/* Tests for loading another manager's team (docs/foreign.js).
 * Run: node tests/test_foreign.js — no dependencies.
 * The fetch tests use a fake fetch function returning canned proxy
 * responses; no real network is used. The build tests use a small
 * player pool that mirrors the real GW13 state.
 */
"use strict";

var F = require("../docs/foreign.js");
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

var asyncTests = [];
function asyncTest(name, fn) {
  asyncTests.push([name, fn]);
}

function assert(cond, msg) {
  if (!cond) throw new Error(msg || "assertion failed");
}

function assertEqual(a, b, msg) {
  if (a !== b) throw new Error((msg || "not equal") + ": " + a + " !== " + b);
}

/* ---------- Fake player pool ---------- */

function player(id, name, team, position, price, form, xgi90, minutes, status) {
  return {
    id: id,
    name: name,
    team: team,
    position: position,
    price: price,
    points: 60,
    form: form,
    value: 0.8,
    ease: 3.0,
    xgi90: xgi90,
    ict_per_game: 10,
    score: 30,
    status: status || "a",
    news: status === "d" ? "Ankle injury - 75% chance of playing" : "",
    congested: false,
    blank: false,
    minutes: minutes == null ? 270 : minutes,
    reason: name + " — form " + form.toFixed(1),
    next_fixture: { opponent: "SUN", home: true, difficulty: 2, kickoff: "2026-12-02T19:30:00Z", event: 13 },
  };
}

/* Tehj's 15, in picks order. */
var SQUAD = [
  player(1, "Verbruggen", "BHA", "GK", 4.8, 3.3, 0.0),
  player(2, "Bentley", "COV", "GK", 3.9, 0.0, 0.0),
  player(3, "Calafiori", "ARS", "DEF", 5.9, 3.2, 0.1),
  player(4, "Muharemović", "LEE", "DEF", 5.2, 6.7, 0.15),
  player(5, "Vuskovic", "BHA", "DEF", 5.4, 4.3, 0.1, 270, "d"),
  player(6, "Van Hecke", "TOT", "DEF", 5.3, 8.0, 0.22),
  player(7, "Thomas", "COV", "DEF", 4.0, 1.3, 0.05),
  player(8, "Wirtz", "LIV", "MID", 7.6, 9.0, 0.47),
  player(9, "Groß", "BHA", "MID", 6.4, 5.3, 0.2),
  player(10, "Tavernier", "BOU", "MID", 6.8, 7.0, 0.3),
  player(11, "Rogers", "CHE", "MID", 8.3, 3.0, 0.25),
  player(12, "Barnes", "NEW", "MID", 6.0, 5.0, 0.2),
  player(13, "Haaland", "MCI", "FWD", 15.7, 4.3, 0.6),
  player(14, "N.Jackson", "AVL", "FWD", 7.3, 6.0, 0.52),
  player(15, "Evanilson", "BOU", "FWD", 6.7, 7.3, 0.4),
];

/* Extra pool players, for replacements. */
var POOL = [
  player(16, "Ajer", "BRE", "DEF", 4.5, 7.3, 0.12),
  player(17, "Robertson", "TOT", "DEF", 4.3, 5.5, 0.26),
  player(18, "Justin", "LEE", "DEF", 4.6, 6.3, 0.18),
  player(19, "McBurnie", "HUL", "FWD", 5.5, 9.8, 0.5),
  player(20, "Barry", "EVE", "FWD", 5.7, 6.0, 0.4),
  player(21, "Sels", "NFO", "GK", 5.0, 6.0, 0.0),
  player(22, "Youth", "ARS", "MID", 4.5, 2.0, 0.1, 45),
  player(23, "Crook", "MCI", "FWD", 6.0, 5.0, 0.3, 270, "i"),
];

function fakeData() {
  return {
    meta: {
      generated_at: "2026-11-30T16:00:00+00:00",
      current_gameweek: 12,
      next_gameweek: 13,
      next_deadline: "2026-12-01T18:30:00Z",
      team_source: "live",
      notes: [],
    },
    team: { rows: [], squad_value: 0, bank: 3.3, total_value: 0, free_transfers: 2, chips: {} },
    scout: [],
    captain: { squad: [], pool: [] },
    transfers: [],
    fixtures: { best: [], worst: [], blanks: [], doubles: [] },
    players: SQUAD.concat(POOL),
  };
}

function fakeHistory() {
  var events = [
    [1, 1, 0], [2, 0, 0], [3, 0, 0], [4, 1, 0], [5, 0, 0], [6, 0, 0],
    [7, 0, 0], [8, 0, 0], [9, 4, 0], [10, 0, 0], [11, 0, 0], [12, 3, 0],
  ];
  return {
    current: events.map(function (e) {
      return { event: e[0], event_transfers: e[1], event_transfers_cost: e[2] };
    }),
    chips: [
      { name: "freehit", event: 4 },
      { name: "wildcard", event: 6 },
    ],
  };
}

