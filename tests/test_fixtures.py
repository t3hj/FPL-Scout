"""Tests for fixture runs, blank/double detection and ordering."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fpl.fixtures import best_runs, format_run, team_runs, worst_runs
from fpl.store import Store


def _store(tmp):
    store = Store(os.path.join(tmp, "test.db"))
    store.upsert_bootstrap(
        {
            "teams": [
                {"id": 1, "name": "Alpha", "short_name": "ALP"},
                {"id": 2, "name": "Beta", "short_name": "BET"},
            ],
            "events": [
                {"id": i, "name": "Gameweek %d" % i, "is_current": i == 13,
                 "is_next": i == 14, "deadline_time": None, "finished": False}
                for i in range(13, 18)
            ],
            "elements": [],
        }
    )
    return store


def _fixture(fixture_id, event, team_h, team_a, diff_h, diff_a):
    return {
        "id": fixture_id,
        "code": fixture_id,
        "event": event,
        "finished": False,
        "kickoff_time": "2026-12-02T20:00:00Z",
        "team_h": team_h,
        "team_a": team_a,
        "team_h_difficulty": diff_h,
        "team_a_difficulty": diff_a,
        "started": False,
        "minutes": 0,
    }


class TestTeamRuns(unittest.TestCase):
    def test_blank_and_double_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "test.db"))
            store.upsert_bootstrap(
                {
                    "teams": [
                        {"id": 1, "name": "Alpha", "short_name": "ALP"},
                        {"id": 2, "name": "Beta", "short_name": "BET"},
                        {"id": 3, "name": "Gamma", "short_name": "GAM"},
                        {"id": 4, "name": "Delta", "short_name": "DEL"},
                    ],
                    "events": [
                        {"id": i, "name": "Gameweek %d" % i,
                         "is_current": i == 13, "is_next": False,
                         "deadline_time": None, "finished": False}
                        for i in range(13, 18)
                    ],
                    "elements": [],
                }
            )
            fixtures = [
                # GW13: ALP plays twice (double), DEL blanks.
                _fixture(1, 13, 1, 2, 2, 4),
                _fixture(2, 13, 1, 3, 2, 3),
                # GW14: everyone plays once.
                _fixture(3, 14, 1, 4, 2, 3),
                _fixture(4, 14, 2, 3, 3, 3),
                # GW15: BET plays twice (double), ALP blanks.
                _fixture(5, 15, 2, 3, 2, 4),
                _fixture(6, 15, 2, 4, 3, 3),
                # GW16: everyone plays once.
                _fixture(7, 16, 1, 2, 2, 4),
                _fixture(8, 16, 3, 4, 3, 3),
                # GW17: everyone plays once.
                _fixture(9, 17, 1, 3, 2, 3),
                _fixture(10, 17, 2, 4, 3, 3),
            ]
            store.upsert_fixtures(fixtures)
            runs = {r["team"]["short_name"]: r for r in team_runs(store, 13, weeks=5)}
            self.assertEqual(runs["ALP"]["doubles"], [13])
            self.assertEqual(runs["ALP"]["blanks"], [15])
            self.assertEqual(runs["BET"]["doubles"], [15])
            self.assertEqual(runs["BET"]["blanks"], [])
            self.assertEqual(runs["GAM"]["doubles"], [])
            self.assertEqual(runs["GAM"]["blanks"], [])
            self.assertEqual(runs["DEL"]["blanks"], [13])
            store.close()

    def test_average_difficulty_and_ordering(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _store(tmp)
            store.upsert_fixtures([
                _fixture(1, 13, 1, 2, 2, 4),
                _fixture(2, 14, 2, 1, 4, 5),
                _fixture(3, 15, 1, 2, 2, 4),
                _fixture(4, 16, 2, 1, 4, 5),
                _fixture(5, 17, 1, 2, 2, 4),
            ])
            runs = team_runs(store, 13, weeks=5)
            by_team = {r["team"]["short_name"]: r for r in runs}
            # ALP: home d2 x3, away d5 x2 -> avg (2+5+2+5+2)/5 = 3.2
            self.assertAlmostEqual(by_team["ALP"]["avg_difficulty"], 3.2)
            # BET: away d4 x3, home d4 x2 -> avg 4.0
            self.assertAlmostEqual(by_team["BET"]["avg_difficulty"], 4.0)
            self.assertEqual(best_runs(runs)[0]["team"]["short_name"], "ALP")
            self.assertEqual(worst_runs(runs)[0]["team"]["short_name"], "BET")
            store.close()

    def test_blank_heavy_run_is_not_the_easiest(self):
        # One easy fixture plus four blanks averaged 1.0 and
        # ranked the easiest run in the league.
        def run(name, difficulties, blanks):
            return {
                "team": {"short_name": name},
                "fixtures": [{"difficulty": d} for d in difficulties],
                "avg_difficulty": (
                    sum(difficulties) / len(difficulties)
                    if difficulties else None),
                "blanks": blanks,
                "doubles": [],
            }

        runs = [
            run("BLANK", [1], [20, 21, 22, 23]),
            run("FULL", [2, 2, 2, 2, 2], []),
        ]
        self.assertEqual(
            best_runs(runs)[0]["team"]["short_name"], "FULL")
        self.assertEqual(
            worst_runs(runs)[0]["team"]["short_name"], "BLANK")

    def test_format_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _store(tmp)
            store.upsert_fixtures([
                _fixture(1, 13, 1, 2, 2, 4),
                _fixture(2, 14, 2, 1, 4, 5),
            ])
            runs = team_runs(store, 13, weeks=2)
            by_team = {r["team"]["short_name"]: r for r in runs}
            self.assertEqual(format_run(by_team["ALP"]), "BET (H) d2, BET (A) d5")
            store.close()



    def test_double_gameweek_is_an_extra_scoring_chance(self):
        # Six hard fixtures (a double) ranked exactly level
        # with five hard fixtures under the per-fixture average.
        def run(name, difficulties, blanks):
            return {
                "team": {"short_name": name},
                "weeks": 5,
                "fixtures": [{"difficulty": d} for d in difficulties],
                "avg_difficulty": 5.0,
                "blanks": blanks,
                "doubles": [],
            }

        runs = [run("SINGLE", [5, 5, 5, 5, 5], []),
                run("DOUBLE", [5, 5, 5, 5, 5, 5], [])]
        self.assertEqual(
            best_runs(runs)[0]["team"]["short_name"], "DOUBLE")
        self.assertEqual(
            worst_runs(runs)[0]["team"]["short_name"], "SINGLE")

    def test_unknown_difficulty_does_not_crash_the_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _store(tmp)
            store.upsert_fixtures([
                _fixture(1, 13, 1, 2, None, 4),
                _fixture(2, 14, 1, 2, 2, 4),
            ])
            runs = team_runs(store, 13, weeks=2)
            alp = [r for r in runs
                   if r["team"]["short_name"] == "ALP"][0]
            # Unknown difficulty counts as average (3), as
            # the ranking prices it: excluding it read the
            # run as easier than the known fixtures say.
            self.assertEqual(alp["avg_difficulty"], 2.5)
            self.assertIn("d?", format_run(alp))
            store.close()


    def test_duplicated_fixture_row_is_not_a_double(self):
        class FakeStore:
            def events(self):
                return [{"id": 20}]

            def fixtures(self):
                fixture = {"id": 1, "event": 20, "team_h": 1,
                           "team_a": 2, "team_h_difficulty": 3,
                           "team_a_difficulty": 3}
                return [fixture, dict(fixture)]

            def teams(self):
                return [{"id": 1, "short_name": "AAA"},
                        {"id": 2, "short_name": "BBB"}]

            def team_by_id(self, team_id):
                return {1: {"short_name": "AAA"},
                        2: {"short_name": "BBB"}}.get(team_id)

        runs = team_runs(FakeStore(), 20, weeks=1)
        self.assertEqual(len(runs[0]["fixtures"]), 1)
        self.assertEqual(runs[0]["doubles"], [])
        self.assertEqual(best_runs(runs, limit=-1), [])


    def test_fractional_event_and_difficulty_are_corrupt(self):
        # Event 19.5 invented a gameweek and difficulty 2.5
        # averaged in as if FDR had half steps; a duplicated
        # club row listed the club twice.
        class FakeStore:
            def events(self):
                return [{"id": 19}, {"id": 19.5}, {"id": True}]
            def fixtures(self):
                return [{"event": 19, "team_h": 1, "team_a": 2,
                         "team_h_difficulty": 2.5,
                         "team_a_difficulty": 3},
                        {"team_h": 1}]
            def teams(self):
                return [{"id": 1, "short_name": "AAA"},
                        {"id": 1, "short_name": "AAA"},
                        {"id": 2, "short_name": "BBB"}]
            def team_by_id(self, team_id):
                return {1: {"short_name": "AAA"},
                        2: {"short_name": "BBB"}}.get(team_id)
        runs = team_runs(FakeStore(), 19, weeks=5)
        self.assertEqual(len(runs), 2)
        self.assertEqual(runs[0]["weeks"], 1)
        self.assertIsNone(runs[0]["fixtures"][0]["difficulty"])

    def test_idless_players_are_not_one_player(self):
        # Keying dedupe on a missing id dropped every later
        # id-less squad player from the team view.
        from fpl.team import build_team_view, status_text
        class FakeStore:
            def upcoming_fixtures(self, *a, **k):
                return []
            def team_by_id(self, team_id):
                return None
        squad = [
            {"player": {"id": None, "web_name": "A", "now_cost": 50,
                        "total_points": "x", "form": "5.0",
                        "element_type": 3, "team": 1, "status": "a"},
             "team_short": "AAA", "position": "MID"},
            {"player": {"id": None, "web_name": "B", "now_cost": True,
                        "total_points": 10, "form": None,
                        "element_type": 3, "team": 1, "status": "a"},
             "team_short": "AAA", "position": "MID"},
        ]
        view = build_team_view(FakeStore(), squad, True, 19)
        self.assertEqual(view["count"], 2)
        # Id 9 and "9" are one player: raw keying counted
        # him and his price twice, and an unhashable id
        # crashed the view.
        dup = [
            {"player": {"id": 9, "web_name": "A", "now_cost": 50,
                        "total_points": 10, "form": 5.0,
                        "element_type": 3, "team": 1,
                        "status": "a"},
             "team_short": "AAA", "position": "MID"},
            {"player": {"id": "9", "web_name": "A", "now_cost": 50,
                        "total_points": 10, "form": 5.0,
                        "element_type": 3, "team": 1,
                        "status": "a"},
             "team_short": "AAA", "position": "MID"},
            {"player": {"id": [9], "web_name": "B", "now_cost": 40,
                        "total_points": 5, "form": 4.0,
                        "element_type": 3, "team": 1,
                        "status": "a"},
             "team_short": "AAA", "position": "MID"},
        ]
        dup_view = build_team_view(FakeStore(), dup, 0, 19)
        self.assertEqual(dup_view["count"], 2)
        self.assertEqual(dup_view["squad_value"], 9.0)
        self.assertEqual(view["bank"], 0.0)
        self.assertIsNone(view["rows"][0]["total_points"])
        self.assertEqual(status_text(
            {"status": "a", "chance_of_playing_next_round": 0}),
            "0% chance of playing")


class TestRound18Runs(unittest.TestCase):
    def test_missing_gameweek_is_a_blank_not_a_slide(self):
        from fpl.fixtures import team_runs

        class FakeStore:
            def events(self):
                return [{"id": 19}, {"id": 21}, {"id": 22}]
            def fixtures(self):
                return [{"id": 1, "event": 19, "team_h": 1,
                         "team_a": 2, "team_h_difficulty": 2,
                         "team_a_difficulty": 4, "finished": 1}]
            def teams(self):
                return [{"id": 1, "short_name": "AAA"},
                        {"id": 2, "short_name": "BBB"}]
            def team_by_id(self, team_id):
                return {1: {"short_name": "AAA"},
                        2: {"short_name": "BBB"}}.get(team_id)
        runs = team_runs(FakeStore(), 19, weeks=3)
        # GW20 missing from the cache is a blank in the window,
        # and the finished GW19 fixture is not a scoring chance.
        self.assertEqual(runs[0]["blanks"], [19, 20, 21])
        self.assertEqual(runs[0]["fixtures"], [])


class TestRound28Runs(unittest.TestCase):
    class FakeStore:
        def __init__(self, events, fixtures):
            self._events = events
            self._fixtures = fixtures

        def events(self):
            return self._events

        def fixtures(self):
            return self._fixtures

        def teams(self):
            return [{"id": 1, "short_name": "AAA"},
                    {"id": 2, "short_name": "BBB"}]

        def team_by_id(self, team_id):
            return {1: {"short_name": "AAA"},
                    2: {"short_name": "BBB"}}.get(team_id)

    def test_corrupt_event_does_not_stretch_the_season(self):
        store = self.FakeStore([{"id": 19}, {"id": 99}], [])
        runs = team_runs(store, 19, weeks=5)
        self.assertEqual(runs[0]["weeks"], 1)
        self.assertEqual(runs[0]["blanks"], [19])

    def test_double_gameweek_in_kickoff_order(self):
        fixtures = [
            {"id": 2, "event": 19, "team_h": 1, "team_a": 2,
             "team_h_difficulty": 5, "team_a_difficulty": 1,
             "kickoff_time": "2027-01-03T15:00:00Z",
             "finished": False},
            {"id": 1, "event": 19, "team_h": 2, "team_a": 1,
             "team_h_difficulty": 2, "team_a_difficulty": 4,
             "kickoff_time": "2027-01-01T15:00:00Z",
             "finished": "true"},
        ]
        store = self.FakeStore([{"id": 19}], fixtures)
        runs = team_runs(store, 19, weeks=1)
        # The finished first leg is not a scoring chance,
        # however the feed spells finished.
        self.assertEqual(len(runs[0]["fixtures"]), 1)
        fixtures[1]["finished"] = False
        runs = team_runs(store, 19, weeks=1)
        self.assertEqual(
            [f["difficulty"] for f in runs[0]["fixtures"]], [4, 5])
        self.assertEqual(runs[0]["doubles"], [19])

    def test_id_spellings_are_one_club(self):
        # team_h "01" beside team id 1 invented a blank, the
        # duplicated club row listed twice, and 3 v "03" was
        # not read as a club playing itself.
        from fpl.scout import _identity_key
        self.assertEqual(_identity_key("+09"), "9")
        self.assertEqual(_identity_key("²"), "²")
        self.assertEqual(len(_identity_key("9" * 5000)), 5000)
        self.assertIsNone(_identity_key(10 ** 5000))
        fixtures = [
            {"id": 1, "event": 19, "team_h": "01", "team_a": 2,
             "team_h_difficulty": 2, "team_a_difficulty": 4,
             "kickoff_time": "2027-01-01T15:00:00z",
             "finished": False},
            {"id": 2, "event": 19, "team_h": 3, "team_a": "03",
             "team_h_difficulty": 2, "team_a_difficulty": 2,
             "kickoff_time": "2027-01-01T15:00:00Z",
             "finished": False},
        ]
        store = self.FakeStore([{"id": 19}], fixtures)
        store.teams = lambda: [
            {"id": 1, "name": "A"}, {"id": "01", "name": "A dup"},
            {"id": 2, "name": "B"}, {"id": 3, "name": "C"}]
        runs = team_runs(store, 19, weeks=1)
        self.assertEqual([r["team"]["name"] for r in runs],
                         ["A", "B", "C"])
        self.assertEqual(len(runs[0]["fixtures"]), 1)
        self.assertTrue(runs[0]["fixtures"][0]["home"])
        self.assertEqual(runs[2]["blanks"], [19])


class TestUnknownDifficultyAndFinished(unittest.TestCase):
    def test_unknown_counts_as_average_in_the_run(self):
        # One easy fixture plus an unknown difficulty read
        # as a 1.0 average run.
        class FakeStore:
            def events(self):
                return [{"id": i} for i in range(19, 22)]

            def teams(self):
                return [{"id": 1, "short_name": "ALP"},
                        {"id": 2, "short_name": "BET"}]

            def team_by_id(self, team_id):
                return {1: {"short_name": "ALP"},
                        2: {"short_name": "BET"}}.get(team_id)

            def fixtures(self):
                return [
                    {"id": 1, "event": 19, "team_h": 1, "team_a": 2,
                     "team_h_difficulty": 1, "team_a_difficulty": 5,
                     "finished": False},
                    {"id": 2, "event": 20, "team_h": 2, "team_a": 1,
                     "team_h_difficulty": None,
                     "team_a_difficulty": None, "finished": False},
                    {"id": 3, "event": 21, "team_h": 1, "team_a": 2,
                     "team_h_difficulty": 3, "team_a_difficulty": 3,
                     "finished": True},
                ]

        runs = team_runs(FakeStore(), 19, weeks=3)
        self.assertEqual(runs[0]["avg_difficulty"], 2.0)
        self.assertEqual(runs[0]["blanks"], [21])
        self.assertEqual(runs[1]["avg_difficulty"], 4.0)


class TestRound59FixtureCap(unittest.TestCase):
    def test_more_than_triple_gameweek_is_capped(self):
        # Five distinct rows in one gameweek priced a quintuple
        # gameweek in the run average and the formatted list;
        # every other surface caps at a triple.
        class FakeStore:
            def events(self):
                return [{"id": 19}]

            def teams(self):
                return [{"id": 1, "short_name": "ALP"},
                        {"id": 2, "short_name": "BET"}]

            def team_by_id(self, team_id):
                return {1: {"short_name": "ALP"},
                        2: {"short_name": "BET"}}.get(team_id)

            def fixtures(self):
                return [
                    {"id": i + 1, "event": 19, "team_h": 1,
                     "team_a": 2, "team_h_difficulty": 1,
                     "team_a_difficulty": 5, "finished": False,
                     "kickoff_time": "2027-01-0%dT00:00:00Z" % (i + 1)}
                    for i in range(5)]

        runs = team_runs(FakeStore(), 19, weeks=1)
        self.assertEqual(len(runs[0]["fixtures"]), 3)
        self.assertEqual(runs[0]["doubles"], [19])


class TestFixtureIdentitySpellings(unittest.TestCase):
    def test_no_id_duplicate_spellings_count_once(self):
        from fpl.scout import team_fixtures
        base = {"event": 20, "team_h": 1, "team_a": 2,
                "team_h_difficulty": 2, "team_a_difficulty": 4,
                "kickoff_time": "2027-01-02T15:00:00Z"}
        for variant in (
                dict(base, event="20"),
                dict(base, team_h_difficulty="2"),
                dict(base, kickoff_time="2027-01-02T16:00:00+01:00"),
                dict(base, kickoff_time="2027-01-02T15:00:00")):
            self.assertEqual(
                len(team_fixtures([base, variant], 1)), 1)


if __name__ == "__main__":
    unittest.main()


class TestUnreadableKickoffIdentity(unittest.TestCase):
    def test_unreadable_kickoff_spellings_count_once(self):
        from fpl.scout import team_fixtures
        base = {"event": 20, "team_h": 1, "team_a": 2,
                "team_h_difficulty": 2, "team_a_difficulty": 4}
        for first, second in (
                (dict(base, kickoff_time=None),
                 dict(base, kickoff_time="")),
                (dict(base, kickoff_time="TBC"),
                 dict(base, kickoff_time="tbc ")),
                (dict(base, kickoff_time=[]), dict(base)),
                (dict(base, kickoff_time={}),
                 dict(base, kickoff_time="  ")),
                (dict(base,
                      kickoff_time="2027-01-02T15:00:00Z"),
                 dict(base, kickoff_time=1798902000))):
            self.assertEqual(
                len(team_fixtures([first, second], 1)), 1)
        # Distinct readable kickoffs stay a double.
        pair = [dict(base, kickoff_time="2027-01-02T15:00:00Z"),
                dict(base, kickoff_time="2027-01-03T15:00:00Z")]
        self.assertEqual(len(team_fixtures(pair, 1)), 2)
