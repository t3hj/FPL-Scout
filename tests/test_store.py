"""Tests for the SQLite cache round-trip."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fpl.store import Store


class TestStore(unittest.TestCase):
    def test_bootstrap_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "test.db"))
            n_teams, n_events, n_players = store.upsert_bootstrap(
                {
                    "teams": [
                        {"id": 1, "name": "Arsenal", "short_name": "ARS",
                         "strength_overall_home": 4,
                         "strength_overall_away": 5,
                         "strength_attack_home": 0,
                         "strength_attack_away": 0,
                         "strength_defence_home": 0,
                         "strength_defence_away": 0},
                    ],
                    "events": [
                        {"id": 12, "name": "Gameweek 12", "is_current": True,
                         "is_next": False,
                         "deadline_time": "2026-11-27T18:30:00Z",
                         "finished": False, "average_entry_score": 11,
                         "most_captained": 411, "top_element": 339},
                        {"id": 13, "name": "Gameweek 13", "is_current": False,
                         "is_next": True,
                         "deadline_time": "2026-12-01T18:30:00Z",
                         "finished": False, "average_entry_score": 0,
                         "most_captained": None, "top_element": None},
                    ],
                    "elements": [
                        {"id": 411, "web_name": "Haaland", "team": 1,
                         "element_type": 4, "now_cost": 157,
                         "total_points": 72, "form": "1.5",
                         "points_per_game": "6.5",
                         "selected_by_percent": "75.4", "status": "a",
                         "news": "", "minutes": 1000,
                         "expected_goal_involvements": "9.01",
                         "ict_index": "97.0"},
                    ],
                }
            )
            self.assertEqual((n_teams, n_events, n_players), (1, 2, 1))
            self.assertEqual(store.current_event()["name"], "Gameweek 12")
            self.assertEqual(store.next_event()["id"], 13)
            player = store.player_by_id(411)
            self.assertEqual(player["web_name"], "Haaland")
            self.assertAlmostEqual(player["form"], 1.5)
            self.assertEqual(store.team_by_short("ARS")["name"], "Arsenal")
            self.assertEqual(store.team_by_short("ars")["name"], "Arsenal")
            store.close()

    def test_fixtures_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "test.db"))
            store.upsert_bootstrap({"teams": [], "events": [], "elements": []})
            count = store.upsert_fixtures([
                {"id": 1, "code": 1, "event": 13, "finished": False,
                 "kickoff_time": "2026-12-02T20:00:00Z", "team_h": 1,
                 "team_a": 2, "team_h_difficulty": 2,
                 "team_a_difficulty": 4, "started": False, "minutes": 0},
            ])
            self.assertEqual(count, 1)
            upcoming = store.upcoming_fixtures(1, 13, limit=5)
            self.assertEqual(len(upcoming), 1)
            self.assertEqual(upcoming[0]["team_h_difficulty"], 2)
            self.assertEqual(len(store.fixtures_for_event(14)), 0)
            store.close()

    def test_meta_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "test.db"))
            store.set_meta("fetched_at", "2026-11-28T23:00:00Z")
            self.assertEqual(store.get_meta("fetched_at"), "2026-11-28T23:00:00Z")
            self.assertIsNone(store.get_meta("missing"))
            store.close()

    def test_upsert_replaces(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "test.db"))
            store.upsert_bootstrap(
                {"teams": [], "events": [],
                 "elements": [{"id": 1, "web_name": "A", "team": 1,
                               "element_type": 3, "now_cost": 50,
                               "total_points": 10, "form": "1.0",
                               "status": "a"}]}
            )
            store.upsert_bootstrap(
                {"teams": [], "events": [],
                 "elements": [{"id": 1, "web_name": "A", "team": 1,
                               "element_type": 3, "now_cost": 55,
                               "total_points": 20, "form": "2.0",
                               "status": "a"}]}
            )
            player = store.player_by_id(1)
            self.assertEqual(player["now_cost"], 55)
            self.assertEqual(player["total_points"], 20)
            self.assertEqual(len(store.players()), 1)
            store.close()


class TestSnapshotSemantics(unittest.TestCase):
    def _boot(self, player_id, name, event_id):
        return {
            "teams": [{"id": 1, "name": "A", "short_name": "ARS"}],
            "events": [{"id": event_id, "is_next": True}],
            "elements": [{"id": player_id, "web_name": name,
                          "team": 1, "element_type": 3,
                          "now_cost": 50}],
        }

    def test_complete_bootstrap_prunes_and_partial_never_stamps(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "test.db"))
            store.upsert_bootstrap(self._boot(1, "Old", 19))
            stamped = store.get_meta("fetched_at")
            self.assertIsNotNone(stamped)
            # Empty response: stale cache must stay labelled stale.
            store.set_meta("fetched_at", "2026-12-01T00:00:00+00:00")
            self.assertEqual(store.upsert_bootstrap({}), (0, 0, 0))
            self.assertEqual(
                store.get_meta("fetched_at"), "2026-12-01T00:00:00+00:00")
            self.assertEqual(
                [p["web_name"] for p in store.players()], ["Old"])
            # Next complete snapshot: departed player and old
            # gameweek are gone, not scouted forever.
            store.upsert_bootstrap(self._boot(2, "New", 20))
            self.assertEqual(
                [p["web_name"] for p in store.players()], ["New"])
            self.assertEqual(store.next_event()["id"], 20)
            self.assertEqual([e["id"] for e in store.events()], [20])
            store.close()

    def test_fixtures_replace_and_corrupt_rows_are_safe(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "test.db"))
            store.upsert_fixtures([
                {"id": 1, "event": 19, "team_h": 1, "team_a": 2},
                {"id": 2, "event": 20, "team_h": 1, "team_a": 3},
            ])
            store.upsert_fixtures([
                {"id": 1, "event": 19, "team_h": 1, "team_a": 2}])
            self.assertEqual([f["id"] for f in store.fixtures()], [1])
            self.assertEqual(store.upsert_fixtures([]), 0)
            self.assertEqual([f["id"] for f in store.fixtures()], [1])
            self.assertEqual(store.upsert_fixtures([None]), 0)
            self.assertEqual(
                len(store.upcoming_fixtures(1, 19, limit=-1)), 0)
            store.close()

    def test_infinite_and_boolean_counts_are_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "test.db"))
            store.upsert_bootstrap({
                "teams": [], "events": [],
                "elements": [{"id": 3, "web_name": "Inf",
                               "now_cost": float("inf"),
                               "form": float("inf"),
                               "minutes": True}],
            })
            row = store.player_by_id(3)
            self.assertIsNone(row["now_cost"])
            self.assertIsNone(row["form"])
            self.assertIsNone(row["minutes"])
            store.close()


class TestRound18Store(unittest.TestCase):
    def test_fractional_ints_and_text_flags_are_corrupt(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "test.db"))
            store.upsert_bootstrap({
                "teams": [{"id": 1, "name": "A", "short_name": "ARS"}],
                "events": [{"id": 19, "name": "GW19",
                            "is_current": "false", "is_next": "false",
                            "finished": "false"}],
                "elements": [{"id": 3, "web_name": "Frac",
                              "now_cost": 55.5, "minutes": 90.9}],
            })
            row = store.player_by_id(3)
            self.assertIsNone(row["now_cost"])
            self.assertIsNone(row["minutes"])
            self.assertIsNone(store.current_event())
            self.assertIsNone(store.next_event())
            store.close()


class TestRound19Store(unittest.TestCase):
    def test_garbage_rows_do_not_wipe_or_invent_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "test.db"))
            store.upsert_bootstrap({
                "teams": [{"id": 1, "name": "A", "short_name": "ARS"}],
                "events": [{"id": 19, "name": "GW19", "is_next": True}],
                "elements": [{"id": 10, "web_name": "Good",
                              "team": 1, "element_type": 3,
                              "now_cost": 55}],
            })
            store.upsert_fixtures([
                {"id": 5, "event": 19, "team_h": 1, "team_a": 2}])
            stamped = store.get_meta("fetched_at")
            store.set_meta("fetched_at", "2026-12-01T00:00:00+00:00")
            # One id-less row per section used to count as a
            # complete bootstrap: SQLite invented id 1 for each,
            # the good cache was deleted and stamped fresh.
            self.assertEqual(
                store.upsert_bootstrap(
                    {"teams": [{}], "events": [{}], "elements": [{}]}),
                (0, 0, 0))
            self.assertEqual(
                [p["web_name"] for p in store.players()], ["Good"])
            self.assertEqual(store.next_event()["id"], 19)
            self.assertEqual(
                store.get_meta("fetched_at"),
                "2026-12-01T00:00:00+00:00")
            self.assertEqual(store.upsert_fixtures([{}]), 0)
            self.assertEqual([f["id"] for f in store.fixtures()], [5])
            self.assertTrue(stamped)
            store.close()


if __name__ == "__main__":
    unittest.main()
