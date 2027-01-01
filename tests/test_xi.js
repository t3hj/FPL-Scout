/* Tests for the Starting XI & bench picker (docs/xi.js).
 * Run: node tests/test_xi.js — no dependencies.
 * Uses the real GW13 squad shape (15 players, 2 GK / 5 DEF /
 * 5 MID / 3 FWD) with fixed fixture difficulties so the tests
 * are deterministic.
 */
"use strict";

var XI = require("../docs/xi.js");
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

/* --- Fixtures --- */

function squadRow(name, team, pos, form, diff, extra) {
  var row = {
    web_name: name,
    team_short: team,
    position: pos,
    cost: 5.0,
    total_points: 40,
    form: form,
    status: "available",
    next_fixture: diff == null ? null : { opponent: "OPP", home: true, difficulty: diff },
  };
  if (extra) Object.keys(extra).forEach(function (k) { row[k] = extra[k]; });
  return row;
}

function scoutRow(name, team, pos, xgi90, ease, extra) {
  var row = {
    name: name, team: team, position: pos, price: 5.0,
    points: 40, form: 5.0, status: "a",
    xgi90: xgi90, ease: ease,
  };
  if (extra) Object.keys(extra).forEach(function (k) { row[k] = extra[k]; });
  return row;
}

/* A 15-man squad from per-position form arrays, all fixtures
 * difficulty 3, no xGI. score = form + 1 for every player. */
function formedSquad(defForms, midForms, fwdForms) {
  var rows = [
    squadRow("GK1", "AAA", "GK", 5, 3),
    squadRow("GK2", "BBB", "GK", 1, 3),
  ];
  defForms.forEach(function (f, i) {
    rows.push(squadRow("DEF" + (i + 1), "AAA", "DEF", f, 3));
  });
  midForms.forEach(function (f, i) {
    rows.push(squadRow("MID" + (i + 1), "BBB", "MID", f, 3));
  });
  fwdForms.forEach(function (f, i) {
    rows.push(squadRow("FWD" + (i + 1), "CCC", "FWD", f, 3));
  });
  return rows;
}

/* The real GW13 squad, fixed difficulties. */
function gw13Squad() {
  return [
    squadRow("Verbruggen", "BHA", "GK", 4.8, 4),
    squadRow("Bentley", "COV", "GK", 0.0, 2),
    squadRow("Calafiori", "ARS", "DEF", 3.2, 3),
    squadRow("Muharemović", "LEE", "DEF", 5.8, 3),
    squadRow("Thomas", "COV", "DEF", 1.0, 3),
    squadRow("Van Hecke", "TOT", "DEF", 6.2, 3),
    squadRow("Vuskovic", "BHA", "DEF", 4.5, 3),
    squadRow("Barnes", "NEW", "MID", 2.8, 3),
    squadRow("Groß", "BHA", "MID", 4.0, 3),
    squadRow("Rogers", "CHE", "MID", 4.5, 3),
    squadRow("Tavernier", "BOU", "MID", 3.5, 3),
    squadRow("Wirtz", "LIV", "MID", 7.2, 3),
    squadRow("Evanilson", "BOU", "FWD", 6.0, 3),
    squadRow("Haaland", "MCI", "FWD", 1.5, 3),
    squadRow("N.Jackson", "AVL", "FWD", 6.0, 3),
  ];
}

function names(rows) {
  return rows.map(function (r) { return r.web_name; });
}

/* --- Scoring --- */

test("xiScore follows the captain-score formula", function () {
  var row = squadRow("Wirtz", "LIV", "MID", 7.2, 2);
  var scored = XI.xiScore(row, { xgi90: 0.46, ease: 3.0, status: "a" });
  // (7.2 + 1) x 4/3 + 2 x 0.46 x 4/3 = 10.93 + 1.23 = 12.16
  // -> 12.2. The xGI term takes the fixture factor, mirror of
  // captain.py.
  assertEqual(scored.score, 12.2);
  assertEqual(scored.blank, false);
});

test("exotic chance spelling does not un-veto a starter", function () {
  // Number() read "0x19" as a 25% chance, so a ruled-out
  // player started at a discounted score instead of zero.
  var row = squadRow("Hurt", "AAA", "MID", 7.2, 2);
  var scored = XI.xiScore(row, {
    xgi90: 0.46, status: "i", chance_of_playing: "0x19",
  });
  assertEqual(scored.injured, true);
  assertEqual(scored.score, 0);
});

test("bench order uses the unrounded score", function () {
  // Both read 6.0 at one decimal; input order used to bench
  // the better midfielder first.
  var pick = XI.pickXI(
    formedSquad([9, 9, 9, 9, 9], [4.96, 5.04, 9, 9, 9],
      [9, 9, 9]), [], null);
  var benchMids = pick.bench.filter(function (r) {
    return r.position === "MID";
  });
  assertEqual(names(benchMids).join(","), "MID2,MID1");
  assertEqual(benchMids[0].xiScore, benchMids[1].xiScore);
  // Bench Boost scores the bench: its total travels with
  // the pick (two mids at 6.0, a forward at 10, keeper 2.0).
  assertEqual(pick.benchTotal, 24);
});

test("card risk marks the XI score down", function () {
  var row = squadRow("Cardy", "AAA", "MID", 5.0, 3);
  var clean = XI.xiScore(row, { xgi90: 0.3, status: "a", minutes: 900, yellow_cards: 0, red_cards: 0 });
  var cardy = XI.xiScore(row, { xgi90: 0.3, status: "a", minutes: 900, yellow_cards: 6, red_cards: 0 });
  assert(cardy.score < clean.score, "expected card deduction must score");
});

test("negative form does not invert the fixture factor", function () {
  var easy = XI.xiScore(squadRow("Cold", "AAA", "MID", -4, 1), null);
  var hard = XI.xiScore(squadRow("Cold", "AAA", "MID", -4, 5), null);
  assert(easy.score > hard.score,
    "easy fixture must not score below a hard one at negative form");
});

test("blank players score 0 and are flagged", function () {
  var row = squadRow("Calafiori", "ARS", "DEF", 3.2, null);
  var scored = XI.xiScore(row, null);
  assertEqual(scored.score, 0);
  assertEqual(scored.blank, true);
});

test("a blank player with healthy 3-week ease still scores 0", function () {
  // Ease averages the next three gameweeks, so a player blanking
  // this week scores well on it. That must not start him.
  var row = squadRow("Blank", "AAA", "MID", 6.0, null);
  var scored = XI.xiScore(row, {
    xgi90: 0.5, ease: 4.0, status: "a", next_fixture: null,
  });
  assertEqual(scored.score, 0);
  assertEqual(scored.blank, true);
  var signing = squadRow("Blank", "AAA", "MID", 6.0, null, { isNew: true });
  var scoredSigning = XI.xiScore(signing, {
    xgi90: 0.5, ease: 4.0, status: "a", next_fixture: null,
  });
  assertEqual(scoredSigning.score, 0);
  assertEqual(scoredSigning.blank, true);
});

test("new signings use the scout 3-week ease, or a neutral fixture", function () {
  var row = squadRow("Barry", "EVE", "FWD", 6.8, null, { isNew: true });
  var withEase = XI.xiScore(row, { xgi90: 0.77, ease: 3.0, status: "a" });
  assertEqual(withEase.score, 9.3, "ease 3.0 -> difficulty 3.0");
  assertEqual(withEase.difficultySource, "ease");
  var noEase = XI.xiScore(row, null);
  assertEqual(noEase.score, 7.8, "neutral difficulty 3, no xGI");
  assertEqual(noEase.difficultySource, "unknown");
});

