"""Fixture difficulty for the next few gameweeks.

For every club: the next fixtures with opponent, home/away and
difficulty (1-5, lower is easier), the average difficulty of the run,
and whether the club blanks (0 fixtures) or doubles (2 fixtures) in
any gameweek in the window. Fixture data covers Premier League games
only — European and cup games are not in the FPL feed.
"""

import re

from collections import defaultdict

from .scout import _identity_key, fixture_identity


def _whole(value, low=None, high=None):
    """A whole number in range, or None. Event 19.5 invented
    a gameweek, True was gameweek 1, and difficulty 2.5
    averaged into the run as if FDR had half steps."""
    if isinstance(value, bool):
        return None
    if isinstance(value, float):
        if not value.is_integer():
            return None
        value = int(value)
    if not isinstance(value, int):
        return None
    if low is not None and value < low:
        return None
    if high is not None and value > high:
        return None
    return value


def team_runs(store, from_event, weeks=5):
    """One entry per club: fixtures, average difficulty, blanks and
    doubles in the window."""
    # Sorted and de-duplicated: an out-of-order or repeated
    # event list silently took the wrong window of gameweeks.
    # A season has 38 gameweeks: a corrupt event 99 in the
    # cache stretched the window past the season and invented
    # blanks in gameweeks that do not exist.
    weeks = min(_whole(weeks, low=0) or 0, 38)
    from_event = _whole(from_event, low=1, high=38)
    if from_event is None:
        return []
    # The window is consecutive gameweeks from from_event, not
    # the next `weeks` events the cache happens to list: a
    # missing GW20 row slid the window to GW22 and the blank
    # that was GW20 for everyone vanished. It still stops at
    # the last gameweek the cache knows (GW38 has no GW39-42
    # blanks after it).
    known = [event_id for e in store.events() if isinstance(e, dict)
             for event_id in [_whole(e.get("id"), low=1, high=38)]
             if event_id is not None and event_id >= from_event]
    if not known or not weeks:
        events = []
    else:
        events = list(range(
            from_event, min(from_event + weeks, max(known) + 1)))
    fixtures_by_team_event = defaultdict(list)
    seen_fixtures = set()
    for fixture in store.fixtures():
        if not isinstance(fixture, dict):
            continue
        if _whole(fixture.get("event"), low=1, high=38) not in events:
            continue
        fixture = dict(
            fixture, event=_whole(fixture.get("event"), low=1, high=38))
        if fixture.get("team_h") is None or fixture.get("team_a") is None:
            continue
        finished = fixture.get("finished")
        if finished is True or finished == 1 or (
                isinstance(finished, str)
                and finished.strip().lower() in ("true", "1")):
            # A finished fixture is not a scoring chance in the
            # run, however it landed in the window.
            continue
        # The same fixture twice invented a double gameweek,
        # even with an updated difficulty on the second row;
        # a club cannot play itself either.
        identity = fixture_identity(fixture)
        if identity in seen_fixtures:
            continue
        seen_fixtures.add(identity)
        if _identity_key(fixture.get("team_h")) is None or _identity_key(fixture.get("team_h")) == _identity_key(fixture.get("team_a")):
            continue
        fixtures_by_team_event[
            (_identity_key(fixture["team_h"]), fixture["event"])].append(fixture)
        fixtures_by_team_event[
            (_identity_key(fixture["team_a"]), fixture["event"])].append(fixture)
    runs = []
    seen_teams = set()
    for team in store.teams():
        if not isinstance(team, dict) or team.get("id") is None:
            continue
        # A duplicated club row listed the club twice.
        if _identity_key(team["id"]) in seen_teams:
            continue
        seen_teams.add(_identity_key(team["id"]))
        fixtures = []
        blanks = []
        doubles = []
        total_difficulty = 0
        count = 0
        for event_id in events:
            team_fixtures = fixtures_by_team_event.get(
                (_identity_key(team["id"]), event_id), []
            )
            if not team_fixtures:
                blanks.append(event_id)
            if len(team_fixtures) > 1:
                doubles.append(event_id)
            # Kickoff order, not cache order: a double
            # gameweek listed its later fixture first.
            def _kickoff(fixture):
                from datetime import datetime, timezone

                raw = fixture.get("kickoff_time")
                if isinstance(raw, str):
                    try:
                        parsed = datetime.fromisoformat(
                            re.sub(r"[zZ]$", "+00:00", raw.strip()))
                    except ValueError:
                        parsed = None
                    if parsed is not None:
                        if parsed.tzinfo is None:
                            parsed = parsed.replace(
                                tzinfo=timezone.utc)
                        return (0, parsed.timestamp())
                return (1, 0.0)

            # At most a triple gameweek: five distinct rows in
            # one gameweek priced a quintuple in the average
            # and the formatted run, as every other surface
            # already caps at three. Earliest fixtures count.
            for fixture in sorted(team_fixtures, key=_kickoff)[:3]:
                home = _identity_key(fixture["team_h"]) == _identity_key(team["id"])
                opponent_id = fixture["team_a"] if home else fixture["team_h"]
                opponent = store.team_by_id(opponent_id)
                difficulty = _whole(
                    fixture.get("team_h_difficulty") if home
                    else fixture.get("team_a_difficulty"), 1, 5)
                if difficulty is None:
                    # Unknown difficulty is not a crash and not
                    # an easy fixture: price it as average and
                    # say so in the row.
                    difficulty = None
                fixtures.append(
                    {
                        "event": event_id,
                        "opponent": (opponent.get("short_name")
                                     if isinstance(opponent, dict)
                                     and isinstance(
                                         opponent.get("short_name"), str)
                                     else "?"),
                        "home": home,
                        "difficulty": difficulty,
                    }
                )
                # Unknown difficulty counts as average in the
                # mean, as the ranking key already prices it:
                # excluding it read one easy fixture plus an
                # unknown as a 1.0 average run.
                total_difficulty += (
                    difficulty if difficulty is not None else 3)
                count += 1
        runs.append(
            {
                "team": team,
                "weeks": len(events),
                "fixtures": fixtures,
                "avg_difficulty": (
                    round(total_difficulty / count, 2) if count else None
                ),
                "blanks": blanks,
                "doubles": doubles,
            }
        )
    return runs


