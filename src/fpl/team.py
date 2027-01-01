"""Your squad, with current prices, form, status and next fixtures."""

import re
import unicodedata

from .config import (
    POSITION_IDS, POSITION_NAMES, normalize_name, plain_float)
from .scout import (
    _event_number, _identity_key, fixture_identity, plain_text,
    status_code, team_fixtures)



# Club spellings that are one club for the three-per-club
# cap: "MCI", "Man City" and "Manchester City" counted as
# three clubs, and " ars" split from "ARS", so a fourth
# player from one club passed in silence.
_CLUB_ALIASES = {
    "ARSENAL": "ARS",
    "ASTON VILLA": "AVL",
    "VILLA": "AVL",
    "BOURNEMOUTH": "BOU",
    "AFC BOURNEMOUTH": "BOU",
    "BRENTFORD": "BRE",
    "BRIGHTON": "BHA",
    "BRIGHTON AND HOVE ALBION": "BHA",
    "BRIGHTON HOVE ALBION": "BHA",
    "BURNLEY": "BUR",
    "CHELSEA": "CHE",
    "CRYSTAL PALACE": "CRY",
    "PALACE": "CRY",
    "EVERTON": "EVE",
    "FULHAM": "FUL",
    "LEEDS": "LEE",
    "LEEDS UNITED": "LEE",
    "LIVERPOOL": "LIV",
    "MAN CITY": "MCI",
    "MANCHESTER CITY": "MCI",
    "MAN UTD": "MUN",
    "MAN UNITED": "MUN",
    "MANCHESTER UNITED": "MUN",
    "NEWCASTLE": "NEW",
    "NEWCASTLE UNITED": "NEW",
    "NOTTINGHAM FOREST": "NFO",
    "NOTTM FOREST": "NFO",
    "FOREST": "NFO",
    "SUNDERLAND": "SUN",
    "TOTTENHAM": "TOT",
    "TOTTENHAM HOTSPUR": "TOT",
    "SPURS": "TOT",
    "WEST HAM": "WHU",
    "WEST HAM UNITED": "WHU",
    "WOLVES": "WOL",
    "WOLVERHAMPTON": "WOL",
    "WOLVERHAMPTON WANDERERS": "WOL",
    "IPSWICH": "IPS",
    "IPSWICH TOWN": "IPS",
    "LEICESTER": "LEI",
    "LEICESTER CITY": "LEI",
    "SOUTHAMPTON": "SOU",
    "SHEFFIELD UNITED": "SHU",
    "SHEFF UTD": "SHU",
    "LUTON": "LUT",
    "LUTON TOWN": "LUT",
    "NORWICH": "NOR",
    "NORWICH CITY": "NOR",
    "WATFORD": "WAT",
    "WEST BROM": "WBA",
    "WEST BROMWICH ALBION": "WBA",
    # "West Bromwich" alone and the long QPR name split
    # from their short codes in the cap.
    "WEST BROMWICH": "WBA",
    "QUEENS PARK RANGERS": "QPR",
    "MIDDLESBROUGH": "MID",
    "COVENTRY": "COV",
    "COVENTRY CITY": "COV",
    "BLACKBURN": "BLA",
    "BLACKBURN ROVERS": "BLA",
    "STOKE": "STK",
    "STOKE CITY": "STK",
    "SWANSEA": "SWA",
    "SWANSEA CITY": "SWA",
    "CARDIFF": "CAR",
    "CARDIFF CITY": "CAR",
    "HULL": "HUL",
    "HULL CITY": "HUL",
    # Utd spellings and the Boro nickname are the same
    # clubs; "Arsenal FC" is handled by stripping FC/AFC
    # in club_key, which split it from ARS before.
    "MANCHESTER UTD": "MUN",
    "WEST HAM UTD": "WHU",
    "NEWCASTLE UTD": "NEW",
    "LEEDS UTD": "LEE",
    "SHEFFIELD UTD": "SHU",
    "BORO": "MID",
    # "The Arsenal", "Sheff United", "Brighton and Hove"
    # and "Wolves Wanderers" counted apart from their
    # clubs; "Nott'm Forest" reaches NOTTM FOREST once
    # the apostrophe goes in club_key below.
    "THE ARSENAL": "ARS",
    "SHEFF UNITED": "SHU",
    "BRIGHTON AND HOVE": "BHA",
    "WOLVES WANDERERS": "WOL",
}