test("doubtful players are marked down, injured players score 0", function () {
  var base = squadRow("Rogers", "CHE", "MID", 4.5, 3);
  var avail = XI.xiScore(base, null);
  var doubtful = XI.xiScore(
    squadRow("Rogers", "CHE", "MID", 4.5, 3, { status: "Doubtful — 75% chance of playing" }),
    null
  );
  assert(doubtful.score < avail.score, "doubtful scores less than available");
  assertEqual(doubtful.doubtful, true);
  var injured = XI.xiScore(
    squadRow("Rogers", "CHE", "MID", 4.5, 3, { status: "Injured — hamstring" }),
    null
  );
  assertEqual(injured.score, 0);
  assertEqual(injured.injured, true);
  // The news line carries the chance: "hamstring injury -
  // 75% chance" is a doubt discounted by 75%, not a veto.
  var flagged = XI.xiScore(
    squadRow("Rogers", "CHE", "MID", 4.5, 3,
      { status: "Hamstring injury - 75% chance of playing" }),
    null
  );
  assertEqual(flagged.injured, false);
  assertEqual(flagged.doubtful, true);
  assert(flagged.score > 0 && flagged.score < avail.score,
    "flagged with a chance scores discounted, not zero");
  // A fixture carrying only its difficulties list is a double
  // gameweek, not a blank.
  var dblRow = squadRow("Dbl", "AAA", "MID", 5.0, null);
  dblRow.next_fixture = { opponent: "BBB", home: true,
    difficulty: null, difficulties: [2, 3], count: 2 };
  var dbl = XI.xiScore(dblRow, null);
  assertEqual(dbl.blank, false);
  assertEqual(dbl.double, true);
  assert(dbl.score > 0, "double gameweek must score");
});

/* --- Formation legality: every legal formation can be produced --- */

test("formation 5-4-1 wins when defenders dominate", function () {
  var pick = XI.pickXI(formedSquad([8, 8, 8, 8, 8], [5, 5, 5, 5, 5], [1, 1, 1]), [], null);
  assertEqual(pick.formation, "5-4-1");
  assertEqual(pick.starters.length, 11);
  assertEqual(pick.bench.length, 4);
});

test("formation 3-4-3 wins when forwards dominate", function () {
  var pick = XI.pickXI(formedSquad([1, 1, 1, 1, 1], [5, 5, 5, 5, 5], [8, 8, 8]), [], null);
  assertEqual(pick.formation, "3-4-3");
});

test("formation 3-5-2 wins when midfielders dominate", function () {
  var pick = XI.pickXI(formedSquad([1, 1, 1, 1, 1], [8, 8, 8, 8, 8], [2, 2, 2]), [], null);
  assertEqual(pick.formation, "3-5-2");
});

test("formation 4-5-1 wins with a strong midfield and weak forwards", function () {
  var pick = XI.pickXI(formedSquad([4, 4, 4, 4, 4], [8, 8, 8, 8, 8], [1, 1, 1]), [], null);
  assertEqual(pick.formation, "4-5-1");
});

test("formation 5-3-2 wins with a strong defence and decent forwards", function () {
  var pick = XI.pickXI(formedSquad([8, 8, 8, 8, 8], [3, 3, 3, 3, 3], [4, 4, 1]), [], null);
  assertEqual(pick.formation, "5-3-2");
});

test("formation 4-4-2 wins on a balanced squad with a weak fifth defender", function () {
  var pick = XI.pickXI(formedSquad([8, 8, 8, 8, 1], [6, 6, 6, 6, 6], [7, 7, 1]), [], null);
  assertEqual(pick.formation, "4-4-2");
});

test("formation 4-3-3 wins with a strong front three", function () {
  var pick = XI.pickXI(formedSquad([6, 6, 6, 6, 1], [4, 4, 4, 4, 4], [8, 8, 8]), [], null);
  assertEqual(pick.formation, "4-3-3");
});

test("formation 5-2-3 wins when defence and forwards dominate", function () {
  // FPL needs at least 2 midfielders, not 3: the eighth
  // legal shape was missing, so this squad was forced
  // into a weaker 5-3-2/4-3-3.
  var pick = XI.pickXI(formedSquad([8, 8, 8, 8, 8], [1, 1, 1, 1, 1], [8, 8, 8]), [], null);
  assertEqual(pick.formation, "5-2-3");
  assert(XI.isLegalFormation({ gk: 1, def: 5, mid: 2, fwd: 3 }),
    "5-2-3 is legal");
});

test("every formation produced is FPL-legal", function () {
  var seed = 7;
  function rnd() {
    seed = (seed * 1103515245 + 12345) % 2147483648;
    return seed / 2147483648;
  }
  for (var i = 0; i < 40; i++) {
    var defs = [], mids = [], fwds = [];
    for (var d = 0; d < 5; d++) defs.push(Math.round(rnd() * 8 * 10) / 10);
    for (var m = 0; m < 5; m++) mids.push(Math.round(rnd() * 8 * 10) / 10);
    for (var f = 0; f < 3; f++) fwds.push(Math.round(rnd() * 8 * 10) / 10);
    var pick = XI.pickXI(formedSquad(defs, mids, fwds), [], null);
    assert(pick !== null, "pick exists for random squad " + i);
    assertEqual(pick.starters.length, 11, "11 starters");
    assertEqual(pick.bench.length, 4, "4 on the bench");
    assert(XI.isLegalFormation(pick.counts), "formation " + pick.formation + " is legal");
    assertEqual(pick.formation, XI.formationLabel(pick.counts));
  }
});

/* --- GW13 squad --- */

test("GW13 pick is legal, has the captain, and benches the cold players", function () {
  var pick = XI.pickXI(gw13Squad(), [], "Wirtz");
  assert(pick !== null);
  assertEqual(pick.starters.length, 11);
  assertEqual(pick.bench.length, 4);
  assert(XI.isLegalFormation(pick.counts), "formation " + pick.formation + " legal");
  assert(names(pick.starters).indexOf("Wirtz") !== -1, "captain starts");
  assert(names(pick.starters).indexOf("Verbruggen") !== -1, "in-form GK starts");
  assert(names(pick.bench).indexOf("Bentley") !== -1, "out-of-form GK benched");
  assert(names(pick.bench).indexOf("Haaland") !== -1, "cold Haaland (form 1.5) benched");
  assert(names(pick.bench).indexOf("Thomas") !== -1, "cold Thomas (form 1.0) benched");
  // Outfield bench is ordered by model score, highest first;
  // the bench goalkeeper is last whatever his score, because
  // he only ever replaces the starting goalkeeper.
  var outfield = pick.bench.filter(function (r) { return r.position !== "GK"; });
  var scores = outfield.map(function (r) { return r.xiScore; });
  for (var i = 1; i < scores.length; i++) {
    assert(scores[i] <= scores[i - 1], "bench ordered desc: " + scores.join(","));
  }
  assertEqual(pick.bench[pick.bench.length - 1].position, "GK");
});

/* --- Captain --- */

