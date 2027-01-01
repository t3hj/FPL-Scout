"""Tests for transfer rule enforcement and sell ranking."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fpl.transfers import (
    replacements,
    sell_reason,
    transfer_plan,
    sell_score,
    validate_squad,
    validate_transfer,
)


def _player(player_id, team, element_type, cost, status="a"):
    return {
        "id": player_id,
        "web_name": "P%d" % player_id,
        "team": team,
        "element_type": element_type,
        "now_cost": int(cost * 10),
        "status": status,
        "total_points": 50,
        "form": 5.0,
    }


def _entry(player, short):
    return {
        "web_name": player["web_name"],
        "team_short": short,
        "position": {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}[player["element_type"]],
        "player": player,
    }


def _legal_squad():
    """2 GK, 5 DEF, 5 MID, 3 FWD; max 3 per club (teams 1-4)."""
    squad = []
    player_id = 1
    # team 1: 3 players, team 2: 3, team 3: 3, team 4: 3, team 5: 3
    plan = [
        (1, 1), (1, 1),  # GK x2 (team 1)
        (2, 1), (2, 2), (2, 2), (2, 3), (2, 3),  # DEF x5
        (3, 3), (3, 4), (3, 4), (3, 4), (3, 5),  # MID x5
        (4, 5), (4, 5), (4, 2),  # FWD x3
    ]
    for element_type, team in plan:
        squad.append(
            _entry(_player(player_id, team, element_type, 5.0), "T%d" % team)
        )
        player_id += 1
    return squad


class TestValidateTransfer(unittest.TestCase):
    def setUp(self):
        self.squad = _legal_squad()

    def test_legal_swap(self):
        outgoing = self.squad[7]["player"]  # a MID from team 3
        incoming = _player(99, 6, 3, 5.0)  # MID, new team, £5.0m
        ok, reasons = validate_transfer(self.squad, outgoing, incoming, 3.3)
        self.assertTrue(ok, reasons)
        self.assertEqual(reasons, [])

    def test_over_budget(self):
        outgoing = self.squad[7]["player"]  # MID £5.0m
        incoming = _player(99, 6, 3, 9.0)  # £9.0m > 5.0 + 3.3
        ok, reasons = validate_transfer(self.squad, outgoing, incoming, 3.3)
        self.assertFalse(ok)
        self.assertTrue(any("£9.0m" in r for r in reasons))

    def test_at_budget_limit_is_ok(self):
        outgoing = self.squad[7]["player"]  # MID £5.0m
        incoming = _player(99, 6, 3, 8.3)  # exactly 5.0 + 3.3
        ok, reasons = validate_transfer(self.squad, outgoing, incoming, 3.3)
        self.assertTrue(ok, reasons)

    def test_wrong_position(self):
        outgoing = self.squad[7]["player"]  # MID
        incoming = _player(99, 6, 4, 5.0)  # FWD
        ok, reasons = validate_transfer(self.squad, outgoing, incoming, 3.3)
        self.assertFalse(ok)
        self.assertIn("different positions", reasons)

    def test_already_owned(self):
        outgoing = self.squad[7]["player"]
        incoming = self.squad[0]["player"]  # a GK already in the squad
        ok, reasons = validate_transfer(self.squad, outgoing, incoming, 3.3)
        self.assertFalse(ok)
        self.assertIn("already in the squad", reasons)

    def test_four_from_one_club(self):
        # Team 3 already has 3 players; incoming is from team 3,
        # outgoing is from team 4.
        outgoing = self.squad[8]["player"]  # MID from team 4
        incoming = _player(99, 3, 3, 5.0)
        ok, reasons = validate_transfer(self.squad, outgoing, incoming, 3.3)
        self.assertFalse(ok)
        self.assertTrue(any("4 players" in r for r in reasons))

    def test_club_cap_uses_live_club_not_snapshot_short(self):
        # Snapshot shorts missing/stale (a player changed clubs
        # since the snapshot) undercounted his club: a fourth
        # team-3 player passed as legal.
        for entry in self.squad:
            if entry["player"]["team"] == 3:
                entry["team_short"] = None
        outgoing = self.squad[8]["player"]  # MID from team 4
        incoming = _player(99, 3, 3, 5.0)
        ok, reasons = validate_transfer(self.squad, outgoing, incoming, 3.3)
        self.assertFalse(ok)
        self.assertTrue(any("4 players" in r for r in reasons))

    def test_same_club_swap_is_ok(self):
        # Outgoing is from team 3 (which has 3); incoming also team 3:
        # the count stays at 3.
        outgoing = self.squad[5]["player"]  # DEF from team 3
        incoming = _player(99, 3, 2, 5.0)
        ok, reasons = validate_transfer(self.squad, outgoing, incoming, 3.3)
        self.assertTrue(ok, reasons)

    def test_same_club_swap_cannot_keep_four_from_one_club(self):
        # The cap binds the resulting squad: a squad already
        # holding four from one club swapping within it stays
        # at four, and was presented as legal.
        squad = [
            _entry(_player(i, 1, 3, 5.0), "T1") for i in range(1, 5)
        ]
        ok, reasons = validate_transfer(
            squad, squad[0]["player"], _player(99, 1, 3, 5.0), 0.0)
        self.assertFalse(ok)
        self.assertTrue(any("4 players" in r for r in reasons))
        # A duplicated squad row is one footballer, not two
        # towards his club's cap.
        squad = squad[:2] + [squad[1]] + [
            _entry(_player(9, 2, 3, 5.0), "T2")]
        ok, reasons = validate_transfer(
            squad, squad[-1]["player"], _player(99, 1, 3, 5.0), 0.0)
        self.assertTrue(ok, reasons)

    def test_outgoing_must_be_owned(self):
        # A fourth team-1 player cannot be bought by "selling"
        # a team-1 player who is not in the squad.
        outgoing = _player(98, 1, 2, 5.0)
        incoming = _player(99, 1, 2, 5.0)
        ok, reasons = validate_transfer(self.squad, outgoing, incoming, 3.3)
        self.assertFalse(ok)
        self.assertIn("outgoing player is not in the squad", reasons)

    def test_club_and_id_type_variants_do_not_dodge_rules(self):
        squad = [
            _entry(_player(i, team, 3, 5.0), "T1")
            for i, team in enumerate((" 1 ", 1, 1.0), start=1)
        ] + [_entry(_player(9, 2, 3, 5.0), "T2")]
        # A fourth team-1 player, however the club is spelled.
        ok, reasons = validate_transfer(
            squad, squad[-1]["player"], _player(99, "1", 3, 5.0), 0.0)
        self.assertFalse(ok)
        self.assertTrue(any("4 players" in r for r in reasons))
        # Id "9" is the owned outgoing player; id "1" is owned.
        outgoing = dict(squad[-1]["player"], id="9")
        ok, reasons = validate_transfer(
            squad, outgoing, dict(_player(1, 3, 3, 5.0), id="1"), 0.0)
        self.assertFalse(ok)
        self.assertIn("already in the squad", reasons)
        self.assertNotIn("outgoing player is not in the squad", reasons)

    def test_nan_bank_makes_nothing_affordable(self):
        outgoing = self.squad[7]["player"]
        incoming = _player(99, 6, 3, 99.0)
        ok, reasons = validate_transfer(
            self.squad, outgoing, incoming, float("nan"))
        self.assertFalse(ok)
        self.assertIn("bank or price data is missing", reasons)

    def test_injured_incoming(self):
        outgoing = self.squad[7]["player"]
        incoming = _player(99, 6, 3, 5.0, status="i")
        ok, reasons = validate_transfer(self.squad, outgoing, incoming, 3.3)
        self.assertFalse(ok)
        self.assertTrue(any("injured" in r for r in reasons))


class TestValidateSquad(unittest.TestCase):
    def test_legal_squad(self):
        self.assertEqual(validate_squad(_legal_squad()), [])

    def test_four_from_one_club(self):
        squad = _legal_squad()
        # Move a team-5 MID to team 1 (which already has 3).
        squad[10]["player"]["team"] = 1
        problems = validate_squad(squad)
        self.assertTrue(any("max 3" in p for p in problems))

    def test_wrong_position_counts(self):
        squad = _legal_squad()
        squad[0]["player"]["element_type"] = 2  # a GK becomes a DEF
        problems = validate_squad(squad)
        self.assertTrue(any("position 1" in p for p in problems))
        self.assertTrue(any("position 2" in p for p in problems))

    def test_duplicated_player(self):
        squad = _legal_squad()
        squad[3] = dict(squad[2])
        problems = validate_squad(squad)
        self.assertIn("squad has a player twice", problems)

    def test_fourteen_players(self):
        squad = _legal_squad()[:14]
        problems = validate_squad(squad)
        self.assertTrue(any("14 players" in p for p in problems))

    def test_corrupt_or_missing_price_is_a_problem(self):
        # A £999.9m or priceless player validated as legal
        # beside the unknown position/id/club checks.
        for bad in (9999, None, True, 55.5, 10 ** 400):
            squad = _legal_squad()
            squad[0]["player"]["now_cost"] = bad
            self.assertIn("a player has no usable price",
                          validate_squad(squad), bad)


class TestSellScore(unittest.TestCase):
    def test_injured_outranks_cold(self):
        injured = {"status": "i", "form": 5.0, "ease": 3.0, "news": ""}
        cold = {"status": "a", "form": 0.5, "ease": 1.0, "news": ""}
        self.assertGreater(sell_score(injured), sell_score(cold))

    def test_hard_fixtures_raise_score(self):
        easy = {"status": "a", "form": 5.0, "ease": 5.0, "news": ""}
        hard = {"status": "a", "form": 5.0, "ease": 1.0, "news": ""}
        self.assertGreater(sell_score(hard), sell_score(easy))

    def test_suspended_outranks_doubtful_as_a_sell(self):
        # Definitely cannot play beats might not play, whatever
        # the flag letter.
        suspended = {"status": "s", "form": 5.0, "ease": 3.0,
                     "news": "", "availability": 0.0, "vetoed": True}
        doubtful = {"status": "d", "form": 5.0, "ease": 3.0,
                    "news": "", "availability": 0.75, "vetoed": False}
        self.assertGreater(sell_score(suspended), sell_score(doubtful))


    def test_negative_prices_and_unknown_position_blocked(self):
        squad = [{"player": {"id": 1, "element_type": 3,
                             "team": 1, "now_cost": 50,
                             "status": "a"}}]
        ok, reasons = validate_transfer(
            squad,
            {"id": 1, "element_type": 99, "team": None,
             "now_cost": -50, "status": "a"},
            {"id": 2, "element_type": 99, "team": None,
             "now_cost": -100, "status": "a"},
            -10.0)
        self.assertFalse(ok)
        self.assertIn("unknown position", reasons)


    def test_sell_score_clamps_availability_before_use(self):
        # Availability 2 scored -8 and -1 scored 16; a string
        # crashed. Clamped first, both read as fit/doubtful.
        fit = {"vetoed": False, "form": 5.0, "ease": 3.0}
        self.assertEqual(
            sell_score(dict(fit, availability=2.0)), 0.0)
        self.assertEqual(
            sell_score(dict(fit, availability=-1.0)), 8.0)
        self.assertEqual(
            sell_score(dict(fit, availability="x")), 8.0)

    def test_unknown_clubs_are_not_one_big_club(self):
        squad = [{"player": {
            "id": i,
            "element_type": (1 if i < 2 else 2 if i < 7
                             else 3 if i < 12 else 4),
            "now_cost": 50,
            "team": None}} for i in range(15)]
        problems = validate_squad(squad)
        self.assertEqual(problems, ["a player has an unknown club"])

    def test_replacements_survive_corrupt_pool_rows(self):
        class Stub:
            def players(self):
                return [
                    {"id": 2, "element_type": 3, "now_cost": "x",
                     "minutes": 900, "status": "a", "team": 2},
                    {"id": 3, "element_type": 3, "now_cost": -50,
                     "minutes": 900, "status": "a", "team": 3},
                ]

        squad = [{"player": {"id": 1, "element_type": 3,
                             "now_cost": 50, "team": 1}}]
        outgoing = {"id": 1, "element_type": 3, "now_cost": 50,
                    "team": 1}
        self.assertEqual(
            replacements(Stub(), squad, outgoing, 1.0, 19), [])
        self.assertEqual(
            replacements(Stub(), squad, outgoing, "x", 19), [])


    def test_missing_id_and_corrupt_price_are_not_legal(self):
        # An id-less incoming player passed as legal; True
        # priced at £0.1m and 55.5 at £5.55m.
        squad = [{"player": {"id": i, "element_type": 3,
                             "team": i, "now_cost": 50}}
                 for i in range(1, 16)]
        out = {"id": 1, "element_type": 3, "team": 1, "now_cost": 50}
        for incoming in (
                {"id": None, "element_type": 3, "team": 99,
                 "now_cost": 50},
                {"id": 99, "element_type": 3, "team": 99,
                 "now_cost": True},
                {"id": 99, "element_type": 3, "team": "",
                 "now_cost": 50},
                {"id": 99, "element_type": 3, "team": 99,
                 "now_cost": 55.5}):
            ok, _reasons = validate_transfer(squad, out, incoming, 0)
            self.assertFalse(ok, incoming)

    def test_sell_score_clamps_corrupt_form_and_ease(self):
        # Form -100 scored +105 and buried availability; a
        # vetoed flag of "false" (text) scored as a veto.
        self.assertEqual(sell_score(
            {"availability": 1, "vetoed": "false",
             "form": -100, "ease": -100}), 8.0)
        self.assertIn("form 0.0", sell_reason(
            {"player": {"web_name": "A"}, "status": "a",
             "news": "", "form": "x", "ease": None}))


class TestRound20TransferPlan(unittest.TestCase):
    def test_same_signing_heads_the_plan_once(self):
        def player(pid, team, form):
            return {"id": pid, "web_name": "P%d" % pid, "team": team,
                    "element_type": 3, "now_cost": 50, "status": "a",
                    "form": form, "points_per_game": form,
                    "expected_goal_involvements": form,
                    "ict_index": 100.0, "minutes": 900,
                    "yellow_cards": 0, "red_cards": 0}

        squad = [{"player": player(i, i, 1.0)} for i in (1, 2, 3)]
        pool = [player(i, i, 1.0) for i in (1, 2, 3)] + [
            player(9, 9, 9.0), player(10, 10, 5.0)]

        class Stub:
            def players(self):
                return list(pool)

            def upcoming_fixtures(self, team_id, from_event,
                                  limit=5, max_event=None):
                return [{"id": 100 + team_id, "event": from_event,
                         "team_h": team_id, "team_a": 99,
                         "team_h_difficulty": 3,
                         "team_a_difficulty": 3,
                         "kickoff_time": "2027-01-01T15:00:00Z"}]

        plan = transfer_plan(Stub(), squad, 0.0, 19, sells=3)
        incoming = [item["options"][0]["player"]["id"]
                    for item in plan if item["options"]]
        self.assertEqual(len(incoming), len(set(incoming)))
        self.assertEqual(incoming[0], 9)
        # The second sell keeps his next-best move (10) rather
        # than vanishing because 9 already heads the plan.
        self.assertEqual(incoming, [9, 10])

    def test_shortlist_truncation_does_not_hide_later_sells(self):
        # One replacement shown per sell, three sells, three
        # targets: truncating each shortlist to one before
        # dedupe left only the first sell in the plan.
        def player(pid, team, form):
            return {"id": pid, "web_name": "P%d" % pid, "team": team,
                    "element_type": 3, "now_cost": 50, "status": "a",
                    "form": form, "points_per_game": form,
                    "expected_goal_involvements": form,
                    "ict_index": 100.0, "minutes": 900,
                    "yellow_cards": 0, "red_cards": 0}

        squad = [{"player": player(i, i, 1.0)} for i in (1, 2, 3)]
        pool = [player(i, i, 1.0) for i in (1, 2, 3)] + [
            player(9, 9, 9.0), player(10, 10, 5.0),
            player(11, 11, 4.0)]

        class Stub:
            def players(self):
                return list(pool)

            def upcoming_fixtures(self, team_id, from_event,
                                  limit=5, max_event=None):
                return [{"id": 100 + team_id, "event": from_event,
                         "team_h": team_id, "team_a": 99,
                         "team_h_difficulty": 3,
                         "team_a_difficulty": 3,
                         "kickoff_time": "2027-01-01T15:00:00Z"}]

        plan = transfer_plan(Stub(), squad, 0.0, 19, sells=3,
                             replacements_per_sell=1)
        incoming = [item["options"][0]["player"]["id"]
                    for item in plan if item["options"]]
        self.assertEqual(incoming, [9, 10, 11])
        self.assertTrue(all(len(item["options"]) == 1
                            for item in plan))


class TestRound29PricePlausibility(unittest.TestCase):
    def test_corrupt_price_and_bank_are_not_a_bargain(self):
        # A £0.1m signing and a £999m bank passed every
        # affordability check.
        outgoing = _player(1, 1, 3, 5.0)
        squad = [_entry(outgoing, "AAA")]
        for cost, bank in ((0.1, 999.0), (0.0, 0.0), (99.9, 999.0)):
            incoming = _player(99, 6, 3, cost)
            ok, _reasons = validate_transfer(
                squad, outgoing, incoming, bank)
            self.assertFalse(ok, (cost, bank))
        ok, _reasons = validate_transfer(
            squad, outgoing, _player(99, 6, 3, 6.0), 5.0)
        self.assertTrue(ok)


class TestDuplicateReplacementCopies(unittest.TestCase):
    def test_valid_copy_survives_a_bad_first_copy(self):
        star = {"id": 99, "web_name": "Star", "element_type": 3,
                "team": 9, "now_cost": 80, "status": "a",
                "form": "5", "points_per_game": "5",
                "expected_goal_involvements": "5",
                "ict_index": "100"}

        class Stub:
            def players(self):
                return [dict(star, minutes=10),
                        dict(star, minutes=900)]

            def upcoming_fixtures(self, team_id, from_event,
                                  limit=10, max_event=None):
                return []

        squad = _legal_squad()
        outgoing = squad[7]["player"]  # a MID
        out = replacements(Stub(), squad, outgoing, 5.0, 19)
        self.assertEqual(
            [m["player"]["web_name"] for m in out], ["Star"])

class TestSellReasonStatusCase(unittest.TestCase):
    def test_uppercase_available_is_available(self):
        reason = sell_reason({
            "player": {"web_name": "Salah"}, "status": " A ",
            "form": 5.0})
        self.assertNotIn("not available", reason)


class TestSellingPrice(unittest.TestCase):
    def test_sale_raises_selling_price_not_current_price(self):
        # Bought at 5.0, now 6.0, sells for 5.5: with an
        # empty bank a 6.0 replacement is unaffordable, and
        # pricing the sale at current cost suggested him.
        squad = _legal_squad()
        outgoing = squad[7]["player"]  # a MID
        outgoing["now_cost"] = 60
        squad[7]["selling_price"] = 5.5
        ok, reasons = validate_transfer(
            squad, outgoing, _player(99, 6, 3, 6.0), 0.0)
        self.assertFalse(ok)
        self.assertIn("only £5.5m available", reasons[0])
        ok, _ = validate_transfer(
            squad, outgoing, _player(99, 6, 3, 5.5), 0.0)
        self.assertTrue(ok)
        # A corrupt selling price is unknown: current cost
        # is the fallback, as for a snapshot squad.
        squad[7]["selling_price"] = "lots"
        ok, _ = validate_transfer(
            squad, outgoing, _player(99, 6, 3, 6.0), 0.0)
        self.assertTrue(ok)

    def test_selling_price_above_current_price_is_corrupt(self):
        # A sale raises at most the current price: a
        # £15.0m selling price on a £5.0m player funded a
        # £14.0m replacement from an empty bank.
        squad = _legal_squad()
        outgoing = squad[7]["player"]
        outgoing["now_cost"] = 50
        squad[7]["selling_price"] = 15.0
        ok, reasons = validate_transfer(
            squad, outgoing, _player(99, 6, 3, 14.0), 0.0)
        self.assertFalse(ok)
        self.assertIn("only £5.0m available", reasons[0])
        # At the current price it is a real selling price.
        squad[7]["selling_price"] = 5.0
        ok, _ = validate_transfer(
            squad, outgoing, _player(99, 6, 3, 5.0), 0.0)
        self.assertTrue(ok)

    def test_huge_corrupt_prices_do_not_crash(self):
        # isfinite/float on a huge corrupt current price
        # crashed the selling-price reads, and the same
        # shape crashed the team view's number/identity
        # reads.
        from fpl.config import _clean_selling_price
        from fpl.team import _clean_number, _missing_key
        from fpl.transfers import selling_price

        squad = _legal_squad()
        outgoing = dict(squad[7]["player"], now_cost=10 ** 400)
        squad[7]["selling_price"] = 5.0
        self.assertEqual(selling_price(squad, outgoing), 5.0)
        self.assertEqual(
            _clean_selling_price(5.0, now_cost=10 ** 400), 5.0)
        self.assertIsNone(_clean_number(10 ** 400))
        self.assertEqual(
            _missing_key("Salah", "ARS", 10 ** 400)[2], "")


class TestRound72FractionalBank(unittest.TestCase):
    def test_fractional_tenths_bank_funds_nothing(self):
        # A £0.15m bank funded a £5.5m signing from a
        # £5.4m sale in Python while the dashboard
        # mirror (whole tenths only) called the same
        # move unaffordable.
        squad = _legal_squad()
        outgoing = dict(squad[7]["player"], now_cost=54)
        squad[7]["player"] = outgoing
        incoming = _player(99, 6, 3, 5.5)
        ok, _ = validate_transfer(
            squad, outgoing, incoming, 0.15)
        self.assertFalse(ok)
        ok, reasons = validate_transfer(
            squad, outgoing, incoming, 0.1)
        self.assertTrue(ok, reasons)


class TestClubNameSpellingsCountToTheCap(unittest.TestCase):
    def test_name_beside_short_code_is_one_club(self):
        # "Arsenal"/"Arsenal FC" beside "ARS" counted as
        # three clubs here, so a fourth Arsenal player
        # passed the cap the dashboard and squad_club_counts
        # already enforce by club_key; an unknown label
        # ("TBC") counted as a club of its own.
        squad = [_entry(_player(i, "ARS", 3, 5.0), "ARS")
                 for i in (1, 2, 3)]
        squad.append(_entry(_player(4, "CHE", 3, 5.0), "CHE"))
        ok, reasons = validate_transfer(
            squad, squad[3]["player"],
            _player(9, "Arsenal", 3, 5.0), 5.0)
        self.assertFalse(ok)
        self.assertIn("would be 4 players from one club",
                      reasons)
        ok, reasons = validate_transfer(
            squad, squad[3]["player"],
            _player(9, "TBC", 3, 5.0), 5.0)
        self.assertFalse(ok)
        self.assertIn("unknown club", reasons)
        positions = [1, 1, 2, 2, 2, 2, 2, 3, 3, 3, 3, 3,
                     4, 4, 4]
        teams = ["ARS", "ARS", "Arsenal", "Arsenal FC"] + \
            ["C%d" % i for i in range(11)]
        squad15 = [_entry(_player(i + 1, teams[i],
                                  positions[i], 5.0), "X")
                   for i in range(15)]
        self.assertIn("team ARS has 4 players (max 3)",
                      validate_squad(squad15))
        # The long names split from their short codes in
        # Python and the dashboard mirrors alike.
        from fpl.team import club_key

        self.assertEqual(club_key("West Bromwich"), "WBA")
        self.assertEqual(
            club_key("Queens Park Rangers"), "QPR")

    def test_football_club_suffix_counts_to_the_cap(self):
        # The spelled-out suffix split from the short code:
        # "Arsenal Football Club" beside three "ARS" rows
        # passed as a fourth club, where "Arsenal FC"
        # already counted towards the cap.
        from fpl.team import club_key

        self.assertEqual(
            club_key("Arsenal Football Club"), "ARS")
        self.assertEqual(
            club_key("Liverpool Football Club"), "LIV")
        self.assertEqual(
            club_key("AFC Bournemouth Football Club"), "BOU")
        self.assertIsNone(club_key("Football Club"))
        squad = [_entry(_player(i, "ARS", 3, 5.0), "ARS")
                 for i in (1, 2, 3)]
        squad.append(_entry(_player(4, "CHE", 3, 5.0), "CHE"))
        ok, reasons = validate_transfer(
            squad, squad[3]["player"],
            _player(9, "Arsenal Football Club", 3, 5.0), 5.0)
        self.assertFalse(ok)
        self.assertIn("would be 4 players from one club",
                      reasons)

    def test_association_football_club_counts_to_the_cap(self):
        # The full formal suffix split from the short
        # code: "Arsenal Association Football Club"
        # beside three "ARS" rows passed as a fourth
        # club, where "Arsenal Football Club" counts.
        from fpl.team import club_key

        self.assertEqual(
            club_key("Arsenal Association Football Club"),
            "ARS")
        self.assertEqual(
            club_key(
                "AFC Bournemouth Association Football Club"),
            "BOU")
        self.assertEqual(
            club_key("Arsenal Association FC"), "ARS")
        self.assertIsNone(
            club_key("Association Football Club"))
        squad = [_entry(_player(i, "ARS", 3, 5.0), "ARS")
                 for i in (1, 2, 3)]
        squad.append(_entry(_player(4, "CHE", 3, 5.0), "CHE"))
        ok, reasons = validate_transfer(
            squad, squad[3]["player"],
            _player(9, "Arsenal Association Football Club",
                    3, 5.0), 5.0)
        self.assertFalse(ok)
        self.assertIn("would be 4 players from one club",
                      reasons)

    def test_bracketed_and_company_club_names_count(self):
        # A bracketed qualifier and the company suffix
        # split from the short code: "Arsenal (ENG)" and
        # "Arsenal Football Club Limited" beside three
        # "ARS" rows passed as a fourth club.
        from fpl.team import club_key

        for name, expected in (
                ("Arsenal (ENG)", "ARS"),
                ("Arsenal (London)", "ARS"),
                ("Liverpool [ENG]", "LIV"),
                ("Arsenal FC Ltd", "ARS"),
                ("Arsenal Football Club Limited", "ARS"),
                ("Chelsea FC plc", "CHE"),
                ("Manchester United Football Club Limited",
                 "MUN"),
                ("Arsenal Holdings plc", "ARS")):
            self.assertEqual(club_key(name), expected, name)
        self.assertIsNone(club_key("(ENG)"))
        squad = [_entry(_player(i, "ARS", 3, 5.0), "ARS")
                 for i in (1, 2, 3)]
        squad.append(_entry(_player(4, "CHE", 3, 5.0), "CHE"))
        for team in ("Arsenal (ENG)",
                     "Arsenal Football Club Limited"):
            ok, reasons = validate_transfer(
                squad, squad[3]["player"],
                _player(9, team, 3, 5.0), 5.0)
            self.assertFalse(ok, team)
            self.assertIn("would be 4 players from one club",
                          reasons)

    def test_punctuated_and_spaced_initial_club_names(self):
        # Punctuation, quotes, a curly-bracket qualifier
        # and spaced initials split from the short code:
        # '"Arsenal"', "Arsenal,", "Arsenal {ENG}" and
        # "Arsenal F C" beside three "ARS" rows passed
        # as a fourth club.
        from fpl.team import club_key

        for name, expected in (
                ("Arsenal {ENG}", "ARS"),
                ('"Arsenal"', "ARS"),
                ("“Arsenal”", "ARS"),
                ("Arsenal,", "ARS"),
                ("Arsenal:", "ARS"),
                ("ARSENAL!", "ARS"),
                ("Arsenal F C", "ARS"),
                ("A F C Bournemouth", "BOU")):
            self.assertEqual(club_key(name), expected, name)
        squad = [_entry(_player(i, "ARS", 3, 5.0), "ARS")
                 for i in (1, 2, 3)]
        squad.append(_entry(_player(4, "CHE", 3, 5.0), "CHE"))
        for team in ('"Arsenal"', "Arsenal F C"):
            ok, reasons = validate_transfer(
                squad, squad[3]["player"],
                _player(9, team, 3, 5.0), 5.0)
            self.assertFalse(ok, team)
            self.assertIn("would be 4 players from one club",
                          reasons)

    def test_unicode_dash_and_apostrophe_club_names(self):
        # Only the en/em dashes read as separators: a
        # hyphen, non-breaking hyphen, figure dash,
        # horizontal bar or minus in "Man City", and a
        # modifier-letter or prime apostrophe in
        # "Nott'm Forest", split from the short code so
        # a fourth player from one club passed the cap.
        from fpl.team import club_key

        for name, expected in (
                ("Man\u2010City", "MCI"),
                ("Man\u2011City", "MCI"),
                ("Man\u2012City", "MCI"),
                ("Man\u2015City", "MCI"),
                ("Man\u2212City", "MCI"),
                ("West\u2011Ham", "WHU"),
                ("Arsenal\u2011FC", "ARS"),
                ("Nott\u02bcm Forest", "NFO"),
                ("Nott\u2032m Forest", "NFO")):
            self.assertEqual(club_key(name), expected, name)
        squad = [_entry(_player(i, "MCI", 3, 5.0), "MCI")
                 for i in (1, 2, 3)]
        squad.append(_entry(_player(4, "CHE", 3, 5.0), "CHE"))
        ok, reasons = validate_transfer(
            squad, squad[3]["player"],
            _player(9, "Man\u2011City", 3, 5.0), 5.0)
        self.assertFalse(ok)
        self.assertIn("would be 4 players from one club",
                      reasons)

    def test_us_company_suffix_club_names_count(self):
        # The US company suffix split from the short
        # code beside the UK one: "Arsenal Inc",
        # "Man City LLC" and "Chelsea Corp" beside
        # three short-code rows passed as a fourth
        # club, where "Arsenal FC Ltd" already counts.
        from fpl.team import club_key

        for name, expected in (
                ("Arsenal Inc", "ARS"),
                ("Arsenal LLC", "ARS"),
                ("Chelsea Corp", "CHE"),
                ("Arsenal Corporation", "ARS"),
                ("Arsenal Football Club Inc", "ARS"),
                ("Man City LLC", "MCI")):
            self.assertEqual(club_key(name), expected, name)
        self.assertIsNone(club_key("Inc"))
        self.assertIsNone(club_key("LLC"))
        squad = [_entry(_player(i, "ARS", 3, 5.0), "ARS")
                 for i in (1, 2, 3)]
        squad.append(_entry(_player(4, "CHE", 3, 5.0), "CHE"))
        ok, reasons = validate_transfer(
            squad, squad[3]["player"],
            _player(9, "Arsenal Inc", 3, 5.0), 5.0)
        self.assertFalse(ok)
        self.assertIn("would be 4 players from one club",
                      reasons)

    def test_european_company_suffix_club_names_count(self):
        # The European and dotted company suffixes
        # split from the short code beside the UK/US
        # ones: "Arsenal GmbH", "Chelsea B.V.", "Man
        # City N.V.", "Arsenal S.A.", "Arsenal Pty
        # Ltd", "Arsenal LLP" and "Arsenal L.L.C."
        # beside three short-code rows passed as a
        # fourth club. A bare suffix is no club.
        from fpl.team import club_key

        for name, expected in (
                ("Arsenal GmbH", "ARS"),
                ("Chelsea B.V.", "CHE"),
                ("Man City N.V.", "MCI"),
                ("Arsenal S.A.", "ARS"),
                ("Arsenal Pty Ltd", "ARS"),
                ("Arsenal LLP", "ARS"),
                ("Arsenal L.L.C.", "ARS"),
                ("Chelsea Co", "CHE"),
                ("Arsenal Company", "ARS"),
                ("Arsenal Football Club GmbH", "ARS")):
            self.assertEqual(club_key(name), expected, name)
        self.assertIsNone(club_key("GmbH"))
        self.assertIsNone(club_key("LLP"))
        self.assertIsNone(club_key("B.V."))
        squad = [_entry(_player(i, "ARS", 3, 5.0), "ARS")
                 for i in (1, 2, 3)]
        squad.append(_entry(_player(4, "CHE", 3, 5.0), "CHE"))
        ok, reasons = validate_transfer(
            squad, squad[3]["player"],
            _player(9, "Arsenal GmbH", 3, 5.0), 5.0)
        self.assertFalse(ok)
        self.assertIn("would be 4 players from one club",
                      reasons)


if __name__ == "__main__":
    unittest.main()