function fakeEntryData(entryId, pickIds) {
  return {
    picks: {
      picks: pickIds.map(function (id, i) {
        return {
          element: id,
          position: i + 1,
          is_captain: id === 8,
          is_vice_captain: id === 13,
        };
      }),
    },
    entry: { id: entryId, last_deadline_bank: 33 },
    history: fakeHistory(),
  };
}

/* ---------- Entry ID validation ---------- */

test("validateEntryId accepts a plain number", function () {
  var r = F.validateEntryId("522419");
  assert(r.ok, "should be ok");
  assertEqual(r.id, 522419);
});

test("validateEntryId trims whitespace", function () {
  assertEqual(F.validateEntryId(" 522419 ").id, 522419);
});

test("validateEntryId rejects text and blanks", function () {
  assert(!F.validateEntryId("abc").ok, "abc should fail");
  assert(!F.validateEntryId("").ok, "empty should fail");
  assert(!F.validateEntryId("12.5").ok, "decimal should fail");
});

/* ---------- Chips and free transfers ---------- */

test("deriveChips reads used chips from history", function () {
  var chips = F.deriveChips(fakeHistory());
  assertEqual(chips.free_hit, "used GW4");
  assertEqual(chips.wildcard, "used GW6");
  assertEqual(chips.bench_boost, "available");
  assertEqual(chips.triple_captain, "available");
  // Second set from GW20: first-half uses no longer spend chips.
  var second = F.deriveChips(fakeHistory(), 20);
  assertEqual(second.free_hit, "available");
  assertEqual(second.wildcard, "available");
  // Free Hit GW19 still blocks GW20 across the set boundary.
  var fh = F.deriveChips(
    { chips: [{ name: "freehit", event: 19 }] }, 20);
  assertEqual(fh.free_hit, "used GW19");
  assertEqual(F.deriveChips(
    { chips: [{ name: "freehit", event: 19 }] }, 21).free_hit,
    "available");
});

test("deriveFreeTransfers rebuilds the banked count", function () {
  assertEqual(F.deriveFreeTransfers(fakeHistory()), 2);
  assertEqual(F.deriveFreeTransfers({ current: [] }), 1);
  var quiet = { current: [1, 2, 3, 4, 5, 6].map(function (gw) {
    return { event: gw, event_transfers: 0, event_transfers_cost: 0 };
  }) };
  assertEqual(F.deriveFreeTransfers(quiet), 5);
  // GW1 is squad setup, not a transfer week: one free
  // transfer for GW2, two in GW3 if GW2 is rolled.
  assertEqual(F.deriveFreeTransfers({ current: [
    { event: 1, event_transfers: 0, event_transfers_cost: 0 },
  ] }), 1);
  assertEqual(F.deriveFreeTransfers({ current: [
    { event: 1, event_transfers: 0, event_transfers_cost: 0 },
    { event: 2, event_transfers: 0, event_transfers_cost: 0 },
  ] }), 2);
  // A mid-season joiner's first week is setup too:
  // skipping only GW1 banked him a second free
  // transfer for GW11 that config.py never gave him.
  assertEqual(F.deriveFreeTransfers({ current: [
    { event: 10, event_transfers: 0, event_transfers_cost: 0 },
  ] }, 11), 1);
  assertEqual(F.deriveFreeTransfers({ current: [
    { event: 10, event_transfers: 0, event_transfers_cost: 0 },
    { event: 11, event_transfers: 0, event_transfers_cost: 0 },
  ] }, 12), 2);
  // A duplicated gameweek row does not bank an extra transfer.
  assertEqual(F.deriveFreeTransfers({ current: [
    { event: 1, event_transfers: 0, event_transfers_cost: 0 },
    { event: 1, event_transfers: 0, event_transfers_cost: 0 },
  ] }), 1);
  // A negative transfer cost does not spend a banked transfer.
  assertEqual(F.deriveFreeTransfers({ current: [
    { event: 1, event_transfers: 0, event_transfers_cost: 0 },
    { event: 2, event_transfers: 1, event_transfers_cost: -4 },
  ] }), 1);
  // A history ending at GW16 read for GW19 banks GW17-18.
  var spentEach = { current: [] };
  for (var gw = 1; gw <= 16; gw++) {
    spentEach.current.push(
      { event: gw, event_transfers: 1, event_transfers_cost: 0 });
  }
  assertEqual(F.deriveFreeTransfers(spentEach, 19), 3);
  assertEqual(F.deriveFreeTransfers(spentEach, 17), 1);
  // Exotic count spellings are corrupt on both surfaces:
  // Number() read "0x2" as two spent transfers here while
  // Python read "1_0" as ten.
  ["0x2", "1_0"].forEach(function (spelling) {
    assertEqual(F.deriveFreeTransfers({ current: [
      { event: 1, event_transfers: 0, event_transfers_cost: 0 },
      { event: 2, event_transfers: spelling,
        event_transfers_cost: 0 },
    ] }, 3), 2, spelling);
  });
  // An exotic chance spelling does not un-veto an injured
  // player: Number() read "0x19" as a 25% chance.
  ["0x19", "2_5"].forEach(function (spelling) {
    var avail = F.availabilityFor(
      { status: "i", chance_of_playing: spelling });
    assertEqual(avail.vetoed, true, spelling);
    assertEqual(avail.availability, 0, spelling);
  });
  assertEqual(F.availabilityFor(
    { status: "i", chance_of_playing: "25" }).availability, 0.25);
  // A fractional transfer count is corrupt, not floored.
  assertEqual(F.deriveFreeTransfers({ current: [
    { event: 1, event_transfers: 0, event_transfers_cost: 0 },
    { event: 2, event_transfers: 2.9, event_transfers_cost: 0 },
  ] }), 2);
  // A Wildcard/Free Hit week keeps banked transfers.
  ["wildcard", "freehit"].forEach(function (chip) {
    assertEqual(F.deriveFreeTransfers({
      current: [1, 2, 3].map(function (gw) {
        return { event: gw, event_transfers: gw === 3 ? 10 : 0,
          event_transfers_cost: 0 };
      }),
      chips: [{ name: chip, event: 3 }],
    }), 2, chip);
  });
});