test("a low-scoring captain is forced into the XI", function () {
  var pick = XI.pickXI(gw13Squad(), [], "Thomas");
  assert(names(pick.starters).indexOf("Thomas") !== -1, "captain Thomas starts");
  assertEqual(pick.captainForced, true);
  assert(pick.droppedForCaptain !== null, "someone was dropped for the captain");
  assert(names(pick.bench).indexOf(pick.droppedForCaptain) !== -1, "dropped player is benched");
  assert(XI.isLegalFormation(pick.counts), "formation still legal after forcing the captain");
});

test("captain constraint is optimised over formations, not swapped in after", function () {
  // Scores are form + 1. Forcing low captain MID5 into the
  // unconstrained 4-3-3 scores 88, but 4-4-2 holding him
  // naturally scores 97 and must win.
  var rows = formedSquad([9, 9, 9, 9, 0], [9, 9, 9, 0, 0], [9, 9, 0]);
  var pick = XI.pickXI(rows, [], "MID5");
  assert(names(pick.starters).indexOf("MID5") !== -1, "captain starts");
  assertEqual(pick.formation, "4-4-2");
  assertEqual(pick.total, 97);
  assertEqual(pick.captainForced, true);
});

test("a goalkeeper captain swaps the goalkeepers", function () {
  var pick = XI.pickXI(gw13Squad(), [], "Bentley");
  assert(names(pick.starters).indexOf("Bentley") !== -1, "captain Bentley starts in goal");
  assert(names(pick.bench).indexOf("Verbruggen") !== -1, "Verbruggen benched");
  assertEqual(pick.counts.gk, 1);
});

/* --- Injured and blank handling --- */

test("an injured star never starts, even with the best form", function () {
  var rows = gw13Squad().map(function (r) {
    if (r.web_name === "Wirtz") r.status = "Injured — ankle";
    return r;
  });
  var pick = XI.pickXI(rows, [], "Van Hecke");
  assert(names(pick.bench).indexOf("Wirtz") !== -1, "injured Wirtz benched");
  assertEqual(pick.starters.length, 11);
});

test("forced injured starters are named, not silent", function () {
  var rows = formedSquad([5, 4, 3, 2, 1], [5, 4, 3, 2, 1], [5, 4, 3]);
  rows[0].status = "injured";
  rows[1].status = "injured";
  var pick = XI.pickXI(rows, [], null);
  assert(pick.forcedStarters.length === 1, "one keeper must be forced in");
  assert(pick.forcedStarters[0].indexOf("unavailable") !== -1,
    "forced starter is labelled unavailable");
});

test("an injured captain is not forced into the XI", function () {
  var rows = gw13Squad().map(function (r) {
    if (r.web_name === "Wirtz") r.status = "Injured — ankle";
    return r;
  });
  var pick = XI.pickXI(rows, [], "Wirtz");
  assert(names(pick.bench).indexOf("Wirtz") !== -1, "injured captain stays benched");
  assertEqual(pick.captainForced, false);
  assertEqual(pick.captainBenched, "injured");
});

test("clean-sheet term prices a defender above an identical forward", function () {
  var defRow = squadRow("DEF1", "AAA", "DEF", 5, 2);
  var fwdRow = squadRow("FWD1", "CCC", "FWD", 5, 2);
  var defScout = scoutRow("DEF1", "AAA", "DEF", 0.5, 3,
    { xgc90_shrunk: 0.9, minutes: 900 });
  var fwdScout = scoutRow("FWD1", "CCC", "FWD", 0.5, 3,
    { xgc90_shrunk: 0.9, minutes: 900 });
  assert(XI.xiScore(defRow, defScout).score >
         XI.xiScore(fwdRow, fwdScout).score,
    "defender clean-sheet ceiling must score");
});

test("a blank player scores 0 and is benched when a replacement exists", function () {
  var rows = gw13Squad().map(function (r) {
    if (r.web_name === "Van Hecke") r.next_fixture = null;
    return r;
  });
  var pick = XI.pickXI(rows, [], "Wirtz");
  assert(names(pick.bench).indexOf("Van Hecke") !== -1, "blank Van Hecke benched");
});

/* --- My week transfer integration --- */

test("a transferred-in player becomes eligible, the sold player disappears", function () {
  var data = {
    meta: { next_gameweek: 13 },
    team: {
      rows: gw13Squad(),
      squad_value: 99.1, bank: 3.3, free_transfers: 0,
      chips: { wildcard: "used GW6", free_hit: "used GW4", bench_boost: "available", triple_captain: "available" },
    },
    scout: [
      { name: "Barry", team: "EVE", position: "FWD", price: 5.7, points: 57, form: 6.8, status: "a", ease: 3.0, xgi90: 0.77 },
    ],
    captain: { squad: [{ name: "Wirtz", score: 11.9, reason: "" }], pool: [] },
  };
  var decisions = D.emptyDecisions(13);
  decisions.transfers.push({
    out: "Haaland", outTeam: "MCI",
    in: "Barry", inTeam: "EVE",
    position: "FWD", outPrice: 15.7, inPrice: 5.7,
  });
  var view = D.applyDecisions(data, decisions);
  assertEqual(view.squadRows.length, 15);
  assert(names(view.squadRows).indexOf("Haaland") === -1, "Haaland gone");
  assert(names(view.squadRows).indexOf("Barry") !== -1, "Barry in the squad");
  var pick = XI.pickXI(view.squadRows, data.scout, view.captain.name);
  assert(pick !== null);
  assertEqual(pick.starters.length, 11);
  assert(names(pick.starters).indexOf("Barry") !== -1, "in-form Barry starts");
  assertEqual(view.captain.name, "Wirtz");
  assert(names(pick.starters).indexOf("Wirtz") !== -1, "captain still starts after a transfer");
});

/* --- Overrides --- */

test("a same-position swap applies, and undo restores the recommendation", function () {
  var pick = XI.pickXI(gw13Squad(), [], "Wirtz");
  var out = pick.starters.find(function (r) { return r.web_name === "Vuskovic"; });
  var sub = pick.bench.find(function (r) { return r.position === "DEF"; });
  assert(out && sub, "Vuskovic starts and a DEF is benched");
  var swapped = XI.applyXiOverrides(pick, [
    { out: out.web_name, outTeam: out.team_short, in: sub.web_name, inTeam: sub.team_short },
  ], "Wirtz");
  assertEqual(swapped.applied.length, 1);
  assertEqual(swapped.ignored, 0);
  assert(names(swapped.starters).indexOf(sub.web_name) !== -1, "sub is now a starter");
  assert(names(swapped.bench).indexOf(out.web_name) !== -1, "starter is now benched");
  assert(XI.isLegalFormation(swapped.counts), "formation legal after swap");
  var undone = XI.applyXiOverrides(pick, [], "Wirtz");
  assertEqual(names(undone.starters).sort().join(","), names(pick.starters).sort().join(","));
});

test("a formation-breaking swap is ignored", function () {
  var pick = XI.pickXI(formedSquad([8, 8, 8, 8, 8], [5, 5, 5, 5, 5], [1, 1, 1]), [], null);
  assertEqual(pick.formation, "5-4-1");
  // Dropping the only forward for a midfielder leaves 5-5-0: no
  // forwards, which is not a legal formation.
  var fwdStarter = pick.starters.find(function (r) { return r.position === "FWD"; });
  var midBench = pick.bench.find(function (r) { return r.position === "MID"; });
  var swapped = XI.applyXiOverrides(pick, [
    { out: fwdStarter.web_name, outTeam: fwdStarter.team_short, in: midBench.web_name, inTeam: midBench.team_short },
  ], null);
  assertEqual(swapped.applied.length, 0, "5-4-1 minus its only forward is illegal");
  assertEqual(swapped.ignored, 1);
  assertEqual(swapped.formation, "5-4-1");
});