def club_key(team):
    """Canonical club code, or None for an unknown label."""
    if not isinstance(team, str):
        return None
    # Camel-eaten spellings are the same club: "ManCity"
    # counted apart from "Man City", so a fourth City
    # player passed the cap.
    # Invisible characters are not part of a club name:
    # a zero-width space inside "Man City" counted apart
    # from "Man City" in the cap.
    # A trademark sign and the tag characters of a
    # subdivision flag (the England flag beside a club
    # name) are spelling too: "Arsenal\u2122" folded to
    # "ARSENAL TM" and the flag's tag letters counted
    # as a word, so a fourth player passed the cap.
    team = re.sub(
        r"[\u200b-\u200f\u00ad\u180e\ufeff\u061c"
        r"\u2060-\u2064\u202a-\u202e\u2066-\u2069"
        r"\u034f\ufe00-\ufe0f\u2122"
        r"\U000e0000-\U000e007f]", "", team)
    # Accents and fullwidth letters are spelling too:
    # an accented or fullwidth "Arsenal" counted apart
    # from ARS, so a fourth Arsenal player passed the
    # cap. NFKD folds both; the combining marks it
    # splits off go with the accent.
    team = re.sub(r"[\u0300-\u036f]", "",
                  unicodedata.normalize("NFKD", team))
    team = re.sub(r"([a-z]{2,})([A-Z])", r"\1 \2", team)
    # A bracketed qualifier is not part of the club:
    # "Arsenal (ENG)" and "Arsenal (London)" counted
    # apart from ARS, so a fourth Arsenal player
    # passed the cap. The curly-bracket spelling is
    # the same qualifier.
    team = re.sub(r"\([^)]*\)|\[[^\]]*\]|\{[^}]*\}",
                  " ", team)
    # Sentence punctuation and quotes are spelling too:
    # '"Arsenal"', "Arsenal," and "Arsenal:" counted
    # apart from ARS beside the plain name.
    # Typographic separators, emoji and the
    # registered/copyright signs are spelling too: an en-dash or bullet between Man and City,
    # and a club name with an emoji beside it, counted
    # apart from MCI/ARS in the cap. The other Unicode
    # dashes (hyphen, non-breaking hyphen, figure dash,
    # horizontal bar, minus) are the same separator
    # beside the en/em pair, and a modifier-letter or
    # prime apostrophe in "Nott'm Forest" is the same
    # apostrophe below.
    team = re.sub(
        r"[\"\u201c\u201d\u00ab\u00bb`,;:!?/\\|<>*_#~^=+"
        r"\u2010-\u2015\u2212\u2022\u00b7\u30fb\u00ae\u00a9"
        r"\u2600-\u27bf\u2b00-\u2bff"
        r"\U0001f000-\U0001faff]", " ", team)
    # A dotted spelling is the spaced spelling:
    # "Man.City" counted apart from MCI, and "F.C."
    # lands on the spaced initials below.
    words = [word for word in team.strip().upper()
             .replace("&", "AND").replace(".", " ")
             .replace("'", "").replace("\u2019", "")
             .replace("\u2018", "").replace("\u02bc", "")
             .replace("\u2032", "")
             .replace("-", " ").split()
             if word not in ("FC", "AFC")]
    # The spaced initials are the same suffix: "Arsenal
    # F C" and "A F C Bournemouth" counted apart from
    # ARS/BOU beside "Arsenal FC".
    cleaned = []
    index = 0
    while index < len(words):
        if words[index:index + 3] == ["A", "F", "C"]:
            index += 3
        elif words[index:index + 2] == ["F", "C"]:
            index += 2
        else:
            cleaned.append(words[index])
            index += 1
    words = cleaned
    # The company suffix is the same club again:
    # "Arsenal Football Club Limited", "Arsenal FC
    # Ltd" and "Arsenal Holdings plc" counted apart
    # from ARS, so a fourth Arsenal player passed.
    # The US spellings are the same suffix again:
    # "Arsenal Inc", "Man City LLC" and "Chelsea
    # Corp" split from their short codes the same way.
    # The European and dotted spellings split it
    # again: "Arsenal GmbH" (the camel split above
    # leaves GMB H), "Chelsea B.V.", "Man City N.V.",
    # "Arsenal S.A.", "Arsenal Pty Ltd", "Arsenal
    # LLP" and "Arsenal L.L.C." each counted apart
    # from the short code. The spelled-out and full
    # formal suffixes ("Football Club", "Association
    # Football Club") are stripped in the same loop,
    # so a company suffix either side of them goes.
    while words:
        if words[-3:] in (["L", "L", "C"],
                           ["P", "L", "C"]):
            del words[-3:]
        elif words[-2:] in (["B", "V"], ["N", "V"],
                             ["S", "A"], ["GMB", "H"],
                             ["FOOTBALL", "CLUB"]):
            del words[-2:]
        elif words[-1] in (
                "LTD", "LIMITED", "PLC", "HOLDINGS",
                "INC", "LLC", "CORP", "CORPORATION",
                "LLP", "LP", "PTY", "BV", "NV", "SA",
                "GMBH", "CO", "COMPANY", "ASSOCIATION"):
            del words[-1:]
        else:
            break
    key = " ".join(words)
    # An unknown-club label is not a club of its own with
    # room under the cap: "TBC"/"unknown" counted as a
    # fourth club beside the three real ones.
    if not key or key in ("?", "-", "TBC", "UNKNOWN", "NONE",
                          "NULL", "N/A", "NA", "N A"):
        return None
    return _CLUB_ALIASES.get(key, key)

