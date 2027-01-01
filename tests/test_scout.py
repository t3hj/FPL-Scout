"""Tests for the scout ranking maths."""

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fpl.team import status_text
from fpl.scout import (
    availability_for,
    fixture_difficulties,
    fixture_ease,
    is_congested,
    is_vetoed,
    player_metrics,
    reason,
    scout,
    discount_score,
    plain_text,
    scout_score,
)
from fpl.store import Store

import tempfile
import os


def _player(**overrides):
    player = {
        "id": 1,
        "web_name": "Test",
        "team": 1,
        "element_type": 3,
        "now_cost": 60,
        "total_points": 50,
        "form": "5.0",
        "points_per_game": "5.0",
        "selected_by_percent": "10.0",
        "status": "a",
        "news": "",
        "minutes": 900,
        "expected_goal_involvements": "4.50",
        "ict_index": "90.0",
    }
    player.update(overrides)
    return player


def _store_with_team(tmp):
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
            "elements": [],
        }
    )
    return store


def _fixture(fixture_id, event, team_h, team_a, diff_h, diff_a, days_ahead):
    kickoff = (
        datetime.now(timezone.utc) + timedelta(days=days_ahead)
    ).isoformat().replace("+00:00", "Z")
    return {
        "id": fixture_id,
        "code": fixture_id,
        "event": event,
        "finished": False,
        "kickoff_time": kickoff,
        "team_h": team_h,
        "team_a": team_a,
        "team_h_difficulty": diff_h,
        "team_a_difficulty": diff_a,
        "started": False,
        "minutes": 0,
    }


class TestScoutScore(unittest.TestCase):
    def test_score_maths(self):
        metrics = {
            "form": 5.0, "value": 1.0, "ease": 4.0,
            "xgi90": 0.5, "ict_per_game": 10.0,
        }
        # 2*5 + 10*1 + 2*4 + 8*0.5 + 0.15*10 = 33.5
        self.assertAlmostEqual(scout_score(metrics), 33.5)

    def test_ease_none_is_worst_not_neutral(self):
        metrics = {
            "form": 0.0, "value": 0.0, "ease": None,
            "xgi90": 0.0, "ict_per_game": 0.0,
        }
        # No fixtures in the window is the worst run, not a
        # neutral one: ease contributes 0, not 2*3.
        self.assertAlmostEqual(scout_score(metrics), 0.0)

    def test_cards_and_congestion_score_in_scout(self):
        base = {
            "form": 5.0, "value": 1.0, "ease": 4.0,
            "xgi90": 0.5, "ict_per_game": 10.0,
            "fixtures_found": 3, "fixtures_wanted": 3,
        }
        cardy = dict(base, cards90_shrunk=0.4)
        # Per-fixture deduction on a per-week score: one
        # fixture a week deducts it once. It used to deduct
        # once per fixture in the window against form counted
        # once, so cards weighed three times their rate.
        self.assertAlmostEqual(
            scout_score(base) - scout_score(cardy), 0.4)
        congested = dict(base, congested=True)
        self.assertAlmostEqual(
            scout_score(congested), scout_score(base) * 0.9)

    def test_ict_capped_at_20(self):
        low = {
            "form": 0.0, "value": 0.0, "ease": 3.0,
            "xgi90": 0.0, "ict_per_game": 20.0,
        }
        high = dict(low, ict_per_game=40.0)
        self.assertAlmostEqual(scout_score(low), scout_score(high))