test("a formation-legal cross-position swap applies", function () {
  var pick = XI.pickXI(gw13Squad(), [], "Wirtz");
  assertEqual(pick.formation, "4-4-2", "GW13 recommends 4-4-2");
  var midStarter = pick.starters
    .filter(function (r) { return r.position === "MID"; })
    .sort(function (a, b) { return a.xiScore - b.xiScore; })[0];
  assert(midStarter.web_name !== "Wirtz", "swapping out a non-captain");
  var defBench = pick.bench.find(function (r) { return r.position === "DEF"; });
  var swapped = XI.applyXiOverrides(pick, [
    { out: midStarter.web_name, outTeam: midStarter.team_short, in: defBench.web_name, inTeam: defBench.team_short },
  ], "Wirtz");
  assertEqual(swapped.applied.length, 1, "4-4-2 -> 5-3-2 is legal");
  assertEqual(swapped.formation, "5-3-2");
});

test("the captain cannot be swapped out, and unknown players are ignored", function () {
  var pick = XI.pickXI(gw13Squad(), [], "Wirtz");
  var benchMid = pick.bench.find(function (r) { return r.position === "MID"; });
  var swapped = XI.applyXiOverrides(pick, [
    { out: "Wirtz", outTeam: "LIV", in: benchMid.web_name, inTeam: benchMid.team_short },
    { out: "Nobody", outTeam: "XXX", in: "Else", inTeam: "YYY" },
  ], "Wirtz");
  assertEqual(swapped.applied.length, 0);
  assertEqual(swapped.ignored, 2);
  assert(names(swapped.starters).indexOf("Wirtz") !== -1, "captain stays");
});

test("eligibleSwaps offers same-position bench players, never for the captain", function () {
  var pick = XI.pickXI(gw13Squad(), [], "Wirtz");
  var starter = pick.starters.find(function (r) { return r.web_name === "Vuskovic"; });
  var options = XI.eligibleSwaps(pick, starter, "Wirtz");
  assert(options.length >= 1, "at least one bench option");
  assert(options.every(function (o) { return o.position === "DEF" || XI.isLegalFormation(XI.countsOf(pick.starters.map(function (r) {
    return r.web_name === starter.web_name ? o : r;
  }))); }), "every option keeps the formation legal");
  var captainRow = pick.starters.find(function (r) { return r.web_name === "Wirtz"; });
  assertEqual(XI.eligibleSwaps(pick, captainRow, "Wirtz").length, 0, "no swaps offered for the captain");
});

test("validateXiSwaps drops malformed entries", function () {
  var good = { out: "A", outTeam: "AAA", in: "B", inTeam: "BBB" };
  var kept = XI.validateXiSwaps([good, { out: "A" }, "nope", null, { out: "A", outTeam: "AAA", in: "B" }]);
  assertEqual(kept.length, 1);
  assertEqual(kept[0].out, "A");
});

test("flagged player with a published chance is doubtful, not benched", function () {
  var row = squadRow("Star", "CHE", "MID", 6.0, 2,
    { status: "Hamstring injury" });
  var withChance = XI.xiScore(row,
    scoutRow("Star", "CHE", "MID", 0.5, 4,
      { status: "i", chance_of_playing: 75 }));
  assertEqual(withChance.injured, false);
  assertEqual(withChance.doubtful, true);
  assert(withChance.score > 0, "discounted score, not zero");
  var noChance = XI.xiScore(row,
    scoutRow("Star", "CHE", "MID", 0.5, 4, { status: "i" }));
  assertEqual(noChance.injured, true);
  assertEqual(noChance.score, 0);
});

test("missing xGI is labelled unknown, not silently zero", function () {
  var row = squadRow("Unknown", "CHE", "MID", 5.0, 3);
  var scored = XI.xiScore(row, null);
  assertEqual(scored.xgiKnown, false);
  assert(XI.xiReason(row, scored).indexOf("xGI unknown") !== -1,
    XI.xiReason(row, scored));
});

test("doubt never beats fit on a negative score", function () {
  var row = squadRow("Cold", "CHE", "FWD", -0.9, 5);
  var pool = scoutRow("Cold", "CHE", "FWD", 0, 5,
    { minutes: 900, yellow_cards: 10, red_cards: 0,
      status: "a", chance_of_playing: 100 });
  var fit = XI.xiScore(row, pool);
  var doubt = XI.xiScore(
    Object.assign({}, row, { status: "doubtful" }),
    Object.assign({}, pool, { status: "d", chance_of_playing: 25 }));
  assert(doubt.score < fit.score,
    "doubt " + doubt.score + " must score below fit " + fit.score);
  // Doubtful flag with injury wording in the news is still a doubt.
  var newsDoubt = XI.xiScore(
    Object.assign({}, row, { status: "Hamstring injury - doubtful" }),
    Object.assign({}, pool, { status: "d", chance_of_playing: null }));
  assertEqual(newsDoubt.injured, false);
  assertEqual(newsDoubt.doubtful, true);
});

test("corrupt inputs cannot poison or flatter the XI score", function () {
  // String form concatenated in (form + 1): "5.0" scored 5.0,
  // not 6.0, at difficulty 3.
  var stringForm = XI.xiScore(squadRow("A", "CHE", "MID", "5.0", 3), null);
  assertEqual(stringForm.score, 6);
  // A null difficulty entry clamped to 1, the easiest fixture.
  var nullDiff = XI.xiScore(
    squadRow("A", "CHE", "MID", 5, 3,
      { next_fixture: { opponent: "OPP", home: true,
                        difficulty: 3, difficulties: [null] } }),
    null);
  assertEqual(nullDiff.score, 6);
  assertEqual(nullDiff.double, false);
  // NaN xGI made the whole score NaN, which sorts nowhere.
  var nanXgi = XI.xiScore(
    squadRow("A", "CHE", "MID", 5, 3),
    scoutRow("A", "CHE", "MID", NaN, 3,
      { status: "a", chance_of_playing: null }));
  assertEqual(nanXgi.score, 6);
  assertEqual(nanXgi.xgiKnown, false);
});

test("duplicated difficulty does not invent a double", function () {
  var scored = XI.xiScore(
    { form: 5, position: "MID",
      next_fixture: { difficulty: 2, difficulties: [2, 2],
                      count: 1 } }, null);
  assertEqual(scored.double, false);
  assertEqual(scored.score, 8);
});

test("duplicated squad row does not start twice", function () {
  var rows = formedSquad([5, 5, 5, 5, 5], [9, 5, 5, 5, 5], [5, 5, 5]);
  rows.push(JSON.parse(JSON.stringify(rows[7])));
  var pick = XI.pickXI(rows, [], null);
  var names = pick.starters.map(function (r) { return r.web_name; });
  assertEqual(names.filter(function (n) { return n === "MID1"; }).length, 1);
  assertEqual(pick.starters.length, 11);
});

