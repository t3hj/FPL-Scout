"""Local SQLite cache for FPL data.

The cache holds the bootstrap (players, teams, gameweeks) and the
fixture list, so every command works offline after a refresh. Only
api.py talks to the network; everything else reads from here.
"""

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .config import plain_float

# Player columns kept from the bootstrap, with their SQLite types.
# Numeric fields that arrive as strings (form, points_per_game, ...)
# are converted to REAL on the way in; anything unparseable is None.
PLAYER_COLUMNS = {
    "id": "INTEGER PRIMARY KEY",
    "web_name": "TEXT",
    "first_name": "TEXT",
    "second_name": "TEXT",
    "team": "INTEGER",
    "element_type": "INTEGER",
    "now_cost": "INTEGER",
    "total_points": "INTEGER",
    "form": "REAL",
    "points_per_game": "REAL",
    "selected_by_percent": "REAL",
    "status": "TEXT",
    "news": "TEXT",
    "chance_of_playing_next_round": "INTEGER",
    "chance_of_playing_this_round": "INTEGER",
    "minutes": "INTEGER",
    "goals_scored": "INTEGER",
    "assists": "INTEGER",
    "clean_sheets": "INTEGER",
    "goals_conceded": "INTEGER",
    "own_goals": "INTEGER",
    "penalties_saved": "INTEGER",
    "penalties_missed": "INTEGER",
    "yellow_cards": "INTEGER",
    "red_cards": "INTEGER",
    "saves": "INTEGER",
    "bonus": "INTEGER",
    "bps": "INTEGER",
    "influence": "REAL",
    "creativity": "REAL",
    "threat": "REAL",
    "ict_index": "REAL",
    "expected_goals": "REAL",
    "expected_assists": "REAL",
    "expected_goal_involvements": "REAL",
    "expected_goals_conceded": "REAL",
    "starts": "INTEGER",
    "transfers_in": "INTEGER",
    "transfers_out": "INTEGER",
    "transfers_in_event": "INTEGER",
    "transfers_out_event": "INTEGER",
    "value_form": "REAL",
    "value_season": "REAL",
    "dreamteam_count": "INTEGER",
    "ep_next": "REAL",
    "ep_this": "REAL",
    # Defensive contributions (CBIT for defenders, CBIRT
    # for midfielders/forwards): the API publishes the
    # season total and per-90; without them the +2
    # threshold route was invisible to every score.
    "defensive_contribution": "INTEGER",
    "defensive_contribution_per_90": "REAL",
}

REAL_COLUMNS = {
    "form", "points_per_game", "selected_by_percent", "influence",
    "creativity", "threat", "ict_index", "expected_goals",
    "expected_assists", "expected_goal_involvements",
    "expected_goals_conceded", "value_form", "value_season",
    "ep_next", "ep_this", "defensive_contribution_per_90",
}


def _to_real(value):
    return plain_float(value)


def _to_int(value):
    number = plain_float(value)
    if number is None or not number.is_integer():
        # 55.5 tenths truncating to 55 repriced a player, and
        # id 1.9 colliding with id 1 merged two players.
        return None
    return int(number)