class TestAvailabilityAndShrinkage(unittest.TestCase):
    def _metrics(self, **overrides):
        base = dict(form=5.0, points_per_game=5.0,
                    expected_goal_involvements=4.5, ict_index=90.0)
        base.update(overrides)
        with tempfile.TemporaryDirectory() as tmp:
            store = _store_with_team(tmp)
            store.upsert_fixtures([_fixture(1, 13, 1, 2, 2, 4, 1)])
            metrics = player_metrics(store, _player(**base), 13)
            store.close()
            return metrics

    def test_small_sample_per90_is_shrunk(self):
        # 90 minutes, 1.00 xGI/90 raw: shrunk well below raw so a
        # one-game haul cannot outrank a proven starter.
        metrics = self._metrics(minutes=90,
                                expected_goal_involvements=1.0)
        self.assertAlmostEqual(metrics["xgi90"], 1.0)
        self.assertLess(metrics["xgi90_shrunk"], 0.25)

    def test_doubtful_discounted_by_chance_of_playing(self):
        fit = self._metrics()
        doubtful = self._metrics(
            status="d", chance_of_playing_next_round=25)
        self.assertAlmostEqual(doubtful["availability"], 0.25)
        # The chance is next round's; the window is three
        # gameweeks, so the discount is (0.25 + 2) / 3, not
        # 0.25 of the whole three-week score.
        self.assertAlmostEqual(
            scout_score(doubtful), scout_score(fit) * 0.75, places=6)

    def test_flag_with_published_chance_is_discounted_not_vetoed(self):
        # The flag alone is not a veto when FPL publishes a chance
        # above zero: the chance is the more specific signal.
        self.assertEqual(availability_for("i", 75), (0.75, False))
        self.assertEqual(availability_for("s", 100), (1.0, False))
        self.assertEqual(availability_for("i", 0), (0.0, True))
        self.assertEqual(availability_for("i", None), (0.0, True))
        self.assertFalse(is_vetoed(
            {"status": "i", "chance_of_playing_next_round": 50}))
        metrics = self._metrics(
            status="i", chance_of_playing_next_round=50)
        self.assertAlmostEqual(metrics["availability"], 0.5)
        self.assertIn("discounted, not excluded", reason(metrics))

    def test_chance_disagreement_cuts_both_ways(self):
        # "Available" with a 25% chance is a doubt; doubtful at
        # 0% is out, not listed at score zero.
        self.assertEqual(availability_for("a", 25), (0.25, False))
        self.assertEqual(availability_for("a", 0), (0.0, True))
        self.assertEqual(availability_for("a", 100), (1.0, False))
        self.assertEqual(availability_for("d", 0), (0.0, True))
        self.assertEqual(availability_for("x", 50), (0.5, False))
        metrics = self._metrics(
            status="a", chance_of_playing_next_round=25)
        self.assertIn("flagged available but 25%", reason(metrics))

    def test_unknown_status_is_doubtful_not_fit(self):
        self.assertEqual(availability_for("x", None), (0.75, False))
        self.assertEqual(availability_for(None, None), (0.75, False))
        self.assertEqual(availability_for("a", None), (1.0, False))
        # A corrupt chance is no chance published: NaN used to
        # clamp to 100 and lift an injured player's veto.
        self.assertEqual(
            availability_for("i", float("nan")), (0.0, True))
        self.assertEqual(
            availability_for("d", float("inf")), (0.75, False))
        # Exotic spellings are no chance published: float()
        # read "2_5" as 25% and un-vetoed an injured player,
        # while the dashboard read "0x19" as the same 25%.
        for spelling in ("2_5", "0x19", "٢٥", "2.5e1"):
            self.assertEqual(
                availability_for("i", spelling), (0.0, True),
                spelling)
        self.assertEqual(availability_for("i", "25"), (0.25, False))

    def test_missing_status_is_not_labelled_available(self):
        self.assertEqual(status_text({}), "status unknown")
        self.assertEqual(status_text({"status": "x"}), "status unknown")
        self.assertEqual(status_text({"status": "a"}), "available")
        metrics = self._metrics(status="x")
        self.assertIn("status unknown", reason(metrics))

    def test_suspension_threshold_and_ep_next_surfaced_not_scored(self):
        metrics = self._metrics(
            minutes=900, yellow_cards=4, ep_next="5.5", starts=10)
        self.assertTrue(metrics["suspension_risk"])
        self.assertIn("one yellow from a suspension", reason(metrics))
        # The deadline bounds the threshold, not the count: at
        # GW13 a player already on 9 (or 14) yellows is still
        # one yellow from a ban.
        self.assertTrue(self._metrics(
            minutes=900, yellow_cards=9)["suspension_risk"])
        self.assertTrue(self._metrics(
            minutes=900, yellow_cards=14)["suspension_risk"])
        self.assertEqual(metrics["ep_next"], 5.5)
        self.assertEqual(metrics["starts"], 10)
        # One yellow in 90 minutes is a small sample, not a
        # card-risk flag.
        small = self._metrics(minutes=90, yellow_cards=1)
        self.assertNotIn("card risk", reason(small))

    def test_team_cache_reuses_fixture_queries(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _store_with_team(tmp)
            store.upsert_fixtures([_fixture(1, 13, 1, 2, 2, 4, 1)])
            calls = []
            original = store.upcoming_fixtures
            store.upcoming_fixtures = (
                lambda *a, **k: (calls.append(a), original(*a, **k))[1])
            cache = {}
            numeric = dict(form=5.0, points_per_game=5.0,
                           expected_goal_involvements=4.5,
                           ict_index=90.0)
            player_metrics(store, _player(id=1, **numeric), 13,
                           team_cache=cache)
            first = len(calls)
            player_metrics(store, _player(id=2, **numeric), 13,
                           team_cache=cache)
            # Same club, same window: no new fixture queries.
            self.assertEqual(len(calls), first)
            self.assertGreater(first, 0)
            store.close()

    def test_reason_labels_season_value_cards_and_ownership(self):
        metrics = self._metrics(
            minutes=900, yellow_cards=4, red_cards=1,
            selected_by_percent="42.5")
        text = reason(metrics)
        self.assertIn("season pts/£m", text)
        self.assertIn("one yellow from a suspension (4 yellows this season)", text)
        self.assertIn("42.5% owned overall", text)
        self.assertAlmostEqual(metrics["ownership"], 42.5)

    def test_reason_quotes_the_shrunk_value_the_score_used(self):
        # A 90-minute cameo at 8.0 points per game and £4.0m
        # has raw value 2.00 pts/£m; the score uses the
        # shrunk 0.33. The reason quoted the raw figure, so
        # the line explaining the ranking flattered exactly
        # the small sample the shrinkage exists to discount
        # (form and xGI in the same line are already shrunk).
        metrics = self._metrics(
            minutes=90, points_per_game="8.0", now_cost=40)
        self.assertAlmostEqual(metrics["value"], 2.0)
        self.assertAlmostEqual(metrics["value_shrunk"], 1 / 3)
        text = reason(metrics)
        self.assertIn("0.33 shrunk season pts/£m", text)
        self.assertNotIn("2.00", text)

    def test_suspended_player_is_not_scouted(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _store_with_team(tmp)
            store.upsert_bootstrap({
                "teams": [{"id": 1, "name": "Alpha", "short_name": "ALP"},
                          {"id": 2, "name": "Beta", "short_name": "BET"}],
                "events": [],
                "elements": [
                    _player(id=1, web_name="Banned", status="s"),
                    _player(id=2, web_name="Fit", status="a"),
                ],
            })
            store.upsert_fixtures([_fixture(1, 13, 1, 2, 2, 4, 1)])
            names = [m["player"]["web_name"]
                     for m in scout(store, 13)]
            self.assertEqual(names, ["Fit"])
            store.close()


class TestFixtureEase(unittest.TestCase):
    def test_average_difficulty(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _store_with_team(tmp)
            store.upsert_fixtures([
                _fixture(1, 13, 1, 2, 2, 4, 1),
                _fixture(2, 14, 2, 1, 3, 4, 5),
            ])
            # Team 1: home d2, away d4 -> avg 3 -> ease 3.0
            self.assertAlmostEqual(fixture_ease(store, 1, 13, 2), 3.0)
            store.close()

    def test_blank_inside_window_is_counted_not_slid_over(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _store_with_team(tmp)
            # Team 1 plays GW13 and GW15, blanks GW14. Ease over
            # the 3-gameweek window uses those two fixtures only,
            # and the blank is counted even though a GW16 fixture
            # exists beyond the window.
            store.upsert_fixtures([
                _fixture(1, 13, 1, 2, 2, 4, 1),
                _fixture(2, 15, 1, 2, 2, 4, 8),
                _fixture(3, 16, 1, 2, 2, 4, 15),
            ])
            self.assertAlmostEqual(fixture_ease(store, 1, 13, 3), 4.0)
            metrics = player_metrics(
                store,
                _player(team=1, form=5.0, points_per_game=5.0,
                        expected_goal_involvements=4.5, ict_index=90.0),
                13, weeks=3)
            self.assertEqual(metrics["blanks"], 1)
            self.assertEqual(metrics["fixtures_found"], 2)
            store.close()

    def test_no_fixtures_is_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _store_with_team(tmp)
            self.assertIsNone(fixture_ease(store, 1, 13, 3))
            store.close()


class TestCongestion(unittest.TestCase):
    def test_three_in_a_week_is_congested(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _store_with_team(tmp)
            store.upsert_fixtures([
                _fixture(1, 13, 1, 2, 2, 4, 1),
                _fixture(2, 14, 1, 2, 2, 4, 3),
                _fixture(3, 15, 2, 1, 2, 4, 6),
            ])
            self.assertTrue(is_congested(store, 1, 13))
            store.close()

    def test_two_in_a_week_is_not_congested(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _store_with_team(tmp)
            store.upsert_fixtures([
                _fixture(1, 13, 1, 2, 2, 4, 1),
                _fixture(2, 14, 1, 2, 2, 4, 5),
            ])
            self.assertFalse(is_congested(store, 1, 13))
            store.close()

    def test_three_spread_out_is_not_congested(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _store_with_team(tmp)
            store.upsert_fixtures([
                _fixture(1, 13, 1, 2, 2, 4, 1),
                _fixture(2, 14, 1, 2, 2, 4, 9),
                _fixture(3, 15, 2, 1, 2, 4, 17),
            ])
            self.assertFalse(is_congested(store, 1, 13))
            store.close()


    def test_other_clubs_fixtures_are_not_congestion(self):
        class Stub:
            def upcoming_fixtures(self, *args, **kwargs):
                return [
                    {"id": i, "team_h": 10 + i, "team_a": 20 + i,
                     "kickoff_time": "2027-01-0%dT15:00:00Z" % (1 + i)}
                    for i in range(3)]

        self.assertFalse(is_congested(Stub(), 1, 13))


class TestScoutFilters(unittest.TestCase):
    def _store_with_players(self, tmp):
        store = _store_with_team(tmp)
        store.upsert_bootstrap(
            {
                "teams": [],
                "events": [],
                "elements": [
                    _player(id=1, web_name="FitMid", element_type=3,
                            now_cost=60, form="6.0", status="a"),
                    _player(id=2, web_name="HurtMid", element_type=3,
                            now_cost=60, form="7.0", status="i"),
                    _player(id=3, web_name="CheapDef", element_type=2,
                            now_cost=45, form="5.0", status="a"),
                    _player(id=4, web_name="BenchWarmer", element_type=3,
                            now_cost=50, form="0.0", status="a",
                            minutes=10),
                    _player(id=5, web_name="PriceyMid", element_type=3,
                            now_cost=120, form="8.0", status="a"),
                ],
            }
        )
        store.upsert_fixtures([
            _fixture(1, 13, 1, 2, 3, 3, 1),
        ])
        return store

    def test_injured_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = self._store_with_players(tmp)
            names = [m["player"]["web_name"] for m in scout(store, 13)]
            self.assertNotIn("HurtMid", names)
            self.assertIn("FitMid", names)
            store.close()

    def test_position_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = self._store_with_players(tmp)
            names = [
                m["player"]["web_name"]
                for m in scout(store, 13, position="DEF")
            ]
            self.assertEqual(names, ["CheapDef"])
            store.close()

    def test_max_price_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = self._store_with_players(tmp)
            names = [
                m["player"]["web_name"]
                for m in scout(store, 13, max_price=6.0)
            ]
            self.assertNotIn("PriceyMid", names)
            self.assertIn("FitMid", names)
            store.close()

    def test_min_minutes_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = self._store_with_players(tmp)
            names = [m["player"]["web_name"] for m in scout(store, 13)]
            self.assertNotIn("BenchWarmer", names)
            store.close()

    def test_detailed_position_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = self._store_with_players(tmp)
            names = [
                m["player"]["web_name"]
                for m in scout(store, 13, position="Centre-Back")
            ]
            self.assertEqual(names, ["CheapDef"])
            store.close()

    def test_unknown_position_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = self._store_with_players(tmp)
            with self.assertRaises(ValueError):
                scout(store, 13, position="STR")
            store.close()

    def test_metrics_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = self._store_with_players(tmp)
            player = store.player_by_id(1)
            metrics = player_metrics(store, player, 13, weeks=3)
            # value = 5.0 ppg / £6.0m
            self.assertAlmostEqual(metrics["value"], 5.0 / 6.0)
            # xGI/90 = 4.50 / 900 * 90 = 0.45
            self.assertAlmostEqual(metrics["xgi90"], 0.45)
            # ICT/game = 90 / (900/90) = 9.0
            self.assertAlmostEqual(metrics["ict_per_game"], 9.0)
            store.close()


class TestDiscountAndCorruptData(unittest.TestCase):
    def test_doubt_never_beats_fit_on_a_negative_score(self):
        self.assertLess(discount_score(-0.5, 0.25), -0.5)
        self.assertAlmostEqual(discount_score(2.0, 0.25), 0.5)
        self.assertEqual(discount_score(float("nan"), 0.5), 0.0)

    def test_corrupt_metrics_do_not_crash_or_invent(self):
        class EmptyStore:
            def upcoming_fixtures(self, *args, **kwargs):
                return []

        player = _player(
            points_per_game="bad",
            expected_goal_involvements=float("nan"),
            ict_index=float("inf"),
            yellow_cards=-5,
            expected_goals_conceded=-10,
            ep_next="nan",
            selected_by_percent="inf",
        )
        metrics = player_metrics(EmptyStore(), player, 13)
        self.assertEqual(metrics["xgi90"], 0.0)
        self.assertIsNone(metrics["xgc90_shrunk"])
        self.assertIsNone(metrics["ep_next"])
        self.assertIsNone(metrics["ownership"])
        self.assertTrue(scout_score(metrics) == scout_score(metrics))

    def test_nan_form_does_not_flatter_a_corrupt_row(self):
        # NaN form poisoned the score to 0, above negative
        # real scores; a non-string status crashed outright.
        metrics = {"ease": 3.0, "form": float("nan"), "value": 1.0,
                   "xgi90": 0.0, "ict_per_game": 0.0,
                   "fixtures_found": 3, "fixtures_wanted": 3,
                   "availability": 1.0}
        self.assertGreater(scout_score(metrics), 0.0)
        self.assertEqual(availability_for(123, None), (0.75, False))

    def test_infinite_limit_and_weeks_do_not_crash(self):
        # int(inf) raises OverflowError, which the corrupt-limit
        # guards (TypeError/ValueError only) missed.
        class EmptyStore:
            def players(self):
                return []

            def upcoming_fixtures(self, *args, **kwargs):
                return []

        self.assertEqual(
            scout(EmptyStore(), 13, limit=float("inf")), [])
        self.assertEqual(
            fixture_difficulties(
                EmptyStore(), 1, 13, float("inf")), [])


    def test_duplicated_fixture_is_not_a_double(self):
        # The scout path had no de-duplication: a repeated row
        # invented a double gameweek (+2 in the score), a
        # self-fixture and a neither-side fixture priced as
        # away games.
        fixture = {"id": 100, "event": 19, "team_h": 1,
                   "team_a": 2, "team_h_difficulty": 2,
                   "team_a_difficulty": 4,
                   "kickoff_time": "2027-01-01T15:00:00Z"}

        class Stub:
            def __init__(self, rows):
                self.rows = rows

            def upcoming_fixtures(self, *args, **kwargs):
                return list(self.rows)

        self.assertEqual(
            fixture_difficulties(
                Stub([fixture, dict(fixture)]), 1, 19, 3), [2])
        self.assertEqual(
            fixture_difficulties(
                Stub([dict(fixture, team_a=1)]), 1, 19, 3), [])
        self.assertEqual(
            fixture_difficulties(
                Stub([dict(fixture, team_h=7, team_a=8)]),
                1, 19, 3), [])

    def test_corrupt_fixture_counts_are_bounded(self):
        base = {"form": 0.0, "ease": 3.0, "value": 0.0,
                "xgi90": 0.0, "ict_per_game": 0.0,
                "availability": 1.0}
        phantom = scout_score(dict(
            base, fixtures_found=99, fixtures_wanted=3))
        triple = scout_score(dict(
            base, fixtures_found=9, fixtures_wanted=3))
        self.assertEqual(phantom, triple)
        self.assertEqual(
            scout_score(dict(
                base, fixtures_found="x", fixtures_wanted=3)),
            scout_score(dict(
                base, fixtures_found=0, fixtures_wanted=3)))
        # A boolean chance is corrupt, not 1%.
        self.assertEqual(availability_for("i", True), (0.0, True))


class TestRound18Scout(unittest.TestCase):
    def test_boolean_difficulty_is_unknown_not_easiest(self):
        class FakeStore:
            def upcoming_fixtures(self, team_id, from_event,
                                  limit=5, max_event=None):
                return [{"id": 1, "event": 19, "team_h": 1,
                         "team_a": 2, "team_h_difficulty": True,
                         "team_a_difficulty": 5}]
        self.assertEqual(fixture_difficulties(FakeStore(), 1, 19, 3),
                         [3])

    def test_idless_players_are_not_one_scout_row(self):
        base = {"id": None, "team": 1, "element_type": 3,
                "minutes": 900, "form": 5, "now_cost": 50,
                "status": "a", "points_per_game": 5,
                "expected_goal_involvements": 5, "ict_index": 100}
        class FakeStore:
            def players(self):
                return [dict(base, web_name="A"),
                        dict(base, web_name="B")]
            def upcoming_fixtures(self, team_id, from_event,
                                  limit=5, max_event=None):
                return [{"id": 1, "event": 19, "team_h": 1,
                         "team_a": 2, "team_h_difficulty": 2,
                         "team_a_difficulty": 4,
                         "kickoff_time": "2027-01-01T00:00:00Z"}]
        names = [m["player"]["web_name"]
                 for m in scout(FakeStore(), 19)]
        self.assertEqual(sorted(names), ["A", "B"])

    def test_available_flag_with_low_chance_says_so(self):
        self.assertEqual(
            status_text({"status": "a",
                         "chance_of_playing_next_round": 25, "news": ""}),
            "25% chance of playing")


class TestRound30ScoutTextAndIdentity(unittest.TestCase):
    def test_plain_text_drops_format_controls(self):
        from fpl.scout import plain_text

        self.assertEqual(
            plain_text("a\u061cb\u206ac\ufe0fd\u034fe"), "abcde")

    def test_fixture_id_types_are_one_fixture(self):
        from fpl.scout import fixture_identity

        self.assertEqual(fixture_identity({"id": 1}),
                         fixture_identity({"id": 1.0}))
        self.assertEqual(fixture_identity({"id": 1}),
                         fixture_identity({"id": "1"}))
        self.assertNotEqual(fixture_identity({"id": ""})[0], "id")
        self.assertNotEqual(fixture_identity({"id": True})[0], "id")

    def test_reason_counts_blanks_and_survives_string_cards(self):
        text = reason({
            "player": {"web_name": "X"}, "form_shrunk": 1.0,
            "blanks": 1, "fixtures_wanted": 3, "status": "a",
            "availability": 1.0, "cards90": 0.5, "minutes": 900,
            "yellow_cards": "4", "red_cards": "0",
        })
        self.assertIn("blank in 1 of next 3", text)
        self.assertIn("4 yellows", text)


class TestSeasonEndingStatusSpellings(unittest.TestCase):
    def test_out_for_season_and_named_injury_are_out(self):
        from fpl.scout import status_code
        for status in ("out for season", "out for the season",
                       "season over", "long-term injury",
                       "hamstring injury", "muscle injury"):
            self.assertEqual(status_code(status), "i", status)
        self.assertEqual(status_code("personal reasons"), "u")
        self.assertEqual(status_code("cup tied"), "n")
        self.assertEqual(status_code("rested"), "rested")
        # Recovered/negated spellings vetoed as injured;
        # ban/illness/AFCON spellings were unknown doubts.
        for status in ("recovered from injury",
                       "available after injury", "not injured",
                       "no injury", "fit to play",
                       "back from suspension"):
            self.assertEqual(status_code(status), "a", status)
        self.assertEqual(
            status_code("hamstring injury doubt"), "d")
        self.assertEqual(
            status_code("returning from injury"), "d")
        for status, code in (("broken leg", "i"),
                             ("concussion", "i"),
                             ("three match ban", "s"),
                             ("suspended (1 match)", "s"),
                             ("afcon", "u"), ("released", "u"),
                             ("not in matchday squad", "n")):
            self.assertEqual(status_code(status), code, status)
        for status, code in (("not eligible", "n"),
                             ("red card suspension", "s"),
                             ("suspended for 3 matches", "s"),
                             ("minor doubt", "d"),
                             ("calf strain", "d"),
                             ("ankle knock", "d"),
                             ("gastroenteritis", "i"),
                             ("food poisoning", "i"),
                             ("contract terminated", "u"),
                             ("serving suspension", "s"),
                             ("red card", "s"),
                             ("banned for 3 matches", "s"),
                             ("torn hamstring", "i"),
                             ("dislocated shoulder", "i"),
                             ("hernia", "i"),
                             ("stomach bug", "i"),
                             ("out with illness", "i"),
                             ("frozen out", "n"),
                             ("not in the matchday squad", "n"),
                             ("calf problem", "d"),
                             ("race to be fit", "d"),
                             ("50-50", "d"),
                             ("sprained ankle", "i"),
                             ("twisted knee", "i"),
                             ("back spasm", "d"),
                             ("operation", "i"),
                             ("not fit", "i"), ("unfit", "i"),
                             ("fitness doubt", "d"),
                             ("removed from squad", "n"),
                             ("five yellow cards", "s"),
                             ("tenth booking", "s"),
                             ("straight red", "s"),
                             ("second yellow", "s"),
                             ("violent conduct", "s"),
                             ("doping ban", "s"),
                             ("failed drug test", "s"),
                             ("on crutches", "i"),
                             ("in plaster", "i"),
                             ("asian cup", "u"),
                             ("olympics", "u"),
                             ("visa issue", "u"),
                             ("registration issue", "n"),
                             ("accumulation of yellow cards", "s"),
                             ("back in training", "d"),
                             ("training individually", "d"),
                             ("non-contact training", "d"),
                             ("awaiting scan", "d"),
                             ("managed minutes", "d"),
                             ("doubtful for the weekend", "d"),
                             ("will be assessed", "d"),
                             ("nearly fit", "d"),
                             ("in squad", "a"),
                             ("travelled with squad", "a"),
                             ("on bench", "a"),
                             ("in a boot", "i"),
                             ("in a cast", "i"),
                             ("in hospital", "i"),
                             ("stress fracture", "i"),
                             ("meniscus tear", "i"),
                             ("knee operation", "i"),
                             ("dental surgery", "i"),
                             ("season ban", "s"),
                             ("suspended pending investigation", "s"),
                             ("world cup", "u"),
                             ("did not travel", "u"),
                             ("awaiting work permit", "u"),
                             ("not yet registered", "n"),
                             ("not in european squad", "n"),
                             ("not fully fit", "d"),
                             ("limited training", "d"),
                             ("game time decision", "d"),
                             ("out of favour", "d"),
                             ("on the bench", "a"),
                             ("named in squad", "a"),
                             ("passed late fitness test", "a"),
                             ("unavailable for selection", "u"),
                             ("injured (hamstring)", "i"),
                             ("doubtful (hamstring)", "d"),
                             ("available (a)", "a"),
                             ("status: injured", "i"),
                             ("out until January", "i"),
                             ("out indefinitely", "i"),
                             ("out with a knock", "i"),
                             ("sidelined for six weeks", "i"),
                             ("missing due to illness", "u"),
                             ("hamstring issue", "d"),
                             ("calf tightness", "d"),
                             ("back pain", "d"),
                             ("suspension served", "a"),
                             ("served his ban", "a"),
                             ("one booking from a ban", "a"),
                             ("recovered from hamstring injury", "a"),
                             ("cleared after injury", "a"),
                             ("returned from suspension", "a"),
                             ("passed his medical", "a"),
                             ("in full training", "a"),
                             ("will not play", "u"),
                             ("in treatment room", "i"),
                             ("doping violation", "s"),
                             ("red carded", "s"),
                             ("five bookings", "s"),
                             ("setback", "i"),
                             ("hamstring tear", "i"),
                             ("sinus infection", "i"),
                             ("ruptured achilles", "i"),
                             ("limped off", "i"),
                             ("still injured", "i"),
                             ("not recovered", "i"),
                             ("weeks away", "i"),
                             ("covid positive", "i"),
                             ("self-isolating", "i"),
                             ("family bereavement", "u"),
                             ("club suspension", "s"),
                             ("exiled from first team", "u"),
                             ("retirement", "u"),
                             ("minor injury", "d"),
                             ("injury scare", "d"),
                             ("nearing return", "d"),
                             ("could feature", "d"),
                             ("not ruled out", "a"),
                             ("no longer banned", "a"),
                             ("playing despite injury", "a"),
                             # A ban risk is not a ban, and a
                             # passed fitness test is not a
                             # doubt; a confirmed absence and
                             # a departure were unknown doubts.
                             ("one yellow from ban", "a"),
                             ("close to a ban", "a"),
                             ("fitness test passed", "a"),
                             ("will not feature", "u"),
                             ("absence confirmed", "i"),
                             ("personal leave of absence", "u"),
                             ("return date unknown", "i"),
                             ("departed for Chelsea", "u"),
                             ("joined Chelsea on loan", "u"),
                             ("not expected to feature", "d"),
                             ("limited minutes", "d"),
                             ("on four yellow cards", "a"),
                             # No-part/sidelines/absence, a
                             # failed medical and any
                             # suspension were unknown doubts;
                             # just back vetoed outright and a
                             # won appeal read as a doubt.
                             ("won't play", "u"),
                             ("on the sidelines", "i"),
                             ("return date tbc", "i"),
                             ("absence", "i"),
                             ("will sit out", "u"),
                             ("not in travelling squad", "n"),
                             ("deregistered", "n"),
                             ("contract cancelled", "u"),
                             ("will play no part", "u"),
                             ("failed medical", "i"),
                             ("two match suspension", "s"),
                             ("yellow card suspension", "s"),
                             ("suspension starts now", "s"),
                             ("just back from injury", "d"),
                             ("game-time decision", "d"),
                             ("late decision", "d"),
                             ("ban appeal won", "a"),
                             ("one booking away from suspension",
                              "a"),
                             ("at risk of suspension", "a"),
                             ("return from suspension", "a"),
                             ("passed scan", "a"),
                             ("available despite knock", "a")):
            self.assertEqual(status_code(status), code, status)
        # A corrupt row is not pickable, and must not crash
        # the run that meets it.
        self.assertTrue(is_vetoed(None))
        self.assertTrue(is_vetoed("corrupt"))

if __name__ == "__main__":
    unittest.main()


class TestRound20ScoutHorizon(unittest.TestCase):
    def _base(self, **overrides):
        metrics = {"form": 5.0, "value_shrunk": 0.5, "ease": 3.0,
                   "xgi90_shrunk": 0.5, "ict_per_game_shrunk": 10.0,
                   "cards90_shrunk": 0.1, "availability": 1.0,
                   "fixtures_wanted": 3}
        metrics.update(overrides)
        return metrics

    def test_fixture_count_scales_the_whole_score(self):
        full = scout_score(self._base(fixtures_found=3))
        self.assertAlmostEqual(
            scout_score(self._base(fixtures_found=2)), full * 2 / 3)
        self.assertAlmostEqual(
            scout_score(self._base(fixtures_found=4)), full * 4 / 3)
        # No fixtures in the window: no matches to score in,
        # however good the form line looks. This scored 20.5.
        self.assertEqual(scout_score(self._base(fixtures_found=0)), 0.0)

    def test_corrupt_rates_are_clamped(self):
        self.assertEqual(
            scout_score(self._base(fixtures_found=3, form=100.0)),
            scout_score(self._base(fixtures_found=3, form=15.0)))
        self.assertEqual(
            scout_score(self._base(fixtures_found=3,
                                   value_shrunk=100.0)),
            scout_score(self._base(fixtures_found=3,
                                   value_shrunk=2.0)))


class TestRound21ScoutLogic(unittest.TestCase):
    def _base(self, **overrides):
        metrics = {"form": 5.0, "value_shrunk": 0.5, "ease": 3.0,
                   "xgi90_shrunk": 0.5, "ict_per_game_shrunk": 10.0,
                   "cards90_shrunk": 0.0, "availability": 1.0,
                   "fixtures_wanted": 3, "fixtures_found": 3}
        metrics.update(overrides)
        return metrics

    def test_clean_sheet_term_tells_defences_apart(self):
        # Identical defenders, one in a tight defence and one
        # in a leaky one, scored identically on the scout and
        # transfer surfaces while the captain surface priced
        # the difference.
        tight = scout_score(self._base(
            element_type=2, xgc90_shrunk=0.7))
        leaky = scout_score(self._base(
            element_type=2, xgc90_shrunk=2.0))
        unknown = scout_score(self._base(
            element_type=2, xgc90_shrunk=None))
        forward = scout_score(self._base(
            element_type=4, xgc90_shrunk=0.7))
        self.assertGreater(tight, leaky)
        self.assertGreater(leaky, unknown)
        self.assertAlmostEqual(forward, unknown)

    def test_value_free_score_for_transfers(self):
        # Cheap and worse beat expensive and better with the
        # value term in (27.2 against 25.0); a transfer buys
        # output, not points per pound.
        expensive = self._base(form=5.0, value_shrunk=0.35)
        cheap = self._base(form=4.2, xgi90_shrunk=0.35,
                           value_shrunk=0.85)
        self.assertGreater(scout_score(cheap),
                           scout_score(expensive))
        self.assertGreater(
            scout_score(expensive, include_value=False),
            scout_score(cheap, include_value=False))

    def test_shrunk_form_is_the_scored_form(self):
        cameo = self._base(form=10.0, form_shrunk=3.6)
        proven = self._base(form=5.0, form_shrunk=5.0)
        self.assertLess(scout_score(cameo), scout_score(proven))


class TestRound23ScoutRobustness(unittest.TestCase):
    class _Store:
        def __init__(self, players, fixtures=()):
            self._players = players
            self._fixtures = list(fixtures)

        def players(self):
            return self._players

        def upcoming_fixtures(self, team_id, from_event, limit=5,
                              max_event=None):
            return self._fixtures

    def _row(self, **overrides):
        row = {"id": 1, "web_name": "A", "team": 1,
               "element_type": 3, "minutes": 900, "now_cost": 50,
               "status": "a", "form": "5.0"}
        row.update(overrides)
        return row

    def test_missing_team_does_not_crash_the_ranking(self):
        store = self._Store([
            {k: v for k, v in self._row(id=1).items() if k != "team"},
            self._row(id=2, web_name="Fine"),
        ])
        names = [m["player"]["web_name"] for m in scout(store, 20)]
        self.assertIn("Fine", names)
        metrics = player_metrics(store, store.players()[0], 20, weeks=3)
        self.assertEqual(metrics["blanks"], 3)
        self.assertIsNone(metrics["ease"])

    def test_fixtures_outside_the_window_do_not_cover_blanks(self):
        fixtures = [
            {"id": i, "event": 98 + i, "team_h": 1, "team_a": 9,
             "team_h_difficulty": 2, "team_a_difficulty": 4}
            for i in range(1, 5)]
        store = self._Store([self._row()], fixtures)
        metrics = player_metrics(store, self._row(), 20, weeks=3)
        self.assertEqual(metrics["blanks"], 3)

    def test_duplicate_id_in_another_type_ranks_once(self):
        store = self._Store([self._row(id=9), self._row(id="9")])
        self.assertEqual(len(scout(store, 20)), 1)

    def test_corrupt_max_price_is_refused_not_ignored(self):
        store = self._Store([self._row()])
        with self.assertRaises(ValueError):
            scout(store, 20, max_price=float("nan"))
        self.assertEqual(len(scout(store, 20, max_price="6.0")), 1)


class TestRound27VetoAndReason(unittest.TestCase):
    def test_veto_overrides_a_disagreeing_availability(self):
        # vetoed=True with availability=1 kept a near-full score
        # for a ruled-out player; the captain score (next
        # gameweek only) must be zero.
        from fpl.captain import captain_score

        metrics = {"form_shrunk": 5.0, "value_shrunk": 1.0,
                   "ease": 5.0, "xgi90_shrunk": 1.0,
                   "ict_per_game_shrunk": 10.0, "element_type": 3,
                   "xgc90_shrunk": 1.0, "fixtures_wanted": 3,
                   "fixtures_found": 3, "availability": 1.0,
                   "vetoed": True}
        fit = dict(metrics, vetoed=False)
        self.assertLess(scout_score(metrics), scout_score(fit))
        self.assertEqual(captain_score(metrics, 1), 0.0)

    def test_reason_survives_corrupt_numeric_fields(self):
        for metrics in (
                {"player": {}, "minutes": "90", "blanks": 1,
                 "fixtures_wanted": "3"},
                {"player": {}, "suspension_risk": True,
                 "yellow_cards": "x"},
                {"player": {}, "ownership": "x"}):
            self.assertIn("unknown player", reason(metrics))


class TestRound27StatusChance(unittest.TestCase):
    def test_string_chance_is_not_plain_available(self):
        self.assertEqual(
            status_text({"status": "a",
                         "chance_of_playing_next_round": "75"}),
            "75% chance of playing")


class TestRound29SeasonEndWindow(unittest.TestCase):
    def test_window_stops_at_gameweek_38(self):
        # GW37 with a three-week window invented a blank in
        # GW39 and scaled every score by two thirds; a
        # string event crashed the suspension check.
        class Store:
            def upcoming_fixtures(self, team, from_event, limit=5,
                                  max_event=None):
                rows = [
                    {"id": 1, "event": 37, "team_h": 1, "team_a": 2,
                     "team_h_difficulty": 2, "team_a_difficulty": 4,
                     "kickoff_time": "2027-05-01T15:00:00Z"},
                    {"id": 2, "event": 38, "team_h": 2, "team_a": 1,
                     "team_h_difficulty": 4, "team_a_difficulty": 2,
                     "kickoff_time": "2027-05-08T15:00:00Z"},
                ]
                return [r for r in rows
                        if r["event"] >= from_event
                        and (max_event is None
                             or r["event"] <= max_event)][:limit]

        player = _player(minutes=1800, yellow_cards=4)
        metrics = player_metrics(Store(), player, 37, weeks=3)
        self.assertEqual(metrics["fixtures_wanted"], 2)
        self.assertEqual(metrics["fixtures_found"], 2)
        self.assertEqual(metrics["blanks"], 0)
        for bad in (39, "37", None):
            metrics = player_metrics(Store(), player, bad, weeks=3)
            self.assertEqual(metrics["fixtures_wanted"], 0)
            with self.assertRaises(ValueError):
                scout(Store(), bad)


class TestRound33CorruptEvent(unittest.TestCase):
    def test_huge_event_string_and_non_dict_player(self):
        class Store:
            def upcoming_fixtures(self, *args, **kwargs):
                return [{"id": 1, "event": "9" * 5000,
                         "team_h": 1, "team_a": 2,
                         "team_h_difficulty": 2,
                         "team_a_difficulty": 3,
                         "kickoff_time": "2027-01-01T15:00:00Z"}]

            def fixtures(self):
                return self.upcoming_fixtures()

        player = _player(team=1, minutes=900)
        metrics = player_metrics(Store(), player, 19, weeks=3)
        self.assertEqual(metrics["fixtures_found"], 0)
        self.assertEqual(metrics["blanks"], 3)
        self.assertEqual(
            player_metrics(Store(), None, 19)["player"], {})


class TestRound29PlainTextReasons(unittest.TestCase):
    def test_feed_text_cannot_forge_reason_lines(self):
        # An ANSI escape in a name/news recoloured the
        # terminal report and a newline forged extra lines.
        from fpl.captain import captain_reason
        from fpl.transfers import sell_reason

        metrics = {
            "player": {"web_name": "Evil\x1b[31m\nForged"},
            "form_shrunk": 5.0, "form": 5.0, "status": "d",
            "news": "out\x1b[2J\nFAKE: all fit",
        }
        for text in (
                reason(metrics),
                sell_reason(metrics),
                captain_reason(metrics, {
                    "opponent": "Opp\x1b[31m\nX", "home": True,
                    "difficulty": 2}),
                status_text({
                    "status": "d",
                    "news": "out\x1b[2J\nFAKE: all fit"})):
            self.assertNotIn("\x1b", text)
            self.assertNotIn("\n", text)


class TestDuplicateRowCopies(unittest.TestCase):
    def test_valid_copy_survives_a_bad_first_copy(self):
        base = {"id": 9, "web_name": "Star", "element_type": 3,
                "team": 2, "now_cost": 80, "status": "a",
                "form": "5", "points_per_game": "5",
                "expected_goal_involvements": "5",
                "ict_index": "100"}

        class Stub:
            def players(self):
                return [dict(base, minutes=10),
                        dict(base, minutes=900)]

            def upcoming_fixtures(self, team_id, from_event,
                                  limit=10, max_event=None):
                return []

        out = scout(Stub(), 19)
        self.assertEqual(
            [m["player"]["web_name"] for m in out], ["Star"])


class TestQualifiedStatusSpellings(unittest.TestCase):
    def test_qualified_spellings_read_as_their_bare_twins(self):
        # "will miss out", "serious/big doubt", not match
        # fit, a bare body part, "expected back soon",
        # leaving/joined another club and an operation
        # required were unknown doubts (0.75, never
        # vetoed) beside their covered twins, and
        # likely/expected to play read as doubtful.
        from fpl.scout import status_code
        for status, code in (
                ("will miss out", "i"),
                ("operation required", "i"),
                ("leaving club", "u"),
                ("joined another club", "u"),
                ("serious doubt", "d"),
                ("big doubt", "d"),
                ("not match fit", "d"),
                ("lacking match fitness", "d"),
                ("ankle", "d"), ("knee", "d"),
                ("cramp", "d"), ("fatigue", "d"),
                ("on the mend", "d"),
                ("assessment needed", "d"),
                ("scan needed", "d"),
                ("expected back soon", "d"),
                ("likely to play", "a"),
                ("expected to play", "a")):
            self.assertEqual(status_code(status), code, status)
        self.assertEqual(status_code("rested"), "rested")


class TestTemporalStatusQualifiers(unittest.TestCase):
    def test_temporal_qualifiers_read_as_bare_twins(self):
        # "sidelined until January", "doubtful for
        # Saturday", "fit for Saturday", "on loan until
        # June" and "expected to miss out" were unknown
        # doubts beside their bare twins; playing through
        # injury vetoed and "no injury doubt" doubted.
        from fpl.scout import status_code
        for status, code in (
                ("sidelined until January", "i"),
                ("absent until January", "u"),
                ("injured until January", "i"),
                ("unavailable until January", "u"),
                ("ruled out until January", "i"),
                ("doubtful for Saturday", "d"),
                ("questionable for Saturday", "d"),
                ("fit for Saturday", "a"),
                ("available for Saturday", "a"),
                ("ready for Saturday", "a"),
                ("not fit for Saturday", "i"),
                ("set to miss Saturday", "i"),
                ("expected to miss out", "i"),
                ("on loan until June", "u"),
                ("loaned to Chelsea", "u"),
                ("transferred to Chelsea", "u"),
                ("awaiting a work permit", "u"),
                ("work permit pending", "u"),
                ("playing through injury", "d"),
                ("ban appeal pending", "d"),
                ("no injury doubt", "a"),
                ("50 percent chance", "d"),
                ("0 percent chance", "i"),
                ("out of contract", "u"),
                ("not in contention", "n")):
            self.assertEqual(status_code(status), code, status)
        self.assertEqual(status_code("rested"), "rested")


class TestRound59IdentityAndFixtures(unittest.TestCase):
    def test_decimal_string_id_is_the_same_player(self):
        # "9.0" keyed apart from 9 and "9", so a duplicated row
        # whose copies disagreed on type ranked twice.
        from fpl.scout import _identity_key, team_fixtures
        self.assertEqual(_identity_key("9.0"), _identity_key(9))
        self.assertEqual(_identity_key("09.00"), _identity_key("9"))
        # A fixture with no opponent is not a scoring chance:
        # it priced the club against "?" at home.
        self.assertEqual(team_fixtures(
            [{"id": 1, "event": 19, "team_h": 1, "team_a": None}], 1),
            [])
        from fpl.team import club_key
        for label in ("?", "-", "TBC", "unknown", "N/A"):
            self.assertIsNone(club_key(label), label)


class TestDefensiveContributionRound61(unittest.TestCase):
    def test_threshold_route_scores_and_unknown_does_not(self):
        # Defensive contributions were not stored or scored
        # anywhere: a centre-back hitting the 10-action
        # threshold most weeks ranked exactly as one who
        # never did, on scout, captain and XI surfaces.
        import sqlite3
        import tempfile
        from pathlib import Path as _Path

        from fpl.captain import captain_score
        from fpl.scout import (
            defensive_contribution_term, player_metrics,
            scout_score)
        from fpl.store import Store

        class _Store:
            def upcoming_fixtures(self, *a, **k):
                return [{"id": 1, "event": 20, "team_h": 1,
                         "team_a": 2, "team_h_difficulty": 3,
                         "team_a_difficulty": 3,
                         "kickoff_time": "2027-01-02T15:00:00Z"}]

        base = {
            "id": 1, "web_name": "CB", "team": 1,
            "element_type": 2, "minutes": 1800,
            "now_cost": 50, "form": "3",
            "points_per_game": "3",
            "expected_goal_involvements": 1,
            "ict_index": 100,
            "expected_goals_conceded": 20, "status": "a"}
        none = player_metrics(_Store(), dict(base), 20)
        zero = player_metrics(
            _Store(), dict(base, defensive_contribution=0), 20)
        hit = player_metrics(
            _Store(),
            dict(base, defensive_contribution=220), 20)
        self.assertIsNone(none["defcon90_shrunk"])
        self.assertEqual(defensive_contribution_term(none), 0.0)
        self.assertLess(defensive_contribution_term(zero), 0.05)
        self.assertGreater(
            defensive_contribution_term(hit), 1.0)
        self.assertGreater(scout_score(hit), scout_score(none))
        self.assertGreater(
            captain_score(hit, 3), captain_score(none, 3))
        # A double gameweek earns the term per fixture.
        self.assertAlmostEqual(
            captain_score(hit, [3, 3])
            - captain_score(none, [3, 3]),
            2 * (captain_score(hit, 3)
                 - captain_score(none, 3)), places=6)
        # Goalkeepers are not eligible; corrupt totals are
        # unknown, not a certain two points.
        gk = player_metrics(
            _Store(), dict(base, element_type=1,
                           defensive_contribution=220), 20)
        self.assertEqual(defensive_contribution_term(gk), 0.0)
        bad = player_metrics(
            _Store(), dict(base, defensive_contribution=-5), 20)
        self.assertEqual(defensive_contribution_term(bad), 0.0)
        # A cache built before the columns existed gains
        # them on open instead of silently scoring zero.
        with tempfile.TemporaryDirectory() as tmp:
            path = _Path(tmp) / "fpl.db"
            conn = sqlite3.connect(str(path))
            conn.execute(
                "CREATE TABLE players (id INTEGER, "
                "web_name TEXT)")
            conn.commit()
            conn.close()
            store = Store(path)
            columns = {row[1] for row in store.conn.execute(
                "PRAGMA table_info(players)")}
            self.assertIn("defensive_contribution", columns)
            self.assertIn(
                "defensive_contribution_per_90", columns)


class TestRound65CorruptAndIdentity(unittest.TestCase):
    def test_reason_reads_status_spellings_and_corrupt_rows(self):
        # "A" read as unknown and a list status crashed the
        # reason, while availability scored both fine.
        self.assertNotIn("status unknown", reason(
            {"player": {"web_name": "X"}, "status": "A",
             "availability": 1.0}))
        self.assertIn("status unknown", reason(
            {"player": {"web_name": "X"}, "status": []}))
        self.assertIn("unknown player", reason(None))

    def test_huge_chance_and_invisible_text(self):
        self.assertEqual(
            availability_for("i", 10 ** 400), (0.0, True))
        self.assertEqual(plain_text("a\u200cb\u200dc"), "abc")

    def test_qualified_out_statuses_veto_like_dashboard(self):
        # "Out of action until January" stripped to "of
        # action until january" and read as an unknown
        # doubt, so a ruled-out player was suggestible in
        # Python while the dashboard mirror vetoed him.
        from fpl.scout import status_code
        for status, code in (
                ("out of action until January", "i"),
                ("out of contention for Saturday", "n"),
                ("out of contract until June", "u"),
                ("out again", "i"), ("out soon", "i"),
                ("out now", "i"),
                ("out of favour for Saturday", "d"),
                ("out of favour", "d"), ("ban over", "a")):
            self.assertEqual(status_code(status), code, status)
            self.assertEqual(
                is_vetoed({"status": status,
                           "chance_of_playing_next_round": None}),
                code in ("i", "n", "u"), status)

    def test_huge_difficulty_and_congestion_days_do_not_crash(self):
        # isfinite(10**400) raised OverflowError on a
        # corrupt difficulty and a corrupt congestion
        # horizon instead of reading unknown/default.
        class Store:
            def upcoming_fixtures(self, *args, **kwargs):
                return [{
                    "id": i, "event": 20, "team_h": 1,
                    "team_a": 2,
                    "team_h_difficulty": 10 ** 400,
                    "team_a_difficulty": 3,
                    "kickoff_time":
                        "2027-01-0%dT15:00:00Z" % (i + 1),
                } for i in range(3)]

        self.assertEqual(
            fixture_difficulties(Store(), 1, 20, 1), [3, 3, 3])
        self.assertTrue(is_congested(
            Store(), 1, 20, days=10 ** 400))

    def test_exotic_spellings_are_no_rate_or_chance(self):
        # float() read a "1_2" defcon rate as 12 per 90 and
        # "0_5" xGC as 5.0; Python's \d read an Arabic-digit
        # chance note as a 25% doubt. Plain decimals still
        # parse, as on the dashboard mirrors.
        from fpl.scout import (
            defensive_contribution_term, scout_score,
            status_code)

        self.assertEqual(defensive_contribution_term(
            {"element_type": 2, "defcon90": "1_2"}), 0.0)
        self.assertGreater(defensive_contribution_term(
            {"element_type": 2, "defcon90": "12"}), 1.0)
        base = {"element_type": 2, "form": 5, "value": 1,
                "xgi90": 0.5, "ease": 3}
        self.assertEqual(
            scout_score(dict(base, xgc90_shrunk="0_5")),
            scout_score(dict(base, xgc90_shrunk=None)))
        self.assertGreater(
            scout_score(dict(base, xgc90_shrunk="0.5")),
            scout_score(dict(base, xgc90_shrunk=None)))
        self.assertNotEqual(
            status_code("٢٥% chance of playing"), "d")
        self.assertEqual(
            status_code("25% chance of playing"), "d")
