"""Captain picks for the next gameweek.

The captain score weights recent form and expected goal involvements
against the difficulty of the next fixture:

    captain score = (form + 1) x fixture factor
                    + 2 x xGI/90 x fixture factor
                    + expected clean-sheet points
                    + expected defensive-contribution points

where the fixture factor is (6 - difficulty) / 3, so an easy fixture
(difficulty 1) multiplies form by 1.67 and a hard one (difficulty 5)
by 0.33. The xGI term takes the same fixture factor: left
unscaled, a player's expected involvements against the hardest
fixture counted exactly as against the easiest, while his form
and clean-sheet terms moved — the one attacking term that did
not know who he was playing. Form is the shrunk form from
scout.py, so a cameo's form does not name the captain. A
player with no fixture next gameweek (a blank) is never
picked. A double gameweek sums the score over both fixtures — two
scoring chances, not one. The expected card deduction per fixture
(shrunk cards per 90, capped) is subtracted, and a congested club
is marked down x0.9 — the XI picker already did the congestion
markdown and neither scored cards, so the three surfaces ranked
the same player three different ways. The clean-sheet term
(GK/DEF 4, MID 1, times a Poisson probability from shrunk
expected goals conceded) prices the defensive ceiling xGI
cannot see; goalkeeper saves are still not scored. The
defensive-contribution term (2 points at the position
threshold, priced as a Poisson chance from the shrunk
per-90 rate in scout.py) is not scaled by difficulty: a
harder fixture usually means more defending, and pricing
it down like a clean sheet would invent the opposite
effect. It was missing entirely, so a threshold-hitting
centre-back ranked as if that route did not exist.
"""

import math

from .config import plain_float
from .scout import (
    KNOWN_STATUSES, UNAVAILABLE_STATUSES, _identity_key, _number,
    defensive_contribution_term, discount_score,
    is_vetoed, plain_text, player_metrics, status_code)
from .team import next_fixture_info

# Clean-sheet points by position (GK/DEF 4, MID 1, FWD 0).
CLEAN_SHEET_POINTS = {1: 4.0, 2: 4.0, 3: 1.0, 4: 0.0}


def clean_sheet_term(metrics, difficulty):
    """Expected clean-sheet points for one fixture: the
    position's clean-sheet value times a Poisson clean-sheet
    probability from shrunk expected goals conceded per 90,
    scaled by fixture difficulty. Zero when xGC is unknown —
    unknown is not a certain clean sheet. Form already
    contains some clean-sheet points; this is a ranking score
    and the term is on a points scale, stated, not hidden."""
    if not isinstance(metrics, dict):
        return 0.0
    xgc = metrics.get("xgc90_shrunk")
    element_type = metrics.get("element_type")
    # True is element_type 1 (goalkeeper) by dict lookup, and
    # 2.0 is a defender; neither is a published position.
    if isinstance(element_type, bool) or not isinstance(element_type, int):
        element_type = None
    value = CLEAN_SHEET_POINTS.get(element_type, 0.0)
    # True was xGC 1.0 and scored a clean-sheet term.
    xgc = plain_float(xgc)
    if xgc is None:
        return 0.0
    if not value or xgc < 0:
        # A negative xGC is corrupt, not the tightest defence
        # in the league: clamping it to zero priced a certain
        # clean sheet (the scout score already reads it so).
        return 0.0
    difficulty = plain_float(difficulty)
    if difficulty is None:
        difficulty = 3.0
    difficulty = max(1.0, min(5.0, difficulty))
    return value * math.exp(-xgc * difficulty / 3.0)