test("corrupt rows and counts do not crash the picker", function () {
  assertEqual(XI.isLegalFormation(null), false);
  assertEqual(XI.formationLabel("x"), "—");
  assertEqual(XI.countsOf([null, { position: "MID" }]).mid, 1);
  assertEqual(XI.annotateRows(null, null).length, 0);
});

test("fractional formation and negated injury status", function () {
  assertEqual(XI.isLegalFormation(
    { gk: 1, def: 3.5, mid: 3.5, fwd: 3 }), false);
  var row = { web_name: "A", team_short: "X", position: "MID",
              form: 5, status: "Not injured — available",
              next_fixture: { opponent: "Y", home: true,
                              difficulty: 3 } };
  assertEqual(XI.xiScore(row, null).injured, false);
  var boolRow = { web_name: "B", team_short: "X", position: "MID",
                  form: true, status: "available",
                  next_fixture: { opponent: "Y", home: "false",
                                  difficulty: true } };
  /* A fixture with a corrupt difficulty is still a fixture:
   * unknown difficulty counts as average (captain.py), it
   * does not bench him as a blank. */
  assertEqual(XI.xiScore(boolRow, { congested: "false" }).blank, false);
  assertEqual(XI.xiScore(boolRow, null).difficulty, 3);
});


test("ruled-out flag vetoes whatever the news wording", function () {
  // "Illness" / "Ineligible" / "Personal reasons" contain
  // none of the words the status-text check looks for, so a
  // ruled-out player started at full score.
  ["Illness", "Ineligible to face parent club",
   "Personal reasons"].forEach(function (status) {
    var row = { web_name: "A", team_short: "X", position: "MID",
                form: 5, status: status,
                next_fixture: { opponent: "Y", home: true,
                                difficulty: 3, difficulties: [3],
                                count: 1 } };
    var scout = { name: "A", team: "X", status: "i",
                  chance_of_playing: null, xgi90_shrunk: 0.5,
                  minutes: 900, yellow_cards: 0, red_cards: 0 };
    assertEqual(XI.xiScore(row, scout).injured, true);
    assertEqual(XI.xiScore(row, scout).score, 0);
    // The same flag with a published chance is a doubt.
    scout.chance_of_playing = 50;
    assertEqual(XI.xiScore(row, scout).injured, false);
  });
});

test("shrunk form scores, not the cameo's raw form", function () {
  var row = { web_name: "Cameo", team_short: "X", position: "MID",
              form: 10, status: "available",
              next_fixture: { opponent: "Y", home: true,
                              difficulty: 3 } };
  var scout = { name: "Cameo", team: "X", status: "a",
                form_shrunk: 3.6, xgi90_shrunk: 0.5,
                minutes: 90, yellow_cards: 0, red_cards: 0 };
  var proven = XI.xiScore(
    { web_name: "Proven", team_short: "X", position: "MID",
      form: 5, status: "available",
      next_fixture: row.next_fixture },
    { name: "Proven", team: "X", status: "a", form_shrunk: 5,
      xgi90_shrunk: 0.5, minutes: 900, yellow_cards: 0,
      red_cards: 0 });
  assert(XI.xiScore(row, scout).score < proven.score,
    "90-minute form 10 must not outscore proven form 5");
});

test("four difficulties do not invent a quadruple gameweek", function () {
  var scored = XI.xiScore(
    { form: 5, position: "MID",
      next_fixture: { difficulty: 2, difficulties: [2, 2, 2, 2] } },
    null);
  assertEqual(scored.score, 24);
});

test("captain is name plus club, and all 15 doubles him", function () {
  // Two Silvas: the injured one listed first used to bench
  // the armband as "injured" while the fit captain started,
  // and the Bench Boost all-15 total left out his extra copy.
  var rows = formedSquad([5, 5, 5, 5, 5], [5, 5, 5, 5, 5],
    [5, 5, 5]);
  rows[12] = squadRow("Silva", "AAA", "FWD", 2, 5,
    { status: "injured" });
  rows[13] = squadRow("Silva", "BBB", "FWD", 9, 1);
  var pick = XI.pickXI(rows, [], "Silva", "BBB");
  assertEqual(pick.captainBenched, null);
  assert(pick.starters.some(function (r) {
    return r.web_name === "Silva" && r.team_short === "BBB";
  }), "fit Silva starts");
  assertEqual(pick.captainExtra, 16.7);
  assert(Math.abs(pick.all15Total -
    (pick.total + pick.benchTotal + pick.captainExtra)) <= 0.11,
    "all 15 includes the captain's extra copy");
  var view = XI.applyXiOverrides(pick, [], "Silva", "BBB");
  assertEqual(view.all15Total, pick.all15Total);
  // The namesake is not swap-protected; the captain is.
  var namesake = pick.bench.find(function (r) {
    return r.web_name === "Silva";
  });
  assert(namesake, "injured Silva is benched");
  assertEqual(XI.isCaptainRow(namesake, "Silva", "BBB"), false);
});

test("duplicated pool row does not bench a fit player", function () {
  var row = squadRow("Star", "AAA", "MID", 5, 2);
  var fit = { name: "Star", team: "AAA", status: "a",
    chance_of_playing: 100, xgi90_shrunk: 1, form_shrunk: 8,
    next_fixture: { difficulty: 2, difficulties: [2], count: 1 } };
  var stale = { name: "Star", team: "AAA", status: "i",
    chance_of_playing: null, xgi90_shrunk: 0, form_shrunk: 0,
    next_fixture: null };
  var ann = XI.annotateRows([row], [fit, stale]);
  assertEqual(ann[0].xiInjured, false);
  assert(ann[0].xiScore > 0, "fit copy scores");
});

test("reason quotes the shrunk form the score used", function () {
  var row = squadRow("Cameo", "AAA", "MID", 10, 2);
  var scored = XI.xiScore(row,
    { name: "Cameo", team: "AAA", status: "a", form_shrunk: 2,
      xgi90_shrunk: 0.1 });
  assert(XI.xiReason(row, scored).indexOf("form 2.0") !== -1,
    XI.xiReason(row, scored));
});

test("formation choice compares raw totals, not rounded ones", function () {
  // 4-4-2 beats 4-5-1 by 0.008; comparing the later raw total
  // against the stored total rounded to 0.1 let the worse
  // formation replace the better one.
  var rows = formedSquad([8, 8, 8, 8, 0], [8, 8, 8, 8, 5.5832],
    [8, 5.5912, 0]);
  var pick = XI.pickXI(rows, [], null, null);
  assertEqual(pick.formation, "4-4-2");
  assert(pick.starters.some(function (r) {
    return r.web_name === "FWD2";
  }), "second forward starts");
  assert(pick.bench.some(function (r) {
    return r.web_name === "MID5";
  }), "fifth midfielder is benched");
});

test("corrupt difficulty counts as average, not easiest", function () {
  var scored = XI.xiScore({
    web_name: "A", position: "MID", form: 5, status: "available",
    next_fixture: { opponent: "X", home: true, difficulty: 0 },
  }, null);
  assertEqual(scored.difficulty, 3);
  assertEqual(scored.blank, false);
});

test("negative xGC is not a certain clean sheet", function () {
  var row = {
    web_name: "A", position: "DEF", form: 5, status: "available",
    next_fixture: { opponent: "X", home: true, difficulty: 3 },
  };
  var corrupt = XI.xiScore(row, { status: "a", xgc90_shrunk: -5 });
  var unknown = XI.xiScore(row, { status: "a" });
  assertEqual(corrupt.scoreRaw, unknown.scoreRaw);
});

