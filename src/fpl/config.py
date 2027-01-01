"""Team configuration: the snapshot squad and the optional FPL entry ID.

The squad ships as a snapshot in config/team.yaml. When an entry ID is
set there, the live squad is pulled from the official FPL API instead;
when it is not set (or the API call fails), the snapshot is used. No
team data is ever invented: a snapshot player that cannot be matched
to a live player is reported as unmatched, not guessed.
"""

import re

import yaml

POSITION_IDS = {"GK": 1, "DEF": 2, "MID": 3, "FWD": 4}
POSITION_NAMES = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}

# One free transfer per gameweek, banked up to five in total (the
# official rule; the API's max_extra_free_transfers=4 is the four
# extra on top of the weekly one).
MAX_BANKED_TRANSFERS = 5


def plain_float(value):
    """A finite float from a number or a plain decimal
    string, or None. float()/Number() alone disagree on
    exotic spellings: Python read "1_5" as a £15m bank and
    a "2_5"% chance that un-vetoed an injured player,
    while the dashboard read "0x19" as that same 25%
    chance and "0x2" as two free transfers. No feed writes
    either spelling; both surfaces now read only plain
    decimals, so a corrupt spelling is no number anywhere."""
    import math

    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip()
        if not re.fullmatch(
                r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", text):
            return None
        value = float(text)
    if not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _clean_bank(value):
    """A bank balance in millions, or 0. A string, infinity
    or a negative bank flowed into the dashboard and priced
    transfers against money that does not exist."""
    import math

    if isinstance(value, str):
        # A quoted number in the YAML is the same bank;
        # reading it as 0 priced transfers against no money.
        # So is the way a manager writes it: "£1.5m", "1.5m"
        # and "£1.5" all read as no bank at all.
        text = value.strip()
        # The labelled forms a manager writes in notes:
        # "bank: £1.5m", "£1.5m in the bank" and "1.5m bank"
        # read as no bank beside the bare "£1.5m".
        # The label needs its separator: a bare prefix
        # strip ate the "bank" of "banked 1.5" and left
        # "ed 1.5" as no bank.
        text = re.sub(r"(?i)^(?:in the )?bank(?:\s*[:=]\s*|\s+)",
                      "", text)
        text = re.sub(r"(?i)\s+(?:in the bank|in bank|bank)$",
                      "", text)
        # "ITB: 1.5", "1.5 ITB", "£1.5m in bank",
        # "banked 1.5", "budget remaining 1.5",
        # "money left: 1.5", "left in bank 1.5",
        # "spare cash 1.5", "cash: 1.5" and "funds: 1.5"
        # read as no bank beside "bank: £1.5m".
        text = re.sub(
            r"(?i)^(?:itb|banked|budget\s+remaining|"
            r"money\s+left|left\s+in\s+(?:the\s+)?bank|"
            r"spare\s+cash|cash|funds)\s*[:=]?\s*",
            "", text)
        text = re.sub(r"(?i)\s+itb$", "", text)
        # "Bank balance: £1.5m", "balance: £1.5m",
        # "remaining bank: 1.5", "bank remaining 1.5",
        # "£1.5m remaining" and "money in bank 1.5" are
        # the same labelled bank beside "bank: £1.5m".
        text = re.sub(
            r"(?i)^(?:bank\s+balance|balance|"
            r"remaining\s+bank|bank\s+remaining|"
            r"money\s+in\s+(?:the\s+)?bank|remaining)"
            r"\s*[:=]?\s*", "", text)
        text = re.sub(r"(?i)\s+remaining$", "", text)
        # A decimal comma is not a thousands separator:
        # stripping every comma read "1,5" and "£1,5m" as
        # a £15m bank that does not exist. Commas in
        # thousands groups ("£1,500,000") still strip.
        if re.fullmatch(
                r"(?i)(?:£|gbp)?\s*\d+,\d{1,2}\s*"
                r"(?:m|millions?|gbp)?", text):
            text = text.replace(",", ".")
        else:
            text = text.replace(",", "")
        # "GBP 1.5", "1.5 GBP", "£1.5 million" and the
        # pounds form "£1,500,000" are the same bank beside
        # "£1.5m"; each read as no bank at all. So are
        # "£1500k", "1.5 million pounds" and a trailing
        # full stop ("£1.5m.").
        had_pound = text.startswith("£") or \
            text.lower().startswith("gbp")
        text = re.sub(r"(?i)^(?:£|gbp)\s*", "", text)
        text = text.rstrip(".")
        thousands = bool(re.search(r"(?i)k$", text))
        text = re.sub(
            r"(?i)\s*(?:gbp|millions?(?:\s+pounds?)?|m|k)$",
            "", text)
        value = plain_float(text)
        if value is None:
            return 0.0
        if thousands:
            value = value / 1000.0
        elif had_pound and value >= 10000:
            value = value / 1000000.0
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    if value < 0 or value > 100 or not math.isfinite(value):
        return 0.0
    # Bank is whole tenths: 1.234 priced transfers against
    # £34k that does not exist. Floor, never round up.
    return math.floor(value * 10 + 1e-9) / 10.0


def _clean_free_transfers(value):
    """Whole free transfers, capped at the official five. A
    configured 99 offered ninety-nine free transfers."""
    import math

    if isinstance(value, str):
        value = plain_float(value)
        if value is None:
            return 0
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    if value < 0 or (isinstance(value, float)
                      and (not math.isfinite(value)
                           or not value.is_integer())):
        # 2.9 free transfers truncated to a plausible two;
        # a fractional count is corrupt, not a bank. The
        # float checks stay float-only: isfinite(10**400)
        # raised OverflowError on a huge configured count,
        # which caps at five like 99 does.
        return 0
    return max(0, min(MAX_BANKED_TRANSFERS, int(value)))


def _clean_chips(value):
    if not isinstance(value, dict):
        return {}
    cleaned = {}
    for key, item in value.items():
        # A config keyed "bbench" was dropped whole, and the
        # spent Bench Boost it recorded was offered again.
        name = _chip_name(key)
        if name and isinstance(item, str):
            cleaned[name] = item
    return cleaned


def load_config(path):
    """Load config/team.yaml. Returns a dict with defaults filled in."""
    with open(path, "r", encoding="utf-8") as handle:
        try:
            config = yaml.safe_load(handle) or {}
        except ValueError:
            # A 5000-digit integer in the YAML crashed the
            # loader on Python's conversion limit and took
            # every command with it; defaults are the honest
            # reading of a config that cannot be read.
            config = {}
    if not isinstance(config, dict):
        # A list/string config crashed setdefault and took every
        # command with it; defaults plus no squad is the honest
        # reading of a config that says nothing usable.
        config = {}
    config.setdefault("entry_id", None)
    config.setdefault("bank", 0.0)
    config.setdefault("free_transfers", 0)
    config.setdefault("chips", {})
    config.setdefault("squad", [])
    entry_id = config["entry_id"]
    if isinstance(entry_id, str) \
            and entry_id.strip().isascii() \
            and entry_id.strip().isdecimal() \
            and len(entry_id.strip()) <= 18:
        # A quoted entry id in the YAML is the same entry;
        # dropping it silently fell back to the snapshot.
        # ASCII only: an Arabic-digit id fetched an entry
        # the config never named.
        entry_id = int(entry_id.strip())
    if isinstance(entry_id, bool) or not isinstance(entry_id, int) \
            or entry_id <= 0 or entry_id >= 10 ** 18:
        config["entry_id"] = None
    else:
        config["entry_id"] = entry_id
    config["bank"] = _clean_bank(config["bank"])
    config["free_transfers"] = _clean_free_transfers(
        config["free_transfers"])
    # CHIP_NAMES is defined below; resolved at call time.
    config["chips"] = _clean_chips(config["chips"])
    if not isinstance(config["squad"], list):
        config["squad"] = []
    return config


_NAME_FOLDS = {"ø": "o", "ł": "l", "đ": "d", "ß": "ss",
               "æ": "ae", "œ": "oe", "þ": "th", "ı": "i",
               "ð": "d", "ŋ": "n", "ħ": "h", "ŧ": "t",
               # Cyrillic/Greek lookalikes spell one player
               # as two: "Pedrinhо" with a Cyrillic о never
               # matched the snapshot's "Pedrinho".
               "а": "a", "е": "e", "о": "o", "р": "p",
               "с": "c", "у": "y", "х": "x", "і": "i",
               "ј": "j", "ѕ": "s", "һ": "h", "ԁ": "d",
               "ο": "o",
               "α": "a", "ε": "e", "ι": "i", "κ": "k",
               "ν": "v", "ρ": "p", "τ": "t", "υ": "u",
               "χ": "x"}


def normalize_name(name):
    """Lowercase a name with spaces and full stops removed, so that
    'N. Jackson' and the API's 'N.Jackson' match. Accents fold
    too: a snapshot typed 'Odegaard' or 'Kante' never matched
    the API's 'Ødegaard' / 'Kanté' and the player read as
    unmatched."""
    if not isinstance(name, str):
        return ""
    import re
    import unicodedata

    # Invisible characters are not part of a name: a
    # zero-width space inside "Pedrinho" never matched the
    # API spelling and the snapshot player went unmatched
    # (mirror of the UCL name_key).
    name = "".join(
        char for char in name
        if ord(char) not in (0x200B, 0x200C, 0x200D, 0x200E,
                             0x200F, 0x00AD, 0x180E, 0xFEFF,
                             0x061C, 0x034F)
        and not 0x2060 <= ord(char) <= 0x2064
        and not 0x202A <= ord(char) <= 0x202E
        and not 0x2066 <= ord(char) <= 0x2069
        and not 0xFE00 <= ord(char) <= 0xFE0F)
    # "StJohn" is Saint John with the space eaten; without
    # the split the St expansion below never fires.
    name = re.sub(r"\bSt(?=[A-Z][a-z])", "St ", name)

    # "Yamal, Lamine" is surname-first, "Vinicius Jr" is
    # Junior abbreviated and deJong is De Jong with the
    # space eaten: each read as a different man from the
    # API spelling and the snapshot player went unmatched.
    if name.count(",") == 1:
        surname, given = name.split(",", 1)
        if surname.strip() and given.strip():
            name = given + " " + surname
    name = re.sub(r"([a-z\u00e0-\u00ff]{2,})([A-Z\u00c0-\u00de])",
                  r"\1 \2", name)
    folded = "".join(
        _NAME_FOLDS.get(char, char) for char in name.lower())
    folded = unicodedata.normalize("NFKD", folded)
    folded = "".join(char for char in folded
                     if not unicodedata.combining(char))
    # Fold again after NFKD: an accented Greek letter
    # decomposes to the base letter the fold map knows
    # (ί to ι), so the tonos spelling keyed apart from
    # the bare one and the player went unmatched. A final
    # sigma is the same letter as the medial one.
    folded = "".join(
        _NAME_FOLDS.get(char, char) for char in folded)
    folded = folded.replace("ς", "σ")
    # Every apostrophe and dash spelling: O‘Neil, O`Neil
    # and Jean—Pierre read as different men from O'Neil
    # and Jean-Pierre.
    folded = " ".join(
        {"jr": "junior", "jnr": "junior", "sr": "senior",
         "st": "saint"}.get(word.strip(".,"), word)
        for word in folded.replace(",", " ").split())
    for char in " .-\u2019'\u2018`\u00b4\u02bc\u02b9\u2032" \
            "\u2010\u2011\u2012\u2013\u2014\u00b7":
        folded = folded.replace(char, "")
    return folded


def match_snapshot_player(store, web_name, team_short):
    """Find the live player for a snapshot entry by name and club.

    Name alone is not enough (two players can share a surname), so the
    club must match too. Returns the player dict, or None.
    """
    # Club spellings are one club, as the cap already knew:
    # " ars ", "Arsenal" and "Man City" read as unmatched
    # beside the exact short codes, so the snapshot player
    # lost his live price, fixture and captain score.
    from .scout import _identity_key
    from .team import club_key

    # A blank or non-text snapshot name is unmatched, not a
    # match for the first nameless cache row at the club;
    # a list name crashed the SQL bind outright.
    if not isinstance(web_name, str) \
            or not normalize_name(web_name):
        return None
    wanted_club = club_key(team_short)
    team = None
    if wanted_club is not None:
        for candidate in store.teams():
            if not isinstance(candidate, dict):
                continue
            if wanted_club in (club_key(candidate.get("short_name")),
                               club_key(candidate.get("name"))):
                team = candidate
                break
    if team is None:
        return None
    wanted = normalize_name(web_name)
    for player in store.players_by_name(web_name):
        if (isinstance(player, dict)
                and _identity_key(player.get("team")) is not None
                and _identity_key(player.get("team"))
                == _identity_key(team.get("id"))):
            return player
    # Fall back to a normalized-name scan (handles spelling variants
    # such as 'N. Jackson' vs 'N.Jackson').
    for player in store.players():
        if (
            isinstance(player, dict)
            and normalize_name(player.get("web_name")) == wanted
            and _identity_key(player.get("team")) is not None
            and _identity_key(player.get("team"))
            == _identity_key(team.get("id"))
        ):
            return player
    return None


def _clean_selling_price(value, tenths=False, now_cost=None):
    """A selling price in £m, or None. The picks API reports
    tenths; a snapshot config writes £m. Whole tenths inside
    the £3.0m-£20.0m price bounds only, and never above the
    current price (now_cost in tenths, when known): a sale
    raises at most the current price, so a higher figure is
    corrupt data inventing bank."""
    # Plain decimals only: float() read a "1_0" selling
    # price as £10.0m and "9_5" tenths as £9.5m, money a
    # sale never raised, beside plain_float everywhere else.
    price = plain_float(value)
    if price is None:
        return None
    if tenths:
        if not price.is_integer():
            return None
        price = price / 10.0
    import math

    if not (math.isfinite(price) and 3.0 <= price <= 20.0
            and abs(price * 10 - round(price * 10)) < 1e-9):
        return None
    # Range before isfinite/float: a huge corrupt
    # current price crashed the selling-price read.
    if isinstance(now_cost, (int, float)) \
            and not isinstance(now_cost, bool) \
            and 30 <= now_cost <= 200 \
            and float(now_cost).is_integer() \
            and price > now_cost / 10.0 + 1e-9:
        return None
    return round(price, 1)


def _squad_from_snapshot(store, config):
    squad = []
    unmatched = []
    entries = config.get("squad")
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            unmatched.append(entry)
            continue
        player = match_snapshot_player(
            store, entry.get("web_name"), entry.get("team")
        )
        squad.append(
            {
                "web_name": entry.get("web_name"),
                "team_short": entry.get("team"),
                "position": entry.get("position"),
                "cost_snapshot": entry.get("cost"),
                # A snapshot may carry the selling price in
                # £m; corrupt is unknown, priced at current
                # cost downstream like a missing one.
                "selling_price": _clean_selling_price(
                    entry.get("selling_price"),
                    now_cost=(player.get("now_cost")
                              if isinstance(player, dict)
                              else None)),
                "player": player,
                "source": "snapshot",
                "is_captain": False,
                "is_vice_captain": False,
            }
        )
        if player is None:
            unmatched.append(entry.get("web_name"))
    return squad, unmatched


def _squad_from_entry(store, api, entry_id, gameweek):
    """Live squad from the API: picks for the given gameweek, mapped to
    cached players. Raises on API failure so the caller can fall back
    to the snapshot."""
    picks_data = api.entry_picks(entry_id, gameweek)
    picks = picks_data.get("picks") if isinstance(picks_data, dict) else None
    squad = []
    unmatched = []
    seen = set()
    for pick in picks if isinstance(picks, list) else []:
        if not isinstance(pick, dict):
            continue
        # A duplicated pick row fielded the same player twice.
        element = pick.get("element")
        if isinstance(element, bool) \
                or not isinstance(element, (int, float)) \
                or element != element \
                or element in (float("inf"), float("-inf")) \
                or element != int(element) or element <= 0:
            unmatched.append(element)
            continue
        element = int(element)
        if element in seen:
            continue
        seen.add(element)
        player = store.player_by_id(element)
        if player is None:
            unmatched.append(element)
            continue
        team = store.team_by_id(player["team"])
        now_cost = player.get("now_cost")
        squad.append(
            {
                "web_name": player["web_name"],
                "team_short": team["short_name"] if team else None,
                # 2.0 is a defender spelled as a float, as
                # everywhere else identity is canonicalised.
                "position": POSITION_NAMES.get(
                    int(player["element_type"])
                    if isinstance(player.get("element_type"),
                                  (int, float))
                    and not isinstance(player.get("element_type"), bool)
                    and float(player["element_type"]).is_integer()
                    else None),
                # A corrupt cost crashed the live squad into
                # the snapshot fallback; unknown is None.
                "cost_snapshot": (
                    now_cost / 10.0
                    if isinstance(now_cost, (int, float))
                    and not isinstance(now_cost, bool)
                    and now_cost == int(now_cost) and now_cost >= 0
                    else None),
                # The picks payload reports what a sale
                # actually raises (tenths): discarding it
                # priced every sale at current cost and
                # suggested replacements the bank could not
                # cover for any player who had risen.
                "selling_price": _clean_selling_price(
                    pick.get("selling_price"), tenths=True,
                    now_cost=now_cost),
                "player": player,
                "source": "live",
                # "false" is truthy: a string flag captained a
                # player the manager never picked.
                "is_captain": pick.get("is_captain") is True,
                "is_vice_captain": pick.get("is_vice_captain") is True,
            }
        )
    return squad, unmatched


def resolve_squad(store, config, api=None):
    """Return (squad, source, notes).

    source is 'live' when the squad was pulled from the API, or
    'snapshot' otherwise. notes lists anything the user should know
    (fallback used, players unmatched). Each squad entry carries the
    live player dict (or None when unmatched) plus its snapshot data.
    """
    entry_id = config.get("entry_id")
    notes = []
    if entry_id and api is not None:
        current = store.current_event()
        gameweek = current["id"] if current else 1
        try:
            squad, unmatched = _squad_from_entry(
                store, api, entry_id, gameweek
            )
            if unmatched:
                notes.append(
                    "Entry picks contained %d player id(s) not in the "
                    "cache; refresh and try again." % len(unmatched)
                )
            return squad, "live", notes
        except Exception as exc:  # noqa: BLE001 - fall back, never crash
            notes.append(
                "Live squad fetch failed (%s); using the snapshot "
                "squad instead." % exc
            )
    squad, unmatched = _squad_from_snapshot(store, config)
    if unmatched:
        notes.append(
            "Could not match to live data (left as snapshot only): "
            + ", ".join(str(name) for name in unmatched)
        )
    return squad, "snapshot", notes


CHIP_NAMES = {
    "freehit": "free_hit",
    "wildcard": "wildcard",
    "bbench": "bench_boost",
    "3xc": "triple_captain",
}

# The dashboard/config spellings of the same chips. A spent
# Bench Boost stored as "bench_boost" (the dashboard's own
# name) or "bench boost" read as never used in the history
# rebuild and was offered again; a config keyed "bbench"
# was dropped by _clean_chips the same way.
_CHIP_ALIASES = {
    "freehit": "free_hit", "free_hit": "free_hit",
    "free hit": "free_hit",
    "wildcard": "wildcard", "wild card": "wildcard",
    "wild-card": "wildcard",
    "bbench": "bench_boost", "bench_boost": "bench_boost",
    "bench boost": "bench_boost", "benchboost": "bench_boost",
    "3xc": "triple_captain",
    "triple_captain": "triple_captain",
    "triple captain": "triple_captain",
    "triplecaptain": "triple_captain",
    # Hyphenated and abbreviated spellings are the same
    # chips: a spent "bench-boost" read as available and
    # was offered again in the week it expires.
    "bench-boost": "bench_boost", "free-hit": "free_hit",
    "triple-captain": "triple_captain",
    "wild_card": "wildcard", "bb": "bench_boost",
    "fh": "free_hit", "tc": "triple_captain",
    "wc": "wildcard",
}


def _chip_name(value):
    """Canonical chip name from any spelling, or None."""
    if not isinstance(value, str):
        return None
    name = value.strip().lower()
    if name in _CHIP_ALIASES:
        return _CHIP_ALIASES[name]
    # The two chip sets are written numbered in exports
    # and notes: "Wildcard 1", "wildcard2", "bbench (2)"
    # read as never used, so a spent chip was offered
    # again in the half it expires. The label forms
    # ("Wildcard chip", "first wildcard", "wildcard_1",
    # "wildcard #1", "free hit!") did the same.
    name = name.strip(" .!")
    # "Used wildcard"/"wildcard played" in a chips-used
    # list read as never used and the spent chip was
    # offered again; a negated note is not a use.
    if re.search(r"\b(?:not|never|unused)\b", name):
        return None
    name = re.sub(r"^(?:used|played|playing)\s+", "", name)
    name = re.sub(r"\s+(?:used|played)$", "", name)
    # "Wildcard active", "on wildcard" and "wildcard
    # week" in a chips list read as never used beside
    # "wildcard played"; a negated note above is not a
    # use, and "no wildcard" stays unrecognised.
    name = re.sub(r"^on\s+", "", name)
    name = re.sub(r"\s+(?:active|week)$", "", name)
    name = re.sub(r"\s+chip$", "", name)
    name = re.sub(r"^(?:first|second)\s+", "", name)
    name = re.sub(r"\s*\((?:first|second)\)$", "", name)
    if name == "3x captain":
        return "triple_captain"
    numbered = re.sub(r"[\s_\-#]*\(?[12]\)?$", "", name)
    return _CHIP_ALIASES.get(numbered)


# Chips come in two sets: the first expires at the GW19 deadline,
# the second runs GW20-38. A chip used in the first half is
# available again in the second; treating each chip as
# once-a-season would show every spent chip as gone from GW20.
CHIP_SECOND_SET_FROM = 20


def _whole_event(value):
    """A gameweek number 1..38, or None. NaN/inf crashed int()
    in every history rebuild that compared event != int(event)
    without a finiteness check first."""
    import math

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not 1 <= value <= 38 or not math.isfinite(value) \
            or value != int(value):
        return None
    return int(value)


def chips_from_history(history, next_gameweek=None):
    """Chips status from an entry history payload, for the given
    next gameweek: a chip used in the current half reads
    'used GWn', the rest are available. Without a gameweek the
    latest use is reported as-is (the dashboard layer re-checks
    the half before offering a chip)."""
    if not isinstance(history, dict):
        history = {}
    # A corrupt next gameweek (NaN, 99, "x") made every
    # same-half comparison False in a different direction:
    # NaN hid a second-half Bench Boost already spent, which
    # is the chip decision this feeds. Unknown means unknown:
    # report the latest use as-is, as without a gameweek.
    import math

    next_gameweek = _whole_event(next_gameweek)
    chips = {name: "available" for name in CHIP_NAMES.values()}
    # A chips field that is not a list (123 from a corrupt
    # payload) crashed iterating it, and the caller then
    # discarded the whole live history for the configured
    # values; the dashboard mirror already reads it as no
    # chip rows. The current rows are guarded the same way.
    chip_rows = history.get("chips", [])
    for chip in (chip_rows if isinstance(chip_rows, list) else []):
        if not isinstance(chip, dict):
            continue
        # "Bbench" or "bbench " is the same spent chip: exact
        # matching read both as never used and offered a
        # Bench Boost that was already gone.
        name = _chip_name(chip.get("name"))
        # A corrupt event ("x", 99, -1, NaN, inf) crashed the
        # half check or spent a chip in a gameweek that does
        # not exist.
        event = _whole_event(chip.get("event"))
        if not name or event is None:
            continue
        # A use dated after the gameweek being decided has
        # not happened yet: a GW35 Bench Boost in the history
        # read for GW30 blocked the chip for five weeks.
        if next_gameweek is not None and event > next_gameweek:
            continue
        if next_gameweek is not None:
            same_half = (event >= CHIP_SECOND_SET_FROM) == (
                next_gameweek >= CHIP_SECOND_SET_FROM)
            # Free Hit cannot be played in consecutive gameweeks,
            # so a GW19 Free Hit still blocks GW20 even though
            # the second chip set starts there. Stripping it here
            # hid that from the dashboard layer, which knew the
            # rule but never saw the GW19 use.
            fh_blocks_next = (
                name == "free_hit" and event == next_gameweek - 1)
            if not same_half and not fh_blocks_next:
                continue
        # A duplicated chip row out of order overwrote the
        # later use with the earlier one.
        previous = chips[name]
        if previous == "available" or event > int(
                previous.split("GW")[1]):
            chips[name] = "used GW%d" % event
    return chips


def free_transfers_from_history(history, next_gameweek=None):
    """Free transfers available for the next gameweek, rebuilt from the
    transfer history: one free transfer per gameweek, banked up to
    five in total, each extra transfer costing four points. Returns 1
    when the history is empty (start of the season).

    Five is the official cap. The API field
    game_settings/max_extra_free_transfers is 4 because it counts the
    extra transfers banked on top of the weekly one (1 + 4 = 5), not
    the total available.
    """
    if not isinstance(history, dict):
        return 1
    current = history.get("current", []) or []
    if not isinstance(current, list) or not current:
        return 1
    # A Wildcard/Free Hit week keeps the transfers banked from
    # earlier weeks: the chip uses that week's own transfer, so
    # the count available the following week is unchanged.
    # Counting the chip week's unlimited transfers as spending
    # the bank wiped it to one.
    chip_rows = history.get("chips", [])
    chip_weeks = {
        event
        for chip in (chip_rows
                     if isinstance(chip_rows, list) else [])
        if isinstance(chip, dict)
        and _chip_name(chip.get("name")) in ("wildcard", "free_hit")
        for event in [_whole_event(chip.get("event"))]
        if event is not None
    }
    banked = 0
    previous_event = None
    # A duplicated gameweek row banked an extra transfer: the
    # gap arithmetic counts each row as a week. Keep the last
    # row per event.
    nxt_known = _whole_event(next_gameweek)
    by_event = {}
    for event in current:
        if not isinstance(event, dict):
            continue
        event_id = _whole_event(event.get("event"))
        if event_id is None:
            continue
        # Rows from the next gameweek on have not banked
        # anything yet: a future GW30 row read for GW19
        # banked up to the five-transfer cap.
        if nxt_known is not None and event_id >= nxt_known:
            continue
        by_event[event_id] = event
    for event_id in sorted(by_event):
        event = by_event[event_id]
        if previous_event is None:
            # The first recorded week is squad setup, not a
            # transfer week: changes are unlimited until the
            # first deadline and the first free transfer
            # arrives for the week after, whenever the
            # manager joined. Counting it as a quiet
            # transfer week banked one nobody had — two
            # free transfers in GW2 for a GW1 joiner, and
            # the same phantom for a GW10 joiner read for
            # GW11 — and a points hit priced free until
            # the cap absorbed it.
            previous_event = event_id
            continue
        # Weeks missing from the history still each add a
        # transfer, up to the cap.
        gap = 1 if previous_event is None else max(
            1, event_id - previous_event)
        available = min(MAX_BANKED_TRANSFERS, banked + gap)
        if event_id in chip_weeks:
            banked = available - 1
        else:
            def _count(value):
                number = plain_float(value)
                if number is None:
                    return 0
                # An infinite count crashed int() and took the
                # whole history rebuild with it; a fractional
                # one (2.9 transfers) truncated into a plausible
                # spend and banked a transfer nobody had.
                if number <= 0 or not number.is_integer():
                    return 0
                return int(number)

            transfers = _count(event.get("event_transfers"))
            # A negative or oversized cost invented free
            # transfers: paid transfers cannot exceed the
            # transfers made.
            paid = min(transfers,
                       _count(event.get("event_transfers_cost")) // 4)
            free_used = transfers - paid
            banked = max(0, available - free_used)
        previous_event = event_id
    # Weeks between the last recorded row and the next
    # gameweek bank a transfer each, like weeks missing
    # inside the history: a history ending at GW16 read for
    # GW19 returned one free transfer however quiet GW17
    # and GW18 had been, because only the weekly one after
    # the last row was ever added.
    nxt = _whole_event(next_gameweek)
    if nxt is not None and previous_event is not None \
            and nxt - 1 > previous_event:
        banked = min(
            MAX_BANKED_TRANSFERS,
            banked + (nxt - 1 - previous_event))
    return min(MAX_BANKED_TRANSFERS, banked + 1)


def resolve_team_info(store, config, api=None):
    """Squad plus bank, free transfers and chips for the dashboard.

    Returns a dict with squad, source, notes, bank, free_transfers
    and chips. The live values come from the FPL API when an entry_id
    is set; any live fetch that fails falls back to the configured
    values and says so in notes.
    """
    squad, source, notes = resolve_squad(store, config, api)
    info = {
        "squad": squad,
        "source": source,
        "notes": notes,
        "bank": _clean_bank(config.get("bank", 0.0)),
        "free_transfers": _clean_free_transfers(
            config.get("free_transfers", 0)),
        "chips": _clean_chips(config.get("chips", {})),
    }
    entry_id = config.get("entry_id")
    if source == "live" and entry_id and api is not None:
        try:
            entry = api.entry(entry_id)
            bank_tenths = entry["last_deadline_bank"]
            if isinstance(bank_tenths, bool) \
                    or not isinstance(bank_tenths, (int, float)) \
                    or bank_tenths != bank_tenths \
                    or bank_tenths in (float("inf"), float("-inf")) \
                    or bank_tenths != int(bank_tenths) \
                    or not 0 <= bank_tenths <= 1000:
                raise ValueError(
                    "corrupt last_deadline_bank %r" % (bank_tenths,))
            info["bank"] = bank_tenths / 10.0
        except Exception as exc:  # noqa: BLE001 - fall back, never crash
            notes.append(
                "Live bank fetch failed (%s); using the configured "
                "bank." % exc
            )
        try:
            history = api.entry_history(entry_id)
            nxt = store.next_event()
            info["chips"] = chips_from_history(
                history, nxt["id"] if nxt else None)
            info["free_transfers"] = free_transfers_from_history(
                history, nxt["id"] if nxt else None)
        except Exception as exc:  # noqa: BLE001 - fall back, never crash
            notes.append(
                "Live chips/history fetch failed (%s); using the "
                "configured values." % exc
            )
    return info
