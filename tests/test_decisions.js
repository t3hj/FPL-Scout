/* Tests for the My week decision rules (docs/decisions.js).
 * Run: node tests/test_decisions.js — no dependencies.
 * Mirrors the real GW13 starting state: bank £3.3m, 0 free
 * transfers, wildcard used GW6, free hit used GW4, bench boost
 * and triple captain available.
 */
"use strict";

var D = require("../docs/decisions.js");

var failures = 0;
var passes = 0;

function test(name, fn) {
  try {
    fn();
    passes += 1;
    console.log("ok - " + name);
  } catch (err) {
    failures += 1;
    console.log("FAIL - " + name + ": " + err.message);
  }
}

function assert(cond, msg) {
  if (!cond) throw new Error(msg || "assertion failed");
}

function assertEqual(a, b, msg) {
  if (a !== b) {
    throw new Error((msg || "") + " expected " + JSON.stringify(b) + ", got " + JSON.stringify(a));
  }
}

function assertDeepEqual(a, b, msg) {
  assertEqual(JSON.stringify(a), JSON.stringify(b), msg);
}

/* --- Fixtures: the real GW13 squad (live prices) --- */
function baseData(overrides) {
  var rows = [
    { web_name: "Verbruggen", team_short: "BHA", position: "GK", cost: 4.8, total_points: 59, form: 4.8, status: "available", next_fixture: { opponent: "BOU", home: false, difficulty: 4 } },
    { web_name: "Bentley", team_short: "COV", position: "GK", cost: 3.9, total_points: 0, form: 0.0, status: "available", next_fixture: { opponent: "IPS", home: true, difficulty: 2 } },
    { web_name: "Calafiori", team_short: "ARS", position: "DEF", cost: 5.9, total_points: 40, form: 3.2, status: "available", next_fixture: null },
    { web_name: "Muharemović", team_short: "LEE", position: "DEF", cost: 5.2, total_points: 30, form: 5.8, status: "available", next_fixture: null },
    { web_name: "Thomas", team_short: "COV", position: "DEF", cost: 4.0, total_points: 12, form: 1.0, status: "available", next_fixture: null },
    { web_name: "Van Hecke", team_short: "TOT", position: "DEF", cost: 5.2, total_points: 45, form: 6.2, status: "available", next_fixture: null },
    { web_name: "Vuskovic", team_short: "BHA", position: "DEF", cost: 5.4, total_points: 38, form: 4.5, status: "available", next_fixture: null },
    { web_name: "Barnes", team_short: "NEW", position: "MID", cost: 6.0, total_points: 28, form: 2.8, status: "available", next_fixture: null },
    { web_name: "Groß", team_short: "BHA", position: "MID", cost: 6.4, total_points: 55, form: 4.0, status: "available", next_fixture: null },
    { web_name: "Rogers", team_short: "CHE", position: "MID", cost: 8.3, total_points: 60, form: 4.5, status: "available", next_fixture: null },
    { web_name: "Tavernier", team_short: "BOU", position: "MID", cost: 6.8, total_points: 42, form: 3.5, status: "available", next_fixture: null },
    { web_name: "Wirtz", team_short: "LIV", position: "MID", cost: 7.6, total_points: 48, form: 7.2, status: "available", next_fixture: null },
    { web_name: "Evanilson", team_short: "BOU", position: "FWD", cost: 6.6, total_points: 44, form: 6.0, status: "available", next_fixture: null },
    { web_name: "Haaland", team_short: "MCI", position: "FWD", cost: 15.7, total_points: 70, form: 1.5, status: "available", next_fixture: null },
    { web_name: "N.Jackson", team_short: "AVL", position: "FWD", cost: 7.3, total_points: 35, form: 6.0, status: "available", next_fixture: null },
  ];
  var data = {
    meta: { next_gameweek: 13 },
    team: {
      rows: rows,
      squad_value: 99.1,
      bank: 3.3,
      free_transfers: 0,
      chips: {
        wildcard: "used GW6",
        free_hit: "used GW4",
        bench_boost: "available",
        triple_captain: "available",
      },
    },
    scout: [
      { name: "Barry", team: "EVE", position: "FWD", price: 5.7, points: 57, form: 6.8, status: "a" },
      { name: "Tzolakis", team: "HUL", position: "GK", price: 4.7, points: 40, form: 4.2, status: "a" },
      { name: "Ajer", team: "BRE", position: "DEF", price: 4.5, points: 33, form: 7.5, status: "a" },
      { name: "Van Hecke", team: "TOT", position: "DEF", price: 5.2, points: 45, form: 6.2, status: "a" },
      { name: "Mitoma", team: "BHA", position: "MID", price: 6.5, points: 50, form: 5.5, status: "a" },
      { name: "Injured One", team: "LEE", position: "MID", price: 5.0, points: 20, form: 2.0, status: "i" },
    ],
    captain: {
      squad: [
        { name: "Wirtz", score: 11.9, reason: "Wirtz — form 7.2 vs SUN (home)" },
        { name: "Van Hecke", score: 10.1, reason: "Van Hecke — form 6.2 vs FUL (home)" },
        { name: "Rogers", score: 8.2, reason: "Rogers — form 4.5 vs CRY (home)" },
      ],
      pool: [],
    },
  };
  if (overrides) {
    if (overrides.free_transfers !== undefined) data.team.free_transfers = overrides.free_transfers;
    if (overrides.bank !== undefined) data.team.bank = overrides.bank;
  }
  return data;
}

function row(data, name) {
  return data.team.rows.find(function (r) { return r.web_name === name; });
}

function transfer(out, inPlayer) {
  return {
    out: out.web_name, outTeam: out.team_short,
    in: inPlayer.name, inTeam: inPlayer.team,
    position: out.position, outPrice: out.cost, inPrice: inPlayer.price,
  };
}

/* --- Empty week --- */

test("empty week: no cost, bank and captain unchanged", function () {
  var data = baseData();
  var view = D.applyDecisions(data, D.emptyDecisions(13));
  assertEqual(view.pointsCost, 0);
  assertEqual(view.bank, 3.3);
  // Next week: the weekly transfer arrives even from zero.
  assertEqual(view.freeTransfersEnd, 1);
  assertEqual(view.squadRows.length, 15);
  assertEqual(view.captain.name, "Wirtz");
  assertEqual(view.captain.score, 11.9);
  assertEqual(view.captainIsOverride, false);
});

/* --- Transfer points cost --- */

test("first transfer costs 4 with 0 free transfers", function () {
  var data = baseData();
  var d = D.emptyDecisions(13);
  d.transfers.push(transfer(row(data, "Haaland"), { name: "Barry", team: "EVE", position: "FWD", price: 5.7 }));
  assertEqual(D.pointsCost(data.team, d), 4);
  assertEqual(D.nextTransferCost(data.team, d), 4);
});

test("exotic free-transfer spelling is no free transfer", function () {
  // Number() read "0x2" as two free transfers and priced a
  // hit as free; Python read the same spelling as corrupt.
  var data = baseData({ free_transfers: "0x2" });
  var d = D.emptyDecisions(13);
  d.transfers.push(transfer(row(data, "Haaland"), { name: "Barry", team: "EVE", position: "FWD", price: 5.7 }));
  assertEqual(D.pointsCost(data.team, d), 4);
  var plain = baseData({ free_transfers: "1" });
  assertEqual(D.pointsCost(plain.team, d), 0);
});

test("one free transfer: first free, second costs 4, third costs 8", function () {
  var data = baseData({ free_transfers: 1 });
  var d = D.emptyDecisions(13);
  assertEqual(D.nextTransferCost(data.team, d), 0);
  d.transfers.push(transfer(row(data, "Haaland"), { name: "Barry", team: "EVE", position: "FWD", price: 5.7 }));
  assertEqual(D.pointsCost(data.team, d), 0);
  assertEqual(D.nextTransferCost(data.team, d), 4);
  d.transfers.push(transfer(row(data, "Bentley"), { name: "Tzolakis", team: "HUL", position: "GK", price: 4.7 }));
  assertEqual(D.pointsCost(data.team, d), 4);
  d.transfers.push(transfer(row(data, "Thomas"), { name: "Ajer", team: "BRE", position: "DEF", price: 4.5 }));
  assertEqual(D.pointsCost(data.team, d), 8);
});

