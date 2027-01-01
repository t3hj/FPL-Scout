"""Tests for the team config: snapshot matching and entry-ID fallback."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fpl.config import (
    chips_from_history,
    free_transfers_from_history,
    load_config,
    match_snapshot_player,
    normalize_name,
    resolve_squad,
    resolve_team_info,
)
from fpl.store import Store


def _store(tmp):
    store = Store(os.path.join(tmp, "test.db"))
    store.upsert_bootstrap(
        {
            "teams": [
                {"id": 1, "name": "Coventry", "short_name": "COV"},
                {"id": 2, "name": "Hull", "short_name": "HUL"},
                {"id": 3, "name": "Arsenal", "short_name": "ARS"},
            ],
            "events": [
                {"id": 12, "name": "Gameweek 12", "is_current": True,
                 "is_next": False, "deadline_time": "2026-11-27T18:30:00Z",
                 "finished": False},
                {"id": 13, "name": "Gameweek 13", "is_current": False,
                 "is_next": True, "deadline_time": "2026-12-01T18:30:00Z",
                 "finished": False},
            ],
            "elements": [
                {"id": 173, "web_name": "Thomas", "team": 1,
                 "element_type": 2, "now_cost": 40, "status": "a"},
                {"id": 642, "web_name": "Thomas", "team": 2,
                 "element_type": 3, "now_cost": 55, "status": "a"},
                {"id": 166, "web_name": "N.Jackson", "team": 3,
                 "element_type": 4, "now_cost": 73, "status": "a"},
            ],
        }
    )
    return store


class FakeApi:
    """Stand-in for the FPL API client."""

    def __init__(self, picks=None, fail=False, entry=None, history=None):
        self.picks = picks
        self.fail = fail
        self.entry_data = entry
        self.history_data = history

    def entry_picks(self, entry_id, gameweek):
        if self.fail:
            raise RuntimeError("network down")
        return {"picks": self.picks or []}

    def entry(self, entry_id):
        if self.fail:
            raise RuntimeError("network down")
        return self.entry_data or {"last_deadline_bank": 0}

    def entry_history(self, entry_id):
        if self.fail:
            raise RuntimeError("network down")
        return self.history_data or {"current": [], "chips": []}


class TestNormalizeName(unittest.TestCase):
    def test_spelling_variants_match(self):
        # Spaces and full stops are stripped, so both spellings match.
        self.assertEqual(normalize_name("N. Jackson"), "njackson")
        self.assertEqual(normalize_name("N.Jackson"), "njackson")
        self.assertEqual(
            normalize_name("N. Jackson"), normalize_name("N.Jackson")
        )
        self.assertEqual(normalize_name("Groß"),
                         normalize_name("Gross"))


class TestMatchSnapshotPlayer(unittest.TestCase):
    def test_team_disambiguates_same_surname(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _store(tmp)
            # Two players called Thomas: COV (DEF) and HUL (MID).
            # The COV one is the match for team COV.
            player = match_snapshot_player(store, "Thomas", "COV")
            self.assertIsNotNone(player)
            self.assertEqual(player["id"], 173)
            player = match_snapshot_player(store, "Thomas", "HUL")
            self.assertEqual(player["id"], 642)
            store.close()

    def test_dotted_name_matches_api_spelling(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _store(tmp)
            player = match_snapshot_player(store, "N. Jackson", "ARS")
            self.assertIsNotNone(player)
            self.assertEqual(player["id"], 166)
            store.close()

    def test_unknown_player_is_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _store(tmp)
            self.assertIsNone(match_snapshot_player(store, "Nobody", "COV"))
            self.assertIsNone(match_snapshot_player(store, "Thomas", "XXX"))
            store.close()


class TestResolveSquad(unittest.TestCase):
    def _config(self):
        return {
            "entry_id": None,
            "bank": 3.3,
            "free_transfers": 0,
            "chips": {},
            "squad": [
                {"web_name": "Thomas", "team": "COV", "position": "DEF",
                 "cost": 4.0},
                {"web_name": "N. Jackson", "team": "ARS", "position": "FWD",
                 "cost": 7.0},
                {"web_name": "Ghost", "team": "COV", "position": "MID",
                 "cost": 5.0},
            ],
        }

    def test_snapshot_resolves_and_flags_unmatched(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _store(tmp)
            squad, source, notes = resolve_squad(store, self._config())
            self.assertEqual(source, "snapshot")
            self.assertEqual(len(squad), 3)
            self.assertEqual(squad[0]["player"]["id"], 173)
            self.assertEqual(squad[1]["player"]["id"], 166)
            self.assertIsNone(squad[2]["player"])
            self.assertTrue(any("Ghost" in n for n in notes))
            store.close()

    def test_entry_id_pulls_live_squad(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _store(tmp)
            config = self._config()
            config["entry_id"] = 1234567
            api = FakeApi(picks=[
                {"element": 173, "position": 3, "is_captain": False,
                 "is_vice_captain": False,
                 "selling_price": 39, "purchase_price": 38},
                {"element": 166, "position": 11, "is_captain": True,
                 "is_vice_captain": False},
            ])
            squad, source, notes = resolve_squad(store, config, api)
            self.assertEqual(source, "live")
            self.assertEqual(len(squad), 2)
            self.assertEqual(squad[1]["web_name"], "N.Jackson")
            self.assertTrue(squad[1]["is_captain"])
            # The picks selling price (tenths) travels with
            # the squad entry; discarding it priced the sale
            # at current cost.
            self.assertEqual(squad[0]["selling_price"], 3.9)
            self.assertIsNone(squad[1]["selling_price"])
            store.close()

    def test_entry_failure_falls_back_to_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _store(tmp)
            config = self._config()
            config["entry_id"] = 1234567
            squad, source, notes = resolve_squad(
                store, config, FakeApi(fail=True)
            )
            self.assertEqual(source, "snapshot")
            self.assertEqual(len(squad), 3)
            self.assertTrue(any("failed" in n for n in notes))
            store.close()

    def test_no_entry_id_uses_snapshot_without_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _store(tmp)
            squad, source, notes = resolve_squad(store, self._config(), None)
            self.assertEqual(source, "snapshot")
            store.close()


def _history(events, chips=None):
    """A history payload: events is a list of (event, transfers, cost)."""
    return {
        "current": [
            {"event": gw, "event_transfers": t, "event_transfers_cost": c}
            for gw, t, c in events
        ],
        "chips": chips or [],
    }


class TestTeamInfo(unittest.TestCase):
    def _config(self):
        return {
            "entry_id": 522419,
            "bank": 0.0,
            "free_transfers": 0,
            "chips": {},
            "squad": [
                {"web_name": "Thomas", "team": "COV", "position": "DEF",
                 "cost": 4.0},
                {"web_name": "N. Jackson", "team": "ARS", "position": "FWD",
                 "cost": 7.0},
            ],
        }

    def test_live_bank_chips_and_free_transfers(self):
        # Transfer history mirroring a real season: one free transfer a
        # week, banked up to five, none spent beyond the free ones.
        events = [
            (1, 1, 0), (2, 0, 0), (3, 0, 0), (4, 1, 0), (5, 0, 0),
            (6, 0, 0), (7, 0, 0), (8, 0, 0), (9, 4, 0), (10, 0, 0),
            (11, 0, 0), (12, 3, 0),
        ]
        chips = [
            {"name": "freehit", "event": 4},
            {"name": "wildcard", "event": 6},
        ]
        api = FakeApi(
            picks=[{"element": 173, "position": 3, "is_captain": False,
                    "is_vice_captain": False}],
            entry={"last_deadline_bank": 33},
            history=_history(events, chips),
        )
        with tempfile.TemporaryDirectory() as tmp:
            store = _store(tmp)
            info = resolve_team_info(store, self._config(), api)
            self.assertEqual(info["source"], "live")
            self.assertEqual(info["bank"], 3.3)
            self.assertEqual(info["free_transfers"], 2)
            self.assertEqual(info["chips"]["free_hit"], "used GW4")
            self.assertEqual(info["chips"]["wildcard"], "used GW6")
            self.assertEqual(info["chips"]["bench_boost"], "available")
            self.assertEqual(info["chips"]["triple_captain"], "available")
            store.close()

    def test_free_transfers_derivation(self):
        self.assertEqual(free_transfers_from_history({"current": []}), 1)
        # Exotic count spellings are corrupt, not transfers:
        # Python read "1_0" as ten spent transfers and the
        # dashboard read "0x2" as two, so the same history
        # banked differently on each surface.
        for spelling in ("1_0", "0x2"):
            self.assertEqual(
                free_transfers_from_history(_history(
                    [(1, 0, 0), (2, spelling, 0)]), 3), 2, spelling)
        # Six quiet weeks bank up to the five-transfer cap.
        quiet = [(gw, 0, 0) for gw in range(1, 7)]
        self.assertEqual(
            free_transfers_from_history(_history(quiet)), 5)
        # Two transfers in week one, one of them costing four points.
        self.assertEqual(
            free_transfers_from_history(_history([(1, 2, 4)])), 1)
        # GW1 is squad setup, not a transfer week: one free
        # transfer for GW2, two in GW3 if GW2 is rolled, one
        # again in GW3 if GW2's is spent.
        self.assertEqual(
            free_transfers_from_history(_history([(1, 0, 0)])), 1)
        self.assertEqual(
            free_transfers_from_history(
                _history([(1, 0, 0), (2, 0, 0)])), 2)
        self.assertEqual(
            free_transfers_from_history(
                _history([(1, 0, 0), (2, 1, 0)])), 1)
        # A mid-season joiner's first week is setup too:
        # one free transfer for GW11, two in GW12 if
        # GW11 is rolled, not two and three.
        self.assertEqual(
            free_transfers_from_history(
                _history([(10, 0, 0)]), next_gameweek=11), 1)
        self.assertEqual(
            free_transfers_from_history(
                _history([(10, 0, 0), (11, 0, 0)]),
                next_gameweek=12), 2)
        # A minus-four week spends the banked transfer: one
        # banked by GW3, two available, two free used, none
        # banked — so one free for GW4.
        spent = [(1, 0, 0), (2, 0, 0), (3, 3, 4)]
        self.assertEqual(
            free_transfers_from_history(_history(spent)), 1)
        # A Wildcard/Free Hit week keeps banked transfers: two
        # available in GW3, ten chip transfers, still two for GW4.
        for chip in ("wildcard", "freehit"):
            chipped = [(1, 0, 0), (2, 0, 0), (3, 10, 0)]
            self.assertEqual(
                free_transfers_from_history(_history(
                    chipped, [{"name": chip, "event": 3}])),
                2, chip)
        # A duplicated gameweek row does not bank an extra one.
        self.assertEqual(
            free_transfers_from_history(
                _history([(1, 0, 0), (1, 0, 0)])), 1)
        # Weeks missing from the history still bank a transfer each.
        self.assertEqual(
            free_transfers_from_history(
                _history([(1, 0, 0), (5, 0, 0)])), 5)
        # A negative transfer cost is corrupt, not a paid
        # transfer: it used to spend the banked one as well.
        self.assertEqual(
            free_transfers_from_history(
                _history([(1, 0, 0), (2, 1, -4)])), 1)
        # A history ending at GW16 read for GW19: GW17 and
        # GW18 bank one each on top of the weekly transfer,
        # so a manager who spent his one free transfer every
        # week to GW16 has three for GW19, not one.
        spent_each = [(gw, 1, 0) for gw in range(1, 17)]
        self.assertEqual(
            free_transfers_from_history(
                _history(spent_each), next_gameweek=19), 3)
        self.assertEqual(
            free_transfers_from_history(
                _history(spent_each), next_gameweek=17), 1)

    def test_chips_from_history(self):
        chips = chips_from_history(_history(
            [], [{"name": "bbench", "event": 9}]))
        self.assertEqual(chips["bench_boost"], "used GW9")
        self.assertEqual(chips["wildcard"], "available")
        self.assertEqual(
            chips_from_history({"current": [], "chips": None})["free_hit"],
            "available",
        )
        # Two chip sets: a first-half use is available again from
        # GW20, and a second-half use does not rewrite the first.
        history = _history([], [{"name": "wildcard", "event": 6},
                                {"name": "bbench", "event": 16}])
        chips = chips_from_history(history, next_gameweek=19)
        self.assertEqual(chips["wildcard"], "used GW6")
        self.assertEqual(chips["bench_boost"], "used GW16")
        chips = chips_from_history(history, next_gameweek=20)
        self.assertEqual(chips["wildcard"], "available")
        self.assertEqual(chips["bench_boost"], "available")
        history = _history([], [{"name": "wildcard", "event": 6},
                                {"name": "wildcard", "event": 25}])
        chips = chips_from_history(history, next_gameweek=26)
        self.assertEqual(chips["wildcard"], "used GW25")
        # Free Hit cannot follow itself across the chip-set
        # boundary: GW19 use stays visible for GW20.
        history = _history([], [{"name": "freehit", "event": 19}])
        chips = chips_from_history(history, next_gameweek=20)
        self.assertEqual(chips["free_hit"], "used GW19")
        chips = chips_from_history(history, next_gameweek=21)
        self.assertEqual(chips["free_hit"], "available")

    def test_live_fetch_failure_keeps_config_values(self):
        config = self._config()
        config["bank"] = 1.5
        config["free_transfers"] = 1
        config["chips"] = {"wildcard": "used GW6"}
        api = FakeApi(fail=True)
        with tempfile.TemporaryDirectory() as tmp:
            store = _store(tmp)
            info = resolve_team_info(store, config, api)
            self.assertEqual(info["source"], "snapshot")
            self.assertEqual(info["bank"], 1.5)
            self.assertEqual(info["free_transfers"], 1)
            self.assertEqual(info["chips"], {"wildcard": "used GW6"})
            store.close()

    def test_snapshot_keeps_config_values(self):
        config = self._config()
        config["entry_id"] = None
        config["bank"] = 2.0
        with tempfile.TemporaryDirectory() as tmp:
            store = _store(tmp)
            info = resolve_team_info(store, config, None)
            self.assertEqual(info["source"], "snapshot")
            self.assertEqual(info["bank"], 2.0)
            store.close()


class TestLoadConfig(unittest.TestCase):
    def test_defaults_filled_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "team.yaml")
            Path(path).write_text("squad: []\n", encoding="utf-8")
            config = load_config(path)
            self.assertIsNone(config["entry_id"])
            self.assertEqual(config["bank"], 0.0)
            self.assertEqual(config["free_transfers"], 0)
            self.assertEqual(config["squad"], [])


    def test_corrupt_history_counts_and_duplicate_chips(self):
        history = {
            "current": [{"event": 1,
                         "event_transfers": float("inf"),
                         "event_transfers_cost": 0}],
            "chips": [{"name": "wildcard", "event": 10},
                      {"name": "wildcard", "event": 5}],
        }
        self.assertEqual(free_transfers_from_history(history), 1)
        self.assertEqual(
            chips_from_history(history, 19)["wildcard"],
            "used GW10")
        # A corrupt next gameweek hid a spent second-half chip:
        # NaN comparisons are all False, so a Bench Boost used
        # in GW25 read as available again.
        bb = {"chips": [{"name": "bbench", "event": 25}]}
        self.assertEqual(
            chips_from_history(bb, float("nan"))["bench_boost"],
            "used GW25")
        self.assertEqual(
            chips_from_history(bb, 99)["bench_boost"], "used GW25")
        self.assertEqual(
            chips_from_history(None, 19)["bench_boost"], "available")
        self.assertEqual(free_transfers_from_history(None), 1)
        self.assertEqual(
            free_transfers_from_history(
                {"current": [None], "chips": [None]}), 1)


class TestCorruptConfigAndHistory(unittest.TestCase):
    def test_non_dict_config_loads_as_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "team.yaml")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("- just\n- a\n- list\n")
            config = load_config(path)
        self.assertEqual(config["squad"], [])
        self.assertIsNone(config["entry_id"])

    def test_fractional_gameweeks_and_bool_counts_are_corrupt(self):
        self.assertEqual(chips_from_history(
            {"chips": [{"name": "bbench", "event": 19.9}]}, 19
        )["bench_boost"], "available")
        self.assertEqual(free_transfers_from_history(
            {"current": [{"event": 5.9, "event_transfers": 0}]}), 1)
        self.assertEqual(free_transfers_from_history(
            {"current": [{"event": 1, "event_transfers": True,
                          "event_transfers_cost": 0}]}), 1)
        self.assertEqual(normalize_name(5), "")

    def test_duplicated_pick_row_fields_a_player_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _store(tmp)
            api = FakeApi(picks=[{"element": 166}, {"element": 166},
                                 "x", {"element": 999}])
            squad, source, notes = resolve_squad(
                store, {"entry_id": 1, "squad": []}, api)
            store.close()
        self.assertEqual(source, "live")
        self.assertEqual([s["web_name"] for s in squad], ["N.Jackson"])

    def test_nan_and_infinite_history_events_do_not_crash(self):
        # int(NaN)/int(inf) raised inside every history rebuild;
        # a corrupt chip event is no chip use, not a crash on
        # the Bench Boost decision path.
        for bad in (float("nan"), float("inf"), float("-inf")):
            chips = chips_from_history(
                {"chips": [{"name": "bbench", "event": bad}]}, 19)
            self.assertEqual(chips["bench_boost"], "available")
            self.assertEqual(
                free_transfers_from_history(
                    {"current": [{"event": bad}],
                     "chips": [{"name": "wildcard", "event": bad}]}),
                1)
        # Fractional transfer counts truncate no more: 2.9
        # transfers is corrupt, counted as no spend.
        history = {"current": [
            {"event": 1, "event_transfers": 2.9,
             "event_transfers_cost": 0},
            {"event": 2, "event_transfers": 0,
             "event_transfers_cost": 0}]}
        self.assertEqual(free_transfers_from_history(history), 2)

    def test_string_captain_flag_does_not_captain(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = _store(tmp)
            api = FakeApi(picks=[{"element": 166,
                                  "is_captain": "false",
                                  "is_vice_captain": "false"}])
            squad, source, notes = resolve_squad(
                store, {"entry_id": 1, "squad": []}, api)
            store.close()
        self.assertEqual(source, "live")
        self.assertFalse(squad[0]["is_captain"])
        self.assertFalse(squad[0]["is_vice_captain"])

    def test_api_ids_cannot_walk_out_of_their_path(self):
        from fpl import api
        for bad in ("../../bootstrap-static", 0, -1, True, "12.5", None):
            with self.assertRaises(ValueError, msg=repr(bad)):
                api.entry(bad)

class TestRound28Config(unittest.TestCase):
    def test_config_values_are_sanitised(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "team.yaml"
            path.write_text(
                "entry_id: -5\nbank: 'lots'\nfree_transfers: 99\n"
                "chips: [wildcard]\nsquad: {}\n")
            config = load_config(path)
            self.assertIsNone(config["entry_id"])
            self.assertEqual(config["bank"], 0.0)
            self.assertEqual(config["free_transfers"], 5)
            self.assertEqual(config["chips"], {})
            self.assertEqual(config["squad"], [])

    def test_accented_names_match_unaccented(self):
        self.assertEqual(normalize_name("Ødegaard"),
                         normalize_name("Odegaard"))
        self.assertEqual(normalize_name("Kanté"),
                         normalize_name("Kante"))
        self.assertEqual(normalize_name("Łukasz Fabiański"),
                         normalize_name("Lukasz Fabianski"))
        # The dashboard fold reads the Cyrillic komi de
        # as d; Python did not, so the same spelling
        # matched on the page and not in the snapshot.
        self.assertEqual(normalize_name("S\u0501alah"),
                         normalize_name("Sdalah"))
        # Folding only before NFKD keyed the Greek tonos
        # spelling apart from the bare one (ί decomposes
        # to ι), and a final sigma split from the medial.
        self.assertEqual(normalize_name("Νίκος"),
                         normalize_name("Νικος"))
        self.assertEqual(normalize_name("ΝΙΚΟΣ"),
                         normalize_name("Νικοσ"))


class TestRound30ChipSpellings(unittest.TestCase):
    def test_spent_bench_boost_under_any_spelling(self):
        for name in ("Bbench", "bbench ", " BBENCH"):
            chips = chips_from_history(
                {"chips": [{"name": name, "event": 18}]}, 19)
            self.assertEqual(chips["bench_boost"], "used GW18", name)

class TestChipSpellings(unittest.TestCase):
    def test_dashboard_spellings_are_spent_chips(self):
        chips = chips_from_history({"chips": [
            {"name": "bench_boost", "event": 6},
            {"name": "free hit", "event": 7},
            {"name": "triple captain", "event": 8}]}, 19)
        self.assertEqual(chips["bench_boost"], "used GW6")
        self.assertEqual(chips["free_hit"], "used GW7")
        self.assertEqual(chips["triple_captain"], "used GW8")

    def test_free_hit_spelling_keeps_the_bank(self):
        history = {
            "current": [
                {"event": event, "event_transfers": 0,
                 "event_transfers_cost": 0}
                for event in range(1, 10)],
            "chips": [{"name": "free_hit", "event": 9}]}
        history["current"][-1] = {
            "event": 9, "event_transfers": 15,
            "event_transfers_cost": 0}
        self.assertEqual(
            free_transfers_from_history(history, 10), 5)

    def test_config_chip_key_spelling_survives(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "team.yaml"
            path.write_text(
                "bank: 1.234\nchips:\n  bbench: used GW6\n")
            config = load_config(path)
        self.assertEqual(config["chips"],
                         {"bench_boost": "used GW6"})
        self.assertEqual(config["bank"], 1.2)



class TestFutureHistoryRows(unittest.TestCase):
    def test_future_chip_and_rows_do_not_block_or_bank(self):
        chips = chips_from_history(
            {"chips": [{"name": "bbench", "event": 35}]}, 30)
        self.assertEqual(chips["bench_boost"], "available")
        history = {"current": [
            {"event": 18, "event_transfers": 1,
             "event_transfers_cost": 0},
            {"event": 30, "event_transfers": 0,
             "event_transfers_cost": 0}]}
        self.assertEqual(
            free_transfers_from_history(history, 19), 1)


class TestNameSpellings(unittest.TestCase):
    def test_apostrophe_dash_and_lookalike_names_match(self):
        for a, b in (("O\u2018Neil", "O'Neil"),
                     ("Jean\u2014Pierre", "Jean-Pierre"),
                     ("Pedrinh\u043e", "Pedrinho")):
            self.assertEqual(normalize_name(a),
                             normalize_name(b), a)

class TestChipAndConfigSpellings(unittest.TestCase):
    def test_hyphenated_and_abbreviated_chips_are_spent(self):
        for name in ("bench-boost", "BB", "free-hit", "FH",
                     "triple-captain", "TC", "wild_card", "WC"):
            chips = chips_from_history(
                {"chips": [{"name": name, "event": 18}]}, 19)
            self.assertIn("used GW18", chips.values(), name)

    def test_quoted_config_numbers_are_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "team.yaml"
            path.write_text(
                "entry_id: '123'\nbank: '1.5'\n"
                "free_transfers: '3'\nsquad: []\n")
            config = load_config(path)
        self.assertEqual(config["entry_id"], 123)
        self.assertEqual(config["bank"], 1.5)
        self.assertEqual(config["free_transfers"], 3)

    def test_huge_entry_id_is_corrupt_not_a_crash(self):
        # A 5000-digit entry id crashed int() (quoted) and
        # the YAML loader (bare) on the conversion limit.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "team.yaml"
            for text in ("entry_id: '" + "9" * 5000 + "'\n",
                         "entry_id: " + "9" * 5000 + "\n"):
                path.write_text(text)
                self.assertIsNone(
                    load_config(path)["entry_id"])

    def test_fractional_free_transfers_are_corrupt(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "team.yaml"
            path.write_text("free_transfers: 2.9\nsquad: []\n")
            self.assertEqual(
                load_config(path)["free_transfers"], 0)

    def test_detailed_positions_count_in_squad(self):
        from fpl.team import squad_position_counts
        # "BOX-TO-BOX MIDFIELDER" was a dead key: hyphens
        # fold to spaces before the lookup, so the role
        # counted as no position at all.
        squad = [{"position": pos} for pos in
                 ("CB", "LB", "CDM", "CAM", "ST", "Goal Keeper",
                  "Box-to-Box Midfielder")]
        self.assertEqual(
            squad_position_counts(squad),
            {"GK": 1, "DEF": 2, "MID": 3, "FWD": 1})

    def test_entry_picks_rejects_gameweek_99(self):
        from fpl.api import entry_picks
        with self.assertRaises(ValueError):
            entry_picks(1, 99)

    def test_club_spellings_count_as_one_club(self):
        from fpl.team import squad_club_counts
        squad = [{"name": name, "team_short": team}
                 for name, team in (
                     ("A", "MCI"), ("B", "Man City"),
                     ("C", "Manchester City"), ("D", " ars"),
                     ("E", "Arsenal"))]
        self.assertEqual(squad_club_counts(squad),
                         {"MCI": 3, "ARS": 2})

    def test_sided_positions_count_in_squad(self):
        from fpl.team import squad_position_counts
        squad = [{"position": pos} for pos in
                 ("LCB", "Left-Back", "Holding Midfielder",
                  "Inside Forward", "Keeper", "FW")]
        self.assertEqual(
            squad_position_counts(squad),
            {"GK": 1, "DEF": 2, "MID": 1, "FWD": 2})

    def test_status_words_read_as_their_flag(self):
        from fpl.scout import availability_for
        from fpl.team import status_text
        self.assertEqual(availability_for("injured", None),
                         (0.0, True))
        self.assertEqual(availability_for("suspended", None),
                         (0.0, True))
        self.assertEqual(availability_for("available", None),
                         (1.0, False))
        self.assertEqual(status_text({"status": "injured"}),
                         "injured")


    def test_fc_suffix_and_utd_spellings_are_one_club(self):
        # "Arsenal FC" split from ARS and "Manchester Utd"
        # from MUN, so a fourth player passed the cap.
        from fpl.team import club_key, squad_club_counts
        self.assertEqual(club_key("Arsenal FC"), "ARS")
        self.assertEqual(club_key("Sunderland AFC"), "SUN")
        self.assertEqual(club_key("Manchester Utd"), "MUN")
        self.assertEqual(club_key("West Ham Utd"), "WHU")
        squad = [{"web_name": name, "team_short": team}
                 for name, team in (
                     ("A", "ARS"), ("B", "Arsenal"),
                     ("C", "Arsenal FC"), ("D", "ARS"))]
        self.assertEqual(squad_club_counts(squad), {"ARS": 4})


    def test_ruled_out_and_loan_statuses_veto(self):
        # Ruled out/on loan/not registered read as unknown
        # doubts and were captained and transferred in.
        from fpl.scout import availability_for
        for status in ("ruled out", "sidelined", "on loan",
                       "left club", "not registered",
                       "injured.", "(i)", "out - injured"):
            self.assertEqual(
                availability_for(status, None), (0.0, True), status)
        self.assertEqual(
            availability_for("late fitness test", None),
            (0.75, False))
        self.assertEqual(
            availability_for("available for selection", None),
            (1.0, False))


    def test_hyphen_and_role_positions_count_in_squad(self):
        from fpl.team import squad_position_counts
        squad = [{"position": pos} for pos in
                 ("Goalie", "Centre-Half", "Left Wing Back",
                  "Defensive-Midfielder", "Left Midfield",
                  "Inside-Forward", "Target Man", "Centre  Back")]
        self.assertEqual(
            squad_position_counts(squad),
            {"GK": 1, "DEF": 3, "MID": 2, "FWD": 2})


class TestNameSpellingIdentity(unittest.TestCase):
    def test_junior_comma_and_camel_spellings_match(self):
        # "Vinicius Jr", surname-first "Yamal, Lamine" and
        # camel-eaten "deJong" never matched the API spelling.
        self.assertEqual(normalize_name("Vinicius Jr"),
                         normalize_name("Vinícius Júnior"))
        self.assertEqual(normalize_name("Yamal, Lamine"),
                         normalize_name("Lamine Yamal"))
        self.assertEqual(normalize_name("deJong"),
                         normalize_name("De Jong"))


class TestBankSpellings(unittest.TestCase):
    def test_pound_and_million_spellings_are_the_bank(self):
        from fpl.config import _clean_bank

        for value in ("£1.5m", "1.5m", "£1.5", " 1.5 ", 1.5):
            self.assertEqual(_clean_bank(value), 1.5, value)
        self.assertEqual(_clean_bank("£-1.5m"), 0.0)
        self.assertEqual(_clean_bank("lots"), 0.0)
        # float() read "1_5" as a £15m bank that does not exist.
        self.assertEqual(_clean_bank("1_5"), 0.0)
        self.assertEqual(_clean_bank("£1_5m"), 0.0)


class TestBankAndChipSpellings(unittest.TestCase):
    def test_gbp_million_and_pounds_bank_spellings(self):
        from fpl.config import _chip_name, _clean_bank

        for value in ("£1.5 million", "1.5 million", "GBP 1.5",
                      "1.5 GBP", "£1,500,000"):
            self.assertEqual(_clean_bank(value), 1.5, value)
        self.assertEqual(_clean_bank(1500000), 0.0)
        # A decimal comma invented a £15m bank; the k and
        # million-pounds forms read as no bank.
        for value in ("1,5", "£1,5m", "£1500k", "1500k",
                      "1.5 million pounds", "£1.5m."):
            self.assertEqual(_clean_bank(value), 1.5, value)
        for value, expected in (("Wildcard 1", "wildcard"),
                                ("wildcard2", "wildcard"),
                                ("bbench (2)", "bench_boost"),
                                ("Free Hit 1", "free_hit"),
                                ("3xc2", "triple_captain"),
                                ("Wildcard chip", "wildcard"),
                                ("first wildcard", "wildcard"),
                                ("wildcard_1", "wildcard"),
                                ("wildcard #1", "wildcard"),
                                ("free hit!", "free_hit"),
                                ("3x captain", "triple_captain")):
            self.assertEqual(_chip_name(value), expected, value)
        for value in ("bank: £1.5m", "£1.5m in the bank",
                      "1.5m bank", "in the bank: £1.5m",
                      "bank balance: £1.5m", "balance: £1.5m",
                      "remaining bank: 1.5",
                      "bank remaining 1.5", "£1.5m remaining",
                      "money in bank 1.5", "ITB: 1.5",
                      "1.5 ITB", "£1.5m in bank",
                      "banked 1.5", "budget remaining 1.5",
                      "money left: 1.5", "left in bank 1.5",
                      "spare cash 1.5", "cash: 1.5",
                      "funds: 1.5"):
            self.assertEqual(_clean_bank(value), 1.5, value)
        for value, expected in (("used wildcard", "wildcard"),
                                ("wildcard played", "wildcard"),
                                ("played bench boost",
                                 "bench_boost"),
                                ("wildcard active", "wildcard"),
                                ("on wildcard", "wildcard"),
                                ("wildcard week", "wildcard"),
                                ("free hit active", "free_hit"),
                                ("on bench boost",
                                 "bench_boost")):
            self.assertEqual(_chip_name(value), expected, value)
        self.assertIsNone(_chip_name("wildcard not used"))
        self.assertIsNone(_chip_name("no wildcard"))


class TestRound59SnapshotClubAndHistory(unittest.TestCase):
    def test_snapshot_club_spellings_match_live_club(self):
        # " ars ", "Arsenal" and "Man City" read as unmatched
        # beside the exact short codes, so the snapshot player
        # lost his live price, fixture and captain score.
        with tempfile.TemporaryDirectory() as tmp:
            store = _store(tmp)
            for club in ("ARS", " ars ", "Arsenal", "Arsenal FC"):
                player = match_snapshot_player(store, "N.Jackson", club)
                self.assertIsNotNone(player, club)
            store.close()

    def test_huge_transfer_count_does_not_crash_history(self):
        history = {"current": [
            {"event": 1},
            {"event": 2, "event_transfers": 10 ** 400,
             "event_transfers_cost": 0}]}
        self.assertEqual(
            free_transfers_from_history(history, 3), 2)



class TestRound65SnapshotAndTeamView(unittest.TestCase):
    def test_invisible_and_saint_spellings_match(self):
        self.assertEqual(
            normalize_name("Pedrin\u200bho"),
            normalize_name("Pedrinho"))
        self.assertEqual(
            normalize_name("StJohn"),
            normalize_name("Saint John"))

    def test_blank_snapshot_name_matches_nobody(self):
        class Store:
            def teams(self):
                return [{"id": 1, "short_name": "ARS",
                         "name": "Arsenal"}]

            def players_by_name(self, name):
                return []

            def players(self):
                return [{"id": 9, "web_name": "", "team": 1},
                        {"id": 10, "web_name": "Salah",
                         "team": "01"}]

        self.assertIsNone(
            match_snapshot_player(Store(), "", "ARS"))
        self.assertIsNone(
            match_snapshot_player(Store(), [], "ARS"))
        # Club id "01" is club 1.
        self.assertEqual(
            match_snapshot_player(Store(), "Salah", "ARS")["id"],
            10)

    def test_corrupt_team_view_values_and_duplicate_variants(self):
        from fpl.team import (
            build_team_view, squad_position_counts, status_text)

        self.assertEqual(status_text("injured"), "no live data")
        self.assertEqual(
            squad_position_counts(
                [{"player": None, "position": []}]),
            {"GK": 0, "DEF": 0, "MID": 0, "FWD": 0})

        class Store:
            def team_by_id(self, team_id):
                return {"short_name": "ARS"}

            def upcoming_fixtures(self, *args, **kwargs):
                return []

        squad = [
            {"player": {"web_name": "Salah", "team": 1,
                        "element_type": 3, "now_cost": 100,
                        "status": "a"}},
            {"player": {"web_name": " salah ", "team": "01",
                        "element_type": "MID", "now_cost": 100,
                        "status": "a"}},
            {"player": {"web_name": "Pricey", "team": 2,
                        "element_type": 4, "now_cost": 10000,
                        "status": "a"}},
        ]
        view = build_team_view(Store(), squad, 999, 19)
        self.assertEqual(view["count"], 2)
        self.assertEqual(view["squad_value"], 10.0)
        self.assertEqual(view["bank"], 0.0)


class TestRound66IdentityAndBounds(unittest.TestCase):
    def test_camel_club_spellings_are_one_club(self):
        # "ManCity" counted apart from "Man City", so a
        # fourth City player passed the cap.
        from fpl.team import club_key

        self.assertEqual(club_key("ManCity"), club_key("Man City"))
        self.assertEqual(club_key("ManchesterCity"), "MCI")
        self.assertEqual(club_key("AstonVilla"), "AVL")

    def test_huge_gameweek_and_bank_read_unknown_not_a_crash(self):
        # math.isfinite(10**400) raised OverflowError in the
        # history rebuild and the config cleaners.
        from fpl.config import (
            _clean_bank, _clean_free_transfers,
            chips_from_history, free_transfers_from_history)

        self.assertEqual(_clean_bank(10 ** 400), 0.0)
        self.assertEqual(_clean_free_transfers(10 ** 400), 5)
        self.assertEqual(_clean_free_transfers(99), 5)
        chips = chips_from_history({}, 10 ** 400)
        self.assertEqual(chips["bench_boost"], "available")
        # A lone first row is the setup week (round 73):
        # one free transfer after it, not two.
        self.assertEqual(free_transfers_from_history(
            {"current": [{"event": 2, "event_transfers": 0}]},
            10 ** 400), 1)

    def test_reason_numbers_are_the_scored_numbers(self):
        # Form 100, ease 99 and a 999% chance printed as
        # fact while every score clamped them.
        from fpl.captain import captain_reason
        from fpl.scout import reason
        from fpl.transfers import sell_reason

        text = reason({"player": {"web_name": "X"}, "form": 100,
                       "ease": 99, "xgi90": 9, "value": 99,
                       "cost": 99, "ownership": 999,
                       "status": "i", "chance_of_playing": 999})
        self.assertIn("form 15.0", text)
        self.assertIn("fixtures ease 5.0", text)
        self.assertIn("100% chance", text)
        self.assertNotIn("999", text)
        self.assertIn("form 15.0", captain_reason(
            {"player": {"web_name": "X"}, "form": 100,
             "xgi90": 9, "status": "a"},
            {"opponent": "ARS", "home": True, "difficulty": 3}))
        self.assertIn("fixtures ease 5.0", sell_reason(
            {"player": {"web_name": "X"}, "status": "a",
             "form": 100, "ease": 99}))


class TestRound67ClubAndHugeInputs(unittest.TestCase):
    def test_invisible_and_apostrophe_club_spellings(self):
        from fpl.team import club_key

        self.assertEqual(club_key("Man\u200bCity"), "MCI")
        self.assertEqual(club_key("Arsenal\u200d"), "ARS")
        self.assertEqual(club_key("Nott'm Forest"), "NFO")
        self.assertEqual(club_key("The Arsenal"), "ARS")
        self.assertEqual(club_key("Sheff United"), "SHU")
        self.assertEqual(club_key("Brighton and Hove"), "BHA")
        self.assertEqual(club_key("Wolves Wanderers"), "WOL")

    def test_huge_reason_numbers_read_unknown_not_a_crash(self):
        from fpl.captain import captain_reason
        from fpl.scout import reason, scout_score

        huge = 10 ** 400
        self.assertIn("X", reason(
            {"player": {"web_name": "X"}, "status": "d",
             "chance_of_playing": huge}))
        self.assertIn("difficulty 3", captain_reason(
            {"player": {"web_name": "X"}},
            {"opponent": "Y", "difficulty": huge,
             "count": huge, "difficulties": [huge]}))
        self.assertEqual(scout_score(None), 0.0)

    def test_exotic_selling_price_is_no_money(self):
        # float() read "1_0" as a £10.0m selling price and
        # "9_5" tenths as £9.5m; plain decimals still parse.
        from fpl.config import _clean_selling_price

        self.assertIsNone(_clean_selling_price("1_0"))
        self.assertIsNone(_clean_selling_price("٩.٥"))
        self.assertIsNone(
            _clean_selling_price("9_5", tenths=True))
        self.assertEqual(_clean_selling_price("10"), 10.0)
        self.assertEqual(
            _clean_selling_price("95", tenths=True), 9.5)

    def test_non_list_chips_field_is_no_chip_rows(self):
        # A corrupt chips field crashed both history
        # rebuilds, and the caller discarded the whole
        # live history for the configured values; the
        # dashboard mirror already reads it as no rows.
        history = {
            "current": [{"event": 1},
                        {"event": 2, "event_transfers": 0}],
            "chips": 123,
        }
        self.assertEqual(
            set(chips_from_history(history, 3).values()),
            {"available"})
        self.assertEqual(
            free_transfers_from_history(history, 3), 2)
        self.assertEqual(
            chips_from_history(
                {"chips": [{"name": "bbench", "event": 2}]},
                3)["bench_boost"],
            "used GW2")


    def test_typographic_club_spellings_count_to_cap(self):
        # Accents, fullwidth letters, typographic
        # separators, emoji, a variation selector and a
        # dotted spelling split from ARS/MCI, so a
        # fourth player from one club passed the cap.
        from fpl.team import club_key

        for name, expected in (
                ("Ársenal", "ARS"),
                ("Ａｒｓｅｎａｌ", "ARS"),
                ("Arsenal\ufe0f", "ARS"),
                ("Arse\u034fnal", "ARS"),
                ("Arsenal \U0001f534", "ARS"),
                ("\U0001f534 Arsenal", "ARS"),
                ("Arsenal\u2013FC", "ARS"),
                ("Man\u2013City", "MCI"),
                ("Man\u2022City", "MCI"),
                ("Man.City", "MCI"),
                ("A.F.C. Bournemouth", "BOU")):
            self.assertEqual(club_key(name), expected, name)

    def test_trademark_and_flag_club_spellings(self):
        # "Arsenal™" folded to "ARSENAL TM", the
        # registered/copyright signs stuck to the name,
        # and an England subdivision flag's tag letters
        # counted as a word beside it, so a fourth
        # player from one club passed the cap.
        from fpl.team import club_key

        england = ("\U0001f3f4\U000e0067\U000e0062"
                   "\U000e0065\U000e006e\U000e0067"
                   "\U000e007f")
        for name, expected in (
                ("Arsenal\u2122", "ARS"),
                ("Arsenal\u00ae", "ARS"),
                ("Arsenal\u00a9", "ARS"),
                ("Arsenal" + england, "ARS"),
                ("Man City" + england, "MCI")):
            self.assertEqual(club_key(name), expected, name)


if __name__ == "__main__":
    unittest.main()
