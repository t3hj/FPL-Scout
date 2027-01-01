"""Official Fantasy Premier League API client.

This is the ONLY module in the project that talks to the FPL API.
Everything else reads from the local SQLite cache (see store.py), so if
the data source ever needs to change, only this file changes.

The API is official, free and needs no key or account. Responses are
parsed defensively: missing fields fall back to None instead of raising.
"""

import requests

BASE = "https://fantasy.premierleague.com/api"
HEADERS = {"User-Agent": "FPL-Scout/0.1"}
TIMEOUT = 30


def _id(value, label):
    """A positive whole-number id, or ValueError. Ids arrive
    from config and the dashboard; interpolating one unchecked
    let "../../bootstrap-static" walk out of the entry path."""
    if isinstance(value, bool):
        raise ValueError("invalid %s: %r" % (label, value))
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("invalid %s: %r" % (label, value)) from None
    if str(value).strip() != str(number) or number <= 0:
        raise ValueError("invalid %s: %r" % (label, value))
    return number


def get_json(path):
    """GET an API path and return the parsed JSON body."""
    url = BASE + path
    response = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    response.raise_for_status()
    return response.json()


def bootstrap_static():
    """Players, teams, gameweeks and element types (one call)."""
    return get_json("/bootstrap-static/")


def fixtures():
    """All Premier League fixtures with difficulty ratings."""
    return get_json("/fixtures/")


def entry(entry_id):
    """Manager info for an FPL entry (team name, rank, chips used)."""
    return get_json("/entry/%s/" % _id(entry_id, "entry id"))


def entry_picks(entry_id, gameweek):
    """A manager's picks, captain and transfers for one gameweek."""
    # Gameweek 99 is not a gameweek: it fetched a picks
    # page that cannot exist and the fallback hid why.
    week = _id(gameweek, "gameweek")
    if not 1 <= week <= 38:
        raise ValueError("invalid gameweek: %r" % (gameweek,))
    return get_json("/entry/%s/event/%s/picks/"
                    % (_id(entry_id, "entry id"), week))


def entry_history(entry_id):
    """A manager's season history: points and rank per gameweek."""
    return get_json("/entry/%s/history/" % _id(entry_id, "entry id"))


def element_summary(player_id):
    """Per-player fixtures, gameweek history and past seasons."""
    return get_json("/element-summary/%s/" % _id(player_id, "player id"))