test("free transfers next week include the weekly one", function () {
  var data = baseData({ free_transfers: 2 });
  var d = D.emptyDecisions(13);
  d.transfers.push(transfer(row(data, "Haaland"), { name: "Barry", team: "EVE", position: "FWD", price: 5.7 }));
  d.transfers.push(transfer(row(data, "Bentley"), { name: "Tzolakis", team: "HUL", position: "GK", price: 4.7 }));
  var view = D.applyDecisions(data, d);
  // Both spent: next week is just the weekly transfer.
  assertEqual(view.freeTransfersEnd, 1);
  assertEqual(view.pointsCost, 0);
  // Spending one of two banks the other: two again next week.
  assertEqual(D.freeTransfersEnd(data.team,
    { rolled: false, transfers: [{}], chipsUsed: [] }), 2);
});

/* --- Rolling --- */

test("rolling banks one transfer, capped at five", function () {
  assertEqual(D.freeTransfersEnd(baseData({ free_transfers: 0 }).team, { rolled: true, transfers: [], chipsUsed: [] }), 1);
  assertEqual(D.freeTransfersEnd(baseData({ free_transfers: 3 }).team, { rolled: true, transfers: [], chipsUsed: [] }), 4);
  assertEqual(D.freeTransfersEnd(baseData({ free_transfers: 4 }).team, { rolled: true, transfers: [], chipsUsed: [] }), 5);
  assertEqual(D.freeTransfersEnd(baseData({ free_transfers: 5 }).team, { rolled: true, transfers: [], chipsUsed: [] }), 5);
});

test("rolling is dropped when a transfer is recorded", function () {
  var d = D.emptyDecisions(13);
  d.rolled = true;
  d.transfers.push(transfer(row(baseData(), "Haaland"), { name: "Barry", team: "EVE", position: "FWD", price: 5.7 }));
  var clean = D.validateDecisions(d, 13);
  assertEqual(clean.rolled, false);
  assertEqual(clean.transfers.length, 1);
});

/* --- Chips --- */

test("wildcard and free hit make transfers free and preserve banked transfers", function () {
  var data = baseData({ free_transfers: 2 });
  ["wildcard", "free_hit"].forEach(function (chip) {
    var d = D.emptyDecisions(13);
    d.chipsUsed = [chip];
    d.transfers.push(transfer(row(data, "Haaland"), { name: "Barry", team: "EVE", position: "FWD", price: 5.7 }));
    d.transfers.push(transfer(row(data, "Bentley"), { name: "Tzolakis", team: "HUL", position: "GK", price: 4.7 }));
    assertEqual(D.pointsCost(data.team, d), 0, chip);
    assertEqual(D.freeTransfersEnd(data.team, d), 2, chip);
    assertEqual(D.transfersAreFree(d), true, chip);
  });
});

test("chips used in earlier weeks cannot be used again", function () {
  var data = baseData();
  var d = D.emptyDecisions(13);
  assertEqual(D.canUseChip(data.team.chips, d, "wildcard").ok, false);
  assertEqual(D.canUseChip(data.team.chips, d, "free_hit").ok, false);
  assertEqual(D.canUseChip(data.team.chips, d, "bench_boost").ok, true);
  assertEqual(D.canUseChip(data.team.chips, d, "triple_captain").ok, true);
});

test("second chip set unlocks at GW20, first set expires after GW19", function () {
  var data = baseData();
  var d19 = D.emptyDecisions(19);
  assertEqual(D.chipState(data.team.chips, d19, "bench_boost").note,
    "expires after GW19");
  assertEqual(D.canUseChip(data.team.chips, d19, "wildcard").ok, false);
  var d20 = D.emptyDecisions(20);
  assertEqual(D.chipState(data.team.chips, d20, "wildcard").state,
    "available");
  assertEqual(D.chipState(data.team.chips, d20, "wildcard").note,
    "second set");
  assertEqual(D.canUseChip(data.team.chips, d20, "wildcard").ok, true);
  // Free Hit in GW19 blocks the second Free Hit in GW20.
  var chips = { free_hit: "used GW19", wildcard: "available",
    bench_boost: "available", triple_captain: "available" };
  assertEqual(D.canUseChip(chips, d20, "free_hit").ok, false);
  assertEqual(D.canUseChip(chips, D.emptyDecisions(21), "free_hit").ok,
    true);
});

test("only one chip per week", function () {
  var data = baseData();
  var d = D.emptyDecisions(13);
  d.chipsUsed = ["bench_boost"];
  var check = D.canUseChip(data.team.chips, d, "triple_captain");
  assertEqual(check.ok, false);
  assert(check.reason.indexOf("Only one chip") !== -1, "reason names the rule");
});

test("chip state labels used-earlier, used-this-week and available", function () {
  var data = baseData();
  var d = D.emptyDecisions(13);
  assertEqual(D.chipState(data.team.chips, d, "wildcard").state, "used-earlier");
  assertEqual(D.chipState(data.team.chips, d, "wildcard").note, "used GW6");
  assertEqual(D.chipState(data.team.chips, d, "bench_boost").state, "available");
  d.chipsUsed = ["bench_boost"];
  assertEqual(D.chipState(data.team.chips, d, "bench_boost").state, "used-this-week");
});

/* --- Transfer validation --- */

test("legal swap passes", function () {
  var data = baseData();
  var view = D.applyDecisions(data, D.emptyDecisions(13));
  var res = D.validateTransfer(view.squadRows, view.bank, row(data, "Haaland"), { name: "Barry", team: "EVE", position: "FWD", price: 5.7, status: "a" });
  assertEqual(res.ok, true, res.reasons.join("; "));
});

test("wrong position is rejected", function () {
  var data = baseData();
  var view = D.applyDecisions(data, D.emptyDecisions(13));
  var res = D.validateTransfer(view.squadRows, view.bank, row(data, "Haaland"), { name: "Tzolakis", team: "HUL", position: "GK", price: 4.7, status: "a" });
  assertEqual(res.ok, false);
  assert(res.reasons.some(function (r) { return r.indexOf("same position") !== -1; }));
});

test("already-owned player is rejected", function () {
  var data = baseData();
  var view = D.applyDecisions(data, D.emptyDecisions(13));
  var res = D.validateTransfer(view.squadRows, view.bank, row(data, "Thomas"), { name: "Van Hecke", team: "TOT", position: "DEF", price: 5.2, status: "a" });
  assertEqual(res.ok, false);
  assert(res.reasons.some(function (r) { return r.indexOf("already in the squad") !== -1; }));
});

test("over-budget transfer is rejected with the maths shown", function () {
  var data = baseData();
  var view = D.applyDecisions(data, D.emptyDecisions(13));
  // Bentley £3.9m + bank £3.3m = £7.2m; a £8.0m keeper is too much.
  var res = D.validateTransfer(view.squadRows, view.bank, row(data, "Bentley"), { name: "Expensive", team: "SUN", position: "GK", price: 8.0, status: "a" });
  assertEqual(res.ok, false);
  assert(res.reasons.some(function (r) { return r.indexOf("£8.0m") !== -1 && r.indexOf("£7.2m") !== -1; }));
});

test("fourth player from one club is rejected; same-club swap is fine", function () {
  var data = baseData();
  var view = D.applyDecisions(data, D.emptyDecisions(13));
  // Brighton already has 3 (Verbruggen, Vuskovic, Groß). Selling
  // Thomas (COV) for Mitoma (BHA) would make 4.
  var res = D.validateTransfer(view.squadRows, view.bank, row(data, "Thomas"), { name: "Mitoma", team: "BHA", position: "MID", price: 6.5, status: "a" });
  assertEqual(res.ok, false);
  assert(res.reasons.some(function (r) { return r.indexOf("4 players") !== -1; }));
  // Selling Groß (BHA) for Mitoma (BHA) keeps Brighton at 3.
  var res2 = D.validateTransfer(view.squadRows, view.bank, row(data, "Groß"), { name: "Mitoma", team: "BHA", position: "MID", price: 6.5, status: "a" });
  assertEqual(res2.ok, true, res2.reasons.join("; "));
  // A squad already holding four from one club cannot swap
  // within it and stay at four.
  var fourRows = [1, 2, 3, 4].map(function (i) {
    return { web_name: "P" + i, team_short: "ARS",
             position: "MID", cost: 5.0 };
  });
  var res3 = D.validateTransfer(fourRows, 0, fourRows[0],
    { name: "New", team: "ARS", position: "MID", price: 5.0,
      status: "a" });
  assertEqual(res3.ok, false);
  assert(res3.reasons.some(function (r) {
    return r.indexOf("4 players") !== -1;
  }));
});