def _clean_number(value, whole=False):
    # The API sends form as a string ("5.0"); parse that, but
    # a boolean or garbled text is missing data.
    # Plain decimals only (plain_float): a huge corrupt int
    # is no form/points figure either.
    number = plain_float(value)
    if number is None or abs(number) >= 10 ** 30:
        return None
    if whole:
        return int(number) if number.is_integer() else None
    return number


def _missing_key(name, team, position):
    """Identity for an id-less row, folded: "Salah"/" salah ",
    ARS/Arsenal and MID/3 are one man, but raw keying
    counted him twice (and his price twice) in the team
    view and the position/club counts."""
    if isinstance(position, bool):
        pos = ""
    elif isinstance(position, (int, float)) \
            and 1 <= position <= 4 \
            and float(position).is_integer():
        # Range first: float() on a huge corrupt position
        # crashed the identity key.
        pos = POSITION_NAMES.get(int(position), "")
    elif isinstance(position, str):
        pos = {"G": "GK", "D": "DEF", "M": "MID",
               "F": "FWD"}.get(position.strip().upper(),
                               position.strip().upper())
    else:
        pos = ""
    # A club id spelled "01" is club 1, not a club called 01.
    club = (_identity_key(team)
            if not isinstance(team, str)
            or team.strip().lstrip("+-").replace(".", "", 1).isdigit()
            else club_key(team))
    return (normalize_name(name), club, pos)


def _is_duplicate(entry, seen_ids, seen_missing):
    """True when this squad row is a player already counted.

    Identity is canonical: id 9, "9" and 9.0 are one player,
    but raw keying counted him twice (and his price twice)
    when the copies disagreed on type, and an unhashable id
    crashed the view outright. Missing ids fall back to
    name/club/position, so distinct id-less players stay
    distinct."""
    player = entry.get("player")
    if isinstance(player, dict):
        player_key = _identity_key(player.get("id"))
        if player_key is not None:
            if player_key in seen_ids:
                return True
            seen_ids.add(player_key)
            return False
        missing_key = _missing_key(
            player.get("web_name"), player.get("team"),
            player.get("element_type"))
    elif player is None:
        missing_key = _missing_key(
            entry.get("web_name"), entry.get("team_short"),
            entry.get("position"))
    else:
        return True
    if not missing_key[0]:
        # No name is no identity: nameless rows at one club
        # are distinct corrupt rows, not one player counted
        # once (folding the club made them collide).
        return False
    # Unhashable name/team values are corrupt rows, not a
    # crash: key them by their text form.
    try:
        hash(missing_key)
    except TypeError:
        missing_key = tuple(str(part) for part in missing_key)
    if missing_key in seen_missing:
        return True
    seen_missing.add(missing_key)
    return False

