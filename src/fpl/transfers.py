"""Transfer suggestions that respect the FPL rules.

A sell candidate is ranked by replacement gain — the best legal
replacement's value-free scout score minus the outgoing
player's (see scout_score: with the value term in, cheapness
alone beat output, and the bank it freed was never spent in
the model) — with the
sell case (injured or doubtful status, cold form, hard fixtures)
as the tie-break. Ranking by sell case alone put a form-0 bench
goalkeeper top even when no better keeper was affordable: the
strongest case to sell is worth nothing without a better player
to buy.
A replacement must be the same position, affordable (its cost is no
more than the outgoing player's cost plus the bank), not already in
the squad, and must keep the club count at three or fewer. Every
suggestion is checked with validate_transfer before it is shown — a
transfer that breaks a rule is never suggested.

The outgoing player is priced at his FPL selling price when the
squad carries one (the entry picks API reports it: a player who
has risen since purchase sells for purchase plus half the rise,
rounded down, not his current price — pricing the sale at the
current price suggested replacements the bank could not cover).
Without a selling price (snapshot squad, older data) the current
price is the fallback and the output says so.
"""

import math
import re

from .config import POSITION_IDS, plain_float
from .scout import (
    UNAVAILABLE_STATUSES,
    _identity_key,
    availability_for,
    fixture_ease,
    is_vetoed,
    plain_text,
    player_metrics,
    reason,
    scout_score,
    status_code,
)
from .team import club_key

POSITION_LIMITS = {1: 2, 2: 5, 3: 5, 4: 3}


def _club_identity(team):
    """One club however the player row spells it. A numeric
    team is the API club id; a name is the same club as its
    short code ("Arsenal"/"Arsenal FC" beside "ARS" counted
    apart here, so a fourth Arsenal player passed the cap
    squad_club_counts and the dashboard already enforce by
    club_key). An unknown label ("TBC", "?") is no club."""
    if isinstance(team, str) and not team.strip() \
            .lstrip("+-").replace(".", "", 1).isdigit():
        return club_key(team)
    return _identity_key(team)