class Store:
    """SQLite cache at <root>/data/fpl.db."""

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self._create_tables()

    def _create_tables(self):
        player_cols = ", ".join(
            "%s %s" % (name, typ) for name, typ in PLAYER_COLUMNS.items()
        )
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT
            );
            CREATE TABLE IF NOT EXISTS teams (
                id INTEGER PRIMARY KEY,
                name TEXT,
                short_name TEXT,
                strength_overall_home INTEGER,
                strength_overall_away INTEGER,
                strength_attack_home INTEGER,
                strength_attack_away INTEGER,
                strength_defence_home INTEGER,
                strength_defence_away INTEGER
            );
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY,
                name TEXT,
                is_current INTEGER,
                is_next INTEGER,
                deadline_time TEXT,
                finished INTEGER,
                average_entry_score INTEGER,
                most_captained INTEGER,
                top_element INTEGER
            );
            CREATE TABLE IF NOT EXISTS players (%s);
            CREATE TABLE IF NOT EXISTS fixtures (
                id INTEGER PRIMARY KEY,
                code INTEGER,
                event INTEGER,
                finished INTEGER,
                kickoff_time TEXT,
                team_h INTEGER,
                team_a INTEGER,
                team_h_score INTEGER,
                team_a_score INTEGER,
                team_h_difficulty INTEGER,
                team_a_difficulty INTEGER,
                started INTEGER,
                minutes INTEGER
            );
            """
            % player_cols
        )
        # CREATE TABLE IF NOT EXISTS never adds a column to
        # a cache built before it existed: a new field would
        # silently stay missing (and its term zero) until
        # the database was deleted by hand.
        existing = {
            row[1] for row in
            self.conn.execute("PRAGMA table_info(players)")}
        for name, typ in PLAYER_COLUMNS.items():
            if name not in existing:
                self.conn.execute(
                    "ALTER TABLE players ADD COLUMN %s %s"
                    % (name, typ))
        self.conn.commit()

    # -- writes ---------------------------------------------------------

    def set_meta(self, key, value):
        self.conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            (key, str(value)),
        )
        self.conn.commit()

    def get_meta(self, key):
        row = self.conn.execute(
            "SELECT value FROM meta WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else None

    def upsert_bootstrap(self, data):
        """Store teams, gameweeks and players from bootstrap-static.

        A complete bootstrap (teams, events and elements all
        present) is a snapshot: rows it no longer lists are
        pruned, so a player who leaves the league stops being
        scouted and an old gameweek stops being "next", and only
        then is fetched_at stamped. A partial payload upserts
        what it carries but never stamps fetched_at — an empty
        response used to re-label the stale cache as fresh and
        defeat the export's 48h guard."""
        if not isinstance(data, dict):
            return 0, 0, 0
        def dict_rows(key):
            rows = data.get(key)
            if not isinstance(rows, list):
                return []
            # A row with no usable id is not a row: inserting it
            # with a NULL INTEGER PRIMARY KEY made SQLite invent
            # id 1 for it, and one such garbage row per section
            # counted as a "complete" bootstrap that deleted the
            # whole cache and stamped it fresh.
            valid = []
            seen_ids = set()
            for row in rows:
                if not isinstance(row, dict):
                    continue
                row_id = _to_int(row.get("id"))
                if row_id is None or row_id <= 0 or row_id in seen_ids:
                    continue
                seen_ids.add(row_id)
                valid.append(row)
            return valid
        raw_teams = dict_rows("teams")
        raw_events = dict_rows("events")
        raw_elements = dict_rows("elements")
        complete = bool(raw_teams and raw_events and raw_elements)
        if complete:
            self.conn.execute("DELETE FROM teams")
            self.conn.execute("DELETE FROM events")
            self.conn.execute("DELETE FROM players")
        def _text(value):
            return value if isinstance(value, str) else None

        teams = [
            (
                _to_int(t.get("id")),
                _text(t.get("name")),
                _text(t.get("short_name")),
                _to_int(t.get("strength_overall_home")),
                _to_int(t.get("strength_overall_away")),
                _to_int(t.get("strength_attack_home")),
                _to_int(t.get("strength_attack_away")),
                _to_int(t.get("strength_defence_home")),
                _to_int(t.get("strength_defence_away")),
            )
            for t in raw_teams
        ]
        self.conn.executemany(
            "INSERT OR REPLACE INTO teams VALUES (?,?,?,?,?,?,?,?,?)", teams
        )
        # Strict flags: the text "false" is truthy and made a
        # finished gameweek current/next in the cache.
        events = [
            (
                _to_int(e.get("id")),
                _text(e.get("name")),
                1 if e.get("is_current") is True else 0,
                1 if e.get("is_next") is True else 0,
                _text(e.get("deadline_time")),
                1 if e.get("finished") is True else 0,
                _to_int(e.get("average_entry_score")),
                _to_int(e.get("most_captained")),
                _to_int(e.get("top_element")),
            )
            for e in raw_events
        ]
        self.conn.executemany(
            "INSERT OR REPLACE INTO events VALUES (?,?,?,?,?,?,?,?,?)", events
        )
        cols = list(PLAYER_COLUMNS)
        placeholders = ", ".join("?" for _ in cols)
        rows = []
        for p in raw_elements:
            row = []
            for col in cols:
                value = p.get(col)
                if col in REAL_COLUMNS:
                    row.append(_to_real(value))
                elif PLAYER_COLUMNS[col] == "INTEGER" or col == "id":
                    row.append(_to_int(value))
                else:
                    row.append(value if isinstance(value, str) else None)
            rows.append(tuple(row))
        self.conn.executemany(
            "INSERT OR REPLACE INTO players (%s) VALUES (%s)"
            % (", ".join(cols), placeholders),
            rows,
        )
        if complete:
            self.set_meta(
                "fetched_at", datetime.now(timezone.utc).isoformat()
            )
        self.conn.commit()
        return len(teams), len(events), len(rows)

    def upsert_fixtures(self, fixtures):
        """Store the fixture list. A non-empty list is the whole
        season's fixtures, so it replaces the cache: a removed
        or rescheduled fixture used to linger and invent a
        double gameweek. An empty or corrupt list keeps the
        last good cache."""
        if not isinstance(fixtures, list):
            return 0
        # Same rule as the bootstrap: an id-less fixture row
        # replaced the whole fixture list with one invented
        # id-1 row. Only usable rows replace the cache.
        valid = []
        seen_ids = set()
        for fixture in fixtures:
            if not isinstance(fixture, dict):
                continue
            fixture_id = _to_int(fixture.get("id"))
            if fixture_id is None or fixture_id <= 0 \
                    or fixture_id in seen_ids:
                continue
            seen_ids.add(fixture_id)
            valid.append(fixture)
        fixtures = valid
        if not fixtures:
            return 0
        rows = [
            (
                _to_int(f.get("id")),
                _to_int(f.get("code")),
                _to_int(f.get("event")),
                1 if f.get("finished") is True else 0,
                f.get("kickoff_time")
                if isinstance(f.get("kickoff_time"), str) else None,
                _to_int(f.get("team_h")),
                _to_int(f.get("team_a")),
                _to_int(f.get("team_h_score")),
                _to_int(f.get("team_a_score")),
                _to_int(f.get("team_h_difficulty")),
                _to_int(f.get("team_a_difficulty")),
                1 if f.get("started") is True else 0,
                _to_int(f.get("minutes")),
            )
            for f in fixtures
        ]
        self.conn.execute("DELETE FROM fixtures")
        self.conn.executemany(
            "INSERT OR REPLACE INTO fixtures VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            rows,
        )
        self.conn.commit()
        return len(rows)

    # -- reads ----------------------------------------------------------

    def _rows(self, sql, params=()):
        return [dict(r) for r in self.conn.execute(sql, params)]

    def _one(self, sql, params=()):
        row = self.conn.execute(sql, params).fetchone()
        return dict(row) if row else None

    def players(self):
        return self._rows("SELECT * FROM players")

    def player_by_id(self, player_id):
        return self._one("SELECT * FROM players WHERE id = ?", (player_id,))

    def players_by_name(self, web_name):
        return self._rows(
            "SELECT * FROM players WHERE lower(web_name) = lower(?)",
            (web_name,),
        )

    def teams(self):
        return self._rows("SELECT * FROM teams ORDER BY short_name")

    def team_by_id(self, team_id):
        return self._one("SELECT * FROM teams WHERE id = ?", (team_id,))

    def team_by_short(self, short_name):
        return self._one(
            "SELECT * FROM teams WHERE lower(short_name) = lower(?)",
            (short_name,),
        )

    def events(self):
        return self._rows("SELECT * FROM events ORDER BY id")

    def current_event(self):
        return self._one(
            "SELECT * FROM events WHERE is_current = 1 ORDER BY id")

    def next_event(self):
        return self._one(
            "SELECT * FROM events WHERE is_next = 1 ORDER BY id")

    def fixtures(self):
        return self._rows("SELECT * FROM fixtures ORDER BY event, kickoff_time")

    def fixtures_for_event(self, event_id):
        return self._rows(
            "SELECT * FROM fixtures WHERE event = ? ORDER BY kickoff_time",
            (event_id,),
        )

    def upcoming_fixtures(self, team_id, from_event, limit=5,
                          max_event=None):
        """Unfinished fixtures for a team from a gameweek onwards,
        optionally capped at max_event so a blank gameweek inside
        the window stays visible instead of the window sliding
        forward to the next fixture."""
        # Range before float(): a huge int limit crashed
        # float() (and would overflow the SQLite binding).
        if isinstance(limit, int) \
                and not isinstance(limit, bool) \
                and limit > 1000000:
            limit = 1000000
        elif isinstance(limit, bool) \
                or not isinstance(limit, (int, float)) \
                or not -1000000 <= limit <= 1000000 \
                or not float(limit).is_integer():
            limit = 0
        limit = max(0, int(limit))
        if max_event is None:
            return self._rows(
                """
                SELECT * FROM fixtures
                WHERE event >= ? AND finished = 0
                  AND (team_h = ? OR team_a = ?)
                ORDER BY event, kickoff_time
                LIMIT ?
                """,
                (from_event, team_id, team_id, limit),
            )
        return self._rows(
            """
            SELECT * FROM fixtures
            WHERE event >= ? AND event <= ? AND finished = 0
              AND (team_h = ? OR team_a = ?)
            ORDER BY event, kickoff_time
            LIMIT ?
            """,
            (from_event, max_event, team_id, team_id, limit),
        )

    def close(self):
        self.conn.close()