/* ---------- Building a foreign team ---------- */

test("buildForeignData builds the team from picks", function () {
  var data = fakeData();
  var foreign = F.buildForeignData(
    data,
    fakeEntryData(522419, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15])
  );
  assertEqual(foreign.team.rows.length, 15);
  assertEqual(foreign.team.bank, 3.3);
  assertEqual(foreign.team.free_transfers, 2);
  assertEqual(foreign.team.chips.free_hit, "used GW4");
  assertEqual(foreign.meta.team_source, "entry 522419");
  assertEqual(foreign.team.rows[7].web_name, "Wirtz");
  assert(foreign.team.rows[7].is_captain, "Wirtz should be captain");
  assertEqual(foreign.captain.squad[0].name, "Wirtz");
  assertEqual(foreign.transfers.length, 3);
  assert(foreign.transfers[0].options.length > 0, "top sell should have options");
});

test("buildForeignData ranks the formless player above the doubt as a sell", function () {
  var data = fakeData();
  var foreign = F.buildForeignData(
    data,
    fakeEntryData(522419, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15])
  );
  // Bentley (form 0.0) outranks Vuskovic (doubtful at 75% but
  // in form): availability scales the sell score by the chance
  // of playing instead of a flat doubtful bonus.
  assertEqual(foreign.transfers[0].sell_name, "Bentley");
});

test("sell ranking follows replacement gain, not sell case alone", function () {
  var data = fakeData();
  // Bentley (form 0) has the strongest sell case, but every
  // keeper scores the same, so his gain is 0. Give a DEF
  // replacement a much higher scout score and the DEF sell
  // must outrank him.
  data.players.forEach(function (p) {
    if (p.name === "Ajer") p.score = 60;
  });
  var foreign = F.buildForeignData(
    data,
    fakeEntryData(522419, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15])
  );
  assert(foreign.transfers[0].gain > 0, "top sell should have positive gain");
  assert(foreign.transfers[0].sell_name !== "Bentley",
    "form-0 keeper with no better replacement must not top the list");
});

test("transfer gain is value-free, not scout-score gain", function () {
  var data = fakeData();
  // Ajer's scout score is huge only through the value term:
  // his value-free transfer score is the worst in the pool,
  // so he must not head the plan as a replacement.
  data.players.forEach(function (p) {
    p.transfer_score = p.score;
    if (p.name === "Ajer") { p.score = 60; p.transfer_score = -99; }
  });
  var foreign = F.buildForeignData(
    data,
    fakeEntryData(522419, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15])
  );
  var names = [];
  foreign.transfers.forEach(function (t) {
    if (t.options.length) names.push(t.options[0].name);
  });
  assert(names.indexOf("Ajer") === -1,
    "cheapness alone must not head the transfer plan");
});

test("transfer shortlists keep headroom past the dedupe", function () {
  // Every sell wants the same targets in the same order.
  // Truncating each shortlist to three before dedupe left
  // the third sell with one option and dropped the rest;
  // each shown sell keeps three options, heads distinct.
  var data = fakeData();
  data.players.forEach(function (p) {
    p.position = "MID";
    p.price = 5.0;
    p.minutes = 900;
    p.status = "a";
    p.transfer_score = p.id <= 15 ? 0 : 100 - p.id;
    p.score = p.transfer_score;
  });
  var foreign = F.buildForeignData(
    data,
    fakeEntryData(522419, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15])
  );
  assertEqual(foreign.transfers.length, 3);
  foreign.transfers.forEach(function (t) {
    assertEqual(t.options.length, 3);
  });
  var heads = foreign.transfers.map(function (t) {
    return t.options[0].name;
  });
  assertEqual(new Set(heads).size, 3);
});