def _run_key(run):
    """Ranking key for a run: scoring opportunity per gameweek.

    Average difficulty alone called one easy fixture plus four
    blanks the easiest run in the league. Each fixture is worth
    6 - difficulty (5 for the easiest, 1 for the hardest), a
    blank is worth nothing, and the total is spread over the
    gameweeks in the window — so a double gameweek is an extra
    scoring chance, not, as the old per-fixture average had it,
    exactly as good as not playing the extra match. Lower is
    easier. Unknown difficulty counts as average (3)."""
    if not isinstance(run, dict):
        return 0.0
    fixtures = run.get("fixtures")
    fixtures = fixtures if isinstance(fixtures, list) else []
    blanks = run.get("blanks")
    blanks = blanks if isinstance(blanks, list) else []
    # Distinct gameweeks, not fixture rows: a double gameweek
    # with no weeks field counted as two weeks and halved its
    # own value. A corrupt blanks field crashed len().
    fixture_weeks = {
        _whole(f.get("event"), low=1, high=38)
        for f in fixtures if isinstance(f, dict)}
    fixture_weeks.discard(None)
    weeks = _whole(run.get("weeks"), low=1, high=38) or (
        len(fixture_weeks) + len(blanks)) or 1
    def _difficulty(fixture):
        if not isinstance(fixture, dict):
            return 3
        return _whole(fixture.get("difficulty"), 1, 5) or 3

    # Same triple cap for a handed-in run: a fourth fixture
    # in one gameweek is not a fourth scoring chance.
    per_event = {}
    value = 0
    for fixture in fixtures:
        event = _whole(fixture.get("event"), low=1, high=38) \
            if isinstance(fixture, dict) else None
        if event is not None:
            per_event[event] = per_event.get(event, 0) + 1
            if per_event[event] > 3:
                continue
        value += 6 - _difficulty(fixture)
    return -value / weeks


def best_runs(runs, limit=5):
    """Easiest fixture runs first (lowest ranking difficulty,
    blanks counted — see _run_key)."""
    ranked = [r for r in runs if isinstance(r, dict)
              and (r.get("fixtures") or r.get("blanks"))] \
        if isinstance(runs, (list, tuple)) else []
    ranked.sort(key=_run_key)
    limit = _whole(limit, low=0) or 0
    return ranked[:limit]


def worst_runs(runs, limit=5):
    """Hardest fixture runs first (blanks counted)."""
    ranked = [r for r in runs if isinstance(r, dict)
              and (r.get("fixtures") or r.get("blanks"))] \
        if isinstance(runs, (list, tuple)) else []
    ranked.sort(key=_run_key, reverse=True)
    limit = _whole(limit, low=0) or 0
    return ranked[:limit]


def format_run(run):
    """Compact fixture list, e.g. 'BOU (H) d4, BRE (A) d4, MCI (A) d5'."""
    parts = []
    fixtures = run.get("fixtures") if isinstance(run, dict) else None
    for fixture in fixtures if isinstance(fixtures, list) else []:
        if not isinstance(fixture, dict):
            continue
        difficulty = _whole(fixture.get("difficulty"), 1, 5)
        parts.append(
            "%s (%s) d%s"
            % (
                fixture.get("opponent") or "?",
                # "false" (text) is truthy and read as home.
                "H" if fixture.get("home") is True else "A",
                difficulty if difficulty is not None else "?",
            )
        )
    return ", ".join(parts)