test("flagged incoming player with a published chance is allowed", function () {
  var data = baseData();
  var view = D.applyDecisions(data, D.emptyDecisions(13));
  var res = D.validateTransfer(view.squadRows, view.bank, row(data, "Barnes"),
    { name: "Flagged", team: "LEE", position: "MID", price: 5.0,
      status: "i", chance_of_playing: 75 });
  assertEqual(res.ok, true, res.reasons.join("; "));
  var res2 = D.validateTransfer(view.squadRows, view.bank, row(data, "Barnes"),
    { name: "Flagged", team: "LEE", position: "MID", price: 5.0,
      status: "i", chance_of_playing: 0 });
  assertEqual(res2.ok, false);
});

test("corrupt price and bank are not a bargain", function () {
  var data = baseData();
  var view = D.applyDecisions(data, D.emptyDecisions(13));
  var res = D.validateTransfer(view.squadRows, 999, row(data, "Barnes"),
    { name: "Cheap", team: "LEE", position: "MID", price: 0.1,
      status: "a" });
  assertEqual(res.ok, false);
});

test("injured incoming player is rejected; unknown status is allowed", function () {
  var data = baseData();
  var view = D.applyDecisions(data, D.emptyDecisions(13));
  var res = D.validateTransfer(view.squadRows, view.bank, row(data, "Barnes"), { name: "Injured One", team: "LEE", position: "MID", price: 5.0, status: "i" });
  assertEqual(res.ok, false);
  var res2 = D.validateTransfer(view.squadRows, view.bank, row(data, "Barnes"), { name: "Unknown", team: "LEE", position: "MID", price: 5.0, status: null });
  assertEqual(res2.ok, true, res2.reasons.join("; "));
});

test("selling a player you do not own, or a NaN bank, is rejected", function () {
  var data = baseData();
  var view = D.applyDecisions(data, D.emptyDecisions(13));
  var ghost = { web_name: "Ghost", team_short: "BHA", position: "DEF", cost: 5.0 };
  var res = D.validateTransfer(view.squadRows, view.bank, ghost,
    { name: "New Def", team: "BHA", position: "DEF", price: 5.0, status: "a" });
  assertEqual(res.ok, false);
  var res2 = D.validateTransfer(view.squadRows, NaN, row(data, "Barnes"),
    { name: "Pricey", team: "LEE", position: "MID", price: 99.0, status: "a" });
  assertEqual(res2.ok, false);
  // isFinite(null) is true: a null cost passed as £0 and then
  // crashed building the rejection message.
  var nullCost = { web_name: "Barnes", team_short: "NEW",
                   position: "MID", cost: null };
  var res3 = D.validateTransfer(view.squadRows, null, nullCost,
    { name: "Pricey", team: "LEE", position: "MID", price: 5.0,
      status: "a" });
  assertEqual(res3.ok, false);
  assert(res3.reasons.some(function (r) {
    return r.indexOf("missing") !== -1;
  }));
});

/* --- Derived view: bank, squad, captain --- */

test("bank and squad value recompute after a transfer", function () {
  var data = baseData();
  var d = D.emptyDecisions(13);
  d.transfers.push(transfer(row(data, "Haaland"), { name: "Barry", team: "EVE", position: "FWD", price: 5.7 }));
  var view = D.applyDecisions(data, d);
  assertEqual(view.bank, 13.3); // 3.3 + 15.7 - 5.7
  assertEqual(view.squadValue, 89.1); // 99.1 - 15.7 + 5.7
  assertEqual(view.totalValue, 102.4);
  assertEqual(view.squadRows.length, 15);
  assert(view.squadRows.some(function (r) { return r.web_name === "Barry" && r.isNew; }), "Barry is in, flagged new");
  assert(!view.squadRows.some(function (r) { return r.web_name === "Haaland"; }), "Haaland is out");
  assertEqual(view.removedRows.length, 1);
  assertEqual(view.removedRows[0].web_name, "Haaland");
});

test("sequential transfers use the running bank", function () {
  var data = baseData();
  var d = D.emptyDecisions(13);
  d.transfers.push(transfer(row(data, "Haaland"), { name: "Barry", team: "EVE", position: "FWD", price: 5.7 }));
  var view = D.applyDecisions(data, d);
  // Bank is now £13.3m, so selling Bentley (£3.9m) for a £10.0m keeper is legal.
  var res = D.validateTransfer(view.squadRows, view.bank, row(data, "Bentley"), { name: "Pricey", team: "SUN", position: "GK", price: 10.0, status: "a" });
  assertEqual(res.ok, true, res.reasons.join("; "));
});

test("captain override replaces the pick; triple captain does not scale the ranking score", function () {
  var data = baseData();
  var d = D.emptyDecisions(13);
  d.captain = "Rogers";
  var view = D.applyDecisions(data, d);
  assertEqual(view.captain.name, "Rogers");
  assertEqual(view.captain.score, 8.2);
  assertEqual(view.captainIsOverride, true);
  assert(!view.captainAlts.some(function (c) { return c.name === "Rogers"; }), "override is not also an alternate");
  assertEqual(view.captainAlts[0].name, "Wirtz");
  d.chipsUsed = ["triple_captain"];
  view = D.applyDecisions(data, d);
  // Points count x3 instead of x2; the ranking score is not
  // points and must not be doubled (that claimed a 2x uplift).
  assertEqual(view.captain.score, 8.2);
  assertEqual(view.captainTripled, true);
});

test("captain override to a new signing has no score yet", function () {
  var data = baseData();
  var d = D.emptyDecisions(13);
  d.transfers.push(transfer(row(data, "Haaland"), { name: "Barry", team: "EVE", position: "FWD", price: 5.7 }));
  d.captain = "Barry";
  var view = D.applyDecisions(data, d);
  assertEqual(view.captain.name, "Barry");
  assertEqual(view.captain.score, null);
  assertEqual(view.captainIsOverride, true);
});

test("selling the captain pick falls back to the next pick", function () {
  var data = baseData();
  // A legal replacement: Mitoma (BHA) would be a fourth Brighton
  // player, so this uses a midfielder from another club.
  data.players = [{ name: "New Mid", team: "EVE", position: "MID",
    price: 6.5, points: 40, form: 5.0, status: "a" }];
  var d = D.emptyDecisions(13);
  d.transfers.push(transfer(row(data, "Wirtz"), { name: "New Mid", team: "EVE", position: "MID", price: 6.5 }));
  var view = D.applyDecisions(data, d);
  assertEqual(view.captain.name, "Van Hecke");
  assertEqual(view.captain.score, 10.1);
  assertEqual(view.captainIsOverride, false);
});

test("signing the pool captain makes him the captain", function () {
  // Squad picks are pre-transfer: selling Wirtz for the pool
  // pick left the old second pick as captain, and selling
  // every squad pick left no captain at all.
  var data = baseData();
  data.captain.pool = [
    { name: "New Mid", team: "EVE", score: 12.5,
      reason: "New Mid — form 9.0 vs BOU (home)" },
  ];
  data.players = [{ name: "New Mid", team: "EVE", position: "MID",
    price: 6.5, points: 40, form: 9.0, status: "a" }];
  var d = D.emptyDecisions(13);
  d.transfers.push(transfer(row(data, "Wirtz"), { name: "New Mid", team: "EVE", position: "MID", price: 6.5 }));
  var view = D.applyDecisions(data, d);
  assertEqual(view.captain.name, "New Mid");
  assertEqual(view.captain.score, 12.5);
  assertEqual(view.captainAlts[0].name, "Van Hecke");
});

/* --- Validation of loaded state --- */

test("validateDecisions rejects wrong version, wrong gameweek and bad entries", function () {
  assertDeepEqual(D.validateDecisions({ version: 99, gameweek: 13 }, 13), D.emptyDecisions(13));
  assertDeepEqual(D.validateDecisions(D.emptyDecisions(12), 13), D.emptyDecisions(13));
  assertDeepEqual(D.validateDecisions(null, 13), D.emptyDecisions(13));
  var d = D.validateDecisions({
    version: 1, gameweek: 13,
    transfers: [{ out: "Haaland" }, transfer(row(baseData(), "Haaland"), { name: "Barry", team: "EVE", position: "FWD", price: 5.7 })],
    rolled: false, chipsUsed: ["bench_boost", "triple_captain", "bogus"], captain: "Wirtz",
  }, 13);
  assertEqual(d.transfers.length, 1, "bad transfer dropped");
  assertEqual(d.chipsUsed.length, 1, "only one chip kept, bogus dropped");
  assertEqual(d.captain, "Wirtz");
});