test("buildForeignData skips low-minute and injured replacements", function () {
  var data = fakeData();
  var foreign = F.buildForeignData(
    data,
    fakeEntryData(522419, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15])
  );
  var names = [];
  foreign.transfers.forEach(function (t) {
    t.options.forEach(function (o) { names.push(o.name); });
  });
  assert(names.indexOf("Youth") === -1, "45-minute player must not be suggested");
  assert(names.indexOf("Crook") === -1, "injured player must not be suggested");
});

test("buildForeignData works for a different entry", function () {
  var data = fakeData();
  var pickIds = [21, 2, 16, 4, 17, 6, 7, 19, 9, 10, 11, 12, 20, 14, 15];
  var foreign = F.buildForeignData(data, fakeEntryData(987654, pickIds));
  assertEqual(foreign.team.rows.length, 15);
  assertEqual(foreign.meta.team_source, "entry 987654");
  assertEqual(foreign.team.rows[0].web_name, "Sels");
  assertEqual(foreign.captain.squad[0].name, "McBurnie");
});

test("buildForeignData flags unmatched picks", function () {
  var data = fakeData();
  var foreign = F.buildForeignData(
    data,
    fakeEntryData(522419, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 99999])
  );
  assertEqual(foreign.team.rows.length, 14);
  assert(foreign.meta.notes.some(function (n) { return n.indexOf("1 player") !== -1; }), "should note the missing player");
});

/* ---------- Decisions stay separate per entry ---------- */

test("createStore scope keeps foreign decisions separate", function () {
  var backend = D.memoryBackend();
  var mine = D.createStore(backend);
  var theirs = D.createStore(backend, "entry987654");
  assertEqual(D.storageKey(13), "fpl-scout.decisions.v1.gw13");
  assertEqual(D.storageKey(13, "entry987654"), "fpl-scout.decisions.v1.gw13.entry987654");
  var d1 = D.emptyDecisions(13);
  d1.captain = "Wirtz";
  mine.save(d1);
  var d2 = D.emptyDecisions(13);
  d2.captain = "McBurnie";
  theirs.save(d2);
  assertEqual(mine.load(13).captain, "Wirtz");
  assertEqual(theirs.load(13).captain, "McBurnie");
});

/* ---------- Proxy fetch ---------- */

function proxyResponse(inner) {
  return {
    ok: true,
    json: function () {
      return Promise.resolve({ contents: JSON.stringify(inner), status: { url: "https://example.com" } });
    },
  };
}

function fakeFetchFor(entryId) {
  var picks = fakeEntryData(entryId, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15]);
  return function (url) {
    var decoded = decodeURIComponent(url);
    if (decoded.indexOf("/picks/") !== -1) {
      return Promise.resolve(proxyResponse(picks.picks));
    }
    if (decoded.indexOf("/history/") !== -1) {
      return Promise.resolve(proxyResponse(picks.history));
    }
    if (decoded.indexOf("/entry/" + entryId + "/") !== -1) {
      return Promise.resolve(proxyResponse(picks.entry));
    }
    return Promise.resolve(proxyResponse({ detail: "Not found." }));
  };
}

asyncTest("fetchEntryData parses the three proxy responses", async function () {
  var data = await F.fetchEntryData(522419, 12, fakeFetchFor(522419));
  assertEqual(data.picks.picks.length, 15);
  assertEqual(data.entry.id, 522419);
  assertEqual(data.entry.last_deadline_bank, 33);
  assertEqual(data.history.chips.length, 2);
});

asyncTest("fetchEntryData rejects an unknown entry", async function () {
  var fetchFn = function () {
    return Promise.resolve(proxyResponse({ detail: "Not found." }));
  };
  var failed = false;
  try {
    await F.fetchEntryData(1, 12, fetchFn);
  } catch (err) {
    failed = true;
    assert(err.message.indexOf("not found") !== -1, "should say not found");
  }
  assert(failed, "should have rejected");
});

asyncTest("fetchEntryData rejects when the proxy is down", async function () {
  var fetchFn = function () {
    return Promise.reject(new Error("network down"));
  };
  var failed = false;
  try {
    await F.fetchEntryData(522419, 12, fetchFn);
  } catch (err) {
    failed = true;
  }
  assert(failed, "should have rejected");
});

/* ---------- Runner ---------- */