def next_fixture_info(store, player, from_event):
    """The player's club fixture(s) in the next gameweek itself.

    Returns a dict with opponent, home/away, difficulty (1-5, lower
    is easier), kickoff and gameweek — or None when the club blanks
    that gameweek. It must not slide forward to a later gameweek:
    a captain or XI pick scored on next week's fixture while
    blanking this week is simply wrong. A double gameweek returns
    the first fixture plus `difficulties`/`count` covering both.
    """
    if not isinstance(player, dict) or player.get("team") is None:
        return None
    event = _event_number(from_event)
    if event is None:
        return None
    # No limit of two: a triple gameweek (two postponements
    # landing in one round) is rare but legal, and capping at
    # two silently dropped a whole scoring fixture from the
    # captain/XI score. max_event bounds the window already.
    # One row per fixture, and only the club's own: the same
    # fixture twice (even with an updated difficulty) is not
    # a double gameweek, and a self-fixture priced the club
    # as its own opponent.
    fixtures = team_fixtures(
        store.upcoming_fixtures(
            player["team"], event, limit=10,
            max_event=event),
        player["team"])
    # The store query bounds the gameweek, but a corrupt or
    # handed-in row past it still priced next week's fixture
    # as this week's double: the gameweek is rechecked here,
    # as fixture_difficulties already rechecks its window.
    fixtures = [fixture for fixture in fixtures
                if _event_number(fixture.get("event")) == event]
    # A triple gameweek is the most there is: five distinct
    # rows in one gameweek priced a quintuple gameweek in
    # the count and the reason line, however the captain
    # score itself capped its list at three.
    # Earliest first, by moment not text: the store orders by
    # kickoff, but a handed-in or refreshed list may not, and
    # the double-gameweek headline named the later opponent
    # (and its difficulty) as the next fixture.
    def _kickoff(fixture):
        raw = fixture.get("kickoff_time")
        if isinstance(raw, str):
            try:
                from datetime import datetime, timezone

                parsed = datetime.fromisoformat(
                    re.sub(r"[zZ]$", "+00:00", raw.strip()))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                return (0, parsed.timestamp(), raw)
            except ValueError:
                pass
        return (1, 0.0, str(raw or ""))

    fixtures = sorted(fixtures, key=_kickoff)[:3]
    if not fixtures:
        return None
    fixture = fixtures[0]
    home = _identity_key(player["team"]) is not None and _identity_key(fixture["team_h"]) == _identity_key(player["team"])
    opponent_id = fixture["team_a"] if home else fixture["team_h"]
    opponent = store.team_by_id(opponent_id)
    def _difficulty(fixture):
        difficulty = (
            fixture.get("team_h_difficulty")
            if _identity_key(player["team"]) is not None and _identity_key(fixture.get("team_h")) == _identity_key(player["team"])
            else fixture.get("team_a_difficulty"))
        # Unknown difficulty is average, never the easiest
        # fixture or a crash downstream. Difficulty 2.5 is
        # corrupt: FDR has no half steps.
        if (isinstance(difficulty, bool)
                or not isinstance(difficulty, (int, float))
                or not float(difficulty).is_integer()
                or not 1 <= difficulty <= 5):
            return 3
        return int(difficulty)

    difficulties = [_difficulty(f) for f in fixtures]
    return {
        "opponent": (opponent.get("short_name")
                     if isinstance(opponent, dict)
                     and isinstance(opponent.get("short_name"), str)
                     else "?"),
        "home": home,
        "difficulty": difficulties[0],
        "difficulties": difficulties,
        "count": len(fixtures),
        "kickoff": fixture.get("kickoff_time"),
        "event": event,
    }