/* --- Storage round-trip --- */

test("storage round-trips, ignores corrupt data and other gameweeks", function () {
  var store = D.createStore(D.memoryBackend());
  var d = D.emptyDecisions(13);
  d.transfers.push(transfer(row(baseData(), "Haaland"), { name: "Barry", team: "EVE", position: "FWD", price: 5.7 }));
  d.chipsUsed = ["bench_boost"];
  d.captain = "Rogers";
  assertEqual(store.save(d), true);
  var loaded = store.load(13);
  assertDeepEqual(loaded, d);
  assertDeepEqual(store.load(14), D.emptyDecisions(14), "other gameweek starts empty");
  store.clear(13);
  assertDeepEqual(store.load(13), D.emptyDecisions(13));
  // Corrupt JSON in the backend is treated as an empty week.
  var backend = D.memoryBackend();
  var store2 = D.createStore(backend);
  backend.setItem(D.storageKey(13), "{not json");
  assertDeepEqual(store2.load(13), D.emptyDecisions(13));
  backend.setItem(D.storageKey(13), JSON.stringify({ version: 2, gameweek: 13 }));
  assertDeepEqual(store2.load(13), D.emptyDecisions(13));
});

test("xi swaps validate and round-trip with the rest of the week", function () {
  var d = D.emptyDecisions(13);
  assertDeepEqual(d.xi, []);
  d.xi.push({ out: "Thomas", outTeam: "COV", in: "Van Hecke", inTeam: "TOT" });
  var store = D.createStore(D.memoryBackend());
  assertEqual(store.save(d), true);
  var loaded = store.load(13);
  assertDeepEqual(loaded.xi, [{ out: "Thomas", outTeam: "COV", in: "Van Hecke", inTeam: "TOT" }]);
  // Malformed swaps are dropped, well-formed ones kept.
  var validated = D.validateDecisions({
    version: 1, gameweek: 13,
    xi: [
      { out: "Thomas", outTeam: "COV", in: "Van Hecke", inTeam: "TOT" },
      { out: "Thomas" },
      "nope",
      null,
    ],
  }, 13);
  assertEqual(validated.xi.length, 1);
  assertEqual(validated.xi[0].in, "Van Hecke");
  // Weeks saved before xi existed still load (xi defaults to []).
  var old = D.validateDecisions({ version: 1, gameweek: 13, transfers: [] }, 13);
  assertDeepEqual(old.xi, []);
});

test("serialise produces the documented JSON shape for the future repo file", function () {
  var d = D.emptyDecisions(13);
  d.transfers.push(transfer(row(baseData(), "Haaland"), { name: "Barry", team: "EVE", position: "FWD", price: 5.7 }));
  var parsed = JSON.parse(D.createStore(D.memoryBackend()).serialise(d));
  assertDeepEqual(Object.keys(parsed).sort(), ["captain", "chipsUsed", "gameweek", "rolled", "transfers", "version", "xi"]);
  assertEqual(parsed.version, 1);
  assertEqual(parsed.gameweek, 13);
  assertEqual(parsed.transfers[0].out, "Haaland");
});


test("stored illegal transfer and spent chip are dropped on replay", function () {
  var data = baseData();
  data.players = [{
    name: "Star", team: "BHA", position: "FWD", price: 15.0,
    points: 100, form: 9.0, status: "i", news: "injured",
    next_fixture: null,
  }];
  var d = D.emptyDecisions(13);
  // Wrong position, fourth Brighton player, injured, unaffordable.
  d.transfers.push({
    out: "Thomas", outTeam: "COV", in: "Star", inTeam: "BHA",
    position: "DEF", outPrice: 4.0, inPrice: 15.0,
  });
  d.chipsUsed = ["wildcard"]; // already used GW6 in the fixture
  var view = D.applyDecisions(data, d);
  assertEqual(view.ignored, 1);
  assertEqual(view.bank, 3.3);
  assertEqual(view.squadRows.length, 15);
  assert(!view.squadRows.some(function (r) {
    return r.web_name === "Star";
  }), "illegal signing is not in the squad");
  assertEqual(view.transfersFree, false);
  assertEqual(view.decisions.transfers.length, 0);
  assertEqual(view.decisions.chipsUsed.length, 0);
});

test("replayed transfer reprices at current prices, no phantom bank", function () {
  // Stored against an older refresh: outPrice £10m then, the
  // row costs £5m now. Banking the stored price invented £5m.
  var data = baseData();
  data.team.bank = 0;
  data.players = [{
    name: "New Mid", team: "EVE", position: "MID", price: 5.0,
    points: 50, form: 4.0, status: "a", chance_of_playing: null,
    next_fixture: null,
  }];
  var d = D.emptyDecisions(13);
  d.transfers.push({
    out: "Barnes", outTeam: "NEW", in: "New Mid", inTeam: "EVE",
    position: "MID", outPrice: 10.0, inPrice: 5.0,
  });
  // Barnes costs £6.0m in the current data, so bank ends £1.0m.
  var view = D.applyDecisions(data, d);
  assertEqual(view.bank, 1.0);
  assertEqual(view.decisions.transfers[0].outPrice, 6.0);
  // And a signing whose price rose past the bank since saving
  // is dropped at replay, not waved through at the old price.
  data.players[0].price = 9.0;
  var view2 = D.applyDecisions(data, d);
  assertEqual(view2.ignored, 1);
  assertEqual(view2.bank, 0);
  assert(!view2.squadRows.some(function (r) {
    return r.web_name === "New Mid";
  }), "risen signing is not in the squad");
});

test("corrupt free-transfer counts are clamped", function () {
  assertEqual(D.freeTransfersEnd(
    { free_transfers: 99 },
    { chipsUsed: ["wildcard"], transfers: [] }), 5);
  assertEqual(D.pointsCost(
    { free_transfers: -2 },
    { chipsUsed: [], transfers: [{}] }), 4);
});

test("unknown position and club are rejected", function () {
  var res = D.validateTransfer(
    [{ web_name: "A", cost: 5 }], 1,
    { web_name: "A", cost: 5 },
    { name: "B", price: 5, status: "a" });
  assertEqual(res.ok, false);
});

test("corrupt export does not crash applyDecisions", function () {
  var out = D.applyDecisions(
    { meta: { next_gameweek: 19 },
      team: { rows: [null, { web_name: "A", team_short: "AAA",
                             position: "MID", cost: "x" }],
              bank: "x", free_transfers: "x", chips: {} } },
    { version: D.VERSION, gameweek: 19, transfers: [],
      chipsUsed: [], captain: null, xi: [] });
  assertEqual(out.bank, 0);
  assertEqual(out.freeTransfersStart, 0);
  assertEqual(out.squadValue, 0);
  assertEqual(out.captain, null);
  var empty = D.applyDecisions(null, null);
  assertEqual(empty.squadRows.length, 0);
});

test("duplicated stored transfer is kept once", function () {
  var t = { out: "A", outTeam: "AAA", in: "B", inTeam: "BBB",
            position: "MID", outPrice: 5, inPrice: 5 };
  var d = D.validateDecisions(
    { version: D.VERSION, gameweek: 19, transfers: [t, t],
      chipsUsed: [] }, 19);
  assertEqual(d.transfers.length, 1);
});

test("empty stored transfer and fractional free transfers", function () {
  // Empty names/made-up position loaded as a real transfer;
  // 2.5 free transfers is corrupt and reads as none, mirror
  // of config.py (flooring invented two free transfers).
  var d = D.validateDecisions(
    { version: D.VERSION, gameweek: 19,
      transfers: [{ out: "", in: "", outTeam: "", inTeam: "",
                    position: "XYZ", outPrice: 1.234, inPrice: 0 }],
      chipsUsed: [], captain: "  ",
      xi: [{ out: "A", outTeam: "X", in: "B", inTeam: "Y" },
           { out: "A", outTeam: "X", in: "B", inTeam: "Y" }] }, 19);
  assertEqual(d.transfers.length, 0);
  assertEqual(d.captain, null);
  assertEqual(d.xi.length, 1);
  assertEqual(D.pointsCost({ free_transfers: 2.5 },
    { chipsUsed: [], transfers: [1, 2, 3] }), 12);
  assertEqual(D.chipState({ wildcard: "Available" },
    { gameweek: 19, chipsUsed: [] }, "wildcard").state, "available");
});