test("availabilityFor: flag with chance discounted, unknown doubtful", function () {
  assertEqual(F.availabilityFor({ status: "i", chance_of_playing: 75 }).vetoed, false);
  assertEqual(F.availabilityFor({ status: "i", chance_of_playing: 75 }).availability, 0.75);
  assertEqual(F.availabilityFor({ status: "i" }).vetoed, true);
  assertEqual(F.availabilityFor({ status: "x" }).availability, 0.75);
  assertEqual(F.availabilityFor({ status: "a", chance_of_playing: 25 }).availability, 0.25);
  assertEqual(F.availabilityFor({ status: "a", chance_of_playing: 0 }).vetoed, true);
  assertEqual(F.availabilityFor({ status: "d", chance_of_playing: 0 }).vetoed, true);
  assertEqual(F.statusText({ status: "" }), "status unknown");
  assertEqual(F.statusText({ status: "x" }), "status unknown");
  // A boolean chance is corrupt, not 1%: it lifted the veto.
  assertEqual(F.availabilityFor(
    { status: "i", chance_of_playing: true }).vetoed, true);
  assertEqual(F.availabilityFor(
    { status: " a ", chance_of_playing: null }).availability, 1);
  // A missing/corrupt history is no chips and one free
  // transfer, not a crash.
  assertEqual(F.deriveChips(null, 19).bench_boost, "available");
  assertEqual(F.deriveChips({ chips: [null] }, 19).wildcard,
    "available");
  assertEqual(F.deriveFreeTransfers(null), 1);
});

test("duplicate chip rows and corrupt transfer counts", function () {
  assertEqual(F.deriveChips(
    { chips: [{ name: "wildcard", event: 10 },
              { name: "wildcard", event: 5 }] }, 19).wildcard,
    "used GW10");
  assertEqual(F.deriveFreeTransfers({
    current: [{ event: 1, event_transfers: "x",
                event_transfers_cost: 0 }], chips: [] }), 1);
});

test("corrupt entry data does not crash buildForeignData", function () {
  var out = F.buildForeignData(null, null);
  assertEqual(out.team.rows.length, 0);
  assertEqual(out.team.bank, 0);
  var out2 = F.buildForeignData(
    { players: [null], meta: null, captain: null },
    { entry: { id: 1, last_deadline_bank: "x" },
      picks: { picks: [null, { element: 99 }] }, history: null });
  assertEqual(out2.team.rows.length, 0);
  assertEqual(out2.meta.next_gameweek, undefined);
});

test("entry id zero and path-shaped ids are rejected before fetching", function () {
  assert(!F.validateEntryId("0").ok, "zero should fail");
  assert(!F.validateEntryId("000").ok, "000 should fail");
});
asyncTest("fetchEntryData validates its ids itself", async function () {
  var called = false;
  var fetchFn = function () { called = true; return Promise.reject(new Error("x")); };
  var rejected = false;
  try { await F.fetchEntryData("../../bootstrap-static", 12, fetchFn); }
  catch (err) { rejected = true; }
  assert(rejected && !called, "should reject without fetching");
});


test("available flag with a chance is not plain available", function () {
  assertEqual(F.statusText({ status: "a", chance_of_playing: 25,
    news: "Knock - 25% chance of playing" }),
    "25% chance of playing");
  assertEqual(F.statusText({ status: "a", chance_of_playing: null,
    news: "" }), "available");
});

test("corrupt gameweek does not hide a spent chip", function () {
  // NaN made every same-half comparison false and a spent
  // second-half Bench Boost read as available.
  [NaN, 99, "20", 20.5].forEach(function (gw) {
    assertEqual(F.deriveChips(
      { chips: [{ name: "bbench", event: 25 }] }, gw).bench_boost,
      "used GW25", String(gw));
  });
  // A chips field of the wrong shape is no chips, not a crash.
  assertEqual(F.deriveFreeTransfers({
    current: [{ event: 1, event_transfers: 0,
                event_transfers_cost: 0 }],
    chips: { wildcard: 1 } }), 1);
});

test("captain reason quotes the shrunk rates the score used", function () {
  var data = fakeData();
  data.players.forEach(function (p) {
    p.form_shrunk = 2.0;
    p.xgi90_shrunk = 0.17;
    p.minutes = 900;
    p.yellow_cards = 0;
    p.red_cards = 0;
    p.next_fixture = { opponent: "ARS", home: "false",
      difficulty: 3, difficulties: [3, 5, 4], count: 3 };
  });
  var foreign = F.buildForeignData(
    data,
    fakeEntryData(522419, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15])
  );
  var reason = foreign.captain.squad[0].reason;
  assert(reason.indexOf("form 2.0") !== -1, reason);
  assert(reason.indexOf("0.17 shrunk xGI/90") !== -1, reason);
  assert(reason.indexOf("(away)") !== -1, reason);
  assert(reason.indexOf("triple gameweek") !== -1, reason);
});

test("pick and pool id spellings are one player", function () {
  var data = fakeData();
  data.players = data.players.slice();
  data.players[0] = Object.assign({}, data.players[0], { id: "01" });
  var entry = fakeEntryData(1, ["+1", 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15]);
  var foreign = F.buildForeignData(data, entry);
  assertEqual(foreign.team.rows.length, 15);
});

