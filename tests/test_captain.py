"""Tests for captain scoring."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fpl.captain import (
    captain_picks, captain_reason, captain_score, clean_sheet_term)
from fpl.scout import fixture_difficulties
from fpl.store import Store
from fpl.team import next_fixture_info


def _player(player_id, team, form, xgi, minutes=900):
    return {
        "id": player_id,
        "web_name": "P%d" % player_id,
        "team": team,
        "element_type": 3,
        "now_cost": 60,
        "total_points": 50,
        "form": form,
        "points_per_game": 5.0,
        "status": "a",
        "news": "",
        "minutes": minutes,
        "expected_goal_involvements": xgi,
        "ict_index": 50.0,
    }


class TestCaptainScore(unittest.TestCase):
    def test_easy_fixture_beats_hard(self):
        metrics = {"form": 5.0, "xgi90": 0.5}
        easy = captain_score(metrics, 2)
        hard = captain_score(metrics, 5)
        # easy: (5+1) * 4/3 + 2*0.5*4/3 = 9.33; hard:
        # (5+1) * 1/3 + 2*0.5*1/3 = 2.33. The xGI term takes
        # the fixture factor too — unscaled, expected
        # involvements against the hardest fixture counted as
        # against the easiest.
        self.assertAlmostEqual(easy, 9.3333333)
        self.assertAlmostEqual(hard, 2.3333333)
        self.assertGreater(easy, hard)

    def test_negative_form_does_not_invert_the_fixture(self):
        # (form + 1) below zero made an easy fixture score
        # worse than a hard one (-5.0 vs -1.0 at form -4).
        metrics = {"form": -4.0, "xgi90": -0.5}
        self.assertGreater(captain_score(metrics, 1),
                           captain_score(metrics, 5))
        # Unknown difficulty in a double counts as average,
        # it does not crash or read as the easiest fixture.
        self.assertAlmostEqual(
            captain_score({"form": 5.0, "xgi90": 0.0}, [2, None]),
            captain_score({"form": 5.0, "xgi90": 0.0}, [2, 3]))

    def test_blank_scores_zero(self):
        metrics = {"form": 8.0, "xgi90": 1.0}
        self.assertEqual(captain_score(metrics, None), 0.0)

    def test_cards_and_congestion_mark_the_score_down(self):
        clean = {"form": 5.0, "xgi90": 0.5}
        cardy = {"form": 5.0, "xgi90": 0.5, "cards90_shrunk": 0.4}
        congested = {"form": 5.0, "xgi90": 0.5, "congested": True}
        self.assertAlmostEqual(
            captain_score(clean, 2) - captain_score(cardy, 2), 0.4)
        self.assertAlmostEqual(
            captain_score(congested, 2), captain_score(clean, 2) * 0.9)

    def test_out_of_range_inputs_are_clamped(self):
        metrics = {"form": 0.0, "xgi90": 0.0, "xgc90_shrunk": -2.0,
                   "element_type": 2, "cards90_shrunk": -1.0,
                   "availability": 5.0}
        # Clean-sheet term cannot exceed the 4 points themselves,
        # difficulty 0 scores as difficulty 1, a negative card
        # deduction adds nothing, availability caps at 1.
        self.assertLessEqual(clean_sheet_term(metrics, 3), 4.0)
        self.assertEqual(captain_score(metrics, 0),
                         captain_score(metrics, 1))
        self.assertEqual(
            clean_sheet_term(
                {"xgc90_shrunk": float("nan"), "element_type": 2}, 3),
            0.0)

    def test_clean_sheet_term_prices_defender_ceiling(self):
        fwd = {"form": 5.0, "xgi90": 0.5, "element_type": 4,
               "xgc90_shrunk": 0.9}
        def_ = {"form": 5.0, "xgi90": 0.5, "element_type": 2,
                "xgc90_shrunk": 0.9}
        unknown = {"form": 5.0, "xgi90": 0.5, "element_type": 2}
        self.assertGreater(captain_score(def_, 2),
                           captain_score(fwd, 2))
        # Unknown xGC is not a certain clean sheet.
        self.assertAlmostEqual(captain_score(unknown, 2),
                               captain_score(fwd, 2))

    def test_double_gameweek_sums_both_fixtures(self):
        metrics = {"form": 5.0, "xgi90": 0.5}
        single = captain_score(metrics, 2)
        double = captain_score(metrics, [2, 2])
        self.assertAlmostEqual(double, 2 * single)

    def test_boolean_xgc_and_quadruple_gameweek(self):
        self.assertEqual(
            clean_sheet_term(
                {"xgc90_shrunk": True, "element_type": 2}, 3), 0.0)
        metrics = {"form": 5.0, "xgi90": 0.5}
        self.assertAlmostEqual(
            captain_score(metrics, [2, 2, 2, 2]),
            captain_score(metrics, [2, 2, 2]))

    def test_reason_clean_sheet_chance_is_clamped(self):
        # A negative xGC is corrupt, not a certain clean
        # sheet: the reason once printed 272%, then 100% by
        # clamping, while the score now prices it at zero.
        fixture = {"opponent": "ARS", "home": True, "difficulty": 3,
                   "count": 1}
        base = {"player": {"web_name": "X"}, "form": 5.0,
                "xgi90": 0.5, "status": "a", "element_type": 2}
        reason = captain_reason(
            dict(base, xgc90_shrunk=-1.0), fixture)
        self.assertNotIn("clean-sheet chance", reason)
        reason = captain_reason(
            dict(base, xgc90_shrunk=float("nan")), fixture)
        self.assertNotIn("clean-sheet chance", reason)

    def test_corrupt_minutes_and_string_chance_do_not_crash(self):
        # A string minutes crashed the pool filter outright and
        # NaN minutes compared False, ranking a player with no
        # usable sample; a string chance crashed the reason.
        from fpl.captain import pool_captain_picks

        class Stub:
            def players(self):
                return [
                    {"id": 1, "web_name": "Str", "team": 1,
                     "minutes": "abc", "status": "a"},
                    {"id": 2, "web_name": "Nan", "team": 1,
                     "minutes": float("nan"), "status": "a"},
                ]

            def upcoming_fixtures(self, *a, **k):
                return []

        self.assertEqual(pool_captain_picks(Stub(), 19), [])
        fixture = {"opponent": "ARS", "home": True,
                   "difficulty": 2, "count": 1}
        reason = captain_reason(
            {"player": {"web_name": "X"}, "form": 5.0,
             "xgi90": 0.5, "status": "d",
             "chance_of_playing": "75", "availability": 0.75},
            fixture)
        self.assertIn("doubtful (75% chance)", reason)

    def test_captain_reason_survives_corrupt_metrics(self):
        # A string availability crashed the comparison, a
        # 999% chance printed as-is, "false" read as home
        # and a fractional count invented a triple gameweek.
        reason = captain_reason(
            {"player": {"web_name": "X"}, "form": True,
             "status": "A", "availability": "0.5",
             "chance_of_playing": 999, "congested": "false"},
            {"opponent": "ARS", "home": "false",
             "difficulty": 2.5, "count": 2.5,
             "difficulties": [2, "x", 9]})
        self.assertIn("away", reason)
        self.assertIn("difficulty 3", reason)
        self.assertIn("100% chance", reason)
        self.assertNotIn("congested", reason)
        self.assertNotIn("gameweek (difficulties", reason)
        # A fixture spelled as text crashed on fixture.get.
        self.assertEqual(
            captain_reason({"player": {"web_name": "X"}}, "vs ARS"),
            "X — no fixture next gameweek")

    def test_triple_gameweek_keeps_all_three_fixtures(self):
        # limit=2 / weeks*2 silently dropped the third fixture
        # of a triple gameweek from captain and scout scoring.
        class TripleStore:
            def upcoming_fixtures(self, team, from_event, limit=5,
                                  max_event=None):
                rows = [{
                    "team_h": team, "team_a": 9,
                    "team_h_difficulty": d, "team_a_difficulty": 3,
                    "kickoff_time": "2027-01-01", "event": from_event,
                } for d in (2, 3, 4)]
                return rows[:limit]

            def team_by_id(self, team_id):
                return {"short_name": "OPP"}

        info = next_fixture_info(TripleStore(), {"team": 1}, 19)
        self.assertEqual(info["difficulties"], [2, 3, 4])
        self.assertEqual(info["count"], 3)
        self.assertEqual(
            fixture_difficulties(TripleStore(), 1, 19, 1), [2, 3, 4])

        # Five distinct rows in one gameweek is corrupt
        # data, not a quintuple gameweek.
        class QuintupleStore(TripleStore):
            def upcoming_fixtures(self, team, from_event, limit=5,
                                  max_event=None):
                rows = [{
                    "id": i, "team_h": team, "team_a": 9 + i,
                    "team_h_difficulty": 2,
                    "team_a_difficulty": 3,
                    "kickoff_time": "2027-01-0%d" % (i + 1),
                    "event": from_event,
                } for i in range(5)]
                return rows[:limit]

        info = next_fixture_info(QuintupleStore(), {"team": 1}, 19)
        self.assertEqual(info["count"], 3)
        self.assertEqual(len(info["difficulties"]), 3)
        self.assertEqual(
            fixture_difficulties(QuintupleStore(), 1, 19, 1),
            [2, 2, 2])

    def test_next_fixture_stays_in_its_gameweek(self):
        # A row from the following gameweek counted as a
        # double in this one: the store query was trusted to
        # bound the window and never rechecked.
        class Store:
            def upcoming_fixtures(self, team, from_event,
                                  limit=5, max_event=None):
                return [
                    {"id": 1, "team_h": team, "team_a": 9,
                     "team_h_difficulty": 2,
                     "team_a_difficulty": 3,
                     "kickoff_time": "2027-01-08", "event": 20},
                    {"id": 2, "team_h": team, "team_a": 8,
                     "team_h_difficulty": 5,
                     "team_a_difficulty": 3,
                     "kickoff_time": "2027-01-01",
                     "event": "19"},
                ]

            def team_by_id(self, team_id):
                return {"short_name": "T%s" % team_id}

        info = next_fixture_info(Store(), {"team": 1}, 19)
        self.assertEqual(info["count"], 1)
        self.assertEqual(info["difficulties"], [5])
        self.assertEqual(info["event"], 19)
        self.assertIsNone(
            next_fixture_info(Store(), {"team": 1}, 99))


class TestCaptainPicks(unittest.TestCase):
    def _store(self, tmp):
        store = Store(os.path.join(tmp, "test.db"))
        store.upsert_bootstrap(
            {
                "teams": [
                    {"id": 1, "name": "Alpha", "short_name": "ALP"},
                    {"id": 2, "name": "Beta", "short_name": "BET"},
                ],
                "events": [
                    {"id": 13, "name": "Gameweek 13", "is_current": False,
                     "is_next": True, "deadline_time": "2026-12-01T18:30:00Z",
                     "finished": False},
                ],
                "elements": [
                    _player(1, 1, 7.0, 4.5),   # in form, easy fixture
                    _player(2, 2, 7.0, 4.5),   # in form, hard fixture
                    _player(3, 1, 1.0, 0.5),   # cold
                ],
            }
        )
        store.upsert_fixtures([
            {"id": 1, "code": 1, "event": 13, "finished": False,
             "kickoff_time": "2026-12-02T20:00:00Z", "team_h": 1, "team_a": 2,
             "team_h_difficulty": 2, "team_a_difficulty": 5,
             "started": False, "minutes": 0},
        ])
        return store

    def test_easy_fixture_player_ranks_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = self._store(tmp)
            squad = [
                {"web_name": "P1", "team_short": "ALP", "position": "MID",
                 "player": store.player_by_id(1)},
                {"web_name": "P2", "team_short": "BET", "position": "MID",
                 "player": store.player_by_id(2)},
                {"web_name": "P3", "team_short": "ALP", "position": "MID",
                 "player": store.player_by_id(3)},
            ]
            picks = captain_picks(store, squad, 13)
            self.assertEqual(picks[0]["player"]["web_name"], "P1")
            # The reason names the opponent: P1 (ALP) hosts BET, P2
            # (BET) travels to ALP.
            self.assertIn("BET (home)", picks[0]["captain_reason"])
            self.assertIn("ALP (away)", picks[1]["captain_reason"])
            store.close()

    def test_blank_player_is_not_a_captain_pick(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = self._store(tmp)
            # P2's team BET has a fixture (away at ALP), so give P3 a
            # team with no fixture by removing all fixtures.
            store.conn.execute("DELETE FROM fixtures")
            store.conn.commit()
            squad = [
                {"web_name": "P1", "team_short": "ALP", "position": "MID",
                 "player": store.player_by_id(1)},
            ]
            picks = captain_picks(store, squad, 13)
            # A blank cannot be a captain pick: an empty list is
            # honest, a score-0 blank as the default captain is
            # not.
            self.assertEqual(picks, [])
            store.close()

    def test_fixture_next_week_does_not_cover_a_blank(self):
        # The club blanks GW13 but plays GW14: the captain score
        # must be zero, not scored on the GW14 fixture.
        with tempfile.TemporaryDirectory() as tmp:
            store = self._store(tmp)
            store.conn.execute("UPDATE fixtures SET event = 14")
            store.conn.commit()
            squad = [
                {"web_name": "P1", "team_short": "ALP", "position": "MID",
                 "player": store.player_by_id(1)},
            ]
            picks = captain_picks(store, squad, 13)
            # A blank cannot be a captain pick: an empty list is
            # honest, a score-0 blank as the default captain is
            # not.
            self.assertEqual(picks, [])
            store.close()



    def test_corrupt_form_and_xgi_score_as_zero_not_nan(self):
        # NaN form made the whole score NaN (then 0 via the
        # discount), which could still outrank a negative score.
        metrics = {"form": float("nan"), "xgi90": float("inf"),
                   "xgi90_shrunk": float("nan"),
                   "cards90_shrunk": float("nan"),
                   "availability": 1.0, "element_type": 4,
                   "xgc90_shrunk": None, "congested": False}
        self.assertAlmostEqual(captain_score(metrics, 3), 1.0)


class TestRound30CaptainCorruptInputs(unittest.TestCase):
    def test_negative_xgc_is_not_a_certain_clean_sheet(self):
        self.assertEqual(clean_sheet_term(
            {"xgc90_shrunk": -5.0, "element_type": 2}, 3), 0.0)

    def test_non_dict_metrics_score_zero(self):
        self.assertEqual(captain_score(None, 3), 0.0)
        self.assertEqual(clean_sheet_term(None, 3), 0.0)

if __name__ == "__main__":
    unittest.main()


class TestRound20CaptainClamps(unittest.TestCase):
    def test_corrupt_form_and_fractional_difficulty(self):
        from fpl.captain import captain_score

        metrics = {"form": 100.0, "xgi90_shrunk": 5.0,
                   "availability": 1.0}
        self.assertEqual(
            captain_score(metrics, 3),
            captain_score({"form": 15.0, "xgi90_shrunk": 2.0,
                           "availability": 1.0}, 3))
        # FDR has no half steps: 2.5 is unknown, priced average.
        self.assertEqual(captain_score(metrics, 2.5),
                         captain_score(metrics, 3))
        self.assertEqual(captain_score(metrics, True),
                         captain_score(metrics, 3))


class TestRound21CaptainLogic(unittest.TestCase):
    def test_xgi_takes_the_fixture_factor(self):
        # xGI-only player: the attacking term was identical
        # against the easiest and hardest fixtures.
        metrics = {"form": 0.0, "xgi90_shrunk": 1.0,
                   "availability": 1.0, "element_type": 4}
        easy = captain_score(metrics, 1)
        hard = captain_score(metrics, 5)
        # (0+1) form term and 2 xGI both scale: easy 5/3+10/3,
        # hard 1/3+2/3.
        self.assertAlmostEqual(easy - hard, 4.0)

    def test_shrunk_form_is_the_scored_form(self):
        cameo = {"form": 10.0, "form_shrunk": 3.6,
                 "xgi90_shrunk": 0.5, "availability": 1.0}
        proven = {"form": 5.0, "form_shrunk": 5.0,
                  "xgi90_shrunk": 0.5, "availability": 1.0}
        self.assertLess(captain_score(cameo, 3),
                        captain_score(proven, 3))


class TestRound27FixtureOrder(unittest.TestCase):
    def test_double_gameweek_headline_is_the_earliest_fixture(self):
        class Store:
            def upcoming_fixtures(self, *args, **kwargs):
                return [
                    {"id": 2, "event": 19, "team_h": 1, "team_a": 3,
                     "team_h_difficulty": 5, "team_a_difficulty": 1,
                     "kickoff_time": "2027-01-03T15:00:00Z"},
                    {"id": 1, "event": 19, "team_h": 2, "team_a": 1,
                     "team_h_difficulty": 2, "team_a_difficulty": 2,
                     "kickoff_time": "2027-01-01T15:00:00Z"}]

            def team_by_id(self, team_id):
                return {"short_name": str(team_id)}

        info = next_fixture_info(Store(), {"team": 1}, 19)
        self.assertEqual(info["opponent"], "2")
        self.assertEqual(info["difficulties"], [2, 5])


class TestRound59HugeNumbers(unittest.TestCase):
    def test_huge_difficulty_and_xgc_are_unknown_not_a_crash(self):
        metrics = {"form": 5.0, "xgi90_shrunk": 0.5,
                   "availability": 1.0, "element_type": 2,
                   "xgc90_shrunk": 10 ** 400}
        self.assertEqual(clean_sheet_term(metrics, 3), 0.0)
        self.assertGreater(captain_score(metrics, 10 ** 400), 0.0)


class TestRound60TeamRowIdAndCorruptShapes(unittest.TestCase):
    def test_team_rows_carry_id_and_corrupt_shapes_do_not_crash(self):
        # Own-team rows carried no id (foreign rows did), so
        # two same-web-name players at one club collapsed in
        # the XI picker; a corrupt squad/runs shape crashed
        # captain_picks/best_runs where siblings read no data.
        from fpl.captain import captain_picks
        from fpl.fixtures import best_runs, worst_runs
        from fpl.team import build_team_view

        class FakeStore:
            def upcoming_fixtures(self, *a, **k):
                return []

            def team_by_id(self, team_id):
                return None

            def players(self):
                return []

        squad = [{"player": {"id": 9, "web_name": "Silva",
                             "now_cost": 50, "element_type": 3,
                             "team": 1, "status": "a"},
                  "team_short": "MCI", "position": "MID"}]
        view = build_team_view(FakeStore(), squad, 0, 19)
        self.assertEqual(str(view["rows"][0]["id"]), "9")
        self.assertEqual(captain_picks(FakeStore(), None, 19), [])
        self.assertEqual(best_runs(None), [])
        self.assertEqual(worst_runs("x"), [])


class TestHugeLimit(unittest.TestCase):
    def test_huge_limit_caps_not_crashes(self):
        # A huge int limit crashed float() in both pick
        # lists beside the huge difficulty already handled.
        from fpl.captain import captain_picks, pool_captain_picks
        from fpl.scout import fixture_difficulties

        class FakeStore:
            def players(self):
                return []

            def upcoming_fixtures(self, *a, **k):
                return []

        self.assertEqual(
            captain_picks(FakeStore(), [], 19, limit=10 ** 400),
            [])
        self.assertEqual(
            pool_captain_picks(FakeStore(), 19, limit=10 ** 400),
            [])
        self.assertEqual(
            fixture_difficulties(FakeStore(), 1, 19, 10 ** 400),
            [])