test("bankStart is the bank before the week's transfers", function () {
  var data = { meta: { next_gameweek: 20 },
    team: { bank: 1.0, free_transfers: 1, chips: {}, rows: [
      { web_name: "A", team_short: "ARS", position: "MID",
        cost: 5.0, form: 5, status: "available" },
      { web_name: "B", team_short: "CHE", position: "FWD",
        cost: 5.0, form: 5, status: "available" }] },
    captain: { squad: [] }, scout: [],
    players: [{ name: "C", team: "LIV", position: "MID",
                price: 4.0, form: 4, status: "a",
                chance_of_playing: null, points: 50,
                next_fixture: null }] };
  var view = D.applyDecisions(data,
    { version: D.VERSION, gameweek: 20,
      transfers: [{ out: "A", outTeam: "ARS", in: "C",
                    inTeam: "LIV", position: "MID",
                    outPrice: 5.0, inPrice: 4.0 }],
      chipsUsed: [], captain: null, xi: [] });
  assertEqual(view.bank, 2);
  assertEqual(view.bankStart, 1);
});

test("club spellings do not dodge the cap or ownership", function () {
  var rows = [
    { web_name: "A", team_short: " ARS", position: "MID", cost: 5 },
    { web_name: "B", team_short: "ars", position: "MID", cost: 5 },
    { web_name: "C", team_short: "ARS ", position: "MID", cost: 5 },
    { web_name: "Out", team_short: "CHE", position: "MID", cost: 5 },
  ];
  var fourth = D.validateTransfer(rows, 0, rows[3],
    { name: "In", team: "ARS", position: "MID", price: 5,
      status: "a" });
  assertEqual(fourth.ok, false);
  var owned = D.validateTransfer(rows, 0, rows[3],
    { name: "a", team: " ars ", position: "MID", price: 5,
      status: "a" });
  assertEqual(owned.ok, false);
});

test("chip checks survive a corrupt decisions shape", function () {
  assertEqual(D.canUseChip({}, { gameweek: 5 }, "wildcard").ok, true);
  assertEqual(D.canUseChip({}, null, "wildcard").ok, true);
  // A gameweek past the season does not unlock the second set.
  assertEqual(D.chipState(
    { wildcard: "used GW6" }, { gameweek: 99, chipsUsed: [] },
    "wildcard").state, "used-earlier");
  // A future-dated use has not happened, but it does not
  // lift the GW1 wildcard/free-hit bar or hide a chip
  // already used this week: stale chip data offered a
  // GW1 wildcard. The second-set return hid a GW20
  // wildcard already played the same way.
  assertEqual(D.canUseChip({ wildcard: "used GW35" },
    { gameweek: 1, chipsUsed: [] }, "wildcard").ok, false);
  assertEqual(D.canUseChip({ free_hit: "used GW35" },
    { gameweek: 1, chipsUsed: [] }, "free_hit").ok, false);
  assertEqual(D.chipState({ wildcard: "used GW35" },
    { gameweek: 5, chipsUsed: ["wildcard"] },
    "wildcard").state, "used-this-week");
  assertEqual(D.chipState({ wildcard: "used GW6" },
    { gameweek: 20, chipsUsed: ["wildcard"] },
    "wildcard").state, "used-this-week");
  assertEqual(D.chipState({ wildcard: "used GW6" },
    { gameweek: 20, chipsUsed: [] },
    "wildcard").note, "second set");
});

test("stored decisions cannot move one player twice", function () {
  var raw = {
    version: 1, gameweek: 19, chipsUsed: [],
    transfers: [
      { out: "A", outTeam: "ARS", in: "X", inTeam: "CHE",
        position: "MID", outPrice: 5, inPrice: 5 },
      { out: "B", outTeam: "LIV", in: "X", inTeam: "CHE",
        position: "MID", outPrice: 5, inPrice: 5 },
      { out: "A", outTeam: "ARS", in: "Y", inTeam: "TOT",
        position: "MID", outPrice: 5, inPrice: 5 },
    ],
    xi: [
      { out: "A", outTeam: "ARS", in: "A", inTeam: "ARS" },
      { out: "A", outTeam: "ARS", in: "B", inTeam: "CHE" },
      { out: "A", outTeam: "ARS", in: "C", inTeam: "LIV" },
    ],
  };
  var d = D.validateDecisions(raw, 19);
  assertEqual(d.transfers.length, 1);
  assertEqual(d.xi.length, 1);
  assertEqual(D.canUseChip(
    {}, { gameweek: 19, chipsUsed: ["bogus"] }, "wildcard").ok, true);
  assertEqual(D.freeTransfersEnd(
    { free_transfers: 0 },
    { chipsUsed: ["wildcard"], transfers: [] }), 1);
});

test("stored transfer prices obey the live price bounds", function () {
  var d = D.validateDecisions({
    version: 1, gameweek: 19,
    transfers: [{
      out: "A", outTeam: "X", in: "B", inTeam: "Y",
      position: "MID", outPrice: 0, inPrice: 999,
    }],
    chipsUsed: [], xi: [],
  }, 19);
  assertEqual(d.transfers.length, 0);
});

test("chip spellings do not resurrect a spent chip", function () {
  assertEqual(
    D.chipState({ bbench: "used GW6" },
      { gameweek: 19, chipsUsed: [] }, "bench_boost").state,
    "used-earlier");
  var d = D.validateDecisions({ version: 1, gameweek: 19,
    transfers: [], chipsUsed: ["bbench"] }, 19);
  assertDeepEqual(d.chipsUsed, ["bench_boost"]);
});

test("stored decisions cannot move one player under two spellings", function () {
  var d = D.validateDecisions({ version: 1, gameweek: 19,
    transfers: [
      { out: "Salah", outTeam: "LIV", in: "Saka", inTeam: "ARS",
        position: "MID", outPrice: 10, inPrice: 9 },
      { out: " salah ", outTeam: "liv", in: "Palmer",
        inTeam: "CHE", position: "MID", outPrice: 10,
        inPrice: 9 },
      { out: "Palmer", outTeam: "CHE", in: " palmer ",
        inTeam: "che", position: "MID", outPrice: 9,
        inPrice: 9 }] }, 19);
  assertEqual(d.transfers.length, 1);
});

test("live transfer prices are whole tenths", function () {
  var rows = [{ web_name: "A", team_short: "ARS",
    position: "MID", cost: 5 }];
  var check = D.validateTransfer(rows, 0.1, rows[0],
    { name: "B", team: "CHE", position: "MID", price: 5.05,
      status: "a" });
  assertEqual(check.ok, false);
});

test("club cap counts folded name spellings as one man", function () {
  // Ødegaard and Odegaard are one row duplicated: counting
  // both put Arsenal at four and blocked a legal swap.
  var rows = [
    { web_name: "Ødegaard", team_short: "ARS", position: "MID", cost: 8 },
    { web_name: "Odegaard", team_short: "ARS", position: "MID", cost: 8 },
    { web_name: "Saka", team_short: "ARS", position: "MID", cost: 9 },
    { web_name: "Salah", team_short: "LIV", position: "MID", cost: 10 }];
  var check = D.validateTransfer(rows, 0, rows[3],
    { name: "Rice", team: "ARS", position: "MID", price: 7,
      status: "a" });
  assertEqual(check.ok, true, check.reasons.join("; "));
});


test("club cap counts same-name teammates by id", function () {
  // Two Silvas at one club keyed as one man by name, so
  // Arsenal counted two and a fourth Arsenal player
  // passed the cap transfers.py enforces by id.
  var rows = [
    { id: 1, web_name: "Silva", team_short: "ARS",
      position: "MID", cost: 5 },
    { id: 2, web_name: "Silva", team_short: "ARS",
      position: "MID", cost: 5 },
    { id: 3, web_name: "Saka", team_short: "ARS",
      position: "MID", cost: 9 },
    { id: 4, web_name: "Salah", team_short: "LIV",
      position: "MID", cost: 10 }];
  var check = D.validateTransfer(rows, 5, rows[3],
    { name: "Rice", team: "ARS", position: "MID", price: 7,
      status: "a" });
  assertEqual(check.ok, false);
  assert(check.reasons.some(function (r) {
    return r.indexOf("4 players") !== -1;
  }), check.reasons.join("; "));
  // The same id twice is still one man, however spelled.
  rows[1] = { id: "01", web_name: "Silva", team_short: "ARS",
    position: "MID", cost: 5 };
  check = D.validateTransfer(rows, 5, rows[3],
    { name: "Rice", team: "ARS", position: "MID", price: 7,
      status: "a" });
  assertEqual(check.ok, true, check.reasons.join("; "));
});