test("negative xGC is not a certain clean sheet for a foreign captain", function () {
  function captainScore(xgc) {
    var player = {
      id: 1, name: "Wall", team: "AAA", position: "DEF",
      price: 5.0, points: 40, form: 5, form_shrunk: 5,
      xgi90: 0.1, xgi90_shrunk: 0.1, minutes: 900,
      yellow_cards: 0, red_cards: 0, status: "a",
      chance_of_playing: 100,
      next_fixture: { opponent: "X", home: true, difficulty: 3,
        difficulties: [3], count: 1 },
    };
    if (xgc != null) player.xgc90_shrunk = xgc;
    var out = F.buildForeignData(
      { players: [player], meta: { next_gameweek: 19 } },
      { entry: { id: 1, last_deadline_bank: 0 },
        picks: { picks: [{ element: 1 }] }, history: null });
    return out.captain.squad[0].score;
  }
  assertEqual(captainScore(-5), captainScore(null));
  assertEqual(F.statusText(null), "status unknown");
  assertEqual(F.statusText({ status: "A", news: "" }), "available");
});

test("corrupt prices and unknown clubs are not replacements", function () {
  function poolPlayer(id, name, team, price, score) {
    return { id: id, name: name, team: team, position: "MID",
      price: price, points: 60, form: 5, form_shrunk: 5,
      ease: 3, xgi90: 0.5, xgi90_shrunk: 0.5, score: score,
      transfer_score: score, status: "a", news: "",
      minutes: 900, yellow_cards: 0, red_cards: 0,
      next_fixture: { opponent: "X", home: true, difficulty: 3 } };
  }
  var data = { meta: { next_gameweek: 20 }, players: [
    poolPlayer(1, "Owned", "ARS", 5, 10),
    poolPlayer(2, "BoolPrice", "CHE", true, 99),
    poolPlayer(3, "Penny", "CHE", 0.1, 98),
    poolPlayer(4, "NoClub", "", 5, 97),
    poolPlayer(5, "StringPrice", "CHE", "5", 96),
    poolPlayer(6, "Real", "CHE", 5, 50),
  ] };
  var entry = { entry: { id: 1, last_deadline_bank: 0 },
    picks: { picks: [{ element: 1 }] }, history: null };
  var out = F.buildForeignData(data, entry);
  assertEqual(out.transfers[0].options.length, 1);
  assertEqual(out.transfers[0].options[0].name, "Real");
  assertEqual(out.team.squad_value, 5);
});

test("status mirror matches the other surfaces", function () {
  // This copy had drifted rounds behind decisions/xi:
  // "will not feature" was an unknown doubt and "one
  // yellow from ban" vetoed as a ban in the foreign view.
  ["will not feature", "absence confirmed",
   "departed for Chelsea", "won't play", "absence",
   "two match suspension", "sidelined until January"]
    .forEach(function (status) {
      assertEqual(
        F.availabilityFor({ status: status }).vetoed, true,
        status);
    });
  ["one yellow from ban", "close to a ban",
   "fitness test passed", "ban appeal won",
   "return from suspension"].forEach(function (status) {
    assertEqual(
      F.availabilityFor({ status: status }).availability, 1,
      status);
  });
  assertEqual(F.availabilityFor(
    { status: "just back from injury" }).availability, 0.75);
});

test("chip aliases and future rows read as in Python", function () {
  var chips = F.deriveChips({ chips: [
    { name: "bench_boost", event: 18 },
    { name: "free hit", event: 16 }] }, 19);
  assertEqual(chips.bench_boost, "used GW18");
  assertEqual(chips.free_hit, "used GW16");
  assertEqual(F.deriveChips(
    { chips: [{ name: "bbench", event: 35 }] }, 30)
    .bench_boost, "available");
  assertEqual(F.deriveFreeTransfers({ current: [
    { event: 18, event_transfers: 1,
      event_transfers_cost: 0 },
    { event: 30, event_transfers: 0,
      event_transfers_cost: 0 }] }, 19), 1);
});