test("player identity folds name spellings", function () {
  assertEqual(
    XI.keyOf({ web_name: "Ødegaard", team_short: "ars" }),
    XI.keyOf({ web_name: "Odegaard", team_short: "ARS" }));
  assertEqual(XI.isCaptainRow(
    { web_name: "Odegaard", team_short: "ARS" },
    "Ødegaard", "ARS"), true);
});

test("annotateRows finds the pool row for a squad player", function () {
  // The pool lookup keyed raw "Ødegaard|ARS" against the
  // folded "odegaard|ARS", so no squad player ever matched
  // his pool row: xGI, shrunk form and the injury flag
  // silently never reached the XI score.
  var row = squadRow("Ødegaard", "ARS", "MID", 5, 3);
  var ann = XI.annotateRows([row], [{
    name: "Ødegaard", team: "ARS", status: "a",
    chance_of_playing: 100, xgi90_shrunk: 0.9, form_shrunk: 5,
    minutes: 900, yellow_cards: 0, red_cards: 0,
  }]);
  assert(ann[0].xiReason.indexOf("0.90 xGI/90") !== -1,
    ann[0].xiReason);
  var hurt = XI.annotateRows([row], [{
    name: "Odegaard", team: "ars", status: "i",
    chance_of_playing: null, xgi90_shrunk: 0.9,
  }]);
  assertEqual(hurt[0].xiInjured, true);
});

test("status and position case do not change the XI score", function () {
  var row = squadRow("Salah", "LIV", "MID", 5, 3);
  var pool = { status: "a", chance_of_playing: 100,
    xgi90_shrunk: 0.5, form_shrunk: 5, minutes: 900,
    yellow_cards: 0, red_cards: 0 };
  var fit = XI.xiScore(row, pool);
  assertEqual(XI.xiScore(row,
    Object.assign({}, pool, { status: " A " })).scoreRaw,
    fit.scoreRaw);
  var defRow = squadRow("Wall", "ARS", "def", 5, 3);
  var defPool = Object.assign({}, pool, { xgc90_shrunk: 0 });
  assertEqual(XI.xiScore(defRow, defPool).scoreRaw,
    XI.xiScore(squadRow("Wall", "ARS", "DEF", 5, 3),
      defPool).scoreRaw);
});


test("position case does not empty the XI picker", function () {
  var rows = [];
  [["gk", 2], ["def", 5], ["mid", 5], ["fwd", 3]]
    .forEach(function (pair) {
      for (var i = 0; i < pair[1]; i++) {
        rows.push(squadRow(pair[0] + i, "ARS", pair[0], 5, 3));
      }
    });
  var pick = XI.pickXI(rows, [], null, null);
  assert(pick && pick.starters.length === 11,
    "legal squad in lowercase positions picks an XI");
  assertEqual(XI.countsOf(rows).gk, 2);
});

test("apostrophe, dash and lookalike names are one man", function () {
  assertEqual(XI.keyOf({ web_name: "O\u2018Neil", team_short: "ARS" }),
    XI.keyOf({ web_name: "O'Neil", team_short: "ARS" }));
  assertEqual(XI.keyOf({ web_name: "Jean\u2014Pierre", team_short: "ARS" }),
    XI.keyOf({ web_name: "Jean-Pierre", team_short: "ARS" }));
  assertEqual(XI.keyOf({ web_name: "Pedrinh\u043e", team_short: "ARS" }),
    XI.keyOf({ web_name: "Pedrinho", team_short: "ARS" }));
});

test("detailed positions count towards the XI", function () {
  var rows = [
    { web_name: "G1", team_short: "ARS", position: "Goal Keeper" },
    { web_name: "D1", team_short: "CHE", position: "CB" },
    { web_name: "M1", team_short: "LIV", position: "CDM" },
    { web_name: "F1", team_short: "MCI", position: "ST" }];
  var counts = XI.countsOf(rows);
  assertEqual(counts.gk, 1);
  assertEqual(counts.def, 1);
  assertEqual(counts.mid, 1);
  assertEqual(counts.fwd, 1);
});

test("junior, comma, camel and club spellings are one player", function () {
  assertEqual(XI.keyOf({ web_name: "Vinicius Jr", team_short: "Arsenal FC" }),
    XI.keyOf({ web_name: "Vinícius Júnior", team_short: "ARS" }));
  assertEqual(XI.keyOf({ web_name: "Yamal, Lamine", team_short: "Man City" }),
    XI.keyOf({ web_name: "Lamine Yamal", team_short: "MCI" }));
  assertEqual(XI.isCaptainRow(
    { web_name: "Salah", team_short: "Liverpool FC" }, "Salah", "LIV"), true);
});

test("qualified status spellings flag like their bare twins", function () {
  var row = squadRow("A", "ARS", "MID", 5, 3);
  var out = XI.annotateRows([row],
    [scoutRow("A", "ARS", "MID", 0.5, 3,
      { status: "will miss out" })]);
  assertEqual(out[0].xiInjured, true);
  var doubt = XI.annotateRows([row],
    [scoutRow("A", "ARS", "MID", 0.5, 3,
      { status: "serious doubt" })]);
  assertEqual(doubt[0].xiInjured, false);
  assertEqual(doubt[0].xiDoubtful, true);
});

test("temporal status qualifiers flag like bare twins", function () {
  var row = squadRow("A", "ARS", "MID", 5, 3);
  var out = XI.annotateRows([row],
    [scoutRow("A", "ARS", "MID", 0.5, 3,
      { status: "sidelined until January" })]);
  assertEqual(out[0].xiInjured, true);
  var doubt = XI.annotateRows([row],
    [scoutRow("A", "ARS", "MID", 0.5, 3,
      { status: "doubtful for Saturday" })]);
  assertEqual(doubt[0].xiInjured, false);
  assertEqual(doubt[0].xiDoubtful, true);
  var fit = XI.annotateRows([row],
    [scoutRow("A", "ARS", "MID", 0.5, 3,
      { status: "fit for Saturday" })]);
  assertEqual(fit[0].xiInjured, false);
  assertEqual(fit[0].xiDoubtful, false);
});

test("ban risk is not a ban and absence vetoes", function () {
  var row = squadRow("A", "ARS", "MID", 5, 3);
  ["one yellow from ban", "close to a ban",
   "fitness test passed"].forEach(function (status) {
    var fit = XI.annotateRows([row],
      [scoutRow("A", "ARS", "MID", 0.5, 3, { status: status })]);
    assertEqual(fit[0].xiInjured, false, status);
    assertEqual(fit[0].xiDoubtful, false, status);
  });
  ["will not feature", "absence confirmed",
   "departed for Chelsea"].forEach(function (status) {
    var out = XI.annotateRows([row],
      [scoutRow("A", "ARS", "MID", 0.5, 3, { status: status })]);
    assertEqual(out[0].xiInjured, true, status);
  });
});