test("signing an owned player under a folded spelling is blocked", function () {
  var rows = [
    { web_name: "Ødegaard", team_short: "ARS", position: "MID", cost: 8 },
    { web_name: "Salah", team_short: "LIV", position: "MID", cost: 12 }];
  var check = D.validateTransfer(rows, 5, rows[1],
    { name: "Odegaard", team: "ARS", position: "MID", price: 8,
      status: "a" });
  assertEqual(check.ok, false);
  assert(check.reasons.some(function (r) {
    return r.indexOf("already in the squad") !== -1;
  }));
});

test("position case does not block a like-for-like transfer", function () {
  var rows = [{ web_name: "A", team_short: "ARS",
    position: "def", cost: 5 }];
  var check = D.validateTransfer(rows, 1, rows[0],
    { name: "B", team: "CHE", position: "Defender",
      price: 5, status: "a" });
  assertEqual(check.ok, true, check.reasons.join("; "));
});

test("hyphenated chip and detailed position spellings load", function () {
  var d = D.validateDecisions({ version: 1, gameweek: 19,
    transfers: [], chipsUsed: ["bench-boost"], xi: [] }, 19);
  assertEqual(d.chipsUsed[0], "bench_boost");
  var rows = [{ web_name: "A", team_short: "ARS",
    position: "CB", cost: 5 }];
  var check = D.validateTransfer(rows, 1, rows[0],
    { name: "B", team: "CHE", position: "Centre-Back",
      price: 5, status: "a" });
  assertEqual(check.ok, true, check.reasons.join("; "));
});

test("club spellings count as one club for the cap", function () {
  var rows = [
    { web_name: "A", team_short: "MCI", position: "DEF", cost: 5 },
    { web_name: "B", team_short: "Man City", position: "DEF", cost: 5 },
    { web_name: "C", team_short: "Manchester City", position: "DEF", cost: 5 },
    { web_name: "D", team_short: "ARS", position: "DEF", cost: 5 }];
  var check = D.validateTransfer(rows, 5, rows[3],
    { name: "E", team: "Manchester City", position: "DEF",
      price: 5, status: "a" });
  assertEqual(check.ok, false);
  var owned = D.validateTransfer(rows, 5, rows[3],
    { name: "A", team: "Manchester City", position: "DEF",
      price: 5, status: "a" });
  assertEqual(owned.ok, false);
});

test("sided position spellings transfer like for like", function () {
  var rows = [{ web_name: "A", team_short: "ARS",
    position: "LCB", cost: 5 }];
  var check = D.validateTransfer(rows, 1, rows[0],
    { name: "B", team: "CHE", position: "Left-Back",
      price: 5, status: "a" });
  assertEqual(check.ok, true, check.reasons.join("; "));
});

test("status words veto like their letter flags", function () {
  var rows = [{ web_name: "A", team_short: "ARS",
    position: "DEF", cost: 5 }];
  var check = D.validateTransfer(rows, 1, rows[0],
    { name: "B", team: "CHE", position: "DEF",
      price: 5, status: "injured" });
  assertEqual(check.ok, false);
  var fit = D.validateTransfer(rows, 1, rows[0],
    { name: "B", team: "CHE", position: "DEF",
      price: 5, status: "available" });
  assertEqual(fit.ok, true, fit.reasons.join("; "));
});

test("FC suffix spellings count towards the club cap", function () {
  var rows = [
    { web_name: "A", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "B", team_short: "Arsenal", position: "DEF", cost: 5 },
    { web_name: "C", team_short: "Arsenal FC", position: "DEF", cost: 5 },
    { web_name: "D", team_short: "CHE", position: "DEF", cost: 5 }];
  var check = D.validateTransfer(rows, 5, rows[3],
    { name: "E", team: "Arsenal FC", position: "DEF",
      price: 5, status: "a" });
  assertEqual(check.ok, false);
});

test("ruled out and on loan statuses veto transfers in", function () {
  var rows = [{ web_name: "A", team_short: "ARS",
    position: "DEF", cost: 5 }];
  ["ruled out", "on loan", "not registered", "injured.",
   "on crutches", "in plaster", "asian cup", "olympics",
   "visa issue", "registration issue",
   "accumulation of yellow cards", "in a boot",
   "in hospital", "stress fracture", "knee operation",
   "season ban", "world cup", "did not travel",
   "not yet registered"].forEach(
    function (status) {
      var check = D.validateTransfer(rows, 1, rows[0],
        { name: "B", team: "CHE", position: "DEF",
          price: 5, status: status });
      assertEqual(check.ok, false, status);
    });
});

test("hyphen and role position spellings transfer like for like", function () {
  var rows = [{ web_name: "A", team_short: "ARS",
    position: "Centre-Half", cost: 5 }];
  var check = D.validateTransfer(rows, 1, rows[0],
    { name: "B", team: "CHE", position: "Left Wing Back",
      price: 5, status: "a" });
  assertEqual(check.ok, true, check.reasons.join("; "));
});

test("season-ending status and numbered chips are read", function () {
  var rows = [{ web_name: "A", team_short: "ARS",
    position: "DEF", cost: 5 }];
  ["out for season", "hamstring injury", "personal reasons",
   "broken leg", "afcon", "released", "three match ban",
   "unavailable for selection", "injured (hamstring)",
   "out until January", "out with a knock",
   "sidelined for six weeks", "will not play",
   "in treatment room", "doping violation", "red carded",
   "setback", "hamstring tear", "sinus infection",
   "limped off", "still injured", "weeks away",
   "covid positive", "club suspension",
   "exiled from first team", "retirement"]
    .forEach(function (status) {
      var check = D.validateTransfer(rows, 1, rows[0],
        { name: "B", team: "CHE", position: "DEF",
          price: 5, status: status });
      assertEqual(check.ok, false, status);
    });
  ["recovered from injury", "not injured", "fit to play",
   "served his ban", "one booking from a ban",
   "recovered from hamstring injury",
   "returned from suspension", "in full training",
   "not ruled out", "no longer banned",
   "playing despite injury", "available (a)"]
    .forEach(function (status) {
      var check = D.validateTransfer(rows, 1, rows[0],
        { name: "B", team: "CHE", position: "DEF",
          price: 5, status: status });
      assertEqual(check.ok, true, status);
    });
  var decisions = D.emptyDecisions(19);
  decisions.chipsUsed = ["Wildcard chip"];
  assertEqual(D.canUseChip({}, decisions, "wildcard").ok, false);
});

test("qualified status spellings veto like their bare twins", function () {
  var rows = [{ web_name: "A", team_short: "ARS",
    position: "MID", cost: 5 }];
  ["will miss out", "leaving club", "joined another club",
   "operation required"].forEach(function (status) {
    var check = D.validateTransfer(rows, 1, rows[0],
      { name: "B", team: "CHE", position: "MID",
        price: 5, status: status });
    assertEqual(check.ok, false, status);
  });
  ["likely to play", "expected to play"].forEach(function (status) {
    var check = D.validateTransfer(rows, 1, rows[0],
      { name: "B", team: "CHE", position: "MID",
        price: 5, status: status });
    assertEqual(check.ok, true, status);
  });
});

test("temporal status qualifiers veto like bare twins", function () {
  var rows = [{ web_name: "A", team_short: "ARS",
    position: "MID", cost: 5 }];
  ["sidelined until January", "on loan until June",
   "expected to miss out", "awaiting a work permit",
   "out of contract"].forEach(function (status) {
    var check = D.validateTransfer(rows, 1, rows[0],
      { name: "B", team: "CHE", position: "MID",
        price: 5, status: status });
    assertEqual(check.ok, false, status);
  });
  ["fit for Saturday", "available for Saturday",
   "no injury doubt"].forEach(function (status) {
    var check = D.validateTransfer(rows, 1, rows[0],
      { name: "B", team: "CHE", position: "MID",
        price: 5, status: status });
    assertEqual(check.ok, true, status);
  });
});