def captain_score(metrics, difficulty):
    """Score for one player against one fixture difficulty (1-5),
    or summed over a list of difficulties for a double gameweek."""
    if difficulty is None or not isinstance(metrics, dict):
        return 0.0
    difficulties = (
        difficulty if isinstance(difficulty, (list, tuple))
        else [difficulty]
    )
    # A triple gameweek is the most there is: a fourth entry
    # invented a quadruple gameweek and quadrupled the score.
    difficulties = difficulties[:3]
    def _finite(value):
        number = plain_float(value)
        return 0.0 if number is None else number

    # Negative form inverted the fixture factor: (form + 1)
    # below zero made an easy fixture score worse than a hard
    # one. There is no positive form to multiply, so floor
    # both rates at zero.
    # Clamped like the scout score: form 100 with xGI/90 of 5
    # scored 128, so one corrupt field named the captain.
    form = max(0.0, min(_finite(
        metrics.get("form_shrunk", metrics.get("form"))), 15.0))
    xgi90 = max(0.0, min(_finite(
        metrics.get("xgi90_shrunk", metrics.get("xgi90"))), 2.0))
    card_deduction = max(
        0.0, min(_finite(metrics.get("cards90_shrunk", 0.0)), 0.5))
    availability = _finite(metrics.get("availability", 1.0))
    availability = max(0.0, min(1.0, availability))
    if metrics.get("vetoed") is True:
        # Ruled out next gameweek is a 0% chance whatever the
        # handed-in availability claims; the captain score is
        # for that gameweek alone, so there is no later week
        # in the window to soften it.
        availability = 0.0
    def _difficulty(value):
        # Unknown difficulty counts as average, as in fixture
        # ease: a null entry crashed the sum, and in the JS
        # mirror clamped to difficulty 1, the easiest there is.
        # FDR has no half steps and True is not difficulty 1:
        # 2.5 and True are unknown here as everywhere else.
        number = plain_float(value)
        if number is None or not number.is_integer():
            return 3.0
        return max(1.0, min(5.0, number))

    score = sum(
        (form + 1.0) * (6.0 - _difficulty(d)) / 3.0
        + 2.0 * xgi90 * (6.0 - _difficulty(d)) / 3.0
        + clean_sheet_term(metrics, _difficulty(d))
        + defensive_contribution_term(metrics)
        - card_deduction
        for d in difficulties
    )
    score = discount_score(score, availability)
    if metrics.get("congested") is True:
        score = discount_score(score, 0.9)
    return score


def captain_reason(metrics, fixture):
    player = metrics.get("player") if isinstance(metrics, dict) else None
    name = (plain_text(player.get("web_name"))
            if isinstance(player, dict)
            and plain_text(player.get("web_name"))
            else "unknown player")
    # A fixture spelled as text crashed the reason on
    # fixture.get; it is no fixture.
    if not isinstance(fixture, dict):
        return "%s — no fixture next gameweek" % name
    def _num(value):
        number = plain_float(value)
        return 0.0 if number is None else number

    def _chance():
        # A string chance ("75", the API's habit for numeric
        # fields) crashed the %d format, 999 read as a 999%
        # chance, and True as 1%: parse and clamp it like
        # the availability maths does.
        chance = plain_float(metrics.get("chance_of_playing"))
        if chance is None:
            return None
        return int(max(0.0, min(100.0, chance)))

    difficulty = fixture.get("difficulty")
    # Range before isfinite/float: a huge corrupt difficulty
    # crashed both instead of reading as average.
    difficulty = (
        int(difficulty)
        if isinstance(difficulty, (int, float))
        and not isinstance(difficulty, bool)
        and 1 <= difficulty <= 5
        and float(difficulty).is_integer()
        else 3)
    # The score uses shrunk xGI/90; the reason quoted the raw
    # rate, so a 90-minute player's reason flattered the pick
    # the score had already marked down.
    # Shrunk form, like the shrunk xGI below: the score uses
    # it, and quoting the raw figure flattered a cameo pick.
    reason = ("%s — form %.1f vs %s (%s), difficulty %d, "
              "%.2f shrunk xGI/90") % (
        name,
        max(0.0, min(15.0, _num(
            metrics.get("form_shrunk", metrics.get("form"))))),
        plain_text(fixture.get("opponent")) or "?",
        # "false" (text) is truthy and read as home.
        "home" if fixture.get("home") is True else "away",
        difficulty,
        max(0.0, min(2.0, _num(
            metrics.get("xgi90_shrunk", metrics.get("xgi90"))))),
    )
    status = status_code(metrics.get("status"))
    chance = _chance()
    if status == "d":
        reason += ", doubtful%s" % (
            " (%d%% chance)" % chance if chance is not None else "")
    elif status in UNAVAILABLE_STATUSES:
        # Flagged but with a published chance: discounted by the
        # chance in the score, and the disagreement is shown.
        reason += ", flagged but %s%% chance of playing" % (
            chance if chance is not None else "?",)
    elif status == "a" and _num(
            metrics.get("availability", 1.0)) < 1.0 \
            and metrics.get("availability") is not None:
        reason += ", flagged available but %s%% chance of playing" % (
            chance if chance is not None else "?",)
    elif status not in KNOWN_STATUSES:
        reason += ", status unknown — treated as doubtful"
    xgc = plain_float(metrics.get("xgc90_shrunk"))
    if (xgc is not None and xgc >= 0
            and isinstance(metrics.get("element_type"), int)
            and not isinstance(metrics.get("element_type"), bool)
            and CLEAN_SHEET_POINTS.get(metrics.get("element_type"))):
        # Same rule as clean_sheet_term: a negative xGC is
        # corrupt and shows no chance, not a certain one.
        cs = math.exp(-xgc * difficulty / 3.0)
        reason += ", %.0f%% clean-sheet chance (model)" % (cs * 100)
    defcon = defensive_contribution_term(metrics)
    if defcon >= 0.5:
        reason += (", %.0f%% defensive-contribution "
                   "chance (model)" % (defcon * 50.0))
    if metrics.get("congested") is True:
        reason += ", congested fixtures"
    if metrics.get("suspension_risk") is True:
        reason += ", one yellow from a suspension"
    count = fixture.get("count", 1)
    # Range before isfinite/float, as difficulty above: a
    # huge count or difficulty entry crashed the reason.
    if isinstance(count, (int, float)) \
            and not isinstance(count, bool) \
            and 2 <= count <= 3 \
            and float(count).is_integer():
        raw_difficulties = fixture.get("difficulties")
        difficulties = [
            int(d) for d in (raw_difficulties
                             if isinstance(raw_difficulties,
                                           (list, tuple))
                             else [])
            if isinstance(d, (int, float))
            and not isinstance(d, bool)
            and 1 <= d <= 5
            and float(d).is_integer()][:int(count)]
        reason += ", %s gameweek (difficulties %s)" % (
            "double" if count == 2 else "triple",
            "/".join(str(d) for d in difficulties))
    return reason

