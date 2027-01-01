/* My week — decision rules and storage for the FPL Scout dashboard.
 *
 * All of one gameweek's decisions live in a single versioned JSON
 * object (see emptyDecisions). The same shape maps 1:1 onto a future
 * docs/decisions.json in the repo, so syncing later means swapping
 * the storage backend, not rewriting the rules. Starting XI swaps
 * live in the same object (the `xi` field), so one save covers the
 * whole week.
 *
 * The outgoing player is priced at his FPL selling price where
 * the squad row carries one (the entry picks payload reports it),
 * else his current price — the same convention as transfers.py.
 * Pricing a risen player's sale at current cost suggested
 * replacements the bank could not cover.
 *
 * Works in the browser (window.FplDecisions) and under node
 * (module.exports) so the same code is tested and shipped.
 */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.FplDecisions = api;
  }
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  var VERSION = 1;
  var MAX_BANKED_TRANSFERS = 5; /* Official cap: five free transfers banked in total. */
  var POINTS_PER_EXTRA_TRANSFER = 4;
  var CHIPS = ["wildcard", "free_hit", "bench_boost", "triple_captain"];
  var CHIP_LABELS = {
    wildcard: "Wildcard",
    free_hit: "Free Hit",
    bench_boost: "Bench Boost",
    triple_captain: "Triple Captain",
  };
  var MAX_PER_CLUB = 3;
  /* The API/config spellings of the same chips: a spent
   * Bench Boost keyed "bbench" read as available and was
   * offered again in the GW19 week it expires. */
  var CHIP_ALIASES = {
    freehit: "free_hit", free_hit: "free_hit",
    "free hit": "free_hit",
    wildcard: "wildcard", "wild card": "wildcard",
    "wild-card": "wildcard",
    bbench: "bench_boost", bench_boost: "bench_boost",
    "bench boost": "bench_boost", benchboost: "bench_boost",
    "3xc": "triple_captain",
    triple_captain: "triple_captain",
    "triple captain": "triple_captain",
    triplecaptain: "triple_captain",
    /* Hyphenated/abbreviated spellings are the same
     * chips: a spent "bench-boost" read as available. */
    "bench-boost": "bench_boost", "free-hit": "free_hit",
    "triple-captain": "triple_captain",
    wild_card: "wildcard", bb: "bench_boost",
    fh: "free_hit", tc: "triple_captain", wc: "wildcard",
  };
  /* Plain decimals only, mirror of config.plain_float:
     Number() alone read "0x19" as a 25% chance that
     un-vetoed an injured player and "0x2" as two free
     transfers, while Python read "1_5" as a £15m bank.
     No feed writes either spelling. */
  function plainNumber(value) {
    if (typeof value === "number") {
      return isFinite(value) ? value : NaN;
    }
    if (typeof value === "string" &&
        /^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)$/
          .test(value.trim())) {
      return Number(value.trim());
    }
    return NaN;
  }

  function chipName(value) {
    if (typeof value !== "string") return null;
    var name = value.trim().toLowerCase()
      .replace(/^[ .!]+|[ .!]+$/g, "");
    /* "Used wildcard"/"wildcard played" read as never
       used; a negated note is not a use. */
    if (/\b(not|never|unused)\b/.test(name)) return null;
    name = name.replace(/^(used|played|playing)\s+/, "")
      .replace(/\s+(used|played)$/, "")
      /* Mirror of config.py: "on wildcard" / "wildcard
         active" / "wildcard week" read as never used here
         and the spent chip was offered again. */
      .replace(/^on\s+/, "")
      .replace(/\s+(active|week)$/, "")
      .replace(/\s+chip$/, "")
      .replace(/^(first|second)\s+/, "")
      .replace(/\s*\((first|second)\)$/, "");
    if (name === "3x captain") return "triple_captain";
    /* Numbered/labelled chip sets: "Wildcard 1",
       "Wildcard chip" and "wildcard_1" read as never used. */
    /* Own-property only: "constructor" keyed as the Object
       constructor itself, which crashed the chip rebuild
       and read as a usable chip here. */
    if (Object.prototype.hasOwnProperty.call(CHIP_ALIASES, name)) {
      return CHIP_ALIASES[name];
    }
    var bare = name.replace(/[\s_\-#]*\(?[12]\)?$/, "");
    return Object.prototype.hasOwnProperty.call(CHIP_ALIASES, bare)
      ? CHIP_ALIASES[bare] : null;
  }
  /* Player identity for stored decisions: "Salah", " salah "
   * and "Ødegaard"/"Odegaard" are one man. Exact matching
   * sold him twice and bought his namesake spelling as a
   * second signing. */
  function nameKey(name, team) {
    /* Surname-first, Jr and camel spellings are one man
     * (mirror of config.normalize_name): "Yamal, Lamine",
     * "Vinicius Jr" and "deJong" sold/bought as second
     * signings beside their long forms. */
    var raw = String(name || "");
    var comma = raw.split(",");
    if (comma.length === 2 && comma[0].trim() && comma[1].trim()) {
      raw = comma[1].trim() + " " + comma[0].trim();
    }
    /* Invisible characters are not part of a name, and
       "StJohn" is Saint John with the space eaten
       (mirror of config.normalize_name). */
    raw = raw.replace(/[\u200b-\u200f\u00ad\u180e\ufeff\u061c\u2060-\u2064\u202a-\u202e\u2066-\u2069\u034f\ufe00-\ufe0f\u2122]/g, "")
      .replace(/\bSt(?=[A-Z][a-z])/g, "St ");
    raw = raw.replace(/([a-z\u00e0-\u00ff]{2,})([A-Z\u00c0-\u00de])/g, "$1 $2");
    function foldLetters(s) {
      return s
        .replace(/ø/g, "o").replace(/ł/g, "l").replace(/đ/g, "d")
        .replace(/ß/g, "ss").replace(/æ/g, "ae")
        .replace(/œ/g, "oe").replace(/þ/g, "th").replace(/ð/g, "d")
        .replace(/ŋ/g, "n").replace(/ħ/g, "h").replace(/ŧ/g, "t")
        .replace(/ı/g, "i").replace(/ԁ/g, "d").replace(/χ/g, "x")
        .replace(/[аα]/g, "a").replace(/[еε]/g, "e")
        .replace(/[оο]/g, "o").replace(/р/g, "p")
        .replace(/с/g, "c").replace(/у/g, "y")
        .replace(/[хχ]/g, "x").replace(/[іι]/g, "i")
        .replace(/ј/g, "j").replace(/ѕ/g, "s")
        .replace(/һ/g, "h").replace(/κ/g, "k")
        .replace(/ν/g, "v").replace(/ρ/g, "p")
        .replace(/τ/g, "t").replace(/υ/g, "u")
        .replace(/ς/g, "σ");
    }
    /* Fold again after NFKD and strip every combining
       mark, mirror of config.normalize_name: the tonos
       spelling keyed apart from the bare one. */
    var folded = foldLetters(foldLetters(raw.trim().toLowerCase())
      .normalize("NFKD").replace(/\p{M}/gu, ""))
      .replace(/,/g, " ");
    /* Tab/newline name parts are the same space
       Python reads (mirror of xi.js keyOf). */
    folded = folded.split(/\s+/).filter(Boolean).map(function (w) {
      /* A player called Constructor keyed as the Object
         constructor function itself, not his name. */
      var words = { jr: "junior", jnr: "junior", sr: "senior",
                    st: "saint" };
      var bare = w.replace(/\./g, "");
      return Object.prototype.hasOwnProperty.call(words, bare)
        ? words[bare] : w;
    }).join("")
      .replace(/[-'.\u2019\u2018`\u00b4\u02bc\u02b9\u2032\u2010-\u2014\u00b7\s]/g, "");
    return folded + "|" + clubKey(team);
  }

  function round1(x) {
    return Math.round(x * 10) / 10;
  }

  function clone(obj) {
    return JSON.parse(JSON.stringify(obj));
  }

  /* ---------- State shape ---------- */

  function emptyDecisions(gameweek) {
    return {
      version: VERSION,
      gameweek: gameweek,
      transfers: [], // {out, outTeam, in, inTeam, position, outPrice, inPrice}
      rolled: false,
      chipsUsed: [], // this week's chips, subset of CHIPS
      captain: null, // web_name override, or null for the scout's pick
      xi: [], // Starting XI swaps: {out, outTeam, in, inTeam}
    };
  }

  function posOf(value) {
    /* Detailed and single-letter spellings are the same
     * positions: a "CB" counted as no defender and a
     * "ST" as no forward, so the XI picker returned
     * null on a legal squad. Winger stays unknown. */
    return {
      G: "GK", GK: "GK", GOALKEEPER: "GK",
      "GOAL KEEPER": "GK",
      D: "DEF", DEF: "DEF", DEFENDER: "DEF", CB: "DEF",
      LB: "DEF", RB: "DEF", LWB: "DEF", RWB: "DEF",
      "CENTRE-BACK": "DEF", "CENTRE BACK": "DEF",
      "CENTER-BACK": "DEF", "CENTER BACK": "DEF",
      "FULL-BACK": "DEF", "FULL BACK": "DEF",
      "WING-BACK": "DEF", "WING BACK": "DEF",
      M: "MID", MID: "MID", MIDFIELDER: "MID",
      CDM: "MID", DM: "MID", CM: "MID", CAM: "MID",
      AM: "MID", LM: "MID", RM: "MID",
      "DEFENSIVE MIDFIELDER": "MID",
      "ATTACKING MIDFIELDER": "MID",
      "CENTRAL MIDFIELDER": "MID",
      F: "FWD", FWD: "FWD", FORWARD: "FWD", ST: "FWD",
      CF: "FWD", SS: "FWD", STRIKER: "FWD",
      "CENTRE FORWARD": "FWD", "CENTRE-FORWARD": "FWD",
      "CENTER FORWARD": "FWD", "SECOND STRIKER": "FWD",
      "GOAL-KEEPER": "GK", KEEPER: "GK",
      DF: "DEF", LCB: "DEF", RCB: "DEF",
      "LEFT-BACK": "DEF", "LEFT BACK": "DEF",
      "RIGHT-BACK": "DEF", "RIGHT BACK": "DEF",
      FULLBACK: "DEF", WINGBACK: "DEF",
      CENTREBACK: "DEF", CENTERBACK: "DEF",
      MF: "MID", DMF: "MID", CMF: "MID", AMF: "MID",
      LDM: "MID", RDM: "MID", LCM: "MID", RCM: "MID",
      LAM: "MID", RAM: "MID", MIDFIELD: "MID",
      "DEFENSIVE MIDFIELD": "MID",
      "ATTACKING MIDFIELD": "MID",
      "CENTRAL MIDFIELD": "MID",
      "LEFT MIDFIELDER": "MID", "RIGHT MIDFIELDER": "MID",
      "WIDE MIDFIELDER": "MID", "CENTRE MIDFIELDER": "MID",
      "HOLDING MIDFIELDER": "MID",
      "BOX TO BOX MIDFIELDER": "MID",
      FW: "FWD", LST: "FWD", RST: "FWD",
      "INSIDE FORWARD": "FWD", "LEFT FORWARD": "FWD",
      "RIGHT FORWARD": "FWD", "TARGET FORWARD": "FWD",
      "FALSE NINE": "FWD",
      GOALIE: "GK", "SWEEPER KEEPER": "GK",
      "CENTRE HALF": "DEF", "CENTER HALF": "DEF",
      "LEFT WING BACK": "DEF", "RIGHT WING BACK": "DEF",
      "LEFT CENTRE BACK": "DEF", "RIGHT CENTRE BACK": "DEF",
      "LEFT MIDFIELD": "MID", "RIGHT MIDFIELD": "MID",
      "HOLDING MIDFIELD": "MID",
      "DEEP LYING FORWARD": "FWD", "WITHDRAWN STRIKER": "FWD",
      "TARGET MAN": "FWD",
    }[String(value || "").trim().toUpperCase()
      .replace(/^[(\[]|[)\]]$/g, "").replace(/[-_]+/g, " ")
      .replace(/\./g, "").replace(/\s+/g, " ").trim()] || null;
  }

  function isWellFormedTransfer(t) {
    // Empty names, a made-up position, a price in thousandths
    // and selling a player to buy himself all loaded as a
    // real stored transfer.
    return (
      t && typeof t === "object" &&
      typeof t.out === "string" && t.out.trim() &&
      typeof t.in === "string" && t.in.trim() &&
      typeof t.outTeam === "string" && t.outTeam.trim() &&
      typeof t.inTeam === "string" && t.inTeam.trim() &&
      nameKey(t.out, t.outTeam) !== nameKey(t.in, t.inTeam) &&
      posOf(t.position) !== null &&
      /* Same price bounds as the live check: a stored £0
       * sale or £999m signing loaded as a real transfer and
       * was charged points before replay re-checked it. */
      typeof t.outPrice === "number" && isFinite(t.outPrice) &&
      t.outPrice >= 3 && t.outPrice <= 20 &&
      round1(t.outPrice) === t.outPrice &&
      typeof t.inPrice === "number" && isFinite(t.inPrice) &&
      t.inPrice >= 3 && t.inPrice <= 20 &&
      round1(t.inPrice) === t.inPrice
    );
  }

  function isWellFormedXiSwap(t) {
    return (
      t &&
      typeof t.out === "string" && t.out.trim() &&
      typeof t.outTeam === "string" && t.outTeam.trim() &&
      typeof t.in === "string" && t.in.trim() &&
      typeof t.inTeam === "string" && t.inTeam.trim() &&
      nameKey(t.out, t.outTeam) !== nameKey(t.in, t.inTeam)
    );
  }

  /* Validate a loaded decisions object. Anything off-spec is dropped
   * back to an empty week rather than trusted. */
  function validateDecisions(raw, gameweek) {
    var d = emptyDecisions(gameweek);
    if (!raw || typeof raw !== "object" || raw.version !== VERSION) return d;
    if (raw.gameweek !== gameweek) return d;
    if (Array.isArray(raw.transfers)) {
      var seenTransfer = Object.create(null);
      var seenOut = Object.create(null);
      var seenIn = Object.create(null);
      d.transfers = raw.transfers.filter(isWellFormedTransfer)
        .filter(function (t) {
          /* One sale and one purchase per player: selling A
           * twice, or buying X twice, loaded as three real
           * transfers and charged points for moves that
           * cannot happen. */
          var outKey = nameKey(t.out, t.outTeam);
          var inKey = nameKey(t.in, t.inTeam);
          var key = outKey + ">" + inKey;
          if (seenTransfer[key] || seenOut[outKey] || seenIn[inKey]) {
            return false;
          }
          seenTransfer[key] = true;
          seenOut[outKey] = true;
          seenIn[inKey] = true;
          return true;
        }).map(function (t) {
          var copy = clone(t);
          copy.position = posOf(copy.position);
          return copy;
        });
    }
    d.rolled = raw.rolled === true && d.transfers.length === 0;
    if (Array.isArray(raw.chipsUsed)) {
      d.chipsUsed = raw.chipsUsed.map(chipName).filter(function (c) {
        return c !== null;
      });
      // One chip per gameweek in FPL.
      d.chipsUsed = d.chipsUsed.slice(0, 1);
    }
    if (typeof raw.captain === "string" && raw.captain.trim()) {
      d.captain = raw.captain.trim();
    }
    if (Array.isArray(raw.xi)) {
      var seenSwap = Object.create(null);
      var seenSwapOut = Object.create(null);
      var seenSwapIn = Object.create(null);
      d.xi = raw.xi.filter(isWellFormedXiSwap).filter(function (t) {
        /* One swap out and one in per player, as transfers. */
        var outKey = nameKey(t.out, t.outTeam);
        var inKey = nameKey(t.in, t.inTeam);
        var key = outKey + ">" + inKey;
        if (seenSwap[key] || seenSwapOut[outKey] ||
            seenSwapIn[inKey]) {
          return false;
        }
        seenSwap[key] = true;
        seenSwapOut[outKey] = true;
        seenSwapIn[inKey] = true;
        return true;
      }).map(clone);
    }
    return d;
  }

  /* ---------- Chips ---------- */

  /* Chips already used in earlier weeks, from the dashboard data
   * (data.team.chips: "available" or "used GW6"). */
  function chipsUsedEarlier(baseChips) {
    var used = Object.create(null);
    CHIPS.forEach(function (chip) {
      var value = baseChips && baseChips[chip];
      if (typeof value !== "string" && baseChips) {
        Object.keys(baseChips).forEach(function (key) {
          if (chipName(key) === chip &&
              typeof baseChips[key] === "string") {
            value = baseChips[key];
          }
        });
      }
      // "Available" (capitalised) read as a used chip.
      if (typeof value === "string" && value.trim() &&
          value.trim().toLowerCase() !== "available") {
        used[chip] = value;
      }
    });
    return used;
  }

  function chipState(baseChips, decisions, chip) {
    chip = chipName(chip) || chip;
    decisions = decisions && typeof decisions === "object"
      ? decisions : {};
    var earlier = chipsUsedEarlier(baseChips);
    var gameweek = typeof decisions.gameweek === "number" &&
        isFinite(decisions.gameweek) &&
        Math.floor(decisions.gameweek) === decisions.gameweek &&
        decisions.gameweek >= 1 && decisions.gameweek <= 38
      ? decisions.gameweek : 0;
    if (earlier[chip]) {
      // Digits anywhere concatenated: "used GW6 2026" parsed
      // as gameweek 62026.
      var gwMatch = String(earlier[chip]).match(/GW\s*(\d+)/i);
      var usedAt = gwMatch ? parseInt(gwMatch[1], 10) : 0;
      /* A use dated after this gameweek has not happened:
       * "used GW35" blocked the chip at GW30. It also does
       * not make the chip available outright: returning
       * "available" here skipped the GW1 wildcard/free-hit
       * bar and the used-this-week state below, so stale
       * future-dated chip data offered a GW1 wildcard.
       * Fall through to those checks instead. */
      var futureUse = usedAt && gameweek && usedAt > gameweek;
      /* Two chip sets: the first expires at the GW19 deadline,
       * the second runs GW20-38. A first-half use does not spend
       * the second-half chip — except Free Hit, which cannot be
       * played in consecutive gameweeks (GW19 blocks GW20).
       * The second-set return likewise skipped used-this-week:
       * a wildcard already played at GW20 read "available". */
      var secondSet = usedAt && usedAt < 20 && gameweek >= 20 &&
        !(chip === "free_hit" && usedAt === gameweek - 1);
      if (!futureUse && !secondSet) {
        return { state: "used-earlier",
                 note: chip === "free_hit" && usedAt &&
                     usedAt === gameweek - 1 && usedAt < 20 &&
                     gameweek >= 20
                   ? "Free Hit cannot follow GW" + usedAt
                   : earlier[chip] };
      }
      if (secondSet &&
          !(Array.isArray(decisions.chipsUsed) &&
            decisions.chipsUsed.map(chipName).indexOf(chip) !== -1)) {
        return { state: "available", note: "second set" };
      }
    }
    if (Array.isArray(decisions.chipsUsed) &&
        decisions.chipsUsed.map(chipName).indexOf(chip) !== -1) {
      return { state: "used-this-week", note: "Used GW" + decisions.gameweek };
    }
    if (gameweek === 19) {
      return { state: "available", note: "expires after GW19" };
    }
    if (gameweek === 1 && (chip === "wildcard" || chip === "free_hit")) {
      return { state: "used-earlier", note: "from GW2" };
    }
    return { state: "available", note: "" };
  }

  function canUseChip(baseChips, decisions, chip) {
    chip = chipName(chip);
    if (chip === null) {
      return { ok: false, reason: "Unknown chip." };
    }
    if (chipState(baseChips, decisions, chip).state !== "available") {
      return { ok: false, reason: CHIP_LABELS[chip] + " is already used." };
    }
    var usedThisWeek = decisions && Array.isArray(decisions.chipsUsed)
      ? decisions.chipsUsed.map(chipName).filter(function (c) {
          return c !== null;
        })
      : [];
    if (usedThisWeek.length > 0) {
      return {
        ok: false,
        reason:
          "Only one chip per gameweek — " +
          CHIP_LABELS[usedThisWeek[0]] +
          " is already used this week.",
      };
    }
    return { ok: true, reason: "" };
  }

  function transfersAreFree(decisions) {
    var used = decisions && Array.isArray(decisions.chipsUsed)
      ? decisions.chipsUsed.map(chipName) : [];
    return used.indexOf("wildcard") !== -1 ||
      used.indexOf("free_hit") !== -1;
  }

  /* ---------- Transfers ---------- */

  /* Squad rows are the dashboard's team rows
   * ({web_name, team_short, position, cost, ...}). */
  function clubKey(team) {
    /* One club however spelled: "MCI", "Man City" and
     * "Manchester City" counted as three clubs and a
     * fourth City player passed the cap (mirror of
     * team.py club_key). */
    if (typeof team !== "string") return "";
    /* Camel-eaten spellings are the same club, mirror
       of team.py: "ManCity" counted apart from
       "Man City" in the cap. */
    /* Invisible characters are not part of a club name,
       mirror of team.py: a zero-width space inside
       "Man City" counted apart from "Man City". */
    var words = team.replace(/[\u200b-\u200f\u00ad\u180e\ufeff\u061c\u2060-\u2064\u202a-\u202e\u2066-\u2069\u034f\ufe00-\ufe0f\u2122]/g, "")
      .replace(/\udb40[\udc00-\udfff]/g, "")
      /* Accents and fullwidth letters are spelling
         too, mirror of team.py: an accented or
         fullwidth Arsenal counted apart from ARS. */
      .normalize("NFKD").replace(/[\u0300-\u036f]/g, "")
      .replace(/([a-z]{2,})([A-Z])/g, "$1 $2")
      /* A bracketed qualifier is not part of the club,
         mirror of team.py: "Arsenal (ENG)" counted
         apart from ARS in the cap. */
      .replace(/\([^)]*\)|\[[^\]]*\]|\{[^}]*\}/g, " ")
      /* Sentence punctuation and quotes are spelling
         too, mirror of team.py: "\"Arsenal\"",
         "Arsenal," and "Arsenal:" counted apart
         from ARS. */
      /* Typographic separators and emoji are
         spelling too, mirror of team.py: an en-dash
         or bullet in Man City, and an emoji beside
         a club name, counted apart in the cap. */
      .replace(/["\u201c\u201d\u00ab\u00bb`,;:!?/\\|<>*_#~^=+\u2010-\u2015\u2212\u2022\u00b7\u30fb\u00ae\u00a9\u2600-\u27bf\u2b00-\u2bff]/g, " ")
      .replace(/[\ud83c-\ud83e][\udc00-\udfff]/g, " ")
      .trim().toUpperCase().replace(/&/g, "AND")
      .replace(/\./g, " ").replace(/['\u2018\u2019\u02bc\u2032]/g, "")
      .replace(/-/g, " ")
      .replace(/\s+/g, " ").trim().split(" ")
      .filter(function (w) { return w !== "FC" && w !== "AFC"; });
    /* The spaced initials are the same suffix, mirror
       of team.py: "Arsenal F C" and "A F C
       Bournemouth" counted apart from ARS/BOU. */
    var cleaned = [];
    for (var ci = 0; ci < words.length; ci++) {
      if (words[ci] === "A" && words[ci + 1] === "F" &&
          words[ci + 2] === "C") { ci += 2; continue; }
      if (words[ci] === "F" && words[ci + 1] === "C") {
        ci += 1; continue;
      }
      cleaned.push(words[ci]);
    }
    words = cleaned;
    /* The company suffix is the same club, mirror of
       team.py: "Arsenal Football Club Limited",
       "Arsenal Holdings plc", the US spellings and
       the European/dotted ones ("Arsenal GmbH",
       "Chelsea B.V.", "Arsenal Pty Ltd", "Arsenal
       LLP", "Arsenal L.L.C.") counted apart from
       the short code. The spelled-out and full
       formal suffixes go in the same loop. */
    while (words.length) {
      var tail3 = words.slice(-3).join(" "),
          tail2 = words.slice(-2).join(" ");
      if (tail3 === "L L C" || tail3 === "P L C") {
        words.splice(-3);
      } else if (["B V", "N V", "S A", "GMB H",
          "FOOTBALL CLUB"].indexOf(tail2) !== -1) {
        words.splice(-2);
      } else if (["LTD", "LIMITED", "PLC", "HOLDINGS",
          "INC", "LLC", "CORP", "CORPORATION", "LLP",
          "LP", "PTY", "BV", "NV", "SA", "GMBH", "CO",
          "COMPANY", "ASSOCIATION"]
          .indexOf(words[words.length - 1]) !== -1) {
        words.splice(-1);
      } else {
        break;
      }
    }
    var key = words.join(" ");
    /* An unknown-club label is not a club of its own with
     * room under the cap (mirror of team.py). */
    if (!key || ["?", "-", "TBC", "UNKNOWN", "NONE", "NULL",
        "N/A", "NA", "N A"].indexOf(key) !== -1) return "";
    var aliases = { "ARSENAL": "ARS", "ASTON VILLA": "AVL", "VILLA": "AVL", "BOURNEMOUTH": "BOU", "AFC BOURNEMOUTH": "BOU", "BRENTFORD": "BRE", "BRIGHTON": "BHA", "BRIGHTON AND HOVE ALBION": "BHA", "BRIGHTON HOVE ALBION": "BHA", "BURNLEY": "BUR", "CHELSEA": "CHE", "CRYSTAL PALACE": "CRY", "PALACE": "CRY", "EVERTON": "EVE", "FULHAM": "FUL", "LEEDS": "LEE", "LEEDS UNITED": "LEE", "LIVERPOOL": "LIV", "MAN CITY": "MCI", "MANCHESTER CITY": "MCI", "MAN UTD": "MUN", "MAN UNITED": "MUN", "MANCHESTER UNITED": "MUN", "NEWCASTLE": "NEW", "NEWCASTLE UNITED": "NEW", "NOTTINGHAM FOREST": "NFO", "NOTTM FOREST": "NFO", "FOREST": "NFO", "SUNDERLAND": "SUN", "TOTTENHAM": "TOT", "TOTTENHAM HOTSPUR": "TOT", "SPURS": "TOT", "WEST HAM": "WHU", "WEST HAM UNITED": "WHU", "WOLVES": "WOL", "WOLVERHAMPTON": "WOL", "WOLVERHAMPTON WANDERERS": "WOL", "IPSWICH": "IPS", "IPSWICH TOWN": "IPS", "LEICESTER": "LEI", "LEICESTER CITY": "LEI", "SOUTHAMPTON": "SOU", "SHEFFIELD UNITED": "SHU", "SHEFF UTD": "SHU", "LUTON": "LUT", "LUTON TOWN": "LUT", "NORWICH": "NOR", "NORWICH CITY": "NOR", "WATFORD": "WAT", "WEST BROM": "WBA", "WEST BROMWICH ALBION": "WBA", "WEST BROMWICH": "WBA", "QUEENS PARK RANGERS": "QPR", "MIDDLESBROUGH": "MID", "COVENTRY": "COV", "COVENTRY CITY": "COV", "BLACKBURN": "BLA", "BLACKBURN ROVERS": "BLA", "STOKE": "STK", "STOKE CITY": "STK", "SWANSEA": "SWA", "SWANSEA CITY": "SWA", "CARDIFF": "CAR", "CARDIFF CITY": "CAR", "HULL": "HUL", "HULL CITY": "HUL", "MANCHESTER UTD": "MUN", "WEST HAM UTD": "WHU", "NEWCASTLE UTD": "NEW", "LEEDS UTD": "LEE", "SHEFFIELD UTD": "SHU", "BORO": "MID", "THE ARSENAL": "ARS", "SHEFF UNITED": "SHU", "BRIGHTON AND HOVE": "BHA", "WOLVES WANDERERS": "WOL" };
    return aliases[key] || key;
  }

  /* Canonical id, mirror of xi.js idKey: 9, "9" and
   * "09" are one player, a hex string is no id. */
  function idKey(value) {
    /* Canonical id, mirror of scout.py _identity_key:
       0, negatives, non-numeric ids and the same digits
       in another script are identity too. Rejecting
       them keyed one man by name beside his id row, so
       he started twice and counted twice to the cap. */
    if (typeof value === "number") {
      return isFinite(value) &&
          Math.floor(value) === value &&
          Math.abs(value) < 1e30
        ? "id:" + BigInt(value).toString() : null;
    }
    if (typeof value !== "string") return null;
    var text = value.trim();
    if (!text) return null;
    var match = /^([+-]?)(\p{Nd}+)(?:\.0+)?$/u.exec(text);
    if (!match) {
      return "id:" + text.toLowerCase()
        .replace(/ß/g, "ss").replace(/ς/g, "σ");
    }
    var starts = [0x30,0x660,0x6f0,0x7c0,0x966,0x9e6,0xa66,0xae6,0xb66,0xbe6,0xc66,0xce6,0xd66,0xde6,0xe50,0xed0,0xf20,0x1040,0x1090,0x17e0,0x1810,0x1946,0x19d0,0x1a80,0x1a90,0x1b50,0x1bb0,0x1c40,0x1c50,0xa620,0xa8d0,0xa900,0xa9d0,0xa9f0,0xaa50,0xabf0,0xff10,0x104a0,0x10d30,0x11066,0x110f0,0x11136,0x111d0,0x112f0,0x11450,0x114d0,0x11650,0x116c0,0x11730,0x118e0,0x11950,0x11c50,0x11d50,0x11da0,0x11f50,0x16a60,0x16ac0,0x16b50,0x1d7ce,0x1d7d8,0x1d7e2,0x1d7ec,0x1d7f6,0x1e140,0x1e2f0,0x1e4f0,0x1e950,0x1fbf0];
    var digits = "";
    for (var ch of match[2]) {
      var cp = ch.codePointAt(0), digit = null;
      for (var i = 0; i < starts.length; i++) {
        if (cp - starts[i] >= 0 && cp - starts[i] <= 9) {
          digit = cp - starts[i];
          break;
        }
      }
      if (digit === null) return "id:" + text.toLowerCase();
      digits += digit;
    }
    digits = digits.replace(/^0+/, "") || "0";
    return digits === "0" ? "id:" + "0"
      : "id:" + (match[1] === "-" ? "-" : "") + digits;
  }

  function clubCounts(rows) {
    var counts = Object.create(null);
    var seen = Object.create(null);
    (Array.isArray(rows) ? rows : []).forEach(function (r) {
      if (!r || typeof r !== "object" ||
          typeof r.web_name !== "string" || !r.web_name ||
          typeof r.team_short !== "string" || !r.team_short) return;
      /* One count per player: a duplicated row counted the
       * same footballer twice towards his club's cap. Club
       * spellings are one club: " ARS", "ars" and "ARS " split
       * the count and a fourth Arsenal player passed. */
      /* Folded identity, like stored decisions: raw
       * lowercase counted "Ødegaard" and "Odegaard" as two
       * men towards the club cap. The id when carried:
       * two same-web-name players at one club (the two
       * Silvas) keyed as one man, so a fourth player from
       * their club passed the cap transfers.py enforces
       * by id. Id-less rows keep the folded name. */
      var key = idKey(r.id) || nameKey(r.web_name, r.team_short);
      if (seen[key]) return;
      seen[key] = true;
      var club = clubKey(r.team_short);
      counts[club] = (counts[club] || 0) + 1;
    });
    return counts;
  }

  /* Check one swap against the FPL rules, given the running bank and
   * the squad as it stands after earlier decisions this week.
   * inPlayer: {name, team, position, price, status,
   * chance_of_playing} — status is the scout letter code
   * ("a"/"d"/"i") when known, null when unknown. A flagged
   * player with a published chance above zero is allowed (the
   * ranking discounts them); flagged with no chance is blocked. */

  /* The same flags spelled out: "injured" read as unknown
   * and never vetoed, "available" discounted as a doubt
   * (mirror of scout.py status_code). */
  function statusCode(status) {
    var text = typeof status === "string"
      ? status.trim().toLowerCase().replace(/^[().[\]]+|[().[\]]+$/g, "")
        .replace(/-/g, " ").replace(/\s+/g, " ").trim() : "";
    // A parenthetical annotation / "status:" label hid
    // the status word, and "out until ..." stripped to
    // an unknown doubt (mirror of scout.py).
    var bare = text.replace(/\([^)]*\)?/g, " ")
      .replace(/\s+/g, " ").trim();
    if (bare) text = bare;
    if (text.indexOf("status:") === 0) {
      text = text.slice(7).trim();
    }
    if (text.indexOf("injury:") === 0) {
      return ["none", "no", "clear"].indexOf(
        text.slice(7).trim()) !== -1 ? "a" : "i";
    }
    if (/^out (until |indefinitely|with |for )/.test(text) ||
        /^sidelined (with|for) /.test(text)) return "i";
    if (/^(missing|absent) (due to|with) /.test(text)) {
      return "u";
    }
    var words = {
      available: "a", fit: "a", "fully fit": "a",
      doubtful: "d", questionable: "d",
      injured: "i", injury: "i", out: "i",
      suspended: "s", suspension: "s", banned: "s",
      unavailable: "u", "not in squad": "n",
      "not in the squad": "n", "not available": "n",
      ineligible: "n",
      "ruled out": "i", "out injured": "i", sidelined: "i",
      ill: "i", sick: "i", absent: "u", missing: "u",
      "on loan": "u", "loaned out": "u", "left club": "u",
      "left the club": "u", transferred: "u", retired: "u",
      "not registered": "n", unregistered: "n",
      "international duty": "u",
      "away on international duty": "u",
      "fitness test": "d", "late fitness test": "d",
      knock: "d", "selection doubt": "d", doubt: "d",
      uncertain: "d", "50/50": "d",
      "available for selection": "a",
      "out for season": "i", "out for the season": "i",
      "season over": "i", "long term injury": "i",
      "personal reasons": "u", "compassionate leave": "u",
      "visa issues": "u", "work permit": "u",       "cup tied": "n",
      "fit to play": "a", "passed fit": "a",
      "available again": "a", "fully available": "a",
      "back available": "a", "ready to play": "a",
      "in contention": "a", "match fit": "a",
      recovered: "a", "fully recovered": "a",
      "back fit": "a", "cleared to play": "a",
      "passed fitness test": "a", "not injured": "a",
      "no injury": "a", "injury free": "a",
      "no longer injured": "a", "recovered from injury": "a",
      "back from injury": "a", "available after injury": "a",
      "fit after injury": "a", "not suspended": "a",
      "no longer suspended": "a", "back from suspension": "a",
      "suspension over": "a", "ban over": "a",
      "not unavailable": "a", "no longer out": "a",
      "back from loan": "a", "returned from loan": "a",
      "no longer sidelined": "a", "not doubtful": "a",
      "no longer doubtful": "a",
      "returning from injury": "d", "major doubt": "d",
      "slight doubt": "d", "minor knock": "d",
      "fitness concern": "d", "being assessed": "d",
      "touch and go": "d", "race against time": "d",
      "unlikely to play": "d", unlikely: "d",
      "doubtful with injury": "d", "injury doubt": "d",
      "injury concern": "d", "injury worry": "d",
      "groin problem": "d", "muscle problem": "d",
      "dead leg": "d", hamstring: "d", dropped: "d",
      illness: "i", virus: "i", flu: "i", covid: "i",
      concussion: "i", "concussion protocol": "i",
      surgery: "i", "underwent surgery": "i", rehab: "i",
      rehabilitation: "i", "long term absentee": "i",
      "season ending": "i", "ruptured acl": "i",
      "expected to miss": "i", "will miss": "i",
      "misses out": "i", "failed fitness test": "i",
      "one match ban": "s", "serving a ban": "s",
      "suspended by club": "s",
      "yellow card accumulation": "s",
      "accumulated bookings": "s",
      "on international duty": "u", "away at afcon": "u",
      afcon: "u", "family reasons": "u",
      bereavement: "u", "paternity leave": "u",
      "personal leave": "u", "contract dispute": "u",
      "refusing to play": "u", departed: "u",
      released: "u", "free agent": "u",
      "no longer at club": "u", loan: "u",
      "loan move": "u", awol: "u", strike: "u",
      "not in matchday squad": "n", "not selected": "n",
      "left out": "n", omitted: "n",
      "ineligible to face parent club": "n",
      "cannot face parent club": "n",
      "not eligible": "n", "minor doubt": "d",
      "red card suspension": "s",
      gastroenteritis: "i", "food poisoning": "i",
      "contract terminated": "u",
      "left by mutual consent": "u",
      "serving suspension": "s",
      "serving a suspension": "s", ban: "s",
      "sent off": "s", "red card": "s",
      hernia: "i", appendicitis: "i", tonsillitis: "i",
      "chest infection": "i", "stomach bug": "i",
      "sickness bug": "i", "needs surgery": "i",
      "surgery required": "i", "ligament damage": "i",
      "with illness": "i", "out with illness": "i",
      "not in the matchday squad": "n",
      "left out of squad": "n", "dropped from squad": "n",
      "excluded from squad": "n", "frozen out": "n",
      "ineligible for this match": "n",
      "facing a late fitness test": "d",
      "race to be fit": "d", "in a race to be fit": "d",
      "late call": "d", "doubt for the weekend": "d",
      "50 50": "d",
      operation: "i", "not fit": "i", unfit: "i",
      "fitness doubt": "d", "removed from squad": "n",
      "five yellow cards": "s", "tenth booking": "s",
      "straight red": "s", "second yellow": "s",
      "violent conduct": "s", "doping ban": "s",
      "failed drug test": "s",
      // Crutches/plaster, a tournament absence, a
      // visa/registration hold and a yellow-card
      // accumulation never vetoed beside their
      // letter twins; back-in-training and the
      // other return spellings were unknown
      // doubts, and in-squad/on-bench read as
      // doubtful beside available.
      "on crutches": "i", "in plaster": "i",
      "asian cup": "u", "olympics": "u",
      "visa issue": "u", "registration issue": "n",
      "accumulation of yellow cards": "s", "recovering": "d",
      "returning to fitness": "d", "back in training": "d",
      "training individually": "d", "light training": "d",
      "non contact training": "d", "awaiting scan": "d",
      "scan pending": "d", "corked thigh": "d",
      "stinger": "d", "managed minutes": "d",
      "minutes managed": "d", "easing back": "d",
      "short of match fitness": "d", "doubtful for weekend": "d",
      "doubtful for the weekend": "d", "will be assessed": "d",
      "to be assessed": "d", "day to day": "d",
      "close to return": "d", "nearly fit": "d",
      "almost fit": "d", "in squad": "a",
      "travelled with squad": "a", "traveled with squad": "a",
      "on bench": "a",
      // A boot/cast/sling, hospital, a fracture,
      // tournament/disciplinary/visa absences, a
      // pending registration, limited training and a
      // game-time decision never read as their letter
      // twins; on-the-bench read as doubtful.
      "in a boot": "i", "wearing a boot": "i", "protective boot": "i",
      "using crutches": "i", "in a cast": "i", "wearing a cast": "i",
      "in a sling": "i", "hospitalised": "i", "hospitalized": "i",
      "in hospital": "i", "fracture": "i", "stress fracture": "i",
      "meniscus tear": "i", "separated shoulder": "i", "pneumonia": "i",
      "glandular fever": "i", "blood clot": "i", "provisional suspension": "s",
      "doping suspension": "s", "did not travel": "u", "not travelled": "u",
      "not traveled": "u", "disciplinary reasons": "u", "bereavement leave": "u",
      "family emergency": "u", "personal matter": "u", "personal issues": "u",
      "awaiting visa": "u", "awaiting work permit": "u", "awaiting clearance": "u",
      "military service": "u", "national service": "u", "world cup": "u",
      "euros": "u", "copa america": "u", "gold cup": "u",
      "olympic games": "u", "registration pending": "n", "pending registration": "n",
      "not yet registered": "n", "awaiting registration": "n", "cup ineligible": "n",
      "european ineligible": "n", "not in european squad": "n", "not in champions league squad": "n",
      "not in premier league squad": "n", "not fully fit": "d", "half fit": "d",
      "partly fit": "d", "partially fit": "d", "limited training": "d",
      "modified training": "d", "individual training": "d", "training alone": "d",
      "missed training": "d", "absent from training": "d", "not training": "d",
      "playing through pain": "d", "awaiting results": "d", "game time decision": "d",
      "gametime decision": "d", "matchday decision": "d", "sweating on fitness": "d",
      "waiting on fitness": "d", "fitness race": "d", "probable": "d",
      "question mark": "d", "out of favour": "d", "out of favor": "d", "transfer listed": "d",
      "on the bench": "a", "benched": "a", "substitute": "a",
      "named in squad": "a", "named on bench": "a", "in starting xi": "a",
      "in starting lineup": "a", "passed late fitness test": "a", "medical clearance": "a",
      "all clear": "a", "back in contention": "a", "expected to start": "a",
      "set to start": "a", "likely to start": "a", "ready": "a",
      // Served/overturned bans and full training were
      // unknown doubts; unavailable-for-selection, a
      // treatment room and a doping violation never
      // vetoed (mirror of scout.py).
      "unavailable for selection": "u", "not available for selection": "n", "available for the weekend": "a",
      "available for weekend": "a", "fit and available": "a", "fully fit and available": "a",
      "suspension served": "a", "ban served": "a", "ban completed": "a",
      "ban ended": "a", "ban expired": "a", "ban overturned": "a",
      "ban rescinded": "a", "ban lifted": "a", "suspension ended": "a",
      "suspension completed": "a", "suspension lifted": "a", "suspension overturned": "a",
      "returned from suspension": "a", "available following suspension": "a", "available after suspension": "a",
      "no longer unavailable": "a", "passed medical": "a", "passed his medical": "a",
      "completed full training": "a", "trained fully": "a", "in full training": "a",
      "resumed full training": "a", "back in full training": "a", "full training": "a",
      "pain free": "a", "symptom free": "a", "scan clear": "a",
      "clear scan": "a", "injury cleared": "a", "without injury": "a",
      "on four yellow cards": "a", "will not play": "u", "wont feature": "u",
    "one yellow from ban": "a", "one yellow from a ban": "a",
    "close to a ban": "a", "ban risk": "a", "suspension risk": "a",
    "fitness test passed": "a", "will not feature": "u",
    "absence confirmed": "i", "personal leave of absence": "u",
    "return date unknown": "i", "back next week": "i",
    "not expected to feature": "d", "limited minutes": "d",
    "minutes cap": "d", "rotation risk": "d", "bench risk": "d",
    "expected to be benched": "d",
      "won't feature": "u", "not expected to play": "u", "set to miss out": "i",
      "indefinite absence": "i", "undergoing treatment": "i", "receiving treatment": "i",
      "in treatment room": "i", "on the treatment table": "i", "not in training": "d",
      "did not train": "d", "unable to train": "d", "withdrew from squad": "n",
      "withdrawn from squad": "n", "pulled out of squad": "n", "late withdrawal": "n",
      "visa delay": "u", "work permit delay": "u", "registration delay": "n",
      "doping violation": "s", "anti doping violation": "s", "failed a drugs test": "s",
      "positive drugs test": "s", "red carded": "s", "shown a red card": "s",
      "sent off in last match": "s", "accumulated five yellow cards": "s", "five bookings": "s",
      "ten bookings": "s", "minor issue": "d", "slight issue": "d",
      "precautionary withdrawal": "d", "withdrawn as a precaution": "d", "load management": "d",
      "minutes restriction": "d", "restricted minutes": "d", "building fitness": "d",
      "lacking match sharpness": "d", "not match sharp": "d", "returned to training": "d",
      "resumed training": "d", "back training": "d", "training again": "d",
      // A setback/tear, a player carried off, a
      // positive test and a disciplinary exile never
      // vetoed; a minor injury vetoed outright and
      // not-ruled-out was an unknown doubt (mirror of
      // scout.py).
      "not ruled out": "a", "no longer banned": "a",
      "not sidelined": "a", "playing despite injury": "a",
      "fit despite knock": "a", "injury not serious": "d",
      "ban appeal successful": "a", "appeal successful": "a",
      "injury scare": "d", "minor injury": "d",
      "slight injury": "d", "doubtful but expected to play": "d",
      "ahead of schedule": "d", "close to fitness": "d",
      "nearing return": "d", "nearing a return": "d",
      "imminent return": "d", "expected back": "d",
      "due back": "d", "return imminent": "d",
      "in line to return": "d", "could return": "d",
      "may return": "d", "might feature": "d",
      "could feature": "d", "pushing to be fit": "d",
      "battling to be fit": "d", "struggling to be fit": "d",
      "carrying a knock": "d", "carrying an injury": "d",
      "setback": "i", "suffered a setback": "i",
      "injury setback": "i", "relapse": "i",
      "reinjured": "i", "re injured": "i",
      "limped off": "i", "subbed off injured": "i",
      "substituted injured": "i", "stretchered off": "i",
      "carried off": "i", "withdrawn injured": "i",
      "failed to recover": "i", "not recovered": "i",
      "still injured": "i", "still out": "i",
      "remains out": "i", "remains sidelined": "i",
      "continues to miss out": "i", "yet to return": "i",
      "no return date": "i", "unknown return date": "i",
      "weeks away": "i", "months away": "i",
      "behind schedule": "i", "rolled ankle": "i",
      "bruised ribs": "i", "cracked ribs": "i",
      "concussed": "i", "shin splints": "i",
      "plantar fasciitis": "i", "achilles tendinitis": "i",
      "patellar tendinitis": "i", "tennis elbow": "i",
      "sciatica": "i", "migraine": "i",
      "covid positive": "i", "tested positive": "i",
      "positive covid test": "i", "self isolating": "i",
      "quarantine": "i", "isolation": "i",
      "family bereavement": "u", "compassionate grounds": "u",
      "personal grounds": "u", "disciplinary": "u",
      "club suspension": "s", "internal suspension": "s",
      "dropped for disciplinary reasons": "u",
      "breach of discipline": "u", "refused to travel": "u",
      "refusing to train": "u", "training with reserves": "u",
      "exiled from first team": "u",
      "banished from squad": "u",
      "surplus to requirements": "u",
      "released by club": "u", "mutual termination": "u",
      "terminated contract": "u", "sacked": "u",
      "dismissed": "u", "walked out": "u",
      "quit club": "u", "retirement": "u", "retiring": "u",
      "cleared to train": "d", "cleared for training": "d",
      // Not-fit/contract/rehab/contention spellings and
      // a pending appeal were unknown doubts beside
      // their letter twins; playing through injury
      // vetoed a man who is playing (mirror of
      // scout.py).
      "out of contract": "u", "without a club": "u",
      clubless: "u", "contract expired": "u",
      "leave of absence": "u", "extended leave": "u",
      "in rehab": "i", "undergoing rehab": "i",
      "in rehabilitation": "i", "not in contention": "n",
      "out of contention": "n", "not involved": "n",
      "did not feature": "n", "not travelling": "n",
      "not traveling": "n", "no chance": "i",
      "zero chance": "i", "minutes limit": "d",
      "not yet eligible": "n", "yet to be registered": "n",
      "registration incomplete": "n",
      "playing through injury": "d",
      "playing through the injury": "d",
      "ban appeal pending": "d",
      "suspension appeal pending": "d",
      "appeal pending": "d", "set to miss": "i",
      "will be missing": "i", loaned: "u",
      "doubtful starter": "d",
      // No-part/sidelines/absence spellings, a failed
      // medical and a cancelled contract never vetoed
      // beside "will not feature"; "just back from
      // injury" vetoed outright via the injury suffix,
      // and a won ban appeal / ban risk / passed scan
      // read as unknown doubts (mirror of scout.py).
      "won't play": "u", "will not be available": "u",
      "not going to play": "u", "on the sidelines": "i",
      "no timeline for return": "i", "return date tbc": "i",
      "long term absence": "i", "extended absence": "i",
      "absence": "i", "will sit out": "u", "sitting out": "u",
      "not in travelling squad": "n", "not in traveling squad": "n",
      "not part of squad": "n", "deregistered": "n",
      "contract cancelled": "u", "contract canceled": "u",
      "will play no part": "u", "plays no part": "u",
      "no part to play": "u", "takes no part": "u",
      "will take no part": "u", "medically ruled out": "i",
      "not medically cleared": "i", "not cleared to play": "i",
      "failed medical": "i", "out of action": "i",
      "late decision": "d", "decision on matchday": "d",
      "matchday call": "d", "precautionary": "d",
      "only just returned": "d", "just back from injury": "d",
      "first game back": "d", "returning to action": "d",
      "ban appeal won": "a", "one booking away from suspension": "a",
      "one yellow away from suspension": "a",
      "at risk of suspension": "a", "return from suspension": "a",
      "given the all clear": "a", "passed scan": "a",
      "scan came back clear": "a", "no structural damage": "a",
      "free to play": "a", "eligible again": "a",
      "in line to start": "a", "expected to be available": "a",
      "should be available": "a", "likely to be fit": "a",
      "available despite knock": "a",
      "suspension starts now": "s",
      "ban begins this week": "s"
    };
    /* Own-property only: a "constructor" status keyed
       as the Object constructor, not a status code. */
    if (Object.prototype.hasOwnProperty.call(words, text)) {
      return words[text];
    }
    // A temporal/event qualifier hid the bare word:
    // "sidelined until January", "doubtful for
    // Saturday", "fit for Saturday", "on loan until
    // June" were unknown doubts beside their bare
    // twins. The longest known status prefixing the
    // text, followed by a qualifier word, is that
    // status (mirror of scout.py).
    function qualified(t) {
      if (/^(no|not) /.test(t) && /doubt$/.test(t)) {
        return "a";
      }
      var m = /^(\d{1,3})\s*(?:%|percent) chance/.exec(t);
      if (m) {
        var chance = parseInt(m[1], 10);
        return chance === 0 ? "i"
          : chance >= 100 ? "a" : "d";
      }
      if (/awaiting\b.*\b(visa|permit|clearance|registration)\b/.test(t) ||
          /\b(visa|work permit|registration) pending\b/.test(t)) {
        return t.indexOf("registration") !== -1 ? "n" : "u";
      }
      if (/\binjury (until|for)\b/.test(t) &&
          !/^(minor|slight) /.test(t)) return "i";
      var qualifiers = ["until", "for", "with", "due",
        "from", "at", "on", "in", "by", "pending",
        "despite", "after", "before", "against", "over",
        "through", "to", "of", "out", "again", "now",
        "soon", "the", "a", "an", "his", "her", "their"];
      var keys = Object.keys(words).sort(function (a, b) {
        return b.length - a.length;
      });
      for (var i = 0; i < keys.length; i++) {
        var key = keys[i];
        if (key === "ready" &&
            t.indexOf("ready to return") === 0) continue;
        if (t.indexOf(key + " ") === 0) {
          var rest = t.slice(key.length + 1).split(" ")[0];
          if (qualifiers.indexOf(rest) !== -1 ||
              words[key] === "d" ||
              /miss$/.test(key)) return words[key];
        }
      }
      return "";
    }
    return (/ ban$/.test(text) &&
        /^(served|completed|finished|returned|back|available|fit|recovered|no|avoided|escaped|one booking|one yellow|close to|risk of|possible|facing) /.test(text)
      ? "a"
      : /^(appealing|appeal) /.test(text) &&
        / (ban|suspension)$/.test(text) ? "d"
      : / injury$/.test(text) &&
        /^(recovered|back|available|fit|returned|cleared|shook off|overcame|no|without) /.test(text)
        ? "a"
      : /^(no|not) /.test(text) && /doubt$/.test(text)
      ? "a"
      : / injury (doubt|concern|worry)$/.test(text)
      ? "d" : /^(broken|fractured|torn|dislocated|sprained|twisted|ruptured) /.test(text)
        ? "i"
      : / ban$/.test(text) ||
        /^suspended /.test(text) ||
        /^banned for /.test(text) ? "s"
      : / suspension$/.test(text) &&
        !/^(served|completed|finished|returned|back|available|fit|recovered|no|avoided|escaped|one booking|one yellow|close to|at risk|risk of|possible|appeal|appealing|suspension lifted|suspension over|suspension ended|suspension completed|suspension overturned) /.test(text) &&
        !/^(suspension lifted|suspension over|suspension ended|suspension completed|suspension overturned)$/.test(text)
        ? "s"
      : /^(fit|available|cleared) despite /.test(text) ? "a"
      : / (strain|knock|problem|spasm|issue|tightness|soreness|stiffness|swelling|bruising|discomfort|niggle|twinge|pain|inflammation)$/.test(text) ? "d"
      : /^will miss /.test(text) ? "i"
      : /^(leaving club|joined another club)$/.test(text) ? "u"
      : /^departed /.test(text) ||
        (/^joined /.test(text) && / on loan$/.test(text)) ? "u"
      : /^(operation|surgery) required$/.test(text) ? "i"
      : /^(likely|expected) to play$/.test(text) ? "a"
      : /^(not match fit|lacking match fitness|ankle|knee|cramp|fatigue|on the mend|assessment needed|scan needed)$/.test(text) ? "d"
      : /^(expected|due) back/.test(text) ? "d"
      : / doubt$/.test(text) && !/^(no|not) /.test(text) ? "d"
      : / (injury|operation|surgery|tear|infection)$/.test(text)
        ? "i" : qualified(text) || text);
  }

  function validateTransfer(rows, bank, outRow, inPlayer) {
    var reasons = [];
    rows = Array.isArray(rows) ? rows : [];
    if (!outRow || typeof outRow !== "object") {
      reasons.push("Pick a player to sell first.");
    }
    if (!inPlayer || typeof inPlayer !== "object") {
      reasons.push("Pick a player to buy first.");
    }
    if (reasons.length) return { ok: false, reasons: reasons };
    /* Unknown position/club on both sides compared equal and
     * passed: mirror of transfers.py, which blocks both. */
    var outPos = posOf(outRow.position);
    var inPos = posOf(inPlayer.position);
    if (!outPos || !inPos) {
      reasons.push("Unknown position.");
    }
    if (!clubKey(outRow.team_short) || !clubKey(inPlayer.team)) {
      reasons.push("Unknown club.");
    }
    if (outPos && inPos && outPos !== inPos) {
      reasons.push(
        inPlayer.name +
          " is a " +
          inPlayer.position +
          " — replacements must be the same position as " +
          outRow.web_name +
          " (" +
          outRow.position +
          ")."
      );
    }
    function samePlayer(r, name, team) {
      /* Folded identity, as clubCounts already knew: raw
       * lowercase read owned "Ødegaard" and incoming
       * "Odegaard" as two men and passed signing him again. */
      return r && typeof r.web_name === "string" &&
        typeof name === "string" &&
        nameKey(r.web_name, r.team_short) ===
          nameKey(name, team) &&
        clubKey(team) !== "";
    }
    var owned = rows.some(function (r) {
      return samePlayer(r, inPlayer.name, inPlayer.team);
    });
    if (owned) reasons.push(inPlayer.name + " is already in the squad.");
    var sellingOwned = rows.some(function (r) {
      return samePlayer(r, outRow.web_name, outRow.team_short);
    });
    if (!sellingOwned) {
      // Mirror of transfers.py: selling a player you do not own
      // credits his club with a departure that never happens.
      reasons.push(outRow.web_name + " is not in the squad.");
    }
    /* isFinite(null) is true, so a null cost passed as £0 and
     * then crashed on toFixed in the message below. A price
     * must be an actual number (a numeric string parses, as in
     * transfers.py). */
    function priceOf(value) {
      return plainNumber(value);
    }
    var bankN = priceOf(bank);
    /* The sale raises the selling price, not the current
     * price; a corrupt selling price is unknown and falls
     * back to current cost, mirror of transfers.py. Above
     * the current cost is corrupt too: a sale raises at
     * most that, so £15.0m on a £5.0m player invented bank. */
    var sellPrice = priceOf(outRow.selling_price);
    var currentCost = priceOf(outRow.cost);
    var outCost = isFinite(sellPrice) && sellPrice >= 3 &&
        sellPrice <= 20 && round1(sellPrice) === sellPrice &&
        (!isFinite(currentCost) || sellPrice <= currentCost + 1e-9)
      ? sellPrice : currentCost;
    var inPrice = priceOf(inPlayer.price);
    if (!isFinite(bankN) || !isFinite(outCost) ||
        !isFinite(inPrice) || bankN < 0 || bankN > 100 ||
        outCost < 3 || outCost > 20 ||
        inPrice < 3 || inPrice > 20 ||
        /* Prices and bank are whole tenths: £5.05m passed
         * affordability against money that does not exist,
         * as the stored-transfer check already knew. */
        round1(bankN) !== bankN || round1(outCost) !== outCost ||
        round1(inPrice) !== inPrice) {
      /* Negative prices/bank are corrupt, not a bargain,
       * and no FPL player costs £0.1m or £99m: mirror of
       * transfers.py. */
      reasons.push("Bank or price data is missing.");
    } else if (inPrice > outCost + bankN + 1e-9) {
      reasons.push(
        inPlayer.name +
          " costs £" +
          inPrice.toFixed(1) +
          "m, only £" +
          round1(outCost + bankN).toFixed(1) +
          "m available (" +
          outRow.web_name +
          " £" +
          outCost.toFixed(1) +
          "m + bank £" +
          bankN.toFixed(1) +
          "m)."
      );
    }
    var counts = clubCounts(rows);
    /* The cap binds the resulting squad: exempting same-club
     * swaps let a squad already holding four from one club
     * swap within it and stay at four, presented as legal.
     * Mirror of transfers.py. */
    var resulting = (counts[clubKey(inPlayer.team)] || 0) + 1 -
      (clubKey(inPlayer.team) === clubKey(outRow.team_short) &&
        clubKey(inPlayer.team) !== "" && sellingOwned ? 1 : 0);
    if (resulting > MAX_PER_CLUB) {
      reasons.push(
        "That would be " + resulting + " players from " +
          inPlayer.team +
          " (max 3 per club)."
      );
    }
    var chanceNumber = plainNumber(inPlayer.chance_of_playing);
    var chance = isFinite(chanceNumber) ? chanceNumber : null;
    var status = statusCode(inPlayer.status);
    if (chance === 0) {
      reasons.push(inPlayer.name +
        " has a 0% chance of playing.");
    } else if (["i", "s", "u", "n"].indexOf(status) !== -1 &&
        !(chance > 0)) {
      reasons.push(inPlayer.name + " is " + {
        i: "injured", s: "suspended",
        u: "unavailable", n: "not in the squad",
      }[status] + " with no chance of playing published.");
    }
    return { ok: reasons.length === 0, reasons: reasons };
  }

  function clampedFree(base) {
    /* Mirror of config.py _clean_free_transfers: a quoted
     * "2" is two free transfers, and a fractional 2.9 is
     * corrupt data reading as none — flooring it invented
     * two and priced a hit as free. */
    var free = plainNumber(base ? base.free_transfers : null);
    if (!isFinite(free) || Math.floor(free) !== free) free = 0;
    return Math.max(0, Math.min(MAX_BANKED_TRANSFERS, free));
  }

  function transferCount(decisions) {
    return decisions && Array.isArray(decisions.transfers)
      ? decisions.transfers.length : 0;
  }

  function pointsCost(base, decisions) {
    if (transfersAreFree(decisions)) return 0;
    var free = clampedFree(base);
    var paid = Math.max(0, transferCount(decisions) - free);
    return paid * POINTS_PER_EXTRA_TRANSFER;
  }

  /* Cost of the NEXT transfer, before it is added. */
  function nextTransferCost(base, decisions) {
    if (transfersAreFree(decisions)) return 0;
    var free = clampedFree(base);
    return transferCount(decisions) < free ? 0 : POINTS_PER_EXTRA_TRANSFER;
  }

  /* Free transfers available NEXT gameweek. Unused transfers
   * bank automatically, so spending one of two leaves two next
   * week (one unused plus the weekly one), not one: the old
   * arithmetic only added the weekly transfer when the week was
   * explicitly rolled, and read as if a partial spend lost it.
   * A Wildcard/Free Hit week keeps the banked count unchanged. */
  function freeTransfersEnd(base, decisions) {
    var start = clampedFree(base);
    if (transfersAreFree(decisions)) {
      /* Retained, but never zero: the weekly transfer still
       * arrives, so a chip week entered with none banked
       * does not leave next week with none either. */
      return Math.max(1, start);
    }
    var unused = Math.max(0, start - transferCount(decisions));
    return Math.min(MAX_BANKED_TRANSFERS, unused + 1);
  }

  /* ---------- Derived view ---------- */

  /* Apply one week of decisions to the dashboard data and return
   * everything the page renders from. `data` is docs/data.json.
   * base = {free_transfers, bank, chips}; rows = data.team.rows;
   * captainSquad = data.captain.squad; scout = data.scout. */
  function applyDecisions(data, decisions) {
    data = data && typeof data === "object" ? data : {};
    var base = data.team && typeof data.team === "object"
      ? data.team : {};
    var meta = data.meta && typeof data.meta === "object"
      ? data.meta : {};
    var d = validateDecisions(decisions, meta.next_gameweek);
    var ignored = (decisions && Array.isArray(decisions.transfers)
      ? decisions.transfers.length
      : 0) - d.transfers.length;

    /* A stored chip that was already spent in an earlier week
     * (or is not playable this week) must not make transfers
     * free or triple the captain: chipState already knew, but
     * transfersAreFree/tripled read the raw stored list. */
    d.chipsUsed = d.chipsUsed.filter(function (chip) {
      var probe = { gameweek: d.gameweek, chipsUsed: [] };
      return chipState(base.chips, probe, chip).state === "available";
    });
    var rows = (Array.isArray(base.rows) ? base.rows : [])
      .filter(function (r) { return r && typeof r === "object"; })
      .map(clone);
    var removed = [];
    /* A negative or oversized bank is corrupt, not money
     * owed or invented; bank is whole tenths (mirror of
     * config.py _clean_bank). */
    var bankRaw = plainNumber(base.bank);
    var bank = isFinite(bankRaw) && bankRaw >= 0 && bankRaw <= 100
      ? Math.floor(bankRaw * 10 + 1e-9) / 10 : 0;
    var bankStart = bank;
    var appliedTransfers = [];
    d.transfers.forEach(function (t) {
      var idx = rows.findIndex(function (r) {
        return nameKey(r.web_name, r.team_short) ===
          nameKey(t.out, t.outTeam);
      });
      if (idx === -1) {
        ignored += 1;
        return;
      }
      /* Look in the full player pool, not just the top-20 scout
       * list: a signing off that list used to arrive with no
       * form, no fixture and an invented "available" status. */
      /* A corrupt non-array pool crashed replay outright. */
      var scoutRow = (Array.isArray(data.scout)
        ? data.scout : []).find(function (s) {
        return s && typeof s === "object" &&
          nameKey(s.name, s.team) === nameKey(t.in, t.inTeam);
      }) || (Array.isArray(data.players)
        ? data.players : []).find(function (s) {
        return s && typeof s === "object" &&
          nameKey(s.name, s.team) === nameKey(t.in, t.inTeam);
      });
      /* Re-check a stored transfer against the current squad,
       * bank and pool before applying it. Decisions are saved
       * against one data refresh and replayed against the next:
       * without this a stale or hand-edited transfer could buy
       * a fourth player from one club, the wrong position, an
       * injured player, or a signing the bank cannot cover,
       * and the page presented the illegal squad as legal.
       * Prices are re-read at replay too: the stored outPrice
       * against a since-fallen current cost invented bank out
       * of nothing (stored £10m out, current £5m, £5m in left a
       * phantom £5m), and a stored inPrice let a signing whose
       * price had risen past the bank through at the old one. */
      /* isFinite(null) is true: a null current cost blocked
       * the stored-price fallback and dropped the transfer. */
      function priceValue(value, fallback) {
        var n = plainNumber(value);
        return isFinite(n) ? n : fallback;
      }
      /* The sale raises the selling price where the row
       * carries one, else the current cost. */
      var rowSell = priceValue(rows[idx].selling_price, null);
      var rowCost = priceValue(rows[idx].cost, null);
      var outPrice = rowSell != null && rowSell >= 3 &&
          rowSell <= 20 &&
          Math.abs(rowSell * 10 - Math.round(rowSell * 10)) < 1e-9 &&
          (rowCost == null || rowSell <= rowCost + 1e-9)
        ? rowSell : priceValue(rows[idx].cost, t.outPrice);
      var inPrice = scoutRow
        ? priceValue(scoutRow.price, t.inPrice) : t.inPrice;
      var checkRow = clone(rows[idx]);
      checkRow.cost = outPrice;
      checkRow.selling_price = outPrice;
      var check = validateTransfer(rows, bank, checkRow, {
        name: t.in,
        team: t.inTeam,
        position: scoutRow ? scoutRow.position : t.position,
        price: inPrice,
        status: scoutRow ? scoutRow.status : null,
        chance_of_playing: scoutRow
          ? scoutRow.chance_of_playing : null,
      });
      if (!check.ok) {
        ignored += 1;
        return;
      }
      var applied = clone(t);
      applied.outPrice = outPrice;
      applied.inPrice = inPrice;
      appliedTransfers.push(applied);
      removed.push(rows[idx]);
      rows.splice(idx, 1);
      bank = round1(bank + outPrice - inPrice);
      rows.push({
        /* The signing's id, so the XI picker tells him from
         * a same-web-name squadmate at the same club. */
        id: scoutRow && scoutRow.id != null ? scoutRow.id : null,
        web_name: t.in,
        team_short: t.inTeam,
        position: scoutRow ? scoutRow.position : t.position,
        cost: inPrice,
        selling_price: inPrice,
        total_points: scoutRow ? scoutRow.points : null,
        /* Shrunk form: the XI scorer prefers it from the pool
         * row, but a signing whose pool row is not matched
         * there still arrives with the marked-down figure. */
        form: scoutRow
          ? (scoutRow.form_shrunk != null ? scoutRow.form_shrunk
            : scoutRow.form) : null,
        status: scoutRow
          ? (statusCode(scoutRow.status) !== "a" && scoutRow.news
              ? scoutRow.news
              : { a: "available", d: "doubtful", i: "injured",
                  s: "suspended", u: "unavailable",
                  n: "not available" }[statusCode(scoutRow.status)] ||
                "no live data")
          : "no live data",
        next_fixture: scoutRow && scoutRow.next_fixture
          ? clone(scoutRow.next_fixture) : null,
        isNew: true,
      });
    });

    var squadValue = round1(
      rows.reduce(function (sum, r) {
        // A negative or text cost is corrupt, not a discount
        // on the squad value.
        return sum + (typeof r.cost === "number" &&
          isFinite(r.cost) && r.cost >= 0 ? r.cost : 0);
      }, 0)
    );

    // Captain: override if it is still in the squad, else the
    // scout's top pick that is still in the squad.
    var inSquad = function (name) {
      return rows.some(function (r) {
        return nameKey(r.web_name, "") === nameKey(name, "");
      });
    };
    var captainData = data.captain && typeof data.captain === "object"
      ? data.captain : {};
    /* Squad picks are pre-transfer: a star signed this week
     * is only in the pool picks, and selling the old captain
     * for him left the page with no captain at all (or the
     * second pick) however obvious the armband was. Merge
     * both lists, keep whoever is in the squad now, one row
     * per player, best score first. */
    var captainByKey = Object.create(null);
    [].concat(
      Array.isArray(captainData.squad) ? captainData.squad : [],
      Array.isArray(captainData.pool) ? captainData.pool : []
    ).forEach(function (c) {
      if (!c || typeof c !== "object" || !inSquad(c.name)) return;
      if (c.team && !rows.some(function (r) {
        return nameKey(r.web_name, r.team_short) ===
          nameKey(c.name, c.team);
      })) return;
      /* Id first: two same-web-name captains at one club
       * merged into one pick, keeping the higher score
       * under whichever name row arrived first. */
      var idNumber = plainNumber(c.id);
      var key = isFinite(idNumber) &&
          Math.floor(idNumber) === idNumber
        ? "id:" + idNumber : nameKey(c.name, c.team);
      var score = typeof c.score === "number" && isFinite(c.score)
        ? c.score : null;
      if (!captainByKey[key] ||
          (score != null &&
            (captainByKey[key].score == null ||
              score > captainByKey[key].score))) {
        captainByKey[key] = c;
      }
    });
    var captainList = Object.keys(captainByKey).map(function (key) {
      return captainByKey[key];
    }).sort(function (a, b) {
      var sa = typeof a.score === "number" && isFinite(a.score)
        ? a.score : -Infinity;
      var sb = typeof b.score === "number" && isFinite(b.score)
        ? b.score : -Infinity;
      return sb - sa;
    });
    var captain = null;
    var isOverride = false;
    if (d.captain && inSquad(d.captain)) {
      var known = captainList.find(function (c) {
        return nameKey(c.name, "") === nameKey(d.captain, "");
      });
      captain = {
        name: d.captain,
        team: known ? known.team : undefined,
        score: known ? known.score : null,
        reason: known
          ? known.reason
          : "Your pick — outside the exported captain picks, so no captain score is shown.",
      };
      isOverride = true;
    } else if (captainList.length) {
      captain = clone(captainList[0]);
    }
    var tripled = d.chipsUsed.indexOf("triple_captain") !== -1;
    /* The captain score is an arbitrary ranking score, not
     * points, so Triple Captain does not scale it. The chip
     * makes the captain's points count three times instead of
     * two — a 1.5x uplift on the normal captain contribution,
     * not a doubling of anything shown here. The flag is carried
     * through so the page can say so. */

    var chips = Object.create(null);
    CHIPS.forEach(function (chip) {
      chips[chip] = chipState(base.chips, d, chip);
    });

    d.transfers = appliedTransfers;
    return {
      gameweek: d.gameweek,
      decisions: d,
      ignored: ignored,
      squadRows: rows,
      removedRows: removed,
      bank: bank,
      // Was the post-transfer bank, so the "was £x" line
      // beside the bank could never appear.
      bankStart: bankStart,
      squadValue: squadValue,
      totalValue: round1(squadValue + bank),
      freeTransfersStart: clampedFree(base),
      freeTransfersEnd: freeTransfersEnd(base, d),
      pointsCost: pointsCost(base, d),
      transfersFree: transfersAreFree(d),
      rolled: d.rolled,
      captain: captain,
      captainIsOverride: isOverride,
      captainTripled: tripled,
      /* Name plus club: filtering by name alone dropped the
       * captain's namesake from the alternatives. */
      captainAlts: captainList.filter(function (c) {
        if (!captain) return true;
        var cId = plainNumber(c.id);
        var captainId = plainNumber(captain.id);
        if (isFinite(cId) && isFinite(captainId)) {
          return cId !== captainId;
        }
        return c.name !== captain.name ||
          clubKey(c.team) !== clubKey(captain.team);
      }),
      chips: chips,
    };
  }

  /* ---------- Storage ---------- */

  /* A scope namespaces one manager's decisions: the default view
   * uses no scope, so existing saved decisions keep their keys. A
   * foreign team loaded by entry ID uses scope "entry<id>", so one
   * visitor's decisions never touch another manager's. */
  function storageKey(gameweek, scope) {
    return (
      "fpl-scout.decisions.v1.gw" +
      gameweek +
      (scope ? "." + scope : "")
    );
  }

  /* A storage backend is {getItem(k), setItem(k, v), removeItem(k)}.
   * localStorage in the browser; an in-memory map under node/tests. */
  function memoryBackend() {
    var map = Object.create(null);
    return {
      getItem: function (k) {
        return Object.prototype.hasOwnProperty.call(map, k) ? map[k] : null;
      },
      setItem: function (k, v) {
        map[k] = String(v);
      },
      removeItem: function (k) {
        delete map[k];
      },
    };
  }

  function defaultBackend() {
    try {
      if (typeof localStorage !== "undefined" && localStorage) {
        return localStorage;
      }
    } catch (e) {
      /* storage unavailable (private mode, blocked) — fall through */
    }
    return memoryBackend();
  }

  function createStore(backend, scope) {
    var store = backend || defaultBackend();
    return {
      load: function (gameweek) {
        var raw = null;
        try {
          raw = store.getItem(storageKey(gameweek, scope));
        } catch (e) {
          raw = null;
        }
        if (!raw) return emptyDecisions(gameweek);
        try {
          return validateDecisions(JSON.parse(raw), gameweek);
        } catch (e) {
          return emptyDecisions(gameweek);
        }
      },
      save: function (decisions) {
        try {
          store.setItem(
            storageKey(decisions.gameweek, scope),
            JSON.stringify(decisions)
          );
          return true;
        } catch (e) {
          return false;
        }
      },
      clear: function (gameweek) {
        try {
          store.removeItem(storageKey(gameweek, scope));
        } catch (e) {
          /* ignore */
        }
      },
      /* Serialise for the future repo-file sync (phase 2): the same
       * JSON shape, so docs/decisions.json is this object verbatim. */
      serialise: function (decisions) {
        return JSON.stringify(decisions, null, 2);
      },
    };
  }

  return {
    VERSION: VERSION,
    CHIPS: CHIPS,
    CHIP_LABELS: CHIP_LABELS,
    MAX_BANKED_TRANSFERS: MAX_BANKED_TRANSFERS,
    POINTS_PER_EXTRA_TRANSFER: POINTS_PER_EXTRA_TRANSFER,
    emptyDecisions: emptyDecisions,
    validateDecisions: validateDecisions,
    chipState: chipState,
    canUseChip: canUseChip,
    transfersAreFree: transfersAreFree,
    validateTransfer: validateTransfer,
    pointsCost: pointsCost,
    nextTransferCost: nextTransferCost,
    freeTransfersEnd: freeTransfersEnd,
    applyDecisions: applyDecisions,
    storageKey: storageKey,
    memoryBackend: memoryBackend,
    createStore: createStore,
  };
});