test("no-part vetoes, just back doubts, return is fit",
  function () {
  var row = squadRow("A", "ARS", "MID", 5, 3);
  ["won't play", "absence", "will play no part",
   "two match suspension"].forEach(function (status) {
    var out = XI.annotateRows([row],
      [scoutRow("A", "ARS", "MID", 0.5, 3, { status: status })]);
    assertEqual(out[0].xiInjured, true, status);
  });
  ["just back from injury", "late decision"]
    .forEach(function (status) {
      var doubt = XI.annotateRows([row],
        [scoutRow("A", "ARS", "MID", 0.5, 3,
          { status: status })]);
      assertEqual(doubt[0].xiInjured, false, status);
      assertEqual(doubt[0].xiDoubtful, true, status);
    });
  ["ban appeal won", "return from suspension",
   "available despite knock"].forEach(function (status) {
    var fit = XI.annotateRows([row],
      [scoutRow("A", "ARS", "MID", 0.5, 3, { status: status })]);
    assertEqual(fit[0].xiInjured, false, status);
    assertEqual(fit[0].xiDoubtful, false, status);
  });
});

test("round59 captain position, bench size and fixture count", function () {
  var squad = formedSquad([5, 5, 5, 5, 5], [5, 5, 5, 5, 5],
    [5, 5, 5]);
  // A captain whose position spelling is unknown crashed the
  // picker instead of simply not forcing him in.
  var weird = squad.concat([
    squadRow("Winger1", "ARS", "Winger", 10, 3)]);
  assert(XI.pickXI(weird, [], "Winger1", "ARS") !== null);
  // A 16th row inflated the bench and the Bench Boost total:
  // the bench is four (three outfield plus the keeper).
  var sixteen = squad.concat([
    squadRow("Extra", "ARS", "MID", 10, 3)]);
  var pick = XI.pickXI(sixteen, [], null, null);
  assertEqual(pick.bench.length, 4);
  assertEqual(pick.bench.filter(function (r) {
    return r.position === "GK"; }).length, 1);
  // Fixture count 0 with a difficulties list scored a double
  // gameweek for a player with no fixture at all.
  var blank = XI.xiScore(
    squadRow("A", "ARS", "MID", 5, null, {
      next_fixture: { opponent: "CHE", home: true,
        difficulty: 2, difficulties: [2, 2], count: 0 } }),
    scoutRow("A", "ARS", "MID", 0.5, 3));
  assertEqual(blank.blank, true);
  assertEqual(blank.scoreRaw, 0);
  // Corrupt ease priced difficulty -93 in the reason line.
  var ease = XI.xiScore(
    squadRow("B", "ARS", "MID", 5, null, { isNew: true }),
    scoutRow("B", "ARS", "MID", 0.5, 99));
  assert(ease.difficulty >= 1 && ease.difficulty <= 5,
    "difficulty " + ease.difficulty);
});

test("round60 namesakes at one club are two players", function () {
  // Name-plus-club keying dropped the second Silva from the
  // squad and scored the first with whichever pool row won.
  var rows = [
    squadRow("Silva", "MCI", "DEF", 2, 3, { id: 1 }),
    squadRow("Silva", "MCI", "MID", 9, 3, { id: "02" }),
  ];
  var pool = [
    scoutRow("Silva", "MCI", "DEF", 0.1, 3,
      { id: 1, form: 2, form_shrunk: 2, xgi90_shrunk: 0.1 }),
    scoutRow("Silva", "MCI", "MID", 1.2, 3,
      { id: 2, form: 9, form_shrunk: 9, xgi90_shrunk: 1.2 }),
  ];
  var annotated = XI.annotateRows(rows, pool);
  assertEqual(annotated.length, 2);
  assert(annotated[1].xiScore > annotated[0].xiScore,
    "midfield Silva keeps his own pool row");
  assertEqual(XI.isCaptainRow(rows[1], "Silva", "MCI", 2), true);
  assertEqual(XI.isCaptainRow(rows[0], "Silva", "MCI", 2), false);
  // No id anywhere keeps the older name-plus-club behaviour.
  assertEqual(XI.annotateRows(
    [squadRow("Silva", "MCI", "DEF", 2, 3)], pool).length, 1);
});

test("defensive contributions score in the XI, unknown does not", function () {
  var row = squadRow("Wall", "AAA", "DEF", 3.0, 3);
  var none = XI.xiScore(row, { xgi90: 0.1, status: "a" });
  var hit = XI.xiScore(row, { xgi90: 0.1, status: "a",
    defcon90_shrunk: 10.4 });
  var gk = XI.xiScore(squadRow("Keeper", "AAA", "GK", 3.0, 3),
    { xgi90: 0.1, status: "a", defcon90_shrunk: 10.4 });
  assert(hit.scoreRaw > none.scoreRaw + 1,
    "threshold route must score");
  assertEqual(gk.scoreRaw, none.scoreRaw);
});

test("unavailable does not displace a fit player", function () {
  // Both keepers injured re-admitted every injured player
  // at score 0: an injured defender displaced a fit
  // defender whose card deduction took him negative, and
  // was labelled forced when a legal XI without him
  // existed. Bench order had the same inversion.
  function row(id, name, pos, form, extra) {
    return squadRow(name, "ARS", pos, form, 5,
      Object.assign({ id: id }, extra || {}));
  }
  var rows = [
    row(1, "GK1", "GK", 5, { status: "Hamstring injury" }),
    row(2, "GK2", "GK", 5, { status: "Hamstring injury" }),
    row(10, "DEFgood0", "DEF", 8), row(11, "DEFgood1", "DEF", 8),
    row(12, "DEFgood2", "DEF", 8), row(13, "DEFfitneg", "DEF", 0),
    row(14, "DEFinj", "DEF", 8, { status: "Hamstring injury" }),
  ];
  for (var i = 0; i < 5; i++) rows.push(row(20 + i, "MID" + i, "MID", 0));
  for (var j = 0; j < 3; j++) rows.push(row(30 + j, "FWD" + j, "FWD", 8));
  var scout = [13, 20, 21, 22, 23, 24].map(function (id) {
    return { id: id, name: "x", team: "ARS", status: "a",
      minutes: 900, yellow_cards: 20, red_cards: 0,
      form_shrunk: 0, xgi90_shrunk: 0 };
  });
  var pick = XI.pickXI(rows, scout, null, null, null);
  var starters = pick.starters.map(function (r) { return r.web_name; });
  assert(starters.indexOf("DEFfitneg") !== -1, starters.join(","));
  assertEqual(starters.indexOf("DEFinj"), -1);
  assertEqual(pick.forcedStarters.join(","), "GK1 (unavailable)");
  var bench = pick.bench.map(function (r) { return r.web_name; });
  assert(bench.indexOf("DEFinj") > bench.indexOf("MID3"), bench.join(","));
  // Identity folds mirror config.normalize_name.
  assertEqual(XI.keyOf({ web_name: "Constructor", team_short: "ARS" }),
    "constructor|ARS");
  assertEqual(
    XI.keyOf({ web_name: "Pedrin\u200bho", team_short: "ARS" }),
    XI.keyOf({ web_name: "Pedrinho", team_short: "ARS" }));
  assertEqual(
    XI.keyOf({ web_name: "StJohn", team_short: "ARS" }),
    XI.keyOf({ web_name: "Saint John", team_short: "ARS" }));
});

test("hex and array ids are not player ids", function () {
  assertEqual(XI.identityKey({ id: 7, web_name: "A", team_short: "ARS" }), "id:7");
  assertEqual(XI.identityKey({ id: "07", web_name: "A", team_short: "ARS" }), "id:7");
  assert(XI.identityKey({ id: "0x7", web_name: "A", team_short: "ARS" }) !== "id:7");
  assert(XI.identityKey({ id: [7], web_name: "A", team_short: "ARS" }) !== "id:7");
});