def captain_picks(store, squad, from_event, weeks=3, limit=3,
                  team_cache=None):
    """Top captain picks from the squad, each with a score and reason."""
    if team_cache is None:
        team_cache = {}
    results = []
    seen_ids = set()
    # A corrupt (non-list) squad crashed the pick list where
    # every sibling surface reads it as no squad.
    for entry in squad if isinstance(squad, (list, tuple)) else []:
        player = entry.get("player") if isinstance(entry, dict) else None
        if not isinstance(player, dict):
            continue
        player_key = _identity_key(player.get("id"))
        if player_key is not None:
            if player_key in seen_ids:
                continue
            seen_ids.add(player_key)
        if is_vetoed(player):
            continue
        metrics = player_metrics(store, player, from_event, weeks=weeks,
                                 team_cache=team_cache)
        fixture = next_fixture_info(store, player, from_event)
        difficulty = fixture["difficulties"] if fixture else None
        if fixture is None:
            # A blank cannot be a captain pick. Listing one at
            # score 0 made a blank the dashboard's default
            # captain when the whole squad blanked.
            continue
        metrics["fixture"] = fixture
        metrics["captain_score"] = captain_score(metrics, difficulty)
        metrics["captain_reason"] = captain_reason(metrics, fixture)
        results.append(metrics)
    results.sort(key=lambda m: m["captain_score"], reverse=True)
    # Range before float(): a huge int limit crashed
    # float() instead of reading as every pick.
    if isinstance(limit, int) and not isinstance(limit, bool) \
            and limit > 1000000:
        limit = 1000000
    elif isinstance(limit, bool) \
            or not isinstance(limit, (int, float)) \
            or not -1000000 <= limit <= 1000000 \
            or not float(limit).is_integer():
        limit = 0
    return results[:max(0, int(limit))]


def pool_captain_picks(store, from_event, weeks=3, limit=3,
                       team_cache=None):
    """Top captain picks from the whole player pool (for comparison
    with the squad picks). Same scoring, same blank rule."""
    if team_cache is None:
        team_cache = {}
    results = []
    seen_ids = set()
    for player in store.players():
        if not isinstance(player, dict):
            continue
        player_key = _identity_key(player.get("id"))
        if player_key is not None:
            if player_key in seen_ids:
                continue
            seen_ids.add(player_key)
        # Parsed, not raw: a string minutes crashed the
        # comparison and NaN compared False, ranking a player
        # with no usable minutes sample as a captain pick.
        if _number(player.get("minutes")) < 90:
            continue
        if is_vetoed(player):
            continue
        metrics = player_metrics(store, player, from_event, weeks=weeks,
                                 team_cache=team_cache)
        fixture = next_fixture_info(store, player, from_event)
        difficulty = fixture["difficulties"] if fixture else None
        if fixture is None:
            continue
        metrics["fixture"] = fixture
        metrics["captain_score"] = captain_score(metrics, difficulty)
        metrics["captain_reason"] = captain_reason(metrics, fixture)
        results.append(metrics)
    results.sort(key=lambda m: m["captain_score"], reverse=True)
    # Range before float(): a huge int limit crashed
    # float() instead of reading as every pick.
    if isinstance(limit, int) and not isinstance(limit, bool) \
            and limit > 1000000:
        limit = 1000000
    elif isinstance(limit, bool) \
            or not isinstance(limit, (int, float)) \
            or not -1000000 <= limit <= 1000000 \
            or not float(limit).is_integer():
        limit = 0
    return results[:max(0, int(limit))]
