/* Load another manager's team in the browser.
 *
 * The FPL API does not send CORS headers, so a page on GitHub Pages
 * cannot call it directly. The three small entry calls (picks, entry,
 * history) go through the AllOrigins public proxy, which fetches the
 * URL and returns the API's JSON inside a wrapper. The player data
 * (form, fixtures, prices) comes from this dashboard's own data.json,
 * so only those three calls travel over the proxy. If the proxy is
 * down, or the entry does not exist, the load fails with a plain
 * message and the dashboard keeps showing the default team.
 *
 * The captain and transfer logic here is a port of the Python
 * versions (src/fpl/captain.py and src/fpl/transfers.py): same
 * captain score, same sell score, same replacement rules — one
 * player per club at most three, same position, affordable, not
 * already owned, not injured, at least 90 minutes played.
 *
 * Works in the browser (window.FplForeign) and under node
 * (module.exports) so the same code is tested and shipped.
 */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.FplForeign = api;
  }
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  var API_BASE = "https://fantasy.premierleague.com/api/";
  var PROXY = "https://api.allorigins.win/get?url=";
  var FETCH_TIMEOUT_MS = 20000;
  var MAX_BANKED_TRANSFERS = 5; /* Official cap: five free transfers banked in total. */
  var MAX_PER_CLUB = 3;

  var CHIP_NAMES = {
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

  function chipNameOf(value) {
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
    if (Object.prototype.hasOwnProperty.call(CHIP_NAMES, name)) {
      return CHIP_NAMES[name];
    }
    var bare = name.replace(/[\s_\-#]*\(?[12]\)?$/, "");
    return Object.prototype.hasOwnProperty.call(CHIP_NAMES, bare)
      ? CHIP_NAMES[bare] : null;
  }

  function discountScore(score, factor) {
    var f = Math.max(0, Math.min(1, factor));
    if (!isFinite(score)) return 0;
    return score >= 0 ? score * f : score * (2 - f);
  }

  function round1(x) {
    return Math.round(x * 10) / 10;
  }

  function round2(x) {
    return Math.round(x * 100) / 100;
  }

  /* An entry ID is the number in a team URL on the FPL site, e.g.
   * fantasy.premierleague.com/entry/522419/event/12/ means 522419. */
  function validateEntryId(value) {
    var text = String(value == null ? "" : value).trim();
    if (!/^[1-9][0-9]{0,8}$/.test(text)) {
      return {
        ok: false,
        message: "Enter your FPL entry ID — the number in your team URL.",
      };
    }
    return { ok: true, id: parseInt(text, 10) };
  }

  function fetchWithTimeout(url, fetchFn) {
    var controller = new AbortController();
    var timer = setTimeout(function () {
      controller.abort();
    }, FETCH_TIMEOUT_MS);
    return fetchFn(url, { signal: controller.signal })
      .then(function (res) {
        clearTimeout(timer);
        if (!res.ok) {
          throw new Error("proxy returned HTTP " + res.status);
        }
        return res.json();
      })
      .catch(function (err) {
        clearTimeout(timer);
        throw err;
      });
  }

  /* One API call through the proxy. The proxy wraps the API's JSON
   * as a string in the "contents" field. */
  function fetchViaProxy(path, fetchFn) {
    var url = PROXY + encodeURIComponent(API_BASE + path);
    return fetchWithTimeout(url, fetchFn).then(function (outer) {
      var inner;
      try {
        inner = JSON.parse(outer.contents);
      } catch (err) {
        throw new Error("the proxy did not return FPL data");
      }
      return inner;
    });
  }

  /* The three calls a foreign team needs: the current gameweek's
   * picks, the entry (for the bank) and the history (for chips and
   * free transfers). */
  function fetchEntryData(entryId, currentEvent, fetchFn) {
    fetchFn = fetchFn || fetch;
    // Validate here too, not only in the form: this function is
    // exported, and an unchecked id walked out of the entry
    // path in the proxy URL.
    var check = validateEntryId(entryId);
    if (!check.ok || validGameweek(currentEvent) === null) {
      return Promise.reject(new Error("invalid entry id or gameweek"));
    }
    entryId = check.id;
    var picksPath =
      "entry/" + entryId + "/event/" + currentEvent + "/picks/";
    return Promise.all([
      fetchViaProxy(picksPath, fetchFn),
      fetchViaProxy("entry/" + entryId + "/", fetchFn),
      fetchViaProxy("entry/" + entryId + "/history/", fetchFn),
    ]).then(function (parts) {
      var picks = parts[0];
      var entry = parts[1];
      var history = parts[2];
      if (!picks || !Array.isArray(picks.picks)) {
        throw new Error("entry " + entryId + " was not found");
      }
      if (!entry || typeof entry.last_deadline_bank !== "number") {
        throw new Error("entry " + entryId + " was not found");
      }
      return { picks: picks, entry: entry, history: history || {} };
    });
  }

  /* Chips come in two sets: the first expires at the GW19
   * deadline, the second runs GW20-38, so a chip used in the
   * first half is available again in the second. */
  function validGameweek(value) {
    return typeof value === "number" && isFinite(value) &&
      Math.floor(value) === value && value >= 1 && value <= 38
      ? value : null;
  }

  function deriveChips(history, nextGameweek) {
    /* A corrupt next gameweek (NaN, 99, "20") made every
     * same-half comparison false in a different direction:
     * NaN hid a second-half Bench Boost already spent.
     * Unknown means unknown: report the latest use as-is,
     * mirror of config.py. */
    nextGameweek = validGameweek(nextGameweek);
    var chips = {
      free_hit: "available",
      wildcard: "available",
      bench_boost: "available",
      triple_captain: "available",
    };
    (history && Array.isArray(history.chips)
      ? history.chips : []).forEach(function (chip) {
      if (!chip || typeof chip !== "object") return;
      var name = chipNameOf(chip.name);
      if (!name || typeof chip.event !== "number" ||
          (nextGameweek != null && chip.event > nextGameweek) ||
          !isFinite(chip.event) ||
          Math.floor(chip.event) !== chip.event ||
          chip.event < 1 || chip.event > 38) return;
      // Free Hit cannot follow itself: a GW19 Free Hit still
      // blocks GW20, so it stays visible across the chip-set
      // boundary for the dashboard layer to enforce.
      var fhBlocksNext = name === "free_hit" &&
        nextGameweek != null && chip.event === nextGameweek - 1;
      if (nextGameweek != null && !fhBlocksNext &&
          (chip.event >= 20) !== (nextGameweek >= 20)) {
        return;
      }
      /* A duplicated chip row out of order overwrote the
       * later use with the earlier one. */
      var previous = chips[name];
      if (previous === "available" ||
          chip.event > Number(previous.split("GW")[1])) {
        chips[name] = "used GW" + chip.event;
      }
    });
    return chips;
  }

  function deriveFreeTransfers(history, nextGameweek) {
    var current = (history && history.current) || [];
    if (!Array.isArray(current)) current = [];
    if (!current.length) {
      return 1;
    }
    /* Mirror of config.py: a Wildcard/Free Hit week keeps the
     * transfers banked from earlier weeks (the chip uses that
     * week's own transfer), and weeks missing from the history
     * still each add one, up to the cap. */
    var chipWeeks = Object.create(null);
    (history && Array.isArray(history.chips)
      ? history.chips : []).forEach(function (chip) {
      if (chip && (chipNameOf(chip.name) === "wildcard" ||
          chipNameOf(chip.name) === "free_hit") &&
          validGameweek(chip.event) !== null) {
        chipWeeks[chip.event] = true;
      }
    });
    var banked = 0;
    var previousEvent = null;
    // A duplicated gameweek row banked an extra transfer.
    var byEvent = Object.create(null);
    var nxtKnown = validGameweek(nextGameweek);
    current.forEach(function (event) {
      if (event && typeof event.event === "number" &&
          isFinite(event.event) &&
          Math.floor(event.event) === event.event &&
          event.event >= 1 && event.event <= 38 &&
          (nxtKnown === null || event.event < nxtKnown)) {
        byEvent[event.event] = event;
      }
    });
    Object.keys(byEvent).map(function (k) { return byEvent[k]; })
      .sort(function (a, b) {
        return a.event - b.event;
      })
      .forEach(function (event) {
        if (previousEvent == null) {
          /* The first recorded week is squad setup, not a
           * transfer week, whenever the manager joined:
           * the first free transfer arrives for the week
           * after. Skipping only GW1 counted a GW10
           * joiner's setup week as quiet and banked a
           * second free transfer for GW11 that config.py
           * never gave him. */
          previousEvent = event.event;
          return;
        }
        var gap = previousEvent == null
          ? 1 : Math.max(1, event.event - previousEvent);
        var available = Math.min(MAX_BANKED_TRANSFERS, banked + gap);
        if (chipWeeks[event.event]) {
          banked = available - 1;
        } else {
          /* A corrupt count ("x", Infinity) poisoned the
           * rebuild to NaN. */
          /* A fractional count is corrupt, not floored:
           * 2.9 transfers spent two free ones here while
           * config.py read the same row as no usable count. */
          /* String counts parse, as in config.py: ignoring
           * "1" banked a free transfer nobody had. */
          function countOf(value) {
            var n = plainNumber(value);
            return isFinite(n) && Math.floor(n) === n
              ? Math.max(0, n) : 0;
          }
          var transfers = countOf(event.event_transfers);
          /* A negative/oversized cost invented free transfers. */
          var cost = countOf(event.event_transfers_cost);
          var paid = Math.min(transfers, Math.floor(cost / 4));
          var freeUsed = transfers - paid;
          banked = Math.max(0, available - freeUsed);
        }
        previousEvent = event.event;
      });
    /* Weeks between the last recorded row and the next
     * gameweek bank one each, mirror of config.py: a
     * history ending at GW16 read for GW19 returned one
     * free transfer however quiet GW17-18 had been. */
    if (typeof nextGameweek === "number" &&
        isFinite(nextGameweek) &&
        Math.floor(nextGameweek) === nextGameweek &&
        nextGameweek >= 1 && nextGameweek <= 38 &&
        previousEvent != null &&
        nextGameweek - 1 > previousEvent) {
      banked = Math.min(MAX_BANKED_TRANSFERS,
        banked + (nextGameweek - 1 - previousEvent));
    }
    return Math.min(MAX_BANKED_TRANSFERS, banked + 1);
  }

  /* Availability mirror of src/fpl/scout.py availability_for.
   * The published chance is the more specific signal in both
   * directions: a flag with a chance above zero is discounted
   * by it, not vetoed; an "available" flag with a chance below
   * 100% is discounted too; 0% vetoes under any flag; an
   * unknown status is doubtful, never assumed fit. */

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

  function availabilityFor(player) {
    var status = statusCode(player && player.status);
    var chance = player ? player.chance_of_playing : null;
    /* A boolean chance is corrupt data, not 1%: true read an
     * injured player as 1% and lifted the veto (mirror of
     * scout.py). An empty string is no chance published. */
    if (typeof chance === "boolean" ||
        (typeof chance === "string" && chance.trim() === "")) {
      chance = null;
    }
    var chanceNumber = plainNumber(chance);
    var fraction = !isFinite(chanceNumber)
      ? null : Math.max(0, Math.min(100, chanceNumber)) / 100;
    if (status === "a") {
      return fraction == null
        ? { availability: 1, vetoed: false }
        : { availability: fraction, vetoed: fraction === 0 };
    }
    if (status === "d") {
      return fraction == null
        ? { availability: 0.75, vetoed: false }
        : { availability: fraction, vetoed: fraction === 0 };
    }
    if (["i", "s", "u", "n"].indexOf(status) !== -1) {
      return fraction
        ? { availability: fraction, vetoed: false }
        : { availability: 0, vetoed: true };
    }
    return fraction == null
      ? { availability: 0.75, vetoed: false }
      : { availability: fraction, vetoed: fraction === 0 };
  }

  /* Display status, from the API's status code and news line. */
  /* Feed text flattened for a one-line reason, mirror of
   * scout.py plain_text: a newline or bidi control in a
   * name/news line forged extra lines and reordered the
   * words on the dashboard, and a non-string news read as
   * "[object Object]". */
  function plainText(value) {
    if (typeof value !== "string") return "";
    var cleaned = "";
    for (var ch of value) {
      var code = ch.codePointAt(0);
      if (ch === "\t" || ch === "\n" || ch === "\r") {
        cleaned += " ";
      } else if (code >= 0x20 && code !== 0x7f &&
          !(code >= 0x202a && code <= 0x202e) &&
          !(code >= 0x2066 && code <= 0x2069) &&
          [0x200b, 0x200c, 0x200d, 0x200e, 0x200f, 0x00ad,
           0x180e, 0xfeff, 0x061c, 0x034f].indexOf(code) === -1 &&
          !(code >= 0x2060 && code <= 0x2064) &&
          !(code >= 0x206a && code <= 0x206f) &&
          !(code >= 0xfe00 && code <= 0xfe0f) &&
          !(code >= 0xfff9 && code <= 0xfffb) &&
          !(code >= 0xe0000 && code <= 0xe007f)) {
        cleaned += ch;
      }
    }
    return cleaned.split(/\s+/).filter(Boolean).join(" ");
  }

  function statusText(player) {
    player = player && typeof player === "object" ? player : {};
    // Case is the feed's spelling, as availabilityFor
    // already knew: "A" read as status unknown.
    var status = statusCode(player.status);
    if (!status) {
      return "status unknown";
    }
    if (status === "a") {
      // Mirror of team.py: an available flag carrying a chance
      // below 100% or injury news is not plain "available".
      var chance = plainNumber(player.chance_of_playing);
      if (isFinite(chance) && chance >= 0 && chance < 100) {
        // Truncated, as team.py's %d: 75.9 read as 76%
        // here and 75% in the Python reason.
        return Math.floor(chance) + "% chance of playing";
      }
      return plainText(player.news) || "available";
    }
    if (plainText(player.news)) {
      return plainText(player.news);
    }
    var labels = {
      i: "injured",
      d: "doubtful",
      u: "unavailable",
      s: "suspended",
      n: "not available",
    };
    return labels[status] || "status unknown";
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


  /* Expected defensive-contribution points per fixture,
   * mirror of scout.py: 2 points at 10+ CBIT (defenders)
   * or 12+ CBIRT (midfielders/forwards), priced as a
   * Poisson chance at the shrunk per-90 rate. Unknown
   * rate or goalkeeper scores 0, never a certain two. */
  function defconTerm(position, rate) {
    var threshold = { DEF: 10, MID: 12, FWD: 12 }[
      posOf(position)] || 0;
    rate = plainNumber(rate);
    if (!threshold || !isFinite(rate) || rate < 0) return 0;
    rate = Math.min(rate, 30);
    var term = Math.exp(-rate), cumulative = term;
    for (var count = 1; count < threshold; count++) {
      term *= rate / count;
      cumulative += term;
    }
    return 2 * Math.max(0, Math.min(1, 1 - cumulative));
  }

  function captainScore(form, xgi90, difficulty, player) {
    if (difficulty == null) {
      return 0;
    }
    // Triple is the most there is; a fourth entry invented a
    // quadruple gameweek (mirror of captain.py).
    var difficulties = (Array.isArray(difficulty)
      ? difficulty : [difficulty]).slice(0, 3);
    /* Mirror of captain.py: expected card deduction per
     * fixture (shrunk, capped) and x0.9 when congested. */
    var cardDeduction = 0;
    function countOf(value) {
      var n = plainNumber(value);
      return isFinite(n) ? Math.max(0, n) : 0;
    }
    if (player && typeof player.minutes === "number" &&
        isFinite(player.minutes) && player.minutes > 0) {
      var cards90 = (countOf(player.yellow_cards) +
        3 * countOf(player.red_cards)) / player.minutes * 90;
      cardDeduction = Math.max(0, Math.min(
        cards90 * player.minutes / (player.minutes + 450), 0.5));
    }
    /* Expected clean-sheet points, mirror of captain.py. */
    var csValue = player
      ? ({ GK: 4, DEF: 4, MID: 1, FWD: 0 }[
          posOf(player.position)] || 0) : 0;
    var xgc = player ? player.xgc90_shrunk : null;
    /* Negative form inverted the fixture factor, and a null
     * difficulty clamped to 1 (easiest): floor form/xGI at
     * zero and price unknown difficulty as average, mirror
     * of captain.py. */
    // Booleans are not rates, and the clamps mirror
    // captain.py: form 100 named a foreign team's captain.
    var formNumber = plainNumber(form);
    var xgiNumber = plainNumber(xgi90);
    var safeForm = isFinite(formNumber)
      ? Math.max(0, Math.min(15, formNumber)) : 0;
    var safeXgi = isFinite(xgiNumber)
      ? Math.max(0, Math.min(2, xgiNumber)) : 0;
    var score = difficulties.reduce(function (sum, d) {
      var diff = typeof d === "number" && isFinite(d) &&
          Math.floor(d) === d
        ? Math.max(1, Math.min(5, d)) : 3;
      /* A negative xGC is corrupt, not a certain clean
       * sheet: clamping it to zero priced one here while
       * xi.js and captain.py scored it unknown. */
      var xgcNumber = plainNumber(xgc);
      var cs = (!isFinite(xgcNumber) || xgcNumber < 0 || !csValue)
        ? 0 : csValue * Math.exp(-xgcNumber * diff / 3);
      /* xGI takes the fixture factor, mirror of captain.py.
       * The defensive-contribution term is not difficulty
       * scaled, mirror of captain.py. */
      return sum + ((safeForm + 1) * (6 - diff)) / 3 +
        2 * safeXgi * (6 - diff) / 3 + cs +
        defconTerm(player && player.position,
          player ? player.defcon90_shrunk : null) -
        cardDeduction;
    }, 0);
    if (player && player.congested === true) {
      score = discountScore(score, 0.9);
    }
    return score;
  }

  function captainReason(player, fixture) {
    player = player && typeof player === "object" ? player : {};
    if (!fixture) {
      return (plainText(player.name) || "unknown player") +
        " — no fixture next gameweek";
    }
    /* The score uses shrunk form and shrunk xGI/90; the reason
     * quoted both raw, so a cameo's reason flattered the pick
     * the score had marked down (mirror of captain.py). */
    function num(value) {
      var n = plainNumber(value);
      return isFinite(n) ? n : 0;
    }
    /* Reason numbers are the scored numbers: form 100
       printed as fact while the score clamped it. */
    var form = Math.max(0, Math.min(15, player.form_shrunk != null
      ? num(player.form_shrunk) : num(player.form)));
    var xgi = Math.max(0, Math.min(2, player.xgi90_shrunk != null
      ? num(player.xgi90_shrunk) : num(player.xgi90)));
    var difficulties = Array.isArray(fixture.difficulties)
      ? fixture.difficulties.filter(function (d) {
          return typeof d === "number" && isFinite(d) &&
            Math.floor(d) === d && d >= 1 && d <= 5;
        }).slice(0, 3) : [];
    var difficulty = difficulties.length ? difficulties[0]
      : (typeof fixture.difficulty === "number" &&
          isFinite(fixture.difficulty) &&
          Math.floor(fixture.difficulty) === fixture.difficulty &&
          fixture.difficulty >= 1 && fixture.difficulty <= 5
          ? fixture.difficulty : 3);
    var count = difficulties.length || 1;
    var reason = (plainText(player.name) || "unknown player") +
      " — form " + form.toFixed(1) +
      " vs " + (plainText(fixture.opponent) || "?") +
      " (" + (fixture.home === true ? "home" : "away") +
      "), difficulty " + difficulty +
      ", " + xgi.toFixed(2) + " shrunk xGI/90";
    /* The score is discounted for doubt and built from
     * clean-sheet/defensive-contribution terms, congestion
     * and suspension risk; the reason named none of them,
     * so a 25%-chance congested defender read as a plain
     * form pick beside the Python reason that states all
     * of it (mirror of captain.py). */
    var status = statusCode(player.status);
    var chanceNumber = plainNumber(player.chance_of_playing);
    var chance = isFinite(chanceNumber)
      ? Math.floor(Math.max(0, Math.min(100, chanceNumber)))
      : null;
    if (status === "d") {
      reason += ", doubtful" + (chance != null
        ? " (" + chance + "% chance)" : "");
    } else if (["i", "s", "u", "n"].indexOf(status) !== -1) {
      reason += ", flagged but " +
        (chance != null ? chance : "?") +
        "% chance of playing";
    } else if (status === "a" &&
        availabilityFor(player).availability < 1) {
      reason += ", flagged available but " +
        (chance != null ? chance : "?") +
        "% chance of playing";
    } else if (["a", "d", "i", "s", "u", "n"]
        .indexOf(status) === -1) {
      reason += ", status unknown — treated as doubtful";
    }
    var csValue = ({ GK: 4, DEF: 4, MID: 1, FWD: 0 }[
      posOf(player.position)] || 0);
    var xgcNumber = plainNumber(player.xgc90_shrunk);
    if (csValue && isFinite(xgcNumber) && xgcNumber >= 0) {
      reason += ", " + Math.round(
        Math.exp(-xgcNumber * difficulty / 3) * 100) +
        "% clean-sheet chance (model)";
    }
    var defcon = defconTerm(player.position,
      player.defcon90_shrunk);
    if (defcon >= 0.5) {
      reason += ", " + Math.round(defcon * 50) +
        "% defensive-contribution chance (model)";
    }
    if (player.congested === true) {
      reason += ", congested fixtures";
    }
    if (player.suspension_risk === true) {
      reason += ", one yellow from a suspension";
    }
    if (count > 1) {
      reason += ", " + (count === 2 ? "double" : "triple") +
        " gameweek (difficulties " +
        difficulties.join("/") + ")";
    }
    return reason;
  }

  function captainPicksForRows(rows, byId) {
    var picks = [];
    rows.forEach(function (row) {
      var player = byId[idKey(row.id)];
      if (!player || availabilityFor(player).vetoed) {
        return;
      }
      var fixture = player.next_fixture || null;
      if (!fixture) {
        return; /* a blank cannot be a captain pick */
      }
      var difficulty = fixture.difficulties || fixture.difficulty;
      var rawScore = discountScore(
        captainScore(
          player.form_shrunk != null ? player.form_shrunk
            : player.form,
          player.xgi90_shrunk != null ? player.xgi90_shrunk
            : player.xgi90,
          difficulty, player),
        availabilityFor(player).availability);
      picks.push({
        name: player.name,
        team: player.team,
        /* Display rounds; ranking does not — two picks
         * 0.08 apart both read 6.0 and row order captained
         * the worse one. */
        score: round1(rawScore),
        scoreRaw: rawScore,
        reason: captainReason(player, fixture),
      });
    });
    picks.sort(function (a, b) {
      return b.scoreRaw - a.scoreRaw;
    });
    return picks.slice(0, 3).map(function (pick) {
      delete pick.scoreRaw;
      return pick;
    });
  }

  function sellScore(player) {
    /* Mirror of transfers.py sell_score: vetoed is the
     * strongest case whatever the flag letter; otherwise the
     * published chance scales it. A suspended player used to
     * score below a doubtful one. */
    var avail = availabilityFor(player);
    var score = avail.vetoed
      ? 10 : 8 * (1 - avail.availability);
    /* Corrupt form/ease poisoned the score to NaN, which
     * sorts nowhere in the sell ranking. */
    // Clamped like transfers.py: form -100 scored +105 and
    // buried every availability signal; corrupt form reads as
    // the coldest real value, not as form 5.
    var formNumber = plainNumber(player.form);
    var form = isFinite(formNumber)
      ? Math.max(0, Math.min(5, formNumber)) : 0;
    score += 5 - form;
    if (player.ease != null) {
      /* Corrupt ease is the hardest run, mirror of
         transfers.py: skipping it scored a corrupt row
         three points kinder than Python did. */
      var easeNumber = plainNumber(player.ease);
      score += 3 - Math.max(0, Math.min(3,
        isFinite(easeNumber) ? easeNumber : 0));
    }
    return score;
  }

  function sellReason(player) {
    var parts = [];
    // The status word is the feed's spelling, as
    // statusCode already knew: "Available" read as not
    // available here while Python's sell reason and the
    // availability maths scored the same player fit.
    if (statusCode(player.status) !== "a") {
      parts.push(plainText(player.news) || "not available");
    }
    var formNumber = plainNumber(player.form);
    parts.push("form " + Math.max(0, Math.min(15,
      isFinite(formNumber) ? formNumber : 0)).toFixed(1));
    if (player.ease != null) {
      var easeNumber = plainNumber(player.ease);
      parts.push("fixtures ease " + Math.max(0, Math.min(5,
        isFinite(easeNumber) ? easeNumber : 0)).toFixed(1));
    }
    return (plainText(player.name) || "unknown player") +
      " — " + parts.join(", ");
  }

  /* Canonical id key: 9, "9", "09" and "+9" are one
   * player. Raw object keys split "09" from 9, so an owned
   * player was suggested as his own replacement and a
   * duplicated pick row counted twice. */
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
        ? BigInt(value).toString() : null;
    }
    if (typeof value !== "string") return null;
    var text = value.trim();
    if (!text) return null;
    var match = /^([+-]?)(\p{Nd}+)(?:\.0+)?$/u.exec(text);
    if (!match) {
      return text.toLowerCase()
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
      if (digit === null) return text.toLowerCase();
      digits += digit;
    }
    digits = digits.replace(/^0+/, "") || "0";
    return digits === "0" ? "0"
      : (match[1] === "-" ? "-" : "") + digits;
  }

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

  function clubCounts(rows) {
    var counts = Object.create(null);
    var seen = Object.create(null);
    rows.forEach(function (row) {
      var key = idKey(row.id);
      if (key != null) {
        if (seen[key]) return;
        seen[key] = true;
      }
      var club = clubKey(row.team_short);
      counts[club] = (counts[club] || 0) + 1;
    });
    return counts;
  }

  /* A price is whole tenths between £3.0m and £20.0m, the
   * bounds transfers.py enforces: true read as a £1.0m
   * bargain, 0.1 and 99 passed, and a string price sorted
   * as money. Unknown club is unverifiable against the
   * three-per-club cap, not a club of its own. */
  function validPrice(value) {
    return typeof value === "number" && isFinite(value) &&
      value >= 3 && value <= 20 &&
      Math.abs(value * 10 - Math.round(value * 10)) < 1e-9;
  }

  function replacementsFor(rows, byId, players, sell, bank) {
    var owned = Object.create(null);
    rows.forEach(function (row) {
      if (idKey(row.id) != null) owned[idKey(row.id)] = true;
    });
    var counts = clubCounts(rows);
    var results = [];
    var seen = Object.create(null);
    players.forEach(function (player) {
      if (!posOf(player.position) ||
          posOf(player.position) !== posOf(sell.position)) {
        return;
      }
      /* No id, no identity: an id-less player was suggested
       * outright, as transfers.py already refused. */
      if (idKey(player.id) == null ||
          owned[idKey(player.id)] || seen[idKey(player.id)]) {
        return;
      }
      if (!isFinite(player.minutes) || player.minutes < 90) {
        return;
      }
      if (availabilityFor(player).vetoed) {
        return;
      }
      /* A negative/corrupt price, or a NaN bank, passed the
       * affordability check as a bargain. */
      if (!validPrice(player.price) || !validPrice(sell.cost) ||
          typeof bank !== "number" || !isFinite(bank) ||
          bank < 0 || bank > 100 ||
          !clubKey(player.team) || !clubKey(sell.team_short) ||
          player.price > sell.cost + bank + 1e-9) {
        return;
      }
      /* Resulting-squad cap, mirror of transfers.py: a
       * same-club swap in a squad already holding four from
       * that club stays at four, not legal. */
      var resulting = (counts[clubKey(player.team)] || 0) + 1 -
        (clubKey(player.team) !== "" &&
          clubKey(player.team) === clubKey(sell.team_short) ? 1 : 0);
      if (resulting > MAX_PER_CLUB) {
        return;
      }
      /* Marked seen only once a copy is a legal replacement:
       * a first copy injured or under the minutes bar hid
       * his valid second copy (mirror of transfers.py). */
      seen[idKey(player.id)] = true;
      results.push(player);
    });
    /* Value-free score, mirror of transfers.py: with the
     * value term in, a cheap worse player beat an expensive
     * better one and the bank his cheapness freed was never
     * spent in the model. Older data without transfer_score
     * falls back to the scout score. */
    function transferScore(player) {
      // A boolean/string score is corrupt, not 1 or "9":
      // it sorted the shortlist on a number nobody computed.
      if (typeof player.transfer_score === "number" &&
          isFinite(player.transfer_score)) {
        return player.transfer_score;
      }
      return typeof player.score === "number" &&
        isFinite(player.score) ? player.score : 0;
    }
    results.sort(function (a, b) {
      return transferScore(b) - transferScore(a);
    });
    /* Headroom for the plan dedupe, mirror of transfers.py:
     * truncating to three here meant a sell whose whole
     * shortlist headed earlier moves vanished. The plan
     * trims back to three after deduping. */
    return results.slice(0, 3 + rows.length).map(function (player) {
      return {
        id: player.id,
        name: player.name,
        team: player.team,
        price: player.price,
        score: transferScore(player),
        reason: player.reason,
      };
    });
  }

  function sellBase(player) {
    if (typeof player.transfer_score === "number" &&
        isFinite(player.transfer_score)) {
      return player.transfer_score;
    }
    return typeof player.score === "number" &&
      isFinite(player.score) ? player.score : 0;
  }

  function transferPlanForRows(rows, byId, players, bank) {
    /* Ranked by replacement gain (best legal replacement's
     * scout score minus the outgoing player's), sell case as
     * tie-break — mirror of transfers.py transfer_plan. Sell
     * case alone put a form-0 bench keeper top even when no
     * better keeper was affordable. */
    var seenSell = Object.create(null);
    var plan = rows
      .map(function (row) {
        return byId[idKey(row.id)];
      })
      .filter(function (player) {
        if (!player) return false;
        /* A duplicated picks row sold the same player twice
         * in the plan, crowding out a real move. */
        var key = idKey(player.id) != null ? "id:" + idKey(player.id)
          : player.name + "|" + player.team;
        if (seenSell[key]) return false;
        seenSell[key] = true;
        return true;
      })
      .map(function (player) {
        var row = rows.find(function (r) {
          return idKey(r.id) === idKey(player.id);
        });
        /* Never above the current price: a sale raises at
         * most that, so a higher figure invents bank. */
        var sellPrice = row && validPrice(row.selling_price) &&
            row.selling_price <= player.price + 1e-9
          ? row.selling_price : player.price;
        var options = replacementsFor(
          rows,
          byId,
          players,
          {
            position: player.position,
            cost: sellPrice,
            team_short: player.team,
          },
          bank
        );
        return {
          sell_name: player.name,
          sell_team: player.team,
          sell_price: sellPrice,
          sell_reason: sellReason(player),
          /* Sort on the raw gain, round for display: gains
           * 1.04 and 1.01 both read 1.0, and the sell-case
           * tie-break then headed the worse move. */
          gain: options.length
            ? options[0].score - sellBase(player) : null,
          sellBase: sellBase(player),
          sellScore: sellScore(player),
          options: options,
        };
      });
    plan.sort(function (a, b) {
      var gainA = a.gain == null ? -Infinity : a.gain;
      var gainB = b.gain == null ? -Infinity : b.gain;
      return gainB - gainA || b.sellScore - a.sellScore;
    });
    // One entry per best replacement, mirror of
    // transfers.py: the same signing headed the plan once
    // per squad player he could replace.
    var seenIncoming = Object.create(null);
    /* Dedupe by canonical id, mirror of transfers.py:
       name+club dropped a same-name same-club namesake
       signing, and one signing spelled "Man City" /
       "Manchester City" headed the plan twice. */
    function optionKey(option) {
      var id = idKey(option.id);
      return id !== null ? "id:" + id
        : option.name + "|" + option.team;
    }
    plan = plan.filter(function (item) {
      if (!item.options.length) return true;
      // Trim to the next-best unseen signing and reprice,
      // mirror of transfers.py: dropping the sell hid it.
      item.options = item.options.filter(function (option) {
        return !seenIncoming[optionKey(option)];
      }).slice(0, 3);
      if (!item.options.length) return false;
      seenIncoming[optionKey(item.options[0])] = true;
      item.gain = item.options[0].score - item.sellBase;
      return true;
    });
    plan.sort(function (a, b) {
      var gainA = a.gain == null ? -Infinity : a.gain;
      var gainB = b.gain == null ? -Infinity : b.gain;
      return gainB - gainA || b.sellScore - a.sellScore;
    });
    return plan.slice(0, 3).map(function (item) {
      if (item.gain != null) item.gain = round1(item.gain);
      delete item.sellScore;
      delete item.sellBase;
      return item;
    });
  }

  /* Build a dashboard-shaped data object for a foreign entry, from
   * this dashboard's own data.json plus the three entry calls. The
   * scout list and fixtures are the same for everyone; only the team,
   * captain picks and transfer suggestions change. */
  function buildForeignData(data, entryData) {
    data = data && typeof data === "object" ? data : {};
    entryData = entryData && typeof entryData === "object"
      ? entryData : {};
    var entryId = entryData.entry && entryData.entry.id;
    var byId = Object.create(null);
    (Array.isArray(data.players) ? data.players : [])
      .forEach(function (player) {
        /* First row wins, as in the Python pool dedupe: a
         * duplicated pool row overwrote the fit copy with a
         * stale injured one. */
        if (player && typeof player === "object" &&
            idKey(player.id) != null &&
            !byId[idKey(player.id)]) {
          byId[idKey(player.id)] = player;
        }
      });
    var rows = [];
    var missing = 0;
    var picks = entryData.picks && Array.isArray(entryData.picks.picks)
      ? entryData.picks.picks : [];
    var seenPick = Object.create(null);
    picks.forEach(function (pick) {
      if (!pick || typeof pick !== "object") return;
      if (idKey(pick.element) != null &&
          seenPick[idKey(pick.element)]) return;
      if (idKey(pick.element) != null) {
        seenPick[idKey(pick.element)] = true;
      }
      var player = byId[idKey(pick.element)];
      if (!player) {
        missing += 1;
        return;
      }
      rows.push({
        id: player.id,
        web_name: player.name,
        team_short: player.team,
        position: player.position,
        cost: player.price,
        /* What a sale raises, from the picks payload
         * (tenths): discarding it priced every sale at
         * current cost. Corrupt is unknown (null). */
        selling_price: typeof pick.selling_price === "number" &&
            isFinite(pick.selling_price) &&
            Math.floor(pick.selling_price) ===
              pick.selling_price &&
            pick.selling_price >= 30 &&
            pick.selling_price <= 200 &&
            pick.selling_price / 10 <= player.price + 1e-9
          ? pick.selling_price / 10 : null,
        total_points: player.points,
        form: player.form,
        next_fixture: player.next_fixture || null,
        status: statusText(player),
        /* "false" is truthy: a string flag captained a
         * player the manager never picked (mirror of
         * config.py). */
        is_captain: pick.is_captain === true,
        is_vice_captain: pick.is_vice_captain === true,
      });
    });
    var entry = entryData.entry && typeof entryData.entry === "object"
      ? entryData.entry : {};
    var meta = data.meta && typeof data.meta === "object"
      ? data.meta : {};
    /* Bank is whole tenths: a negative or fractional value
     * is corrupt data, not a bank balance. */
    var bank = typeof entry.last_deadline_bank === "number" &&
        isFinite(entry.last_deadline_bank) &&
        Math.floor(entry.last_deadline_bank) ===
          entry.last_deadline_bank &&
        entry.last_deadline_bank >= 0 &&
        entry.last_deadline_bank <= 1000
      ? entry.last_deadline_bank / 10 : 0;
    var squadValue = round1(
      rows.reduce(function (sum, row) {
        // A boolean cost is not £1.0m of squad value.
        return sum + (validPrice(row.cost) ? row.cost : 0);
      }, 0)
    );
    var notes = [
      "Team loaded from entry " +
        entryId +
        " through a public proxy — prices, form and fixtures come " +
        "from this dashboard's daily data.",
    ];
    if (missing) {
      notes.push(
        missing +
          " player(s) in the picks were not in the dashboard data; " +
          "refresh the dashboard and try again."
      );
    }
    return {
      meta: {
        generated_at: meta.generated_at,
        current_gameweek: meta.current_gameweek,
        next_gameweek: meta.next_gameweek,
        next_deadline: meta.next_deadline,
        team_source: "entry " + entryId,
        notes: notes,
      },
      team: {
        rows: rows,
        squad_value: squadValue,
        bank: bank,
        total_value: round1(squadValue + bank),
        free_transfers: deriveFreeTransfers(
          entryData.history, meta.next_gameweek),
        chips: deriveChips(entryData.history, meta.next_gameweek),
      },
      scout: data.scout,
      captain: {
        squad: captainPicksForRows(rows, byId),
        pool: data.captain && Array.isArray(data.captain.pool)
          ? data.captain.pool : [],
      },
      transfers: transferPlanForRows(rows, byId, data.players || [], bank),
      fixtures: data.fixtures,
      players: data.players,
    };
  }

  return {
    validateEntryId: validateEntryId,
    fetchEntryData: fetchEntryData,
    deriveChips: deriveChips,
    deriveFreeTransfers: deriveFreeTransfers,
    statusText: statusText,
    availabilityFor: availabilityFor,
    buildForeignData: buildForeignData,
  };
});
