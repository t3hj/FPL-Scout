"""Tests for the refresh and export guards: never publish bad data."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fpl import cli
from fpl.export import export
from fpl.store import Store


def _good_bootstrap():
    # A real season's shape: 20 clubs, 38 gameweeks. One team,
    # two events and id-0 elements used to pass as "complete".
    return {
        "teams": [{"id": i, "name": "Team %d" % i,
                   "short_name": "T%02d" % i} for i in range(1, 21)],
        "events": [
            {"id": i, "name": "Gameweek %d" % i,
             "is_current": i == 12, "is_next": i == 13,
             "deadline_time": "2026-12-01T18:30:00Z",
             "finished": i < 12}
            for i in range(1, 39)
        ],
        "elements": [{"id": i} for i in range(1, 201)],
    }


def _good_fixtures():
    return [{"id": i, "event": 13, "team_h": 1, "team_a": 2,
             "kickoff_time": "2026-12-02T20:00:00Z", "finished": False,
             "team_h_difficulty": 2, "team_a_difficulty": 2}
            for i in range(1, 381)]


class _FakeApiModule:
    def __init__(self, bootstrap, fixtures):
        self._bootstrap = bootstrap
        self._fixtures = fixtures

    def bootstrap_static(self):
        return self._bootstrap

    def fixtures(self):
        return self._fixtures


class TestRefreshGuard(unittest.TestCase):
    def test_empty_bootstrap_is_rejected(self):
        fake = _FakeApiModule({"teams": [], "events": [], "elements": []},
                              _good_fixtures())
        with mock.patch.object(cli, "api_mod", fake):
            with self.assertRaises(SystemExit):
                cli.cmd_refresh(None)

    def test_empty_fixtures_are_rejected(self):
        fake = _FakeApiModule(_good_bootstrap(), [])
        with mock.patch.object(cli, "api_mod", fake):
            with self.assertRaises(SystemExit):
                cli.cmd_refresh(None)

    def test_duplicated_rows_do_not_pass_as_complete(self):
        bootstrap = _good_bootstrap()
        bootstrap["elements"] = [{"id": 1}] * 200
        bootstrap["teams"] = [{"id": 1}] * 20
        fake = _FakeApiModule(bootstrap, [{"id": 1}] * 380)
        with mock.patch.object(cli, "api_mod", fake):
            with self.assertRaises(SystemExit):
                cli.cmd_refresh(None)

    def test_complete_data_passes_the_guard(self):
        fake = _FakeApiModule(_good_bootstrap(), _good_fixtures())
        with mock.patch.object(cli, "api_mod", fake):
            with mock.patch.object(cli, "_store") as store_mock:
                store = store_mock.return_value
                store.upsert_bootstrap.return_value = (200, 1, 2)
                store.upsert_fixtures.return_value = 1
                cli.cmd_refresh(None)
        store_mock.assert_called_once()


def _fake_store(tmp, minutes):
    store = Store(os.path.join(tmp, "test.db"))
    teams = [
        {"id": 1, "name": "Arsenal", "short_name": "ARS"},
        {"id": 2, "name": "Chelsea", "short_name": "CHE"},
        {"id": 3, "name": "Liverpool", "short_name": "LIV"},
    ]
    events = [
        {"id": 12, "name": "Gameweek 12", "is_current": True,
         "is_next": False, "deadline_time": "2026-11-27T18:30:00Z",
         "finished": False},
        {"id": 13, "name": "Gameweek 13", "is_current": False,
         "is_next": True, "deadline_time": "2026-12-01T18:30:00Z",
         "finished": False},
    ]
    positions = [1, 1, 2, 2, 2, 2, 2, 3, 3, 3, 3, 3, 4, 4, 4]
    elements = []
    for i, pos in enumerate(positions):
        elements.append({
            "id": 100 + i,
            "web_name": "Player%d" % i,
            "team": teams[i % 3]["id"],
            "element_type": pos,
            "now_cost": 50,
            "status": "a",
            "form": 5.0,
            "total_points": 60,
            "points_per_game": 5.0,
            "minutes": minutes,
            "expected_goal_involvements": 3.0,
            "ict_index": 100.0,
        })
    store.upsert_bootstrap(
        {"teams": teams, "events": events, "elements": elements})
    from datetime import datetime, timezone
    store.set_meta(
        "fetched_at", datetime.now(timezone.utc).isoformat())
    store.upsert_fixtures([
        {"id": 1, "code": 1, "event": 13, "finished": False,
         "kickoff_time": "2026-12-02T20:00:00Z", "team_h": 1, "team_a": 2,
         "team_h_difficulty": 2, "team_a_difficulty": 2},
        {"id": 2, "code": 2, "event": 13, "finished": False,
         "kickoff_time": "2026-12-02T20:00:00Z", "team_h": 3, "team_a": 1,
         "team_h_difficulty": 2, "team_a_difficulty": 2},
    ])
    return store


def _config():
    return {
        "entry_id": None,
        "bank": 3.3,
        "free_transfers": 0,
        "chips": {},
        "squad": [
            {"web_name": "Player%d" % i,
             "team": ["ARS", "CHE", "LIV"][i % 3]}
            for i in range(15)
        ],
    }


class TestCliWindows(unittest.TestCase):
    def _fixtures_output(self, weeks, from_event=37):
        import contextlib
        import io

        store = mock.Mock()
        store.get_meta.return_value = None
        store.next_event.return_value = {
            "id": from_event, "name": "Gameweek %d" % from_event,
            "deadline_time": "2027-05-01T00:00:00Z"}
        args = mock.Mock()
        args.weeks = weeks
        buf = io.StringIO()
        with mock.patch.object(cli, "_store", return_value=store), \
                mock.patch.object(cli, "team_runs", return_value=[]), \
                contextlib.redirect_stdout(buf):
            code = cli.cmd_fixtures(args)
        return code, buf.getvalue()

    def test_fixture_window_stops_at_gameweek_38(self):
        # GW37 + 5 weeks headed itself "to Gameweek 41".
        code, out = self._fixtures_output(5)
        self.assertEqual(code, 0)
        self.assertIn("to Gameweek 38", out)
        self.assertNotIn("Gameweek 41", out)

    def test_non_positive_window_is_refused(self):
        for weeks in (0, -2):
            code, out = self._fixtures_output(weeks)
            self.assertEqual(code, 1)
            self.assertIn("positive whole number", out)


class TestExportGuard(unittest.TestCase):
    def test_empty_scout_refuses_to_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _fake_store(tmp, minutes=0)
            out = Path(tmp) / "data.json"
            with self.assertRaises(ValueError):
                export(store, _config(), None, out)
            self.assertFalse(out.exists())

    def test_unmatched_squad_refuses_to_write(self):
        # A squad matching nobody in the cache used to publish
        # fifteen blank rows, no captain and no transfers.
        with tempfile.TemporaryDirectory() as tmp:
            store = _fake_store(tmp, minutes=270)
            config = _config()
            for entry in config["squad"]:
                entry["web_name"] = "Nobody"
            out = Path(tmp) / "data.json"
            with self.assertRaises(ValueError):
                export(store, config, None, out)
            self.assertFalse(out.exists())

    def test_stale_cache_refuses_to_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _fake_store(tmp, minutes=270)
            store.set_meta("fetched_at", "2020-01-01T00:00:00Z")
            out = Path(tmp) / "data.json"
            out.write_text('{"previous": true}', encoding="utf-8")
            with self.assertRaises(ValueError):
                export(store, _config(), None, out)
            # The previous export stays untouched.
            self.assertEqual(
                out.read_text(encoding="utf-8"), '{"previous": true}')
            store.close()

    def test_valid_export_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _fake_store(tmp, minutes=270)
            out = Path(tmp) / "data.json"
            data = export(store, _config(), None, out)
            self.assertTrue(out.exists())
            saved = json.loads(out.read_text())
            self.assertEqual(saved["meta"]["next_gameweek"], 13)
            self.assertEqual(len(saved["team"]["rows"]), 15)
            # Live position fills in where the snapshot has
            # none; a positionless row breaks the XI picker.
            self.assertTrue(all(
                row["position"] for row in saved["team"]["rows"]))
            self.assertEqual(data["meta"]["team_source"], "snapshot")
            # The full player dump ships for the load-your-team view.
            self.assertEqual(len(saved["players"]), 15)
            first = saved["players"][0]
            for key in ("id", "name", "team", "position", "price",
                        "form", "value", "ease", "xgi90", "score",
                        "status", "reason", "next_fixture"):
                self.assertIn(key, first)