test("ban risk does not block and absence does", function () {
  var rows = [{ web_name: "A", team_short: "ARS",
    position: "MID", cost: 5 }];
  ["will not feature", "absence confirmed",
   "departed for Chelsea", "joined Chelsea on loan"]
    .forEach(function (status) {
      var check = D.validateTransfer(rows, 1, rows[0],
        { name: "B", team: "CHE", position: "MID",
          price: 5, status: status });
      assertEqual(check.ok, false, status);
    });
  ["one yellow from ban", "close to a ban",
   "fitness test passed"].forEach(function (status) {
    var check = D.validateTransfer(rows, 1, rows[0],
      { name: "B", team: "CHE", position: "MID",
        price: 5, status: status });
    assertEqual(check.ok, true, status);
  });
});

test("no-part and suspension spellings block, return does not",
  function () {
  var rows = [{ web_name: "A", team_short: "ARS",
    position: "MID", cost: 5 }];
  ["won't play", "on the sidelines", "absence",
   "will play no part", "failed medical",
   "two match suspension", "suspension starts now"]
    .forEach(function (status) {
      var check = D.validateTransfer(rows, 1, rows[0],
        { name: "B", team: "CHE", position: "MID",
          price: 5, status: status });
      assertEqual(check.ok, false, status);
    });
  ["ban appeal won", "at risk of suspension",
   "return from suspension", "passed scan",
   "available despite knock"].forEach(function (status) {
    var check = D.validateTransfer(rows, 1, rows[0],
      { name: "B", team: "CHE", position: "MID",
        price: 5, status: status });
    assertEqual(check.ok, true, status);
  });
});

test("round59 chip spellings, free transfers and corrupt replay", function () {
  // Python read "wildcard active"/"on wildcard" as spent; this
  // mirror offered the chip again and charged hits under it.
  assertEqual(D.chipState({ "on bench boost": "used GW6" },
    { gameweek: 19, chipsUsed: [] }, "bench_boost").state,
    "used-earlier");
  assertEqual(D.transfersAreFree(
    { chipsUsed: ["wildcard active"] }), true);
  assertEqual(D.validateDecisions({ version: 1, gameweek: 19,
    transfers: [], chipsUsed: ["on wildcard"], xi: [] }, 19)
    .chipsUsed[0], "wildcard");
  // Mirror of config.py: "2" is two free transfers, 2.9 is
  // corrupt and reads as none (the floor invented two).
  assertEqual(D.pointsCost({ free_transfers: "2" },
    { transfers: [{}, {}], chipsUsed: [] }), 0);
  assertEqual(D.pointsCost({ free_transfers: 2.9 },
    { transfers: [{}, {}], chipsUsed: [] }), 8);
  // An unknown club is unverifiable against the cap, not a
  // club of its own that always has room.
  var rows = [{ web_name: "A", team_short: "ARS",
    position: "MID", cost: 5 }];
  ["?", "TBC", "unknown", "-"].forEach(function (team) {
    assertEqual(D.validateTransfer(rows, 0, rows[0],
      { name: "B", team: team, position: "MID", price: 5,
        status: "a" }).ok, false, team);
  });
  // A non-array scout pool crashed replay; a null current cost
  // (isFinite(null) is true) blocked the stored-price fallback;
  // a negative bank displayed and priced as money owed.
  var data = { meta: { next_gameweek: 19 },
    team: { bank: -5, free_transfers: 1, chips: {}, rows: [
      { web_name: "A", team_short: "ARS", position: "MID",
        cost: null }] },
    scout: "nope", players: [],
    captain: { squad: [], pool: [] } };
  var view = D.applyDecisions(data, { version: 1, gameweek: 19,
    transfers: [{ out: "A", outTeam: "ARS", in: "B",
      inTeam: "CHE", position: "MID", outPrice: 5, inPrice: 5 }],
    chipsUsed: [], xi: [] });
  assertEqual(view.ignored, 0);
  assertEqual(view.bank, 0);
  assertEqual(view.squadRows[0].web_name, "B");
});

test("selling price, not current cost, funds the replacement", function () {
  var rows = [{ web_name: "A", team_short: "ARS",
    position: "MID", cost: 6, selling_price: 5.5 }];
  assertEqual(D.validateTransfer(rows, 0, rows[0],
    { name: "B", team: "CHE", position: "MID", price: 6,
      status: "a" }).ok, false);
  assertEqual(D.validateTransfer(rows, 0, rows[0],
    { name: "B", team: "CHE", position: "MID", price: 5.5,
      status: "a" }).ok, true);
  // Replay banks the selling price too.
  var data = { meta: { next_gameweek: 19 },
    team: { bank: 0, free_transfers: 1, chips: {}, rows: rows },
    scout: [], players: [{ name: "B", team: "CHE",
      position: "MID", price: 5, status: "a" }],
    captain: { squad: [], pool: [] } };
  var view = D.applyDecisions(data, { version: 1, gameweek: 19,
    transfers: [{ out: "A", outTeam: "ARS", in: "B",
      inTeam: "CHE", position: "MID", outPrice: 6, inPrice: 5 }],
    chipsUsed: [], xi: [] });
  assertEqual(view.bank, 0.5);
});

test("selling price above current cost invents no bank", function () {
  // A sale raises at most the current price: £15.0m on a
  // £5.0m player funded a £14.0m replacement, empty bank.
  var rows = [{ web_name: "A", team_short: "ARS",
    position: "MID", cost: 5, selling_price: 15 }];
  assertEqual(D.validateTransfer(rows, 0, rows[0],
    { name: "B", team: "CHE", position: "MID", price: 14,
      status: "a" }).ok, false);
  assertEqual(D.validateTransfer(rows, 0, rows[0],
    { name: "B", team: "CHE", position: "MID", price: 5,
      status: "a" }).ok, true);
  var data = { meta: { next_gameweek: 19 },
    team: { bank: 0, free_transfers: 1, chips: {}, rows: rows },
    scout: [], players: [{ name: "B", team: "CHE",
      position: "MID", price: 5, status: "a" }],
    captain: { squad: [], pool: [] } };
  var view = D.applyDecisions(data, { version: 1, gameweek: 19,
    transfers: [{ out: "A", outTeam: "ARS", in: "B",
      inTeam: "CHE", position: "MID", outPrice: 15, inPrice: 5 }],
    chipsUsed: [], xi: [] });
  assertEqual(view.bank, 0);
});


test("camel club spellings count towards the cap", function () {
  // "ManCity" counted apart from "Man City", so a fourth
  // City player passed as legal.
  var rows = [
    { web_name: "A", team_short: "MCI", position: "MID", cost: 5 },
    { web_name: "B", team_short: "Man City", position: "MID", cost: 5 },
    { web_name: "C", team_short: "Manchester City", position: "MID", cost: 5 },
    { web_name: "D", team_short: "ARS", position: "MID", cost: 5 } ];
  var check = D.validateTransfer(rows, 10, rows[3],
    { name: "E", team: "ManCity", position: "MID", price: 5,
      status: "a" });
  assertEqual(check.ok, false);
});

test("invisible and apostrophe club spellings count towards the cap", function () {
  var rows = [
    { web_name: "A", team_short: "NFO", position: "MID", cost: 5 },
    { web_name: "B", team_short: "Forest", position: "MID", cost: 5 },
    { web_name: "C", team_short: "Nottingham Forest", position: "MID", cost: 5 },
    { web_name: "D", team_short: "ARS", position: "MID", cost: 5 } ];
  var check = D.validateTransfer(rows, 10, rows[3],
    { name: "E", team: "Nott'm Forest", position: "MID", price: 5,
      status: "a" });
  assertEqual(check.ok, false);
  var rows2 = [
    { web_name: "A", team_short: "MCI", position: "MID", cost: 5 },
    { web_name: "B", team_short: "Man City", position: "MID", cost: 5 },
    { web_name: "C", team_short: "Manchester City", position: "MID", cost: 5 },
    { web_name: "D", team_short: "ARS", position: "MID", cost: 5 } ];
  assertEqual(D.validateTransfer(rows2, 10, rows2[3],
    { name: "E", team: "Man\u200bCity", position: "MID", price: 5,
      status: "a" }).ok, false);
});