test("round59 chip spellings, duplicate pool and corrupt entry", function () {
  // Python read these spellings as spent; this mirror offered
  // both chips again in the week the first set expires.
  var chips = F.deriveChips({ chips: [
    { name: "wildcard active", event: 6 },
    { name: "on bench boost", event: 7 }] }, 19);
  assertEqual(chips.wildcard, "used GW6");
  assertEqual(chips.bench_boost, "used GW7");
  // String transfer counts are the API's habit elsewhere:
  // ignoring them banked a free transfer nobody had.
  assertEqual(F.deriveFreeTransfers({ current: [
    { event: 1 },
    { event: 2, event_transfers: "1",
      event_transfers_cost: "0" }] }, 3), 1);
  function poolPlayer(id, name, team, extra) {
    var p = { id: id, name: name, team: team, position: "MID",
      price: 5, points: 10, form: 5, minutes: 900, status: "a",
      ease: 3, score: 50, transfer_score: 50, reason: name,
      next_fixture: { opponent: "CHE", home: true,
        difficulty: 3, difficulties: [3], count: 1 } };
    Object.keys(extra || {}).forEach(function (k) {
      p[k] = extra[k]; });
    return p;
  }
  var players = [
    poolPlayer(1, "Sell", "ARS", { form: 1, score: 1,
      transfer_score: 1 }),
    // First copy injured/under the minutes bar hid his valid
    // second copy; an id-less player was suggested outright.
    poolPlayer(2, "Buy", "CHE", { minutes: 0, status: "i",
      score: 99, transfer_score: 99 }),
    poolPlayer(2, "Buy", "CHE", {}),
    poolPlayer(null, "NoId", "LIV", { score: 60,
      transfer_score: 60 }),
    poolPlayer("9.0", "Nine", "NEW", { score: 55,
      transfer_score: 55 }),
    poolPlayer(9, "Nine", "NEW", { score: 54,
      transfer_score: 54 }),
  ];
  var out = F.buildForeignData(
    { meta: { next_gameweek: 19 }, players: players, scout: [],
      captain: { pool: [] }, fixtures: {} },
    { picks: { picks: [{ element: 1, is_captain: "false",
        is_vice_captain: "false" }] },
      entry: { id: 1, last_deadline_bank: 99999 },
      history: { current: [], chips: [] } });
  // "false" is truthy: the string flag captained him here
  // while Python read it as no captain. A £9,999.9m bank is
  // corrupt, not money.
  assertEqual(out.team.rows[0].is_captain, false);
  assertEqual(out.team.rows[0].is_vice_captain, false);
  assertEqual(out.team.bank, 0);
  var names = out.transfers[0].options.map(function (o) {
    return o.name; });
  assert(names.indexOf("Buy") !== -1, names.join(","));
  assertEqual(names.indexOf("NoId"), -1);
  assertEqual(names.filter(function (n) {
    return n === "Nine"; }).length, 1);
});

(async function () {
  for (var i = 0; i < asyncTests.length; i++) {
    var name = asyncTests[i][0];
    var fn = asyncTests[i][1];
    try {
      await fn();
      passes += 1;
      console.log("ok - " + name);
    } catch (err) {
      failures += 1;
      console.log("FAIL - " + name + ": " + err.message);
    }
  }
  console.log("\n" + passes + " passed, " + failures + " failed");
  process.exit(failures ? 1 : 0);
})();

test("defensive contributions score for a foreign captain", function () {
  function captainScore(defcon) {
    var player = {
      id: 1, name: "Wall", team: "AAA", position: "DEF",
      price: 5.0, points: 40, form: 5, form_shrunk: 5,
      xgi90: 0.1, xgi90_shrunk: 0.1, minutes: 900,
      yellow_cards: 0, red_cards: 0, status: "a",
      chance_of_playing: 100,
      next_fixture: { opponent: "X", home: true, difficulty: 3,
        difficulties: [3], count: 1 },
    };
    if (defcon != null) player.defcon90_shrunk = defcon;
    var out = F.buildForeignData(
      { players: [player], meta: { next_gameweek: 19 } },
      { entry: { id: 1, last_deadline_bank: 0 },
        picks: { picks: [{ element: 1 }] }, history: null });
    return out.captain.squad[0].score;
  }
  assert(captainScore(10.4) > captainScore(null) + 1,
    "threshold route must score");
  assertEqual(captainScore(-5), captainScore(null));
});

test("foreign selling price funds replacements, not current cost", function () {
  function pool(price) {
    return [
      { id: 1, name: "Sell", team: "AAA", position: "MID",
        price: 6.0, points: 10, form: 1, minutes: 900,
        status: "a", chance_of_playing: 100, score: 1,
        transfer_score: 1 },
      { id: 2, name: "Buy", team: "BBB", position: "MID",
        price: price, points: 50, form: 5, minutes: 900,
        status: "a", chance_of_playing: 100, score: 9,
        transfer_score: 9 },
    ];
  }
  function build(price) {
    return F.buildForeignData(
      { players: pool(price), meta: { next_gameweek: 19 } },
      { entry: { id: 1, last_deadline_bank: 0 },
        picks: { picks: [{ element: 1, selling_price: 55 }] },
        history: null });
  }
  var out = build(6.0);
  assertEqual(out.team.rows[0].selling_price, 5.5);
  assertEqual(out.transfers[0].sell_price, 5.5);
  assertEqual(out.transfers[0].options.length, 0);
  assertEqual(build(5.5).transfers[0].options.length, 1);
});