def status_text(player):
    """Short status line from the FPL API's own fields."""
    if not isinstance(player, dict):
        return "no live data"
    status = status_code(player.get("status"))
    if status == "a":
        # An available flag carrying injury news or a published
        # chance below 100% is a contradiction, not proof of
        # fitness: the scout discounts by that chance, so the
        # label must not read plain "available" at 25%.
        chance = player.get("chance_of_playing_next_round")
        # The API sends numeric fields as strings elsewhere
        # ("75" form); a string chance read as plain
        # "available" here while the scout discounted him.
        chance = plain_float(chance)
        if chance is not None and 0 <= chance < 100:
            return "%d%% chance of playing" % chance
        news = plain_text(player.get("news"))
        return news or "available"
    if not status:
        # Missing status is not proof of fitness; the scout
        # treats it as doubtful, so the label must not claim
        # "available" (the JS mirror already says this).
        return "status unknown"
    news = plain_text(player.get("news"))
    if news:
        return news
    labels = {
        "i": "injured",
        "d": "doubtful",
        "u": "unavailable",
        "s": "suspended",
        "n": "not available",
    }
    return labels.get(status, "status unknown")


def build_team_view(store, squad, bank, from_event):
    """One row per squad player, grouped by position, plus totals.

    Rows carry the live price from the API (the snapshot price is kept
    alongside for comparison) and the next fixture. Totals use live
    prices only; players with no live data are excluded from the value
    and counted separately.
    """
    rows = []
    value = 0.0
    missing = 0
    bank = plain_float(bank)
    if bank is None:
        bank = 0.0
    import math

    if bank < 0 or bank > 100:
        # A £999m bank is corrupt data, not money (mirror of
        # config._clean_bank); bank is whole tenths, floored.
        bank = 0.0
    bank = math.floor(bank * 10 + 1e-9) / 10.0
    seen_ids = set()
    seen_missing = set()
    for entry in squad if isinstance(squad, (list, tuple)) else []:
        if not isinstance(entry, dict):
            continue
        if _is_duplicate(entry, seen_ids, seen_missing):
            continue
        player = entry.get("player")
        if player is None:
            missing += 1
            rows.append(
                {
                    "id": _identity_key(
                        entry.get("player_id")
                        if entry.get("player_id") is not None
                        else entry.get("id")),
                    "web_name": entry.get("web_name"),
                    "team_short": entry.get("team_short"),
                    "position": entry.get("position"),
                    "cost": None,
                    "cost_snapshot": entry.get("cost_snapshot"),
                    "total_points": None,
                    "form": None,
                    "status": "no live data",
                    "next_fixture": None,
                }
            )
            continue
        # A corrupt or negative price is missing data, not a
        # negative squad value (and a string crashed the view).
        raw_cost = plain_float(player.get("now_cost"))
        cost = raw_cost / 10.0 if raw_cost is not None else None
        # True priced a player at £0.1m and 55.5 at £5.55m:
        # prices are whole tenths.
        if (cost is not None
                and (not raw_cost.is_integer()
                     or not 30 <= raw_cost <= 200)):
            # No FPL player costs £0.1m or £1000m: a corrupt
            # now_cost priced the squad value at either end.
            cost = None
        if cost is not None:
            value += cost
        live_team = store.team_by_id(player.get("team"))
        element_type = player.get("element_type")
        if isinstance(element_type, bool) or not isinstance(
                element_type, int):
            # True priced as a goalkeeper, 2.0 as a defender.
            element_type = None
        rows.append(
            {
                # The id travels with the row, as it already
                # did on foreign-team rows: name-plus-club
                # keying collapsed two same-web-name players
                # at one club into one man in the XI picker.
                "id": _identity_key(player.get("id")),
                "web_name": (player.get("web_name")
                             if isinstance(player.get("web_name"), str)
                             else entry.get("web_name")),
                # Live club, not the snapshot's: position was
                # fixed for this, club was not, so a transferred
                # player still showed (and capped) as his old
                # club in the team view.
                "team_short": (
                    live_team.get("short_name")
                    if isinstance(live_team, dict)
                    and isinstance(live_team.get("short_name"), str)
                    else entry.get("team_short")),
                # Live position, not the snapshot's: a stale or
                # missing snapshot position left the row
                # positionless and the XI picker returned null.
                "position": POSITION_NAMES.get(
                    element_type,
                    entry.get("position")),
                "cost": cost,
                # What a sale raises, when the picks payload
                # reported it: the dashboard transfer check
                # priced the sale at current cost without it.
                # Never above the current cost: a sale raises
                # at most that, so a higher figure is corrupt
                # data inventing bank on the dashboard.
                "selling_price": (
                    entry.get("selling_price")
                    if isinstance(entry.get("selling_price"),
                                  (int, float))
                    and not isinstance(
                        entry.get("selling_price"), bool)
                    # Range before isfinite: a huge corrupt
                    # selling price crashed the team view.
                    and 3.0 <= entry["selling_price"] <= 20.0
                    and math.isfinite(entry["selling_price"])
                    and abs(entry["selling_price"] * 10
                            - round(entry["selling_price"] * 10))
                    < 1e-9
                    and (cost is None
                         or entry["selling_price"] <= cost + 1e-9)
                    else None),
                "cost_snapshot": _clean_number(
                    entry.get("cost_snapshot")),
                # Corrupt points/form passed straight into
                # the view (the export was fixed for this;
                # the team view was not).
                "total_points": _clean_number(
                    player.get("total_points"), whole=True),
                "form": _clean_number(player.get("form")),
                "status": status_text(player),
                "next_fixture": next_fixture_info(store, player, from_event),
            }
        )
    order = {"GK": 0, "DEF": 1, "MID": 2, "FWD": 3}
    rows.sort(key=lambda r: (order.get(r["position"], 9),
                             r["web_name"]
                             if isinstance(r["web_name"], str) else ""))
    return {
        "rows": rows,
        "squad_value": round(value, 1),
        "bank": bank,
        "total_value": round(value + bank, 1),
        "count": len(rows),
        "missing": missing,
    }