test("a duplicated row in other-script digits counts once to the cap", function () {
  var rows = [
    { id: 9, web_name: "Saka", team_short: "ARS", position: "MID", cost: 5 },
    { id: "\u0669", web_name: "Saka", team_short: "ARS", position: "MID", cost: 5 },
    { id: 10, web_name: "Rice", team_short: "ARS", position: "MID", cost: 5 },
    { id: 12, web_name: "Out", team_short: "CHE", position: "MID", cost: 5 } ];
  var check = D.validateTransfer(rows, 10, rows[3],
    { name: "In", team: "ARS", position: "MID", price: 5,
      status: "a" });
  assertEqual(check.ok, true);
});

test("West Bromwich and Queens Park Rangers count to the cap", function () {
  // The long names split from WBA/QPR in Python and
  // here, so a fourth player from either club passed.
  [["WBA", "West Bromwich"], ["QPR", "Queens Park Rangers"]]
    .forEach(function (pair) {
      var rows = [
        { web_name: "A", team_short: pair[0], position: "DEF", cost: 5 },
        { web_name: "B", team_short: pair[0], position: "DEF", cost: 5 },
        { web_name: "C", team_short: pair[0], position: "DEF", cost: 5 },
        { web_name: "D", team_short: "CHE", position: "DEF", cost: 5 }];
      var check = D.validateTransfer(rows, 5, rows[3],
        { name: "E", team: pair[1], position: "DEF",
          price: 5, status: "a" });
      assertEqual(check.ok, false, pair[1]);
    });
});

test("Football Club suffix counts to the cap", function () {
  // The spelled-out suffix split from ARS in Python and
  // here, so a fourth Arsenal player passed the cap.
  var rows = [
    { web_name: "A", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "B", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "C", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "D", team_short: "CHE", position: "DEF", cost: 5 }];
  var check = D.validateTransfer(rows, 5, rows[3],
    { name: "E", team: "Arsenal Football Club",
      position: "DEF", price: 5, status: "a" });
  assertEqual(check.ok, false, "Arsenal Football Club");
});

test("Association Football Club suffix counts to the cap",
  function () {
  // The full formal suffix split from ARS in Python
  // and here, so a fourth Arsenal player passed.
  var rows = [
    { web_name: "A", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "B", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "C", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "D", team_short: "CHE", position: "DEF", cost: 5 }];
  var check = D.validateTransfer(rows, 5, rows[3],
    { name: "E", team: "Arsenal Association Football Club",
      position: "DEF", price: 5, status: "a" });
  assertEqual(check.ok, false,
    "Arsenal Association Football Club");
});

test("Bracketed and company club names count to the cap",
  function () {
  // A bracketed qualifier and the company suffix split
  // from ARS in Python and here, so a fourth Arsenal
  // player passed the cap.
  var rows = [
    { web_name: "A", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "B", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "C", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "D", team_short: "CHE", position: "DEF", cost: 5 }];
  ["Arsenal (ENG)", "Arsenal (London)",
   "Arsenal Football Club Limited",
   "Arsenal Holdings plc"].forEach(function (team) {
    var check = D.validateTransfer(rows, 5, rows[3],
      { name: "E", team: team,
        position: "DEF", price: 5, status: "a" });
    assertEqual(check.ok, false, team);
  });
});

test("Punctuated and spaced-initial club names count",
  function () {
  // Punctuation, quotes, a curly-bracket qualifier
  // and spaced initials split from ARS in Python and
  // here, so a fourth Arsenal player passed the cap.
  var rows = [
    { web_name: "A", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "B", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "C", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "D", team_short: "CHE", position: "DEF", cost: 5 }];
  ['"Arsenal"', "Arsenal,", "Arsenal {ENG}",
   "Arsenal F C"].forEach(function (team) {
    var check = D.validateTransfer(rows, 5, rows[3],
      { name: "E", team: team,
        position: "DEF", price: 5, status: "a" });
    assertEqual(check.ok, false, team);
  });
});

test("Typographic club spellings count to the cap",
  function () {
  // Accents, fullwidth letters, typographic
  // separators, emoji and a dotted spelling split
  // from ARS here as in Python, so a fourth Arsenal
  // player passed the cap.
  var rows = [
    { web_name: "A", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "B", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "C", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "D", team_short: "CHE", position: "DEF", cost: 5 }];
  ["Ársenal", "Ａｒｓｅｎａｌ", "Arsenal\ufe0f",
   "Arsenal \ud83d\udd34", "Arsenal\u2013FC"].forEach(
    function (team) {
    var check = D.validateTransfer(rows, 5, rows[3],
      { name: "E", team: team,
        position: "DEF", price: 5, status: "a" });
    assertEqual(check.ok, false, team);
  });
});

test("Trademark and flag club spellings count to the cap",
  function () {
  // Mirror of team.py: "Arsenal™" folded to
  // "ARSENAL TM", the registered/copyright signs stuck
  // to the name, and an England subdivision flag's tag
  // letters counted as a word beside it.
  var rows = [
    { web_name: "A", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "B", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "C", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "D", team_short: "CHE", position: "DEF", cost: 5 }];
  var england = "\ud83c\udff4\udb40\udc67\udb40\udc62" +
    "\udb40\udc65\udb40\udc6e\udb40\udc67\udb40\udc7f";
  ["Arsenal\u2122", "Arsenal\u00ae", "Arsenal\u00a9",
   "Arsenal" + england].forEach(function (team) {
    var check = D.validateTransfer(rows, 5, rows[3],
      { name: "E", team: team,
        position: "DEF", price: 5, status: "a" });
    assertEqual(check.ok, false, team);
  });
});

test("Unicode dash club spellings count to the cap",
  function () {
  // Mirror of team.py: only the en/em dashes read as
  // separators, so a non-breaking hyphen in
  // "Man City" and a modifier-letter apostrophe in
  // "Nott'm Forest" split from the short code and a
  // fourth player from one club passed the cap.
  var rows = [
    { web_name: "A", team_short: "MCI", position: "DEF", cost: 5 },
    { web_name: "B", team_short: "MCI", position: "DEF", cost: 5 },
    { web_name: "C", team_short: "MCI", position: "DEF", cost: 5 },
    { web_name: "D", team_short: "CHE", position: "DEF", cost: 5 }];
  ["Man\u2010City", "Man\u2011City", "Man\u2012City",
   "Man\u2015City", "Man\u2212City"].forEach(
    function (team) {
    var check = D.validateTransfer(rows, 5, rows[3],
      { name: "E", team: team,
        position: "DEF", price: 5, status: "a" });
    assertEqual(check.ok, false, team);
  });
});

test("US company suffix club spellings count to the cap",
  function () {
  // Mirror of team.py: "Arsenal Inc" and "Man City LLC"
  // split from the short code beside "Arsenal FC Ltd",
  // so a fourth player from one club passed the cap.
  var rows = [
    { web_name: "A", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "B", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "C", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "D", team_short: "CHE", position: "DEF", cost: 5 }];
  ["Arsenal Inc", "Arsenal LLC", "Arsenal Corporation",
   "Arsenal Football Club Inc"].forEach(
    function (team) {
    var check = D.validateTransfer(rows, 5, rows[3],
      { name: "E", team: team,
        position: "DEF", price: 5, status: "a" });
    assertEqual(check.ok, false, team);
  });
});

test("European company suffix club spellings count to the cap",
  function () {
  // Mirror of team.py: "Arsenal GmbH", "Chelsea B.V."
  // and "Arsenal L.L.C." split from the short code
  // beside "Arsenal FC Ltd", so a fourth player from
  // one club passed the cap.
  var rows = [
    { web_name: "A", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "B", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "C", team_short: "ARS", position: "DEF", cost: 5 },
    { web_name: "D", team_short: "CHE", position: "DEF", cost: 5 }];
  ["Arsenal GmbH", "Arsenal S.A.", "Arsenal Pty Ltd",
   "Arsenal LLP", "Arsenal L.L.C.",
   "Arsenal Football Club GmbH"].forEach(
    function (team) {
    var check = D.validateTransfer(rows, 5, rows[3],
      { name: "E", team: team,
        position: "DEF", price: 5, status: "a" });
    assertEqual(check.ok, false, team);
  });
});

console.log("\n" + passes + " passed, " + failures + " failed");
process.exit(failures ? 1 : 0);