test("foreign selling price above current price is corrupt", function () {
  // A sale raises at most the current price: a £15.0m
  // selling price on a £6.0m player funded a £14.0m buy.
  var out = F.buildForeignData(
    { players: [
        { id: 1, name: "Sell", team: "AAA", position: "MID",
          price: 6.0, points: 10, form: 1, minutes: 900,
          status: "a", chance_of_playing: 100, score: 1,
          transfer_score: 1 },
        { id: 2, name: "Buy", team: "BBB", position: "MID",
          price: 14.0, points: 50, form: 5, minutes: 900,
          status: "a", chance_of_playing: 100, score: 9,
          transfer_score: 9 },
      ],
      meta: { next_gameweek: 19 } },
    { entry: { id: 1, last_deadline_bank: 0 },
      picks: { picks: [{ element: 1, selling_price: 150 }] },
      history: null });
  assertEqual(out.team.rows[0].selling_price, null);
  assertEqual(out.transfers[0].sell_price, 6.0);
  assertEqual(out.transfers[0].options.length, 0);
});

test("a constructor chip is no chip, not a crash", function () {
  // The plain alias map keyed "constructor" as the Object
  // constructor itself: deriveChips crashed on it, and the
  // decisions layer read it as a usable chip.
  var chips = F.deriveChips({ chips: [
    { name: "constructor", event: 19 },
    { name: "__proto__", event: 19 } ] }, 19);
  assertEqual(chips.bench_boost, "available");
  assertEqual(D.canUseChip({}, D.emptyDecisions(19),
    "constructor").ok, false);
  var dec = D.emptyDecisions(19);
  dec.chipsUsed = ["constructor"];
  assertEqual(D.validateDecisions(dec, 19).chipsUsed.length, 0);
});

test("same-name same-club namesake signings both head the plan", function () {
  // Plan dedupe keyed name+club, so the second Silva was
  // dropped as the first and his sell lost its move
  // (mirror of transfers.py deduping by player id).
  var data = fakeData();
  var silvaA = player(24, "Silva", "MCI", "MID", 5.0, 8.0, 0.4);
  var silvaB = player(25, "Silva", "MCI", "MID", 5.0, 8.0, 0.4);
  silvaA.score = 99;
  silvaB.score = 98;
  data.players = data.players.concat([silvaA, silvaB]);
  var foreign = F.buildForeignData(
    data,
    fakeEntryData(522419, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15])
  );
  var heads = foreign.transfers.map(function (t) {
    return t.options.length ? t.options[0].id : null;
  });
  assert(heads.indexOf(24) !== -1, "first Silva should head a move");
  assert(heads.indexOf(25) !== -1, "namesake Silva should head a move");
});

test("foreign captain and sell reasons state the discount", function () {
  // The captain score was discounted for a 25% chance,
  // congestion and suspension risk and built from
  // clean-sheet/defensive terms, but the reason named
  // none of it; "Available" read as not available in
  // the sell reason (mirror of captain.py/transfers.py).
  function mk(id, name, pos, extra) {
    return Object.assign({
      id: id, name: name, team: "ARS", position: pos,
      price: 5, points: 60, form: 9, form_shrunk: 9,
      value: 0.8, ease: 3, xgi90: 0.5, xgi90_shrunk: 0.5,
      ict_per_game: 10, score: 30, status: "a", news: "",
      congested: false, minutes: 900,
      next_fixture: { opponent: "SUN", home: true,
        difficulty: 2, event: 13 },
    }, extra || {});
  }
  var players = [
    mk(1, "DoubtDef", "DEF", {
      status: "d", chance_of_playing: 25,
      news: "Ankle - 25% chance", xgc90_shrunk: 0.5,
      defcon90_shrunk: 14, congested: true,
      suspension_risk: true }),
    mk(2, "AvailWord", "MID", {
      status: "Available", form: 0, form_shrunk: 0 }),
  ];
  var out = F.buildForeignData(
    { meta: { next_gameweek: 13 }, players: players,
      captain: { pool: [] } },
    { picks: { picks: [{ element: 1 }, { element: 2 }] },
      entry: { last_deadline_bank: 0 },
      history: { current: [], chips: [] } }, 123);
  assertEqual(out.captain.squad[0].reason,
    "DoubtDef — form 9.0 vs SUN (home), difficulty 2, " +
    "0.50 shrunk xGI/90, doubtful (25% chance), " +
    "72% clean-sheet chance (model), " +
    "89% defensive-contribution chance (model), " +
    "congested fixtures, one yellow from a suspension");
  var avail = out.transfers.filter(function (t) {
    return t.sell_name === "AvailWord";
  })[0];
  assertEqual(avail.sell_reason,
    "AvailWord — form 0.0, fixtures ease 3.0");
  // Bidi/newline feed text is flattened, as in Python.
  assertEqual(F.statusText({
    status: "i", news: "Out\u202E\nnow" }), "Out now");
});