test("tab and newline name parts fold like spaces", function () {
  // Python's split() reads any whitespace; the JS fold
  // split on a plain space, so "Vinicius\tJr" keyed
  // apart from "Vinicius Jr" and the Jr fold missed.
  assertEqual(
    XI.keyOf({ web_name: "Vinicius\tJr", team_short: "RMA" }),
    XI.keyOf({ web_name: "Vinicius Jr", team_short: "RMA" }));
  assertEqual(
    XI.keyOf({ web_name: "Vinicius\nJr", team_short: "RMA" }),
    XI.keyOf({ web_name: "Vinicius Junior", team_short: "RMA" }));
});

test("a positionless row takes no bench slot", function () {
  // A corrupt "WINGER" row counted as an outfield sub,
  // displaced a real bench player and inflated the
  // Bench Boost total.
  var rows = formedSquad([5, 5, 5, 5, 1], [5, 5, 5, 5, 1],
                         [5, 5, 1]);
  var base = XI.pickXI(rows, [], null, null, null);
  rows.push(squadRow("GHOST", "AAA", "WINGER", 99, 3));
  var pick = XI.pickXI(rows, [], null, null, null);
  assertEqual(pick.bench.map(function (r) {
    return r.web_name;
  }).join(","), base.bench.map(function (r) {
    return r.web_name;
  }).join(","));
  assertEqual(pick.all15Total, base.all15Total);
});

test("zero, negative and other-script ids are identity", function () {
  // Rejecting them keyed one man by name beside his id
  // row, so he could start twice (mirror of scout.py).
  assertEqual(XI.identityKey({ id: 0, web_name: "A", team_short: "ARS" }), "id:0");
  assertEqual(XI.identityKey({ id: "0", web_name: "B", team_short: "ARS" }), "id:0");
  assertEqual(XI.identityKey({ id: "\u0661\u0662", web_name: "A", team_short: "ARS" }), "id:12");
  assertEqual(XI.identityKey({ id: -3, web_name: "A", team_short: "ARS" }), "id:-3");
  assertEqual(
    XI.keyOf({ web_name: "\u039d\u03af\u03ba\u03bf\u03c2", team_short: "ARS" }),
    XI.keyOf({ web_name: "\u039d\u03b9\u03ba\u03bf\u03c3", team_short: "ARS" }));
  assertEqual(XI.posOf("Box-to-Box Midfielder"), "MID");
});

test("xi reason names the chance and the benching flag", function () {
  // A 25% doubt and a 75% doubt read identically while
  // their scores differed threefold, and a "two match
  // ban" / bare "s" read as plain "Unavailable".
  function row(status) {
    return { web_name: "A", team_short: "AAA",
      position: "MID", form: 5, status: status,
      next_fixture: { opponent: "X", home: true,
        difficulty: 2, difficulties: [2], count: 1 } };
  }
  function reason(status, chance) {
    var scored = XI.xiScore(row(status), {
      status: status, chance_of_playing: chance,
      form_shrunk: 5, xgi90_shrunk: 0.5, minutes: 900 });
    return XI.xiReason(row(status), scored);
  }
  assert(reason("d", 25).indexOf(
    "doubtful (25% chance) — marked down") !== -1,
    reason("d", 25));
  assertEqual(reason("s", null), "Suspended — benched");
  assertEqual(reason("two match ban", null),
    "Suspended — benched");
  assertEqual(reason("n", null), "Not in the squad — benched");
  assertEqual(reason("a", 0),
    "0% chance of playing — benched");
});

test("bench boost adds all four bench scores to the model total", function () {
  var plain = XI.pickXI(gw13Squad(), [], "Wirtz", 2);
  var boosted = XI.pickXI(gw13Squad(), [], "Wirtz", 2, { benchBoost: true });
  assertEqual(boosted.benchBoost, true);
  assert(boosted.benchTotal > 0, "bench has a score");
  assertEqual(
    Math.round((boosted.total - plain.total) * 10) / 10,
    boosted.benchTotal
  );
  // Same XI either way, and swaps keep the bench in the total.
  assertEqual(names(boosted.starters).join(","), names(plain.starters).join(","));
  var swapped = XI.applyXiOverrides(boosted, [], "Wirtz");
  assertEqual(swapped.total, boosted.total);
  assertEqual(swapped.benchBoost, true);
});

test("triple captain bonus is twice the captain score on top of the XI", function () {
  var normal = XI.pickXI(gw13Squad(), [], "Wirtz", 2);
  var triple = XI.pickXI(gw13Squad(), [], "Wirtz", 3);
  var wirtz = normal.starters.find(function (r) { return r.web_name === "Wirtz"; });
  assertEqual(normal.captainBonus, wirtz.xiScore);
  assertEqual(triple.captainBonus, Math.round(wirtz.xiScore * 2 * 10) / 10);
  assertEqual(
    Math.round((triple.total - normal.total) * 10) / 10,
    wirtz.xiScore
  );
});


test("vice-captain takes the multiplier only if the captain plays no minutes", function () {
  var rows = gw13Squad();
  var normal = XI.pickXI(rows, [], "Wirtz", 3, { viceName: "Evanilson" });
  assertEqual(normal.armbandName, "Wirtz");
  var wirtz = normal.starters.find(function (r) { return r.web_name === "Wirtz"; });
  assertEqual(normal.captainBonus, Math.round(wirtz.xiScore * 2 * 10) / 10);
  var fallback = XI.pickXI(rows, [], "Wirtz", 3, { viceName: "Evanilson", captainMinutes: 0 });
  assertEqual(fallback.armbandName, "Evanilson");
  var evanilson = fallback.starters.find(function (r) { return r.web_name === "Evanilson"; });
  assert(evanilson, "vice starts");
  assertEqual(fallback.captainBonus, Math.round(evanilson.xiScore * 2 * 10) / 10);
  // Vice cannot be swapped out, and no swaps are offered for them.
  assertEqual(XI.eligibleSwaps(normal, evanilson, "Wirtz", "Evanilson").length, 0);
  var benchFwd = normal.bench.find(function (r) { return r.position === "FWD"; });
  if (benchFwd) {
    var swapped = XI.applyXiOverrides(normal, [
      { out: "Evanilson", outTeam: "BOU", in: benchFwd.web_name, inTeam: benchFwd.team_short },
    ], "Wirtz", "Evanilson");
    assertEqual(swapped.applied.length, 0);
    assert(names(swapped.starters).indexOf("Evanilson") !== -1, "vice stays");
  }
});


console.log("\n" + passes + " passed, " + failures + " failed");
process.exit(failures ? 1 : 0);

test("transfer hits are subtracted from the model total", function () {
  var plain = XI.pickXI(gw13Squad(), [], "Wirtz", 2);
  var hit = XI.pickXI(gw13Squad(), [], "Wirtz", 2, { pointsCost: 8 });
  assertEqual(hit.pointsCost, 8);
  assertEqual(Math.round((plain.total - hit.total) * 10) / 10, 8);
  var swapped = XI.applyXiOverrides(hit, [], "Wirtz");
  assertEqual(swapped.total, hit.total);
  assertEqual(swapped.pointsCost, 8);
});

console.log("\n" + passes + " passed, " + failures + " failed");
process.exit(failures ? 1 : 0);