def _whole(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    return value if isinstance(value, int) else None


def _limit(value):
    whole = _whole(value)
    return max(0, whole) if whole is not None else 0


def _squad_players(squad):
    if not isinstance(squad, (list, tuple)):
        return []
    return [e for e in squad if isinstance(e, dict)
            and isinstance(e.get("player"), dict)]
MAX_PER_CLUB = 3


def selling_price(squad, outgoing):
    """The outgoing player's selling price in £m, or None.

    Carried on the squad entry from the entry picks payload.
    A corrupt value (boolean, fractional tenths, outside the
    £3.0m-£20.0m price bounds) is unknown, not money. So is
    a selling price above the current price: a sale raises
    at most the current price (purchase plus half any rise,
    or the fallen current price), so a £15.0m selling price
    on a £5.0m player funded a £14.0m replacement from an
    empty bank — money that does not exist."""
    if not isinstance(outgoing, dict):
        return None
    out_key = _identity_key(outgoing.get("id"))
    if out_key is None:
        return None
    for entry in _squad_players(squad):
        if _identity_key(entry["player"].get("id")) != out_key:
            continue
        price = plain_float(entry.get("selling_price"))
        if price is None:
            return None
        if not (3.0 <= price <= 20.0
                and abs(price * 10 - round(price * 10)) < 1e-9):
            return None
        now_cost = outgoing.get("now_cost")
        # Range before isfinite/float: a huge corrupt
        # current price crashed the selling-price read.
        if isinstance(now_cost, (int, float)) \
                and not isinstance(now_cost, bool) \
                and 30 <= now_cost <= 200 \
                and float(now_cost).is_integer() \
                and price > now_cost / 10.0 + 1e-9:
            return None
        return round(price, 1)
    return None




def validate_transfer(squad, outgoing, incoming, bank):
    """Check a one-for-one swap against the FPL rules.

    squad is the resolved squad (config entries with live players).
    outgoing and incoming are player dicts from the cache. bank is in
    £m. Returns (ok, reasons) — reasons is empty when ok is True.
    """
    reasons = []
    if not isinstance(outgoing, dict) or not isinstance(incoming, dict):
        return False, ["missing player data"]
    out_pos = _whole(outgoing.get("element_type"))
    in_pos = _whole(incoming.get("element_type"))
    if out_pos not in POSITION_LIMITS or in_pos not in POSITION_LIMITS:
        reasons.append("unknown position")
    elif out_pos != in_pos:
        reasons.append("different positions")
    def _club(player):
        return _club_identity(player.get("team"))
    if _club(outgoing) is None or _club(incoming) is None:
        reasons.append("unknown club")
    # A missing id is missing identity: an id-less incoming
    # player passed as legal, and an id-less outgoing player
    # matched any id-less squad row as "owned".
    if _identity_key(outgoing.get("id")) is None \
            or _identity_key(incoming.get("id")) is None:
        reasons.append("missing player id")
    squad = _squad_players(squad)
    owned_ids = {
        _identity_key(e["player"].get("id")) for e in squad
        if _identity_key(e["player"].get("id")) is not None
    }
    if _identity_key(outgoing.get("id")) not in owned_ids:
        # Selling a player you do not own: the club-cap check
        # below credits his club with a departure that never
        # happens, so a fourth player from that club passed.
        reasons.append("outgoing player is not in the squad")
    if _identity_key(incoming.get("id")) in owned_ids:
        reasons.append("already in the squad")
    def _cost(player):
        tenths = plain_float(player.get("now_cost"))
        if tenths is None:
            return float("nan")
        # Prices are whole tenths: True was £0.1m, 55.5 £5.55m.
        if not tenths.is_integer():
            return float("nan")
        # No FPL player costs £0.1m or £99m: a corrupt price
        # at either end passed as a bargain or priced every
        # move against money that does not exist.
        if not 30 <= tenths <= 200:
            return float("nan")
        return tenths / 10.0

    # The sale raises the selling price, not the current
    # price: a £5.5m selling price on a £6.0m player with an
    # empty bank cannot fund a £6.0m replacement.
    sell = selling_price(squad, outgoing)
    out_cost = sell if sell is not None else _cost(outgoing)
    in_cost = _cost(incoming)
    bank = plain_float(bank)
    if bank is None:
        bank = float("nan")
    # Bank is whole tenths, as the dashboard mirror
    # already reads it: a £0.15m bank funded a £5.5m
    # signing from a £5.4m sale here while the
    # dashboard called the same move unaffordable —
    # money that does not exist.
    if not (math.isfinite(bank) and math.isfinite(out_cost)
            and math.isfinite(in_cost)) or min(
                bank, out_cost, in_cost) < 0 or bank > 100.0 \
            or abs(bank * 10 - round(bank * 10)) > 1e-9:
        # Negative prices/bank are corrupt data, not a bargain:
        # a -£10m signing passed every affordability check.
        # NaN comparisons are all False, so a NaN bank used to
        # make every price affordable.
        reasons.append("bank or price data is missing")
    elif in_cost > out_cost + bank + 1e-9:
        reasons.append(
            "costs £%.1fm, only £%.1fm available "
            "(outgoing £%.1fm + bank £%.1fm)"
            % (in_cost, out_cost + bank, out_cost, bank)
        )
    out_team = _club(outgoing)
    in_team = _club(incoming)
    # Count live club ids, not the snapshot team_short labels:
    # a missing or stale short (a player who changed clubs
    # since the snapshot) undercounted his club, so a fourth
    # player from it passed as legal. The outgoing player
    # leaves, so a same-club swap never raises the count.
    # One count per player: a duplicated squad row counted the
    # same footballer twice towards his club's cap.
    counted_ids = set()
    in_club_count = 0
    for e in squad:
        player = e["player"]
        player_id = _identity_key(player.get("id"))
        if player_id is not None:
            if player_id in counted_ids:
                continue
            counted_ids.add(player_id)
        if _club_identity(player.get("team")) == in_team \
                and in_team is not None:
            in_club_count += 1
    # The cap binds the squad that results, not the swap in
    # isolation: exempting same-club swaps outright let a squad
    # already holding four from one club swap within it and
    # stay at four, presented as legal.
    resulting = in_club_count + 1
    if (in_team is not None and in_team == out_team
            and _identity_key(outgoing.get("id")) in owned_ids):
        resulting -= 1
    if resulting > MAX_PER_CLUB:
        reasons.append(
            "would be %d players from one club" % resulting)
    if is_vetoed(incoming):
        # No chance of playing: flagged unavailable with none
        # published, or a published 0% under any flag. A flag
        # with a chance above zero is allowed and discounted in
        # the ranking instead of blocked outright.
        if incoming.get("chance_of_playing_next_round") == 0:
            reasons.append(
                "incoming player has a 0% chance of playing")
        else:
            reasons.append(
                "incoming player is %s with no chance of playing "
                "published" % {
                    "i": "injured", "s": "suspended",
                    "u": "unavailable", "n": "not in the squad",
                }.get(status_code(incoming.get("status")), "unavailable"))
    return (not reasons), reasons


def sell_score(metrics):
    """Higher means a stronger case to sell. Availability
    dominates, then form, then fixtures. A vetoed player
    (injured/suspended/unavailable with no chance published)
    is the strongest case whatever the flag letter is — the
    old scoring gave a suspended player +4 and a doubtful one
    +6, so the player who definitely could not play ranked
    below the player who might. A flagged player with a
    published chance is scored by that chance, like a doubt."""
    score = 0.0
    if not isinstance(metrics, dict):
        return 0.0
    availability = metrics.get("availability")
    # "false" (text) is truthy and scored as a veto.
    vetoed = metrics.get("vetoed") is True
    if availability is None and metrics.get("vetoed") is None:
        availability, vetoed = availability_for(
            metrics.get("status"), metrics.get("chance_of_playing"))

    def _finite(value):
        number = plain_float(value)
        return 0.0 if number is None else number

    # Clamp before use, not after: availability 2 scored -8
    # (the fittest player was the strongest sell case in
    # reverse), -1 scored 16, and a string crashed.
    availability = max(0.0, min(1.0, _finite(availability)))
    if vetoed:
        score += 10.0
    else:
        score += 8.0 * (1.0 - availability)
    # Clamp the inputs, not just the bonus: form -100 scored
    # +105 and buried every availability signal; ease -100
    # did the same. Form/ease below zero are corrupt, read
    # as the coldest real value.
    form = max(0.0, min(5.0, _finite(metrics.get("form"))))
    score += 5.0 - form
    if metrics.get("ease") is not None:
        ease = max(0.0, min(3.0, _finite(metrics.get("ease"))))
        score += 3.0 - ease
    return score


def sell_reason(metrics):
    if not isinstance(metrics, dict):
        return "unknown player"
    player = metrics.get("player")
    name = (plain_text(player.get("web_name"))
            if isinstance(player, dict)
            and plain_text(player.get("web_name"))
            else "unknown player")
    def _num(value):
        number = plain_float(value)
        return 0.0 if number is None else number
    parts = []
    # Status case is the feed's spelling: "A" read as not
    # available in the sell reason while availability_for
    # scored the same player fit.
    if status_code(metrics.get("status")) != "a":
        news = metrics.get("news")
        parts.append(plain_text(news) or "not available")
    parts.append("form %.1f" % max(
        0.0, min(15.0, _num(metrics.get("form")))))
    if metrics.get("ease") is not None:
        parts.append("fixtures ease %.1f" % max(
            0.0, min(5.0, _num(metrics.get("ease")))))
    return "%s — %s" % (name, ", ".join(parts))


def sell_candidates(store, squad, from_event, weeks=3, limit=5,
                    team_cache=None):
    """Rank the squad by case to sell. Returns metrics dicts with a
    sell score and a reason."""
    if team_cache is None:
        team_cache = {}
    results = []
    seen_ids = set()
    for entry in _squad_players(squad):
        player = entry["player"]
        player_key = _identity_key(player.get("id"))
        if player_key is not None:
            if player_key in seen_ids:
                continue
            seen_ids.add(player_key)
        metrics = player_metrics(store, player, from_event, weeks=weeks,
                                 team_cache=team_cache)
        metrics["sell_score"] = sell_score(metrics)
        metrics["sell_reason"] = sell_reason(metrics)
        results.append(metrics)
    results.sort(key=lambda m: m["sell_score"], reverse=True)
    return results[:_limit(limit)]


def replacements(store, squad, outgoing, bank, from_event,
                 weeks=3, limit=3, team_cache=None):
    """Best replacements for an outgoing player, all rule-checked."""
    if not isinstance(outgoing, dict):
        return []
    position = _whole(outgoing.get("element_type"))
    if position not in POSITION_LIMITS:
        return []
    owned_ids = {
        _identity_key(e["player"].get("id"))
        for e in _squad_players(squad)
        if _identity_key(e["player"].get("id")) is not None
    }

    def _price(player):
        tenths = plain_float(player.get("now_cost"))
        if tenths is None:
            return None
        if not tenths.is_integer():
            return None
        price = tenths / 10.0
        return price if math.isfinite(price) \
            and 3.0 <= price <= 20.0 else None

    sell = selling_price(squad, outgoing)
    out_cost = sell if sell is not None else _price(outgoing)
    bank = plain_float(bank)
    if bank is None:
        bank = float("nan")
    if team_cache is None:
        team_cache = {}
    results = []
    seen_ids = set()
    for player in store.players():
        if not isinstance(player, dict):
            continue
        if _whole(player.get("element_type")) != position:
            continue
        # No id, no identity: validate_transfer rejects these
        # now, and keying dedupe on None hid the rest.
        player_key = _identity_key(player.get("id"))
        if player_key is None:
            continue
        if player_key in owned_ids or player_key in seen_ids:
            continue
        minutes = plain_float(player.get("minutes")) or 0.0
        if minutes < 90:
            continue
        if is_vetoed(player):
            continue
        # A corrupt price/bank crashed here before
        # validate_transfer could reject it; a negative price
        # passed the affordability pre-filter as a bargain.
        price = _price(player)
        if (price is None or out_cost is None
                or not math.isfinite(bank) or bank < 0
                or price > out_cost + bank + 1e-9):
            continue
        ok, _ = validate_transfer(squad, outgoing, player, bank)
        if not ok:
            continue
        # Marked seen only once a copy is a legal
        # replacement: a first copy under the minutes bar,
        # vetoed or corruptly priced hid his valid copy.
        seen_ids.add(player_key)
        metrics = player_metrics(store, player, from_event, weeks=weeks,
                                 team_cache=team_cache)
        metrics["score"] = scout_score(metrics, include_value=False)
        metrics["reason"] = reason(metrics)
        results.append(metrics)
    results.sort(key=lambda m: m["score"], reverse=True)
    return results[:_limit(limit)]


def transfer_plan(store, squad, bank, from_event, weeks=3,
                  sells=3, replacements_per_sell=3, team_cache=None):
    """Top sells by replacement gain, each with rule-checked
    replacements. Every squad player is considered, not just
    the strongest sell cases: a cold player with a much better
    replacement available outranks an injured player whose only
    replacements are worse. Gain is in scout-score units, not
    points, and can be negative — the plan then shows the
    least-bad swaps, labelled with their gain, not a claim
    that selling helps. The gain is value-free (see module
    docstring): money saved by a downgrade is not credited,
    because no second move spending it is modelled."""
    if team_cache is None:
        team_cache = {}
    # Fetch headroom for the dedupe below: every other sell
    # considered can already head the plan with one signing, so
    # replacements_per_sell plus one per other squad player
    # guarantees a full list survives trimming. Fetching
    # exactly replacements_per_sell meant a sell whose whole
    # shortlist headed earlier moves vanished, however good
    # his next signing was.
    per_sell = _limit(replacements_per_sell)
    squad_size = len(squad) if isinstance(squad, (list, tuple)) else 0
    fetch = per_sell + max(0, squad_size - 1) if per_sell else 0
    plan = []
    for sell in sell_candidates(store, squad, from_event, weeks=weeks,
                                limit=len(squad) if isinstance(squad, (list, tuple)) else 0,
            team_cache=team_cache):
        outgoing = sell["player"]
        options = replacements(
            store, squad, outgoing, bank, from_event,
            weeks=weeks, limit=fetch,
            team_cache=team_cache,
        )
        sell["score"] = scout_score(sell, include_value=False)
        sell["gain"] = (
            options[0]["score"] - sell["score"] if options else None
        )
        plan.append({"sell": sell, "options": options})
    plan.sort(
        key=lambda item: (
            item["sell"]["gain"]
            if item["sell"]["gain"] is not None else float("-inf"),
            item["sell"]["sell_score"],
        ),
        reverse=True,
    )
    # One plan entry per best replacement: the same signing
    # headed the plan once per squad player he could replace,
    # so the top three "moves" were one move stated three
    # ways and every other idea was crowded out.
    seen_incoming = set()
    unique = []
    for item in plan:
        if item["options"]:
            # Dropping the whole sell hid his next-best move:
            # trim to replacements not already heading the
            # plan and reprice the gain on the new best.
            item["options"] = [
                option for option in item["options"]
                if _identity_key(option["player"].get("id"))
                not in seen_incoming][:per_sell]
            if not item["options"]:
                continue
            seen_incoming.add(
                _identity_key(item["options"][0]["player"].get("id")))
            item["sell"]["gain"] = (
                item["options"][0]["score"] - item["sell"]["score"])
        unique.append(item)
    unique.sort(
        key=lambda item: (
            item["sell"]["gain"]
            if item["sell"]["gain"] is not None else float("-inf"),
            item["sell"]["sell_score"],
        ),
        reverse=True,
    )
    return unique[:_limit(sells)]


def validate_squad(squad):
    """Check a whole squad against the FPL rules. Returns a list of
    problems (empty when the squad is legal)."""
    problems = []
    players = [e["player"] for e in _squad_players(squad)]
    # Missing ids are missing data, not the same player twice.
    ids = [_identity_key(player.get("id")) for player in players
           if _identity_key(player.get("id")) is not None]
    if len(ids) != len(set(ids)):
        # A duplicated defender in place of another defender
        # keeps positions and club counts legal on paper.
        problems.append("squad has a player twice")
    if len(players) != 15:
        problems.append("squad has %d players, not 15" % len(players))
    counts = {}
    for player in players:
        element_type = _whole(player.get("element_type"))
        if element_type not in POSITION_LIMITS:
            problems.append("a player has an unknown position")
        counts[element_type] = counts.get(element_type, 0) + 1
    for element_type, wanted in POSITION_LIMITS.items():
        got = counts.get(element_type, 0)
        if got != wanted:
            problems.append(
                "position %d: %d players, need %d"
                % (element_type, got, wanted)
            )
    if any(_identity_key(player.get("id")) is None
           for player in players):
        problems.append("a player has no id")
    # A corrupt or missing price validated as legal beside
    # the unknown-position/id/club checks: a £999.9m (or
    # priceless) squad read as rule-checked, and every
    # affordability sum downstream priced against money
    # that does not exist. Whole tenths in the published
    # £3.0m-£20.0m bounds, as validate_transfer reads it.
    def _usable_price(player):
        tenths = plain_float(player.get("now_cost"))
        return tenths is not None and tenths.is_integer() \
            and 30 <= tenths <= 200
    if any(not _usable_price(player) for player in players):
        problems.append("a player has no usable price")
    clubs = {}
    unknown_club = False
    for player in players:
        # An unknown club is not one big club: fifteen unknown
        # clubs merged into "team None has 15 players". It is
        # still unverifiable against the cap, so say so once.
        team = _club_identity(player.get("team"))
        if team is None:
            unknown_club = True
            continue
        clubs[team] = clubs.get(team, 0) + 1
    if unknown_club:
        problems.append("a player has an unknown club")
    for team_id, count in clubs.items():
        if count > MAX_PER_CLUB:
            problems.append(
                "team %s has %d players (max %d)"
                % (team_id, count, MAX_PER_CLUB)
            )
    return problems