def squad_position_counts(squad):
    """How many players per position are in the squad. Live
    position first: the snapshot position goes stale exactly
    like the team view's did."""
    counts = {"GK": 0, "DEF": 0, "MID": 0, "FWD": 0}
    seen_ids = set()
    seen_missing = set()
    for entry in squad if isinstance(squad, (list, tuple)) else []:
        if not isinstance(entry, dict):
            continue
        if _is_duplicate(entry, seen_ids, seen_missing):
            continue
        player = entry.get("player")
        element_type = player.get("element_type") \
            if isinstance(player, dict) else None
        if isinstance(element_type, bool) or not isinstance(
                element_type, int):
            element_type = None
        position = (
            POSITION_NAMES.get(element_type)
            if element_type else None) or entry.get("position")
        if isinstance(position, str):
            # Detailed/full spellings count too: a squad
            # written CB/CDM/ST counted as no defenders,
            # midfielders or forwards at all.
            position = {
                "G": "GK", "GK": "GK", "GOALKEEPER": "GK",
                "GOAL KEEPER": "GK",
                "D": "DEF", "DEF": "DEF", "DEFENDER": "DEF",
                "CB": "DEF", "LB": "DEF", "RB": "DEF",
                "LWB": "DEF", "RWB": "DEF",
                "CENTRE-BACK": "DEF", "CENTRE BACK": "DEF",
                "CENTER-BACK": "DEF", "CENTER BACK": "DEF",
                "FULL-BACK": "DEF", "FULL BACK": "DEF",
                "WING-BACK": "DEF", "WING BACK": "DEF",
                "M": "MID", "MID": "MID", "MIDFIELDER": "MID",
                "CDM": "MID", "DM": "MID", "CM": "MID",
                "CAM": "MID", "AM": "MID", "LM": "MID",
                "RM": "MID", "DEFENSIVE MIDFIELDER": "MID",
                "ATTACKING MIDFIELDER": "MID",
                "CENTRAL MIDFIELDER": "MID",
                "F": "FWD", "FWD": "FWD", "FORWARD": "FWD",
                "ST": "FWD", "CF": "FWD", "SS": "FWD",
                "STRIKER": "FWD", "CENTRE FORWARD": "FWD",
                "CENTRE-FORWARD": "FWD",
                "CENTER FORWARD": "FWD",
                "SECOND STRIKER": "FWD",
                # Sided/full spellings are the same
                # positions: LCB/Left-Back/Holding
                # Midfielder counted as nobody.
                "GOAL-KEEPER": "GK", "KEEPER": "GK",
                "DF": "DEF", "LCB": "DEF", "RCB": "DEF",
                "LEFT-BACK": "DEF", "LEFT BACK": "DEF",
                "RIGHT-BACK": "DEF", "RIGHT BACK": "DEF",
                "FULLBACK": "DEF", "WINGBACK": "DEF",
                "CENTREBACK": "DEF", "CENTERBACK": "DEF",
                "MF": "MID", "DMF": "MID", "CMF": "MID",
                "AMF": "MID", "LDM": "MID", "RDM": "MID",
                "LCM": "MID", "RCM": "MID", "LAM": "MID",
                "RAM": "MID", "MIDFIELD": "MID",
                "DEFENSIVE MIDFIELD": "MID",
                "ATTACKING MIDFIELD": "MID",
                "CENTRAL MIDFIELD": "MID",
                "LEFT MIDFIELDER": "MID",
                "RIGHT MIDFIELDER": "MID",
                "WIDE MIDFIELDER": "MID",
                "CENTRE MIDFIELDER": "MID",
                "HOLDING MIDFIELDER": "MID",
                "BOX TO BOX MIDFIELDER": "MID",
                "FW": "FWD", "LST": "FWD", "RST": "FWD",
                "INSIDE FORWARD": "FWD",
                "LEFT FORWARD": "FWD",
                "RIGHT FORWARD": "FWD",
                "TARGET FORWARD": "FWD",
                "FALSE NINE": "FWD",
                # Hyphen/role spellings beside the map:
                # Goalie, Centre-Half, Left Wing Back and
                # Inside-Forward counted as nobody.
                "GOALIE": "GK", "SWEEPER KEEPER": "GK",
                "CENTRE HALF": "DEF", "CENTER HALF": "DEF",
                "LEFT WING BACK": "DEF",
                "RIGHT WING BACK": "DEF",
                "LEFT CENTRE BACK": "DEF",
                "RIGHT CENTRE BACK": "DEF",
                "LEFT MIDFIELD": "MID", "RIGHT MIDFIELD": "MID",
                "HOLDING MIDFIELD": "MID",
                "DEEP LYING FORWARD": "FWD",
                "WITHDRAWN STRIKER": "FWD",
                "TARGET MAN": "FWD",
            }.get(" ".join(position.strip().upper()
                           .strip("()[]").replace("-", " ")
                           .replace(".", "").split()),
                  position.strip().upper())
        if isinstance(position, str) and position in counts:
            counts[position] += 1
    return counts


def squad_club_counts(squad, store=None):
    """How many players per club are in the squad. Live club
    first when a store is given: a player who changed clubs
    since the snapshot was still counted for his old club,
    the same undercount validate_transfer was fixed for."""
    counts = {}
    seen_ids = set()
    seen_missing = set()
    for entry in squad if isinstance(squad, (list, tuple)) else []:
        if not isinstance(entry, dict):
            continue
        if _is_duplicate(entry, seen_ids, seen_missing):
            continue
        club = entry.get("team_short")
        player = entry.get("player")
        if store is not None and isinstance(player, dict):
            team = store.team_by_id(player.get("team"))
            if isinstance(team, dict) and isinstance(
                    team.get("short_name"), str):
                club = team.get("short_name")
        key = club_key(club)
        if key:
            counts[key] = counts.get(key, 0) + 1
    return counts
