/* Starting XI & bench — pick the best 11 from the squad for the
 * current gameweek, and order the bench for auto-subs.
 *
 * The ranking signal is the same expected-output formula the
 * captain picks use (see src/fpl/captain.py):
 *
 *     score = (form + 1) x (6 - difficulty) / 3
 *             + 2 x xGI/90 x (6 - difficulty) / 3
 *             + expected clean-sheet points - card deduction
 *
 * form is the shrunk form when the pool row carries it (a
 * cameo's form is marked down towards a fringe prior in
 * scout.py); the xGI term takes the fixture factor, as in
 * captain.py — unscaled, expected involvements against the
 * hardest fixture counted as against the easiest.
 *
 * form is the FPL form figure, difficulty is this gameweek's
 * fixture difficulty (1-5), xGI/90 is expected goal involvements
 * per 90 from the player list (the full pool, not just the top
 * scout picks — a squad player off the scout list used to score
 * with xGI silently treated as zero). A player with no fixture
 * this gameweek scores 0 and is benched; a double gameweek sums
 * the score over both fixtures. Injured players are never
 * starters, unless FPL publishes a chance of playing above zero
 * for them — then they are doubtful, marked down by that chance.
 * Doubtful players are marked down by their chance (x0.75 when
 * none is published) and congested ones slightly (x0.9).
 *
 * Formations are the eight FPL-legal ones (1 GK, 3-5 DEF, 2-5 MID,
 * 1-3 FWD): 3-4-3, 3-5-2, 4-3-3, 4-4-2, 4-5-1, 5-3-2, 5-4-1, 5-2-3.
 * The picker takes the formation with the highest total score.
 *
 * Works in the browser (window.FplXI) and under node
 * (module.exports) so the same code is tested and shipped.
 */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.FplXI = api;
  }
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  /* Legal FPL formations, in tie-break order: on equal totals the
   * first listed wins. 4-3-3 is the usual balanced default. */
  var FORMATIONS = [
    { def: 4, mid: 3, fwd: 3 },
    { def: 3, mid: 4, fwd: 3 },
    { def: 4, mid: 4, fwd: 2 },
    { def: 3, mid: 5, fwd: 2 },
    { def: 4, mid: 5, fwd: 1 },
    { def: 5, mid: 3, fwd: 2 },
    { def: 5, mid: 4, fwd: 1 },
    /* The eighth legal shape: FPL needs at least 2
     * midfielders, not 3, so 5-2-3 is a legal XI. Missing
     * here, the picker could never field five strong
     * defenders and three strong forwards together, and a
     * swap into 5-2-3 read as formation-breaking. */
    { def: 5, mid: 2, fwd: 3 },
  ];

  var DOUBT_FACTOR = 0.75;
  var CONGESTED_FACTOR = 0.9;

  /* Availability/congestion factor: plain multiplication rewards
   * doubt when the base score is negative (-0.5 x 0.25 beats
   * -0.5 fit), so a negative score moves further from zero. */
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

  function discountScore(score, factor) {
    var f = Math.max(0, Math.min(1, factor));
    if (!isFinite(score)) return 0;
    return score >= 0 ? score * f : score * (2 - f);
  }

  function round1(x) {
    return Math.round(x * 10) / 10;
  }

  function clone(obj) {
    return JSON.parse(JSON.stringify(obj));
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

  function keyOf(row) {
    if (!row || typeof row !== "object") return "|";
    /* One identity per footballer: "Salah"/" salah " and
     * "Ødegaard"/"Odegaard" keyed as two men, so a
     * duplicated row could start and bench at once. */
    /* Surname-first, Jr and camel spellings are one man
     * (mirror of config.normalize_name). */
    var raw = String(row.web_name || "");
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
    var name = foldLetters(foldLetters(raw.trim().toLowerCase())
      .normalize("NFKD").replace(/\p{M}/gu, ""))
      .replace(/,/g, " ");
    /* A tab or newline between name parts is the same
       space Python's split() reads: "Vinicius\tJr"
       keyed apart from "Vinicius Jr" and the Jr fold
       never fired. */
    name = name.split(/\s+/).filter(Boolean).map(function (w) {
      /* A player called Constructor keyed as the Object
         constructor function itself, not his name. */
      var words = { jr: "junior", jnr: "junior", sr: "senior",
                    st: "saint" };
      var bare = w.replace(/\./g, "");
      return Object.prototype.hasOwnProperty.call(words, bare)
        ? words[bare] : w;
    }).join("")
      .replace(/[-'.\u2019\u2018`\u00b4\u02bc\u02b9\u2032\u2010-\u2014\u00b7\s]/g, "");
    return name + "|" + clubKey(row.team_short);
  }

  /* Player identity is the id when the export carries one:
   * two same-web-name players at one club (the two Silvas)
   * keyed as one man, so annotateRows dropped the second
   * from the squad entirely and the bench partition could
   * not tell starter from namesake. Name-plus-club stays
   * the fallback for older exports with no id, and for the
   * stored swap/captain names, which carry no id. */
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

  function identityKey(row) {
    if (!row || typeof row !== "object") return "|";
    return idKey(row.id) || keyOf(row);
  }

  /* Captain identity is name plus club when the club is known:
   * web names collide, and matching the first Silva benched
   * the armband as "injured" while the fit Silva started.
   * Older exports carry no captain club; name alone is the
   * fallback there, not a claim the names are unique. */
  function isCaptainRow(row, captainName, captainTeam, captainId) {
    /* Id first: name-plus-club captains the first Silva,
     * whichever Silva the pick named. */
    var wanted = idKey(captainId);
    if (wanted && row && idKey(row.id)) {
      return idKey(row.id) === wanted;
    }
    if (!row || !captainName ||
        keyOf(row).split("|")[0] !==
          keyOf({ web_name: captainName }).split("|")[0]) {
      return false;
    }
    if (!captainTeam) return true;
    return clubKey(row.team_short) === clubKey(captainTeam);
  }

  function formationLabel(counts) {
    if (!counts || ![counts.def, counts.mid, counts.fwd].every(
        function (n) {
          return typeof n === "number" && isFinite(n) &&
            Math.floor(n) === n && n >= 0;
        })) {
      return "—";
    }
    return counts.def + "-" + counts.mid + "-" + counts.fwd;
  }

  function isLegalFormation(counts) {
    if (!counts || typeof counts !== "object") return false;
    // 3.5-3.5-3 summed to 11 and read as a legal formation.
    if (![counts.gk, counts.def, counts.mid, counts.fwd].every(
        function (n) {
          return typeof n === "number" && Math.floor(n) === n;
        })) return false;
    return (
      counts.gk === 1 &&
      counts.def >= 3 && counts.def <= 5 &&
      counts.mid >= 2 && counts.mid <= 5 &&
      counts.fwd >= 1 && counts.fwd <= 3 &&
      counts.gk + counts.def + counts.mid + counts.fwd === 11
    );
  }

  /* Position case/spelling is the feed's, as xiScore's
   * clean-sheet term already knew: a squad written "gk"/
   * "def" counted as no goalkeeper and no defenders, and
   * pickXI returned null for a legal squad. */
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

  function countsOf(rows) {
    var c = { gk: 0, def: 0, mid: 0, fwd: 0 };
    (Array.isArray(rows) ? rows : []).forEach(function (r) {
      if (!r || typeof r !== "object") return;
      var pos = posOf(r.position);
      if (pos === "GK") c.gk += 1;
      else if (pos === "DEF") c.def += 1;
      else if (pos === "MID") c.mid += 1;
      else if (pos === "FWD") c.fwd += 1;
    });
    return c;
  }

  /* Is this squad row injured / doubtful? The status strings are
   * the dashboard's own words ("available", "doubtful", "injured",
   * or FPL injury news verbatim). */
  function isInjured(row) {
    /* Cannot score this gameweek: injured, suspended,
     * unavailable or not in the squad. The status strings are
     * the dashboard's words or FPL news verbatim. */
    var status = String((row && row.status) || "");
    // "Not injured" and "injury-free" vetoed a fit player.
    if (/not injured|injury[- ]free|no injury|recovered|(served|completed|finished) (his |a |the )?ban|ban (served|completed|ended|expired|overturned|rescinded|lifted)|suspension (served|ended|completed|lifted|overturned)|one booking (away )?from a ban|returned from suspension|available following suspension|passed (his )?medical|full training|back from (injury|suspension|loan)|not (suspended|unavailable|doubtful)|no longer (injured|suspended|out|sidelined|doubtful)|available after injury|fit after injury|passed (fit|fitness test)|not ruled out|not sidelined|no longer banned|appeal successful|playing despite injury|fit despite knock|minor injury|slight injury|injury scare/i.test(status)) {
      return false;
    }
    return /will not play|won't feature|not expected to play|set to miss out|indefinite absence|treatment room|treatment table|undergoing treatment|withdrew from squad|withdrawn from squad|late withdrawal|doping violation|drugs test|red carded|out until|out indefinitely|sidelined for|injur|suspend|serving (a )?suspension|red card|straight red|second yellow|violent conduct|doping ban|failed drug test|five yellow cards|tenth booking|accumulation of yellow cards|on crutches|in plaster|in a boot|protective boot|in a cast|in a sling|hospital|fracture|meniscus tear|pneumonia|glandular fever|blood clot|provisional suspension|doping suspension|retrospective ban|season ban|lifetime ban|did not travel|disciplinary reasons|bereavement leave|family emergency|personal (matter|issues)|awaiting (visa|work permit|clearance)|military service|national service|world cup|copa america|gold cup|olympic games|registration pending|not yet registered|cup ineligible|not in (european|champions league|premier league) squad|asian cup|olympics|visa issue|registration issue|sent off|frozen out|removed from squad|sprained|twisted|operation|not fit|unfit|hernia|appendicitis|stomach bug|chest infection|torn|dislocated|needs surgery|unavailable|not available|ruled out|out for (the )?season|season over|sidelined|on loan|left (the )?club|not registered|unregistered|international duty|personal reasons|compassionate leave|cup[- ]tied|illness|concussion|afcon|released|free agent|match ban|accumulated bookings|not in (the )?matchday squad|excluded from squad|parent club|setback|relapse|reinjured|re-injured|limped off|stretchered off|carried off|withdrawn injured|still injured|still out|remains (out|sidelined)|not recovered|failed to recover|weeks away|months away|no return date|yet to return|hamstring tear|calf tear|muscle tear|ligament tear|sinus infection|respiratory infection|covid positive|tested positive|self[- ]isolating|quarantine|family bereavement|compassionate grounds|personal grounds|club suspension|internal suspension|dropped for disciplinary|breach of discipline|refused to travel|refusing to train|training with reserves|exiled from|banished from|surplus to requirements|released by club|mutual termination|terminated contract|sacked|dismissed|walked out|quit club|retirement|retiring|shin splints|plantar fasciitis|tendinitis|sciatica|migraine|concussed|rolled ankle|cracked ribs/i.test(status);
  }


  /* The same flags spelled out: "injured" read as unknown
   * and never vetoed (mirror of scout.py status_code). */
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

  function isDoubtful(row, scoutRow) {
    if (/doubtful|% chance|fitness test|selection doubt/i.test(String(row.status || ""))) return true;
    if (!scoutRow) return false;
    // Status case/spacing is the feed's spelling: "A" and
    // " a " read as unknown status, so a fit player was
    // marked down as a doubt on this surface alone.
    var status = statusCode(scoutRow.status);
    if (status === "d") return true;
    /* The chance cuts both ways: an "available" flag with a
     * published chance below 100% is a doubt, and an unknown
     * status is doubtful, never assumed fit. */
    if (typeof scoutRow.chance_of_playing === "number" &&
        isFinite(scoutRow.chance_of_playing) &&
        scoutRow.chance_of_playing < 100) return true;
    return ["a", "d", "i", "s", "u", "n"].indexOf(status) === -1;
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

  /* Score one squad row for this gameweek. scoutRow is the matching
   * entry from data.scout (name + team), or null when the player is
   * not on the scout list. */
  function xiScore(row, scoutRow) {
    row = row && typeof row === "object" ? row : {};
    scoutRow = scoutRow && typeof scoutRow === "object"
      ? scoutRow : null;
    function num(value) {
      // Booleans are not numbers here: form true scored as
      // form 1, difficulty true as the easiest fixture.
      var n = plainNumber(value);
      return isFinite(n) ? n : null;
    }
    /* Numbers, not whatever the export carried: a string form
     * ("5.0", the API's own type) concatenated in (form + 1)
     * and scored as 5.01 instead of 6, and a NaN xGI made the
     * whole score NaN, which sorts nowhere in the XI picker. */
    /* Negative form inverted the fixture factor (easy scored
     * worse than hard); floor it at zero, mirror of captain.py. */
    /* Shrunk form from the pool row when carried: row.form is
     * the raw figure, and a 90-minute cameo's form 10 started
     * ahead of proven players on this surface alone. */
    var formValue = scoutRow && num(scoutRow.form_shrunk) != null
      ? num(scoutRow.form_shrunk) : num(row.form);
    // Clamped like captain.py: form 100 named the captain and
    // filled the XI around one corrupt field.
    var form = formValue == null ? 0 : Math.max(0, Math.min(15, formValue));
    var rawXgi = scoutRow
      ? (scoutRow.xgi90_shrunk != null ? scoutRow.xgi90_shrunk
        : scoutRow.xgi90)
      : null;
    var xgiValue = num(rawXgi);
    var xgiKnown = xgiValue != null;
    var xgi90 = xgiKnown ? Math.max(0, Math.min(2, xgiValue)) : 0;
    var difficulty = null;
    var difficultySource = "fixture";
    /* The fixture that counts is this gameweek's: the squad
     * row's, or the player pool's for a new signing. The 3-week
     * ease average must never stand in for it — a player
     * blanking this week but playing next week has a healthy
     * ease, and scoring him on it started blank players. Ease
     * is only a fallback for a new signing whose pool row
     * carries no next_fixture field at all (older data). */
    var fixture = row.next_fixture ||
      (scoutRow && scoutRow.next_fixture) || null;
    var fixtureDifficulty = fixture ? num(fixture.difficulty) : null;
    if (fixtureDifficulty != null &&
        Math.floor(fixtureDifficulty) === fixtureDifficulty &&
        fixtureDifficulty >= 1 && fixtureDifficulty <= 5) {
      difficulty = fixtureDifficulty;
    } else if (fixture) {
      /* A fixture with a corrupt difficulty (0, 6, 2.5) is
       * still a fixture: difficulty 0 scored as easier than
       * the easiest fixture there is, and the reason quoted
       * it. Unknown counts as average, as in captain.py. */
      difficulty = 3;
      difficultySource = "unknown";
    } else if (row.isNew && scoutRow && num(scoutRow.ease) != null &&
        !("next_fixture" in scoutRow)) {
      /* Corrupt ease priced difficulty -93 in the reason;
       * ease is 6 minus a 1-5 difficulty, so clamp it. */
      difficulty = Math.max(1, Math.min(5, 6 - num(scoutRow.ease)));
      difficultySource = "ease";
    } else if (row.isNew && !scoutRow) {
      /* New signing with no fixture data at all: assume an
       * average fixture rather than benching a good pick. */
      difficulty = 3;
      difficultySource = "unknown";
    }
    var chanceNumber = scoutRow
      ? plainNumber(scoutRow.chance_of_playing) : NaN;
    var publishedChance = isFinite(chanceNumber)
      ? Math.max(0, Math.min(100, chanceNumber))
      : null;
    if (publishedChance == null) {
      /* The news line itself carries the chance ("Hamstring
       * injury - 75% chance of playing"). Without a pool row
       * the word "injury" vetoed him outright, chance and
       * all — the flag-with-a-chance rule needs the chance
       * wherever it is published. */
      var chanceMatch = String(row.status || "")
        .match(/(\d+(?:\.\d+)?)\s*%\s*chance/i);
      if (chanceMatch) {
        publishedChance = Math.max(
          0, Math.min(100, Number(chanceMatch[1])));
      }
    }
    // A flag with a published chance above zero is a doubt, not
    // a veto: the chance is the more specific signal.
    /* A doubtful flag is a doubt even when the news line says
     * "hamstring injury": the flag, not the wording, decides. */
    /* The flag itself vetoes, not the wording of the news:
     * "Illness", "Ineligible to face parent club" and
     * "Personal reasons" contain none of the words isInjured
     * looks for, so a ruled-out player started at full score
     * whenever the export carried his news verbatim. Mirror
     * of scout.py availability_for. */
    var scoutStatus = scoutRow ? statusCode(scoutRow.status) : "";
    var injured = publishedChance === 0 ||
      (["i", "s", "u", "n"].indexOf(scoutStatus) !== -1 &&
        !(publishedChance > 0)) ||
      (isInjured(row) && !(publishedChance > 0) &&
        scoutStatus !== "d");
    var doubtful = !injured &&
      (isDoubtful(row, scoutRow) || isInjured(row));
    // "false" (text) is truthy and discounted a fit player.
    var congested = Boolean(scoutRow && scoutRow.congested === true);
    /* Only finite difficulties count: a null entry clamped to
     * difficulty 1, the easiest fixture there is, and scored a
     * corrupt row as a banker. All-corrupt falls back to the
     * single difficulty (or blank) instead. */
    var difficulties = fixture &&
        Array.isArray(fixture.difficulties)
      ? fixture.difficulties.filter(function (d) {
          var value = num(d);
          return value != null && Math.floor(value) === value &&
            value >= 1 && value <= 5;
        }).map(Number)
      : null;
    if (difficulties && !difficulties.length) difficulties = null;
    /* The export's own fixture count bounds the list: a
     * duplicated difficulty row invented a double gameweek
     * and doubled the score. */
    if (difficulties && difficulties.length > 3) {
      difficulties = difficulties.slice(0, 3);
    }
    if (fixture && typeof fixture.count === "number" &&
        isFinite(fixture.count)) {
      if (Math.floor(fixture.count) <= 0) {
        /* Count 0 is no fixture: a stray difficulties list
         * scored a double gameweek for a blank player. */
        difficulties = null;
        difficulty = null;
      } else if (difficulties &&
          difficulties.length > fixture.count) {
        difficulties = difficulties.slice(
          0, Math.floor(fixture.count));
      }
    }
    /* A fixture carrying only its difficulties list (the
     * double-gameweek shape) is not a blank: difficulty was
     * null, so he scored 0 and was benched with a double
     * gameweek in hand. */
    if (difficulty === null && difficulties) {
      difficulty = difficulties[0];
    }
    var blank = difficulty === null;
    var score = 0;
    if (!blank && !injured) {
      /* Expected card deduction per fixture, mirror of
       * captain.py: (yellows + 3 x reds) per 90, shrunk by
       * minutes/(minutes + 450), capped at 0.5. */
      var cardDeduction = 0;
      var minutes = scoutRow ? num(scoutRow.minutes) : null;
      if (minutes != null && minutes > 0) {
        var yellowsValue = num(scoutRow.yellow_cards);
        var redsValue = num(scoutRow.red_cards);
        var yellows = yellowsValue == null
          ? 0 : Math.max(0, yellowsValue);
        var reds = redsValue == null ? 0 : Math.max(0, redsValue);
        var cards90 = (yellows + 3 * reds) / minutes * 90;
        cardDeduction = Math.max(0, Math.min(
          cards90 * minutes / (minutes + 450), 0.5));
      }
      /* Expected clean-sheet points, mirror of captain.py:
       * GK/DEF 4, MID 1, times exp(-shrunk xGC/90 x difficulty
       * / 3). Unknown xGC scores 0, never a certain clean
       * sheet. Without it a defender's ceiling was understated
       * against a forward's. */
      var csValue = { GK: 4, DEF: 4, MID: 1, FWD: 0 }[
        posOf(row.position)] || 0;
      var xgc = scoutRow ? scoutRow.xgc90_shrunk : null;
      var xgcValue = num(xgc);
      function csTerm(d) {
        /* A negative xGC is corrupt, not a certain clean
         * sheet: clamping it to zero priced one. */
        return (xgcValue == null || xgcValue < 0 || !csValue)
          ? 0 : csValue * Math.exp(-xgcValue * Math.max(1, Math.min(5, d)) / 3);
      }
      var defcon = defconTerm(row.position,
        scoutRow && scoutRow.defcon90_shrunk != null
          ? num(scoutRow.defcon90_shrunk)
          : num(row.defcon90_shrunk));
      if (difficulties) {
        score = difficulties.reduce(function (sum, d) {
          var factor = (6 - Math.max(1, Math.min(5, d))) / 3;
          return sum + (form + 1) * factor + 2 * xgi90 * factor +
            csTerm(d) + defcon - cardDeduction;
        }, 0);
      } else {
        var factor = (6 - Math.max(1, Math.min(5, difficulty))) / 3;
        score = (form + 1) * factor + 2 * xgi90 * factor +
          csTerm(difficulty) + defcon - cardDeduction;
      }
      if (doubtful) {
        /* Use the FPL chance of playing when the export carries
         * it (25% is not 75%); 0.75 is only the fallback. */
        var chance = publishedChance != null
          ? publishedChance / 100 : DOUBT_FACTOR;
        score = discountScore(score, chance);
      }
      if (congested) score = discountScore(score, CONGESTED_FACTOR);
    }
    return {
      /* Display rounds to 0.1; ranking must not: two
       * players 0.08 apart both read 6.0 and input order
       * picked the starter and the bench order. */
      score: round1(score),
      scoreRaw: score,
      /* The form the score actually used (shrunk when the pool
       * carries it): the reason quoted the raw figure, so a
       * cameo's reason read "form 10.0" beside a score built
       * on 2.0. */
      form: form,
      difficulty: difficulty,
      difficultySource: difficultySource,
      xgi90: xgi90,
      xgiKnown: xgiKnown,
      blank: blank,
      double: Boolean(difficulties && difficulties.length > 1),
      injured: injured,
      doubtful: doubtful,
      congested: congested,
      /* For the reason line: the chance the discount
       * actually used, and the flag behind a benching. */
      chance: publishedChance,
      statusCode: scoutStatus || statusCode(row.status),
    };
  }

  function xiReason(row, scored) {
    var parts = [];
    if (scored.blank) return "No fixture this gameweek";
    if (scored.injured) {
      // The flag itself, not a substring of the news: a
      // "two match ban" and a bare "s" both read as plain
      // "Unavailable", and a 0% chance under an available
      // flag hid the reason he was benched.
      if (scored.chance === 0) {
        return "0% chance of playing — benched";
      }
      var label = { s: "Suspended", i: "Injured",
        n: "Not in the squad", u: "Unavailable" }[
        scored.statusCode] || "Unavailable";
      return label + " — benched";
    }
    var scoredForm = plainNumber(scored.form);
    var rowForm = plainNumber(row.form);
    var formNumber = isFinite(scoredForm) ? scoredForm
      : (isFinite(rowForm) ? rowForm : 0);
    parts.push("form " + Math.max(0, Math.min(15,
      formNumber)).toFixed(1));
    if (row.next_fixture) {
      parts.push(
        "vs " + (row.next_fixture.opponent || "?") +
        " (" + (row.next_fixture.home === true ? "H" : "A") +
        "), difficulty " +
        scored.difficulty
      );
    } else if (scored.difficultySource === "ease") {
      parts.push("fixtures ease " + (6 - scored.difficulty).toFixed(1) + " (3-week avg)");
    } else {
      parts.push("fixture unknown — assumed average");
    }
    if (scored.xgi90 > 0.05) parts.push(scored.xgi90.toFixed(2) + " xGI/90");
    else if (!scored.xgiKnown) parts.push("xGI unknown — not in player data");
    if (scored.doubtful) {
      // Name the chance the score discounted by: a 25%
      // doubt and a 75% doubt read identically while
      // their scores differed threefold.
      parts.push(scored.chance != null
        ? "doubtful (" + Math.floor(scored.chance) +
          "% chance) — marked down"
        : "doubtful — marked down");
    }
    if (scored.double) parts.push("double gameweek");
    if (scored.congested) parts.push("congested fixtures");
    return parts.join(", ");
  }

  /* Annotate each squad row with its XI score and reason, without
   * mutating the input rows. */
  function annotateRows(rows, scout) {
    var lookup = Object.create(null);
    var lookupById = Object.create(null);
    (Array.isArray(scout) ? scout : []).forEach(function (s) {
      if (s && typeof s === "object") {
        if (idKey(s.id) && !lookupById[idKey(s.id)]) {
          lookupById[idKey(s.id)] = s;
        }
        /* First row wins, as in the Python pool dedupe: a
         * duplicated pool row overwrote the fit copy with a
         * stale injured one and benched the player. The key
         * is the folded identity keyOf builds for squad rows:
         * keying the pool by its raw "Salah|LIV" spelling
         * never matched "salah|LIV", so no squad player ever
         * found his pool row and every XI score silently
         * lost xGI, shrunk form, status, chance, congestion,
         * cards and the clean-sheet term. */
        var key = keyOf({ web_name: s.name, team_short: s.team });
        if (!lookup[key]) lookup[key] = s;
      }
    });
    /* One row per footballer: a duplicated squad row started
     * the same player twice in the XI. */
    var seen = Object.create(null);
    var unique = (Array.isArray(rows) ? rows : []).filter(
      function (row) {
        if (!row || typeof row !== "object") return false;
        var key = identityKey(row);
        if (seen[key]) return false;
        seen[key] = true;
        return true;
      });
    return unique.map(function (row) {
      var copy = clone(row);
      /* A row with an id borrows only its own pool row: the
       * namesake's form/xGI/status scored the wrong Silva.
       * No id (older export) keeps the name-plus-club match. */
      var poolRow = idKey(row.id)
        ? lookupById[idKey(row.id)] || null
        : lookup[keyOf(row)] || null;
      /* A new signing's row has no fixture; borrow the pool's so
       * the reason line names the actual opponent. */
      if (!copy.next_fixture && poolRow && poolRow.next_fixture) {
        copy.next_fixture = clone(poolRow.next_fixture);
      }
      var scored = xiScore(row, poolRow);
      copy.xiScore = scored.score;
      copy.xiScoreRaw = scored.scoreRaw;
      copy.xiReason = xiReason(row, scored);
      copy.xiBlank = scored.blank;
      copy.xiInjured = scored.injured;
      copy.xiDoubtful = scored.doubtful;
      return copy;
    });
  }

  function rawScore(row) {
    return typeof row.xiScoreRaw === "number" &&
        isFinite(row.xiScoreRaw) ? row.xiScoreRaw : row.xiScore;
  }

  function sortByScoreDesc(rows) {
    return rows.slice().sort(function (a, b) {
      return rawScore(b) - rawScore(a);
    });
  }

  /* Bench in auto-sub order: outfield subs by score, then the
   * goalkeeper. A bench goalkeeper only ever replaces the
   * starting goalkeeper, so ranking him first by score (a
   * keeper's model score can top the bench) presented him as
   * first sub for an outfield absence he cannot cover. */
  /* The bench is four: three outfield subs plus the keeper.
   * A 16th squad row inflated the bench and the Bench Boost
   * total with a fifth scorer who cannot be fielded. */
  function legalBench(rows) {
    /* A row with no known position is not an outfield
       sub: a corrupt "WINGER" row took a bench slot,
       displaced a real sub and inflated the Bench
       Boost total with a scorer who cannot be fielded. */
    rows = rows.filter(function (r) {
      return posOf(r.position) !== null;
    });
    var sorted = sortBench(rows);
    if (sorted.length <= 4) return sorted;
    var outfield = sorted.filter(function (r) {
      return posOf(r.position) !== "GK"; }).slice(0, 3);
    var keeper = sorted.filter(function (r) {
      return posOf(r.position) === "GK"; }).slice(0, 1);
    var bench = outfield.concat(keeper);
    sorted.forEach(function (r) {
      if (bench.length < 4 && bench.indexOf(r) === -1) {
        bench.push(r);
      }
    });
    return sortBench(bench);
  }

  /* An unavailable bench player scores 0, which outranked
     a fit player whose card deduction took him negative:
     he was presented as first sub for an absence he
     cannot cover. Fit first, then score. */
  function sortAvailableFirst(rows) {
    return rows.slice().sort(function (a, b) {
      var aOut = a.xiInjured || a.xiBlank ? 1 : 0;
      var bOut = b.xiInjured || b.xiBlank ? 1 : 0;
      return aOut - bOut || rawScore(b) - rawScore(a);
    });
  }

  function sortBench(rows) {
    var outfield = sortAvailableFirst(
      rows.filter(function (r) { return posOf(r.position) !== "GK"; }));
    var keepers = sortAvailableFirst(
      rows.filter(function (r) { return posOf(r.position) === "GK"; }));
    return outfield.concat(keepers);
  }

  /* Pick the best XI from annotated rows. Injured players are left
   * out unless no legal XI exists without them (both goalkeepers
   * injured, say) — then the least-bad injured player fills in. */
  function pickXI(rows, scout, captainName, captainTeam, captainId) {
    var captainMultiplier = 2, chipOptions = {}, chipMode = false;
    if (typeof captainTeam === "number") { chipMode = true; chipMode = true; captainMultiplier = captainTeam; chipOptions = captainId || {}; captainTeam = null; captainId = null; }
    var annotated = annotateRows(rows, scout);
    var byPos = { GK: [], DEF: [], MID: [], FWD: [] };
    annotated.forEach(function (r) {
      var pos = posOf(r.position);
      if (pos) {
        r.position = pos;
        byPos[pos].push(r);
      }
    });
    Object.keys(byPos).forEach(function (pos) {
      byPos[pos] = sortByScoreDesc(byPos[pos]);
    });

    function attempt(allowInjured, captainRow) {
      var available = Object.create(null);
      Object.keys(byPos).forEach(function (pos) {
        /* The injured fallback (both keepers out) re-admitted
           every injured player at score 0, so an injured
           defender displaced a fit defender whose card
           deduction took him negative, and the page called
           him forced when a legal XI without him existed.
           Blank players did the same without any fallback.
           Unavailable fills a slot only when no fit player
           at that position can. */
        available[pos] = sortAvailableFirst(allowInjured
          ? byPos[pos]
          : byPos[pos].filter(function (r) { return !r.xiInjured; }));
      });
      if (available.GK.length < 1 || available.DEF.length < 3 ||
          available.MID.length < 2 || available.FWD.length < 1) {
        return null;
      }
      if (captainRow &&
          (!available[captainRow.position] ||
           available[captainRow.position].indexOf(captainRow) === -1)) {
        return null;
      }
      var best = null;
      FORMATIONS.forEach(function (f) {
        if (available.DEF.length < f.def || available.MID.length < f.mid ||
            available.FWD.length < f.fwd) {
          return;
        }
        /* With a captain to start, every formation is built
         * around him and the best total wins. Picking the
         * formation first and swapping the captain in after
         * could lose to a different shape that held him
         * naturally (4-4-2 with a low midfielder captain beats
         * forcing him into 4-3-3). */
        function take(pos, count) {
          var pool = available[pos];
          if (!captainRow || captainRow.position !== pos) {
            return pool.slice(0, count);
          }
          return [captainRow].concat(
            pool.filter(function (r) { return r !== captainRow; })
              .slice(0, count - 1));
        }
        var starters = [].concat(
          take("GK", 1), take("DEF", f.def),
          take("MID", f.mid), take("FWD", f.fwd)
        );
        var total = starters.reduce(function (sum, r) {
          return sum + rawScore(r);
        }, 0);
        var unavailable = starters.filter(function (r) {
          return r.xiInjured || r.xiBlank;
        }).length;
        /* Compare raw totals, round only for display: the
         * stored total was rounded to 0.1, so a later formation
         * 0.008 worse still beat the rounded figure and the
         * picker returned the worse XI (seeded brute force,
         * round 26). */
        if (!best || unavailable < best.unavailable ||
            (unavailable === best.unavailable &&
             total > best.totalRaw)) {
          best = {
            starters: starters,
            total: round1(total),
            totalRaw: total,
            unavailable: unavailable,
            counts: { gk: 1, def: f.def, mid: f.mid, fwd: f.fwd },
          };
        }
      });
      return best;
    }

    var unconstrained = attempt(false, null) || attempt(true, null);
    if (!unconstrained) return null;

    /* The captain must start, unless he is injured or blank:
     * never force a player who cannot score into the XI — the
     * armband pick is stale and the page must say so. */
    var captainRow = captainName
      ? annotated.find(function (r) {
          return isCaptainRow(r, captainName, captainTeam, captainId);
        })
      : null;
    var captainForced = false;
    var droppedForCaptain = null;
    var captainBenched = null;
    var best = unconstrained;
    if (captainRow && (captainRow.xiInjured || captainRow.xiBlank)) {
      captainBenched = captainRow.xiInjured
        ? "injured" : "no fixture";
    } else if (captainRow) {
      var constrained =
        attempt(false, captainRow) || attempt(true, captainRow);
      if (constrained) {
        var unconstrainedKeys = Object.create(null);
        unconstrained.starters.forEach(function (r) {
          unconstrainedKeys[identityKey(r)] = true;
        });
        captainForced = !unconstrainedKeys[identityKey(captainRow)];
        if (captainForced) {
          var constrainedKeys = Object.create(null);
          constrained.starters.forEach(function (r) {
            constrainedKeys[identityKey(r)] = true;
          });
          var dropped = unconstrained.starters.filter(function (r) {
            return !constrainedKeys[identityKey(r)];
          });
          var samePos = dropped.filter(function (r) {
            return r.position === captainRow.position;
          });
          var drop = (samePos.length ? samePos : dropped)
            .sort(function (a, b) { return rawScore(a) - rawScore(b); })[0];
          droppedForCaptain = drop ? drop.web_name : null;
        }
        best = constrained;
      }
    }

    var starters = best.starters;
    var starterKeys = Object.create(null);
    starters.forEach(function (r) { starterKeys[identityKey(r)] = true; });
    var bench = legalBench(annotated.filter(function (r) {
      return !starterKeys[identityKey(r)];
    }));

    var benchRaw = bench.reduce(function (sum, r) {
      return sum + rawScore(r);
    }, 0);
    var startersRaw = starters.reduce(function (sum, r) {
      return sum + rawScore(r);
    }, 0);
    /* The captain scores double: an all-15 Bench Boost total
     * without his extra copy understated the week by his
     * whole score. No extra when he cannot score — the
     * vice-captain is not modelled, and captainBenched says
     * the armband needs changing. */
    var captainStarter = starters.find(function (r) {
      return isCaptainRow(r, captainName, captainTeam, captainId);
    });
    var captainExtra = captainStarter &&
        !captainStarter.xiInjured && !captainStarter.xiBlank
      ? rawScore(captainStarter) * (captainMultiplier - 1) : 0;
    var armbandStarter = captainStarter;
    if (chipOptions.captainMinutes === 0 && chipOptions.viceName) { var viceStarter = starters.find(function (r) { return r.web_name === chipOptions.viceName; }); if (viceStarter) { armbandStarter = viceStarter; captainExtra = rawScore(viceStarter) * (captainMultiplier - 1); } }
    var benchBoost = !!chipOptions.benchBoost;
    return {
      formation: formationLabel(best.counts),
      counts: best.counts,
      starters: starters,
      bench: bench,
      total: round1(best.total + (chipMode ? captainExtra : 0) + (benchBoost ? benchRaw : 0)),
      captainBonus: round1(captainExtra),
      armbandName: armbandStarter ? armbandStarter.web_name : null,
      viceName: chipOptions.viceName || null,
      benchBoost: benchBoost, chipMode: chipMode,
      /* Bench Boost scores the bench too: without this the
       * page showed an XI-only total in the one week the
       * bench total is the decision. */
      benchTotal: round1(benchRaw),
      captainExtra: round1(captainExtra),
      all15Total: round1(startersRaw + benchRaw + captainExtra),
      captainName: captainName || null,
      captainTeam: captainTeam || null,
      captainId: captainId != null ? captainId : null,
      captainForced: captainForced,
      droppedForCaptain: droppedForCaptain,
      captainBenched: captainBenched,
      /* Starters who cannot score this gameweek, forced in
       * because no legal XI exists without them (both keepers
       * out, a blank-heavy squad). The page must say so —
       * "injured players never start" was only true until the
       * fallback quietly started one. */
      forcedStarters: starters
        .filter(function (r) { return r.xiInjured || r.xiBlank; })
        .map(function (r) {
          return r.web_name + (r.xiInjured ? " (unavailable)" : " (no fixture)");
        }),
    };
  }

  /* ---------- Overrides (stored in decisions.xi) ---------- */

  function isWellFormedXiSwap(t) {
    return (
      t &&
      typeof t.out === "string" && t.out &&
      typeof t.outTeam === "string" && t.outTeam &&
      typeof t.in === "string" && t.in &&
      typeof t.inTeam === "string" && t.inTeam
    );
  }

  function validateXiSwaps(raw) {
    if (!Array.isArray(raw)) return [];
    return raw.filter(isWellFormedXiSwap).map(clone);
  }

  /* Apply the user's XI swaps to a recommended pick. A swap is
   * allowed when the outgoing player is a starter, the incoming
   * player is on the bench, and the formation stays legal. The
   * captain can never be swapped out — change the captain in
   * My week instead. Anything that no longer applies (a player
   * transferred out, say) is dropped and counted as ignored. */
  function applyXiOverrides(pick, overrides, captainName, captainTeam, captainId) {
    var starters = pick.starters.slice();
    var bench = legalBench(pick.bench.slice());
    var applied = [];
    var ignored = 0;
    validateXiSwaps(overrides).forEach(function (swap) {
      /* Folded identity: a stored swap naming "Odegaard"
       * beside squad "Ødegaard" was ignored as stale. */
      var outIdx = starters.findIndex(function (r) {
        return keyOf(r) === keyOf(
          { web_name: swap.out, team_short: swap.outTeam });
      });
      var inIdx = bench.findIndex(function (r) {
        return keyOf(r) === keyOf(
          { web_name: swap.in, team_short: swap.inTeam });
      });
      if (outIdx === -1 || inIdx === -1) {
        ignored += 1;
        return;
      }
      if ((captainTeam && starters[outIdx].web_name === captainTeam) || isCaptainRow(starters[outIdx], captainName,
          captainTeam || pick.captainTeam,
          captainId != null ? captainId : pick.captainId)) {
        ignored += 1;
        return;
      }
      var next = starters.slice();
      next[outIdx] = bench[inIdx];
      if (!isLegalFormation(countsOf(next))) {
        ignored += 1;
        return;
      }
      bench[inIdx] = starters[outIdx];
      starters = next;
      bench = sortBench(bench);
      applied.push(swap);
    });
    var total = starters.reduce(function (sum, r) {
      return sum + rawScore(r);
    }, 0);
    var benchRaw = bench.reduce(function (sum, r) {
      return sum + rawScore(r);
    }, 0);
    var captainStarter = starters.find(function (r) {
      return isCaptainRow(r, captainName,
        captainTeam || pick.captainTeam,
        captainId != null ? captainId : pick.captainId);
    });
    var captainExtra = captainStarter &&
        !captainStarter.xiInjured && !captainStarter.xiBlank
      ? rawScore(captainStarter) : 0;
    return {
      formation: formationLabel(countsOf(starters)),
      counts: countsOf(starters),
      starters: starters,
      bench: bench,
      total: round1(total + (pick.chipMode ? (pick.captainBonus || 0) : 0) + (pick.benchBoost ? benchRaw : 0)), captainBonus: pick.captainBonus || 0, armbandName: pick.armbandName || null, viceName: pick.viceName || null, benchBoost: !!pick.benchBoost, chipMode: !!pick.chipMode,
      benchTotal: round1(benchRaw),
      captainExtra: round1(captainExtra),
      all15Total: round1(total + benchRaw + captainExtra),
      captainName: pick.captainName,
      captainTeam: pick.captainTeam || captainTeam || null,
      captainId: pick.captainId != null ? pick.captainId
        : (captainId != null ? captainId : null),
      captainForced: pick.captainForced,
      droppedForCaptain: pick.droppedForCaptain,
      captainBenched: pick.captainBenched || null,
      forcedStarters: starters
        .filter(function (r) { return r.xiInjured || r.xiBlank; })
        .map(function (r) {
          return r.web_name + (r.xiInjured ? " (unavailable)" : " (no fixture)");
        }),
      applied: applied,
      ignored: ignored,
    };
  }

  /* Bench players who can swap in for one starter while keeping
   * the formation legal. Same-position swaps always qualify. */
  function eligibleSwaps(pick, starterRow, captainName, captainTeam, captainId) { if (starterRow && captainTeam && starterRow.web_name === captainTeam) return []; if (captainTeam && pick.starters.some(function(r){return r.web_name===captainTeam;})) captainTeam=null;
    if (starterRow && captainTeam && starterRow.web_name === captainTeam) return [];
    if (starterRow && captainTeam && starterRow.web_name === captainTeam) return [];
    if (isCaptainRow(starterRow, captainName,
        captainTeam || pick.captainTeam,
        captainId != null ? captainId : pick.captainId)) return [];
    return pick.bench.filter(function (candidate) {
      if (posOf(candidate.position) &&
          posOf(candidate.position) ===
            posOf(starterRow.position)) return true;
      /* This starter, not every namesake: keyOf replaced
       * both Silvas and judged a formation nobody fielded. */
      var next = pick.starters.map(function (r) {
        return r === starterRow ? candidate : r;
      });
      return isLegalFormation(countsOf(next));
    });
  }

  return {
    FORMATIONS: FORMATIONS,
    formationLabel: formationLabel,
    isLegalFormation: isLegalFormation,
    countsOf: countsOf,
    xiScore: xiScore,
    xiReason: xiReason,
    annotateRows: annotateRows,
    pickXI: pickXI,
    isWellFormedXiSwap: isWellFormedXiSwap,
    validateXiSwaps: validateXiSwaps,
    applyXiOverrides: applyXiOverrides,
    eligibleSwaps: eligibleSwaps,
    isCaptainRow: isCaptainRow,
    keyOf: keyOf,
    identityKey: identityKey,
    posOf: posOf,
  };
});
