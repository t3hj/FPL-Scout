"""Scout: rank players by form, value, fixtures, expected output and ICT.

The score is transparent and documented in the README:

    score = (2 x form (shrunk, see below) + 10 x value
            + 2 x fixture ease
            + 8 x expected goal involvements per 90
            + 0.15 x ICT per 90 (capped at 20)
            + expected clean-sheet points per fixture
            + expected defensive-contribution points
            - expected card deduction per fixture)
            x fixtures per gameweek in the window
            x horizon availability x 0.9 if congested

Every term is a per-fixture rate, so the window scales the
whole score: a player blanking once in three weeks keeps two
thirds of his per-fixture score and a double gameweek earns
four thirds. The old flat +2/-2 per extra or missing fixture
left a player with no fixtures at all in the window scoring
20.5 on form and value he had no match to use in.

Horizon availability: the published chance is for the next
round only, so it discounts one week of the three-week window,
not all three — a 25% doubt scores (0.25 + 2) / 3 of his fit
score, on the stated assumption he is back after that round.
Captain and XI scoring, which is one gameweek, still applies
the full chance. Card deduction and congestion are scored
here as they already were in captain/XI scoring; leaving them
out ranked the same player differently on the scout/transfer
surface than on the captain/XI surface.

Value, xGI/90 and ICT per 90 are shrunk towards zero by
minutes/(minutes + 450) before scoring, so a 90-minute sample
cannot outrank a proven starter on per-90 rates alone. Form is
shrunk towards a fringe-player prior of 2.0 until he has 450
minutes: it was the one unshrunk term, and at weight 2 a
90-minute cameo with form 10 outscored a proven starter on
form alone, however hard his per-90 rates had been marked
down. Form is already an average over recent games, so past
that sample bar it counts in full — shrinking a proven
player's form towards the prior compressed real form gaps
until a cold player with an easy fixture outranked an in-form
one with a hard fixture as captain. Season minutes are the
sample proxy (there is no last-three-games series), so a
returning player's form is marked down until his minutes
build — stated, not hidden. The raw rates are still shown in the
reason line.

The clean-sheet term mirrors captain/XI scoring (GK/DEF 4,
MID 1, times a Poisson probability from shrunk expected goals
conceded at the window's average difficulty). Without it the
scout and transfer surfaces could not tell a defender in the
league's tightest defence from one in its leakiest, given the
same form and fixture ease, while the captain surface could.
Form and value already contain some clean-sheet points; this
is a ranking score and the term is on a points scale, as in
captain.py.

The defensive-contribution term is the same kind of term:
2 points in a match at 10+ clearances/blocks/interceptions/
tackles for a defender, 12+ including recoveries for a
midfielder or forward, goalkeepers not eligible. It was
missing entirely, so a centre-back or defensive midfielder
who hits the threshold most weeks ranked as if that route
to points did not exist. The season total per 90 is shrunk
towards a stated position prior with 450 minutes of weight
and priced as a Poisson threshold chance; a missing total
scores nothing, never a certain two points. Form and value
already contain past defensive-contribution points, as with
clean sheets.

- form: the FPL form figure (rolling points per game)
- value: points per game per £m
- fixture ease: 6 minus the average difficulty of the next few
  gameweeks (difficulty 1-5, lower is easier)
- expected goal involvements per 90: expected goals + expected
  assists, per 90 minutes played
- ICT per 90: the FPL ICT index divided by 90-minute units
  played (the field name ict_per_game is kept for export
  compatibility; it was never per game)

Rotation risk is flagged from league fixture congestion (three games
in a week — a double gameweek plus a midweek round). The FPL API does
not publish European or cup fixtures, so midweek cup games are not
visible here — that limit is stated in the output, not hidden.

Availability: the status flag alone is never a veto when FPL also
publishes a chance of playing above zero — the chance is the more
specific signal, so a flagged player with a published chance stays
in, discounted by that chance and flagged in the reason. A flagged
player with no chance, or a 0% chance, is excluded. The
disagreement cuts both ways: an "available" flag with a published
chance below 100% is discounted by that chance, and a doubtful
flag at 0% is excluded, not scored at zero and still listed. An
unknown status code is treated as doubtful, not as fit: missing
data is not proof of fitness.

Limits, stated plainly: value is season points per game per £m
(a season average, not recent form); there is no last-three-games
minutes series and no bookmaker-odds input in the cached data, so
neither is modelled. Overall ownership is surfaced from the API;
rival/league ownership is not published there and is not claimed.
The API's own ep_next (its expected-points figure) and season
starts are surfaced labelled, not scored: ep_next is an opaque
model that already uses form and fixtures, so adding it to the
score would double-count both, and season starts are not a
last-three-games minutes series.
"""

import math
import re
from datetime import datetime, timedelta

from .config import POSITION_IDS, plain_float

MIN_MINUTES = 90
# FPL status codes that cannot score next gameweek: injured,
# suspended, unavailable, not in squad. Doubtful ('d') stays in,
# discounted by chance of playing. Checking only 'i' let a
# suspended player be a captain pick.
UNAVAILABLE_STATUSES = {"i", "s", "u", "n"}
KNOWN_STATUSES = {"a", "d"} | UNAVAILABLE_STATUSES

# The same flags spelled out: "injured" read as unknown
# (doubtful at 0.75, never vetoed) and "available" was
# discounted as a doubt, beside their letter twins.
_STATUS_WORDS = {
    "available": "a", "fit": "a", "fully fit": "a",
    "doubtful": "d", "questionable": "d",
    "injured": "i", "injury": "i", "out": "i",
    "suspended": "s", "suspension": "s", "banned": "s",
    "unavailable": "u",
    "not in squad": "n", "not in the squad": "n",
    "not available": "n", "ineligible": "n",
    # Ruled out / sidelined / on loan / left the club /
    # not registered cannot score either, and a fitness
    # test is a doubt: every one read as unknown (doubtful
    # at 0.75, never vetoed) beside its letter twin.
    "ruled out": "i", "out injured": "i", "sidelined": "i",
    "ill": "i", "sick": "i",
    "absent": "u", "missing": "u", "on loan": "u",
    "loaned out": "u", "left club": "u", "left the club": "u",
    "transferred": "u", "retired": "u",
    "not registered": "n", "unregistered": "n",
    "international duty": "u", "away on international duty": "u",
    "fitness test": "d", "late fitness test": "d",
    "knock": "d", "selection doubt": "d", "doubt": "d",
    "uncertain": "d", "50/50": "d",
    "available for selection": "a",
    # Season-ending and absence spellings beside those:
    # "out for season", a named injury, personal leave
    # and cup-tied read as unknown (doubtful at 0.75,
    # never vetoed) beside their letter twins.
    "out for season": "i", "out for the season": "i",
    "season over": "i", "long term injury": "i",
    "personal reasons": "u", "compassionate leave": "u",
    "visa issues": "u", "work permit": "u",
    "cup tied": "n",
    # Negated and recovered spellings read the wrong way:
    # "recovered from injury" and "available after injury"
    # vetoed as injured (the named-injury suffix below),
    # and "not injured" was an unknown doubt. Ban, illness,
    # AFCON, released and parent-club spellings were
    # unknown doubts beside their letter twins.
    "fit to play": "a", "passed fit": "a",
    "available again": "a", "fully available": "a",
    "back available": "a", "ready to play": "a",
    "in contention": "a", "match fit": "a",
    "recovered": "a", "fully recovered": "a",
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
    "unlikely to play": "d", "unlikely": "d",
    "doubtful with injury": "d", "injury doubt": "d",
    "injury concern": "d", "injury worry": "d",
    "groin problem": "d", "muscle problem": "d",
    "dead leg": "d", "hamstring": "d", "dropped": "d",
    "illness": "i", "virus": "i", "flu": "i", "covid": "i",
    "concussion": "i", "concussion protocol": "i",
    "surgery": "i", "underwent surgery": "i", "rehab": "i",
    "rehabilitation": "i", "long term absentee": "i",
    "season ending": "i", "ruptured acl": "i",
    "expected to miss": "i", "will miss": "i",
    "misses out": "i", "failed fitness test": "i",
    "one match ban": "s", "serving a ban": "s",
    "suspended by club": "s",
    "yellow card accumulation": "s",
    "accumulated bookings": "s",
    "on international duty": "u", "away at afcon": "u",
    "afcon": "u", "family reasons": "u",
    "bereavement": "u", "paternity leave": "u",
    "personal leave": "u", "contract dispute": "u",
    "refusing to play": "u", "departed": "u",
    "released": "u", "free agent": "u",
    "no longer at club": "u", "loan": "u",
    "loan move": "u", "awol": "u", "strike": "u",
    "not in matchday squad": "n", "not selected": "n",
    "left out": "n", "omitted": "n",
    "ineligible to face parent club": "n",
    "cannot face parent club": "n",
    # Beside those: "not eligible" never vetoed beside
    # "ineligible", a red-card suspension and a ban spelled
    # "suspended for 3 matches" were unknown doubts, illness
    # spellings beside "flu" stayed in, and a terminated
    # contract read as a doubt.
    "not eligible": "n", "minor doubt": "d",
    "red card suspension": "s",
    "gastroenteritis": "i", "food poisoning": "i",
    "contract terminated": "u",
    "left by mutual consent": "u",
    # Beside those: serving a suspension, a red card, a
    # torn muscle, an illness bug and a frozen-out player
    # never vetoed beside their letter twins, and a named
    # "calf problem" was an unknown doubt beside "groin
    # problem" (the suffix rule below).
    "serving suspension": "s", "serving a suspension": "s",
    "ban": "s", "sent off": "s", "red card": "s",
    "hernia": "i", "appendicitis": "i", "tonsillitis": "i",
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
    # Beside those: a sprained/twisted joint, an operation
    # and "not fit" stayed in beside "surgery"; a back
    # spasm and a fitness doubt were unknown beside
    # "knock"; "removed from squad" read as a doubt beside
    # "excluded from squad"; and the booking/red-card
    # suspension spellings never vetoed beside "red card".
    "operation": "i", "not fit": "i", "unfit": "i",
    "fitness doubt": "d", "removed from squad": "n",
    "five yellow cards": "s", "tenth booking": "s",
    "straight red": "s", "second yellow": "s",
    "violent conduct": "s", "doping ban": "s",
    "failed drug test": "s",
    # Crutches/plaster, a tournament absence, a
    # visa/registration hold and a yellow-card
    # accumulation never vetoed beside their
    # letter twins; back-in-training and the
    # other return spellings were unknown
    # doubts, and in-squad/on-bench read as
    # doubtful beside available.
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
    # A boot/cast/sling, hospital, a fracture or a
    # meniscus tear never vetoed beside "on crutches";
    # tournament/disciplinary/visa absences and a
    # pending registration were unknown doubts; limited
    # training and a game-time decision were unknown
    # beside "knock"; and on-the-bench/named-in-squad
    # read as doubtful beside available.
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
    # A served/overturned ban, a passed medical and full
    # training read as unknown doubts (or vetoed, via the
    # ban suffix below); unavailable-for-selection, a
    # treatment room, a doping violation and a late
    # withdrawal never vetoed beside their letter twins.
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
    "cleared to train": "d", "cleared for training": "d",
    # A setback/tear, a player carried off, a positive
    # test and a disciplinary exile never vetoed beside
    # their letter twins; a minor injury vetoed outright
    # via the injury suffix, and not-ruled-out read as an
    # unknown doubt.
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
    # Not-fit/contract/rehab/contention spellings and a
    # pending appeal were unknown doubts beside their
    # letter twins; playing through injury vetoed a man
    # who is playing.
    "out of contract": "u", "without a club": "u",
    "clubless": "u", "contract expired": "u",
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
    "will be missing": "i", "loaned": "u",
    "doubtful starter": "d",
    # No-part/sidelines/absence spellings, a failed
    # medical and a cancelled contract never vetoed
    # beside "will not feature"; "just back from
    # injury" vetoed outright via the injury suffix,
    # and a won ban appeal / ban risk / passed scan
    # read as unknown doubts beside available.
    "won't play": "u", "will not be available": "u",
    "not going to play": "u", "on the sidelines": "i",
    "no timeline for return": "i", "return date tbc": "i",
    "long term absence": "i", "extended absence": "i", "absence": "i",
    "will sit out": "u", "sitting out": "u",
    "not in travelling squad": "n", "not in traveling squad": "n",
    "not part of squad": "n", "deregistered": "n",
    "contract cancelled": "u", "contract canceled": "u",
    "will play no part": "u", "plays no part": "u",
    "no part to play": "u", "takes no part": "u",
    "will take no part": "u", "medically ruled out": "i",
    "not medically cleared": "i", "not cleared to play": "i",
    "failed medical": "i", "out of action": "i", "late decision": "d",
    "decision on matchday": "d", "matchday call": "d",
    "precautionary": "d", "only just returned": "d",
    "just back from injury": "d", "first game back": "d",
    "returning to action": "d", "ban appeal won": "a",
    "one booking away from suspension": "a",
    "one yellow away from suspension": "a",
    "at risk of suspension": "a", "return from suspension": "a",
    "given the all clear": "a", "passed scan": "a",
    "scan came back clear": "a", "no structural damage": "a",
    "free to play": "a", "eligible again": "a",
    "in line to start": "a", "expected to be available": "a",
    "should be available": "a", "likely to be fit": "a",
    "available despite knock": "a",
    "suspension starts now": "s",
    "ban begins this week": "s",
}


def status_code(status):
    """An FPL status flag as its letter code, or ""."""
    if not isinstance(status, str):
        return ""
    # Punctuation is spelling: "injured.", "(i)" and
    # "out - injured" read as unknown beside "injured".
    text = " ".join(status.strip().lower()
                    .strip("().[]").replace("-", " ").split())
    # A parenthetical annotation is not the status:
    # "injured (hamstring)" and "doubtful (hamstring)"
    # read as unknown beside "injured"/"doubtful", and a
    # "status:" label hid the word after it.
    bare = " ".join(re.sub(r"\([^)]*\)?", " ", text).split())
    if bare:
        text = bare
    if text.startswith("status:"):
        text = text[len("status:"):].strip()
    if text.startswith("injury:"):
        return "a" if text[len("injury:"):].strip() in (
            "none", "no", "clear") else "i"
    # "Out until January", "out indefinitely" and "out
    # with a knock" are ruled out; stripping the "out"
    # first left "until january" as an unknown doubt.
    if text.startswith(("out until ", "out indefinitely",
                        "out with ", "out for ")):
        return "i"
    if text.startswith(("sidelined with ", "sidelined for ")):
        return "i"
    if text.startswith(("missing due to ", "missing with ",
                        "absent due to ", "absent with ")):
        return "u"
    # A qualified known status that itself starts with
    # "out" ("out of action until January", "out of
    # contention for Saturday", "out again") was stripped
    # to "of action until january" / "again" and read as
    # an unknown doubt, so a ruled-out player was
    # suggestible in Python while the dashboard mirror
    # vetoed him. The longest known status prefixing the
    # text, followed by a qualifier, is that status —
    # the same rule the qualified check below applies,
    # run before the strip can hide the prefix.
    if text in _STATUS_WORDS:
        return _STATUS_WORDS[text]
    _qualifiers = {
        "until", "for", "with", "due", "from", "at", "on",
        "in", "by", "pending", "despite", "after",
        "before", "against", "over", "through", "to",
        "of", "out", "again", "now", "soon", "the", "a",
        "an", "his", "her", "their"}
    for _key in sorted(_STATUS_WORDS, key=len, reverse=True) \
            if text.startswith("out ") else ():
        if text.startswith(_key + " "):
            _rest = text[len(_key) + 1:].split(" ", 1)[0]
            if _rest in _qualifiers or \
                    _STATUS_WORDS[_key] == "d" or \
                    _key.endswith("miss"):
                return _STATUS_WORDS[_key]
            break
    text = text.removeprefix("out ").strip() \
        if text.startswith("out ") and text != "out" else text
    if text in _STATUS_WORDS:
        return _STATUS_WORDS[text]
    if "out " + text in _STATUS_WORDS:
        return _STATUS_WORDS["out " + text]
    # A finished ban/injury is available, not a veto: the
    # suffix rules below read "served his ban", "one
    # booking from a ban" and "recovered from hamstring
    # injury" as suspended/injured.
    if text.endswith(" ban") and text.startswith((
            "served ", "completed ", "finished ",
            "returned ", "back ", "available ", "fit ",
            "recovered ", "no ", "avoided ", "escaped ",
            "one booking ", "one yellow ", "close to ",
            "risk of ", "possible ",
            "facing ")):
        return "a"
    if text.startswith(("appealing ", "appeal ")) and \
            text.endswith((" ban", " suspension")):
        return "d"
    if text.endswith(" injury") and text.startswith((
            "recovered ", "back ", "available ", "fit ",
            "returned ", "cleared ", "shook off ",
            "overcame ", "no ", "without ")):
        return "a"
    # An injury doubt is a doubt, not an injury: the
    # named-injury suffix below vetoed "hamstring injury
    # doubt" outright.
    if text.startswith(("no ", "not ")) and \
            text.endswith("doubt"):
        return "a"
    if text.endswith((" injury doubt", " injury concern",
                      " injury worry")):
        return "d"
    if text.startswith(("broken ", "fractured ", "torn ",
                        "dislocated ", "sprained ",
                        "twisted ", "ruptured ")):
        return "i"
    # Any ban ("season ban", "retrospective ban") and
    # any suspended spelling ("suspended pending
    # investigation") is a suspension; "ban over" is
    # already read as available above.
    if text.endswith(" ban") or \
            text.startswith(("suspended ", "banned for ")):
        return "s"
    # Any suspension ("two match suspension", "yellow
    # card suspension") is a suspension beside any ban;
    # a lifted/served/appealed one and ban risk are not.
    if text.endswith(" suspension") and not text.startswith((
            "served ", "completed ", "finished ",
            "returned ", "back ", "available ", "fit ",
            "recovered ", "no ", "avoided ", "escaped ",
            "one booking ", "one yellow ", "close to ",
            "at risk ", "risk of ", "possible ",
            "appeal ", "appealing ", "suspension lifted",
            "suspension over", "suspension ended",
            "suspension completed", "suspension overturned")):
        return "s"
    # Fit/available despite a knock is available: the
    # knock suffix below read it as a doubt.
    if text.startswith(("fit despite ", "available despite ",
                        "cleared despite ")):
        return "a"
    # A named strain/knock/problem is a doubt beside
    # "knock" and "groin problem": unknown status, never
    # named as one.
    if text.endswith((" strain", " knock", " problem",
                      " spasm", " issue", " tightness",
                      " soreness", " stiffness", " swelling",
                      " bruising", " discomfort", " niggle",
                      " twinge", " pain", " inflammation")):
        return "d"
    # A named injury ("hamstring injury") is an injury,
    # and a named operation/surgery ("knee operation",
    # "dental surgery") beside the bare spellings. A
    # named tear/infection ("hamstring tear", "sinus
    # infection") is the same ruling-out.
    if text.endswith((" injury", " operation", " surgery",
                      " tear", " infection")):
        return "i"
    # A qualified spelling was an unknown doubt beside
    # its bare twin on every surface: "will miss out"
    # beside "will miss", "serious/big doubt" beside
    # "major doubt", not match fit, a bare body part
    # beside "hamstring", "expected back soon" beside
    # "expected back", leaving/joined another club,
    # an operation required, and likely/expected to
    # play read as doubtful beside fit.
    if text.startswith("will miss "):
        return "i"
    if text in ("leaving club", "joined another club"):
        return "u"
    # A departure/loan move names the new club, so no
    # dictionary entry can carry it: "departed for
    # Chelsea" and "joined Chelsea on loan" were unknown
    # doubts beside "joined another club".
    if text.startswith("departed ") or \
            (text.startswith("joined ")
             and text.endswith(" on loan")):
        return "u"
    if text in ("operation required", "surgery required"):
        return "i"
    if text in ("likely to play", "expected to play"):
        return "a"
    if text in ("not match fit", "lacking match fitness",
                "ankle", "knee", "cramp",
                "fatigue", "on the mend",
                "assessment needed", "scan needed"):
        return "d"
    if text.startswith(("expected back", "due back")):
        return "d"
    if text.endswith(" doubt") and not text.startswith(
            ("no ", "not ")):
        return "d"
    # A temporal/event qualifier hid the bare word on
    # every surface: "sidelined until January", "absent
    # until", "injured until", "doubtful for Saturday",
    # "fit/available/ready for Saturday", "on loan until
    # June" and "expected to miss out" were unknown
    # doubts (0.75, never vetoed, wrong reason) beside
    # their bare twins. The longest known status that
    # prefixes the text, followed by a qualifier word,
    # is that status; a percent chance and paperwork
    # still pending read the same way. "no injury doubt"
    # is available, not a doubt.
    if text.startswith(("no ", "not ")) and \
            text.endswith("doubt"):
        return "a"
    # [0-9], not \d: Python's \d matches Arabic digits, so
    # a "٢٥% chance" note read as a 25% doubt here while
    # every dashboard mirror read no chance at all.
    match = re.match(r"([0-9]{1,3})\s*(?:%|percent) chance",
                     text)
    if match:
        chance = int(match.group(1))
        return "i" if chance == 0 else \
            "a" if chance >= 100 else "d"
    if re.search(r"awaiting\b.*\b(?:visa|permit|"
                 r"clearance|registration)\b", text) or \
            re.search(r"\b(?:visa|work permit|"
                      r"registration) pending\b", text):
        return "n" if "registration" in text else "u"
    if re.search(r"\binjury (?:until|for)\b", text) and \
            not text.startswith(("minor ", "slight ")):
        return "i"
    qualifiers = {
        "until", "for", "with", "due", "from", "at", "on",
        "in", "by", "pending", "despite", "after",
        "before", "against", "over", "through", "to",
        "of", "out", "again", "now", "soon", "the", "a",
        "an", "his", "her", "their"}
    for key in sorted(_STATUS_WORDS, key=len,
                      reverse=True):
        if key == "ready" and \
                text.startswith("ready to return"):
            continue
        if text.startswith(key + " "):
            rest = text[len(key) + 1:].split(" ", 1)[0]
            if rest in qualifiers or \
                    _STATUS_WORDS[key] == "d" or \
                    key.endswith("miss"):
                return _STATUS_WORDS[key]
    return text


def _number(value, default=0.0):
    """A finite float from an API field, or the default. A string
    or NaN in form/xGI used to crash the export or poison every
    score it touched (NaN sorts nowhere and comparisons with it
    are all False)."""
    # True was form/minutes/cost 1.0 wherever _number fed a
    # score; a boolean is corrupt data, not a rate. Plain
    # decimals only, as plain_float states.
    number = plain_float(value)
    return default if number is None else number


def plain_text(value):
    """Feed text flattened for a one-line reason: an ANSI
    escape in a name or injury news recoloured the terminal
    report and a newline forged extra lines in it. Invisible
    format/bidi characters go too — the line must read as
    the words it holds."""
    if not isinstance(value, str):
        return ""
    cleaned = "".join(
        " " if char in "\t\n\r" else char for char in value
        if char in "\t\n\r"
        or (ord(char) >= 0x20 and ord(char) != 0x7F
        and not 0x202A <= ord(char) <= 0x202E
        and not 0x2066 <= ord(char) <= 0x2069
        and ord(char) not in (0x200B, 0x200C, 0x200D, 0x200E,
                              0x200F, 0x00AD,
                              0x180E, 0xFEFF, 0x061C, 0x034F)
        and not 0x2060 <= ord(char) <= 0x2064
        # Deprecated format controls, variation selectors and
        # interlinear annotation anchors are the same trick:
        # the line read as words it did not hold.
        and not 0x206A <= ord(char) <= 0x206F
        and not 0xFE00 <= ord(char) <= 0xFE0F
        and not 0xFFF9 <= ord(char) <= 0xFFFB
        and not 0xE0000 <= ord(char) <= 0xE007F))
    return " ".join(cleaned.split())


def _identity_key(value):
    """Canonical player/club identity: id 9, "9" and 9.0 are
    one player. Keying dedupe on the raw value ranked a
    duplicated row twice when the copies disagreed on type
    (transfers.py already canonicalises this way)."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() \
            and abs(value) < 10 ** 30 else None
    if isinstance(value, int):
        # str() of a 5000-digit int raises past Python's
        # conversion limit; a corrupt id must not crash.
        return str(value) if abs(value) < 10 ** 30 else None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        # "+09" is id 9; "²".isdigit() is True but int()
        # rejects it, and a 5000-digit string crashed int()
        # too. Normalise digits without converting.
        import re
        import unicodedata

        # "9.0" is id 9 too: keying it apart ranked a
        # duplicated row twice when copies disagreed on type.
        match = re.fullmatch(r"([+-]?)(\d+)(?:\.0+)?", text)
        if match:
            digits = "".join(
                str(unicodedata.digit(char))
                for char in match.group(2)).lstrip("0") or "0"
            if digits == "0":
                return "0"
            return ("-" if match.group(1) == "-" else "") + digits
        return text.casefold()
    return None


def discount_score(score, factor):
    """Apply an availability/congestion factor to a score.

    Plain multiplication rewards doubt when the base score is
    negative: a 25% doubt at -0.5 scored -0.125, above the same
    player fit. A doubtful or congested player must never rank
    above himself fit, so a negative score is pushed further
    from zero by the same proportion."""
    factor = max(0.0, min(1.0, _number(factor, 0.0)))
    score = _number(score, 0.0)
    if not math.isfinite(score):
        return 0.0
    return score * factor if score >= 0 else score * (2.0 - factor)


def _chance_fraction(chance):
    """Published chance of playing as a 0-1 fraction, or None
    when FPL publishes no usable chance."""
    # A boolean chance is corrupt data, not 1%: True read
    # an injured player as 1% and lifted the veto. A huge
    # int chance crashed float() and took the availability
    # check with it; NaN clamped to 100 by min() ordering,
    # which read an injured player with a corrupt chance as
    # fully fit. No usable chance is no chance published,
    # in either direction.
    value = plain_float(chance)
    if value is None:
        return None
    return max(0.0, min(100.0, value)) / 100.0


def availability_for(status, chance):
    """(availability, vetoed) from a status flag and chance.

    The published chance is the more specific signal in both
    directions:
    - available: 1.0, unless a chance below 100% is published —
      then discounted by it (0% vetoes)
    - doubtful: the published chance (0% vetoes), or 0.75 when
      none is given
    - injured/suspended/unavailable/not in squad: vetoed, unless
      a chance above zero is published — then discounted by it
    - unknown or missing status: the published chance if there
      is one, else doubtful at 0.75, never assumed fit
    """
    status = status_code(status)
    fraction = _chance_fraction(chance)
    if status == "a":
        if fraction is None:
            return 1.0, False
        return fraction, fraction == 0.0
    if status == "d":
        if fraction is None:
            return 0.75, False
        return fraction, fraction == 0.0
    if status in UNAVAILABLE_STATUSES:
        if fraction:
            return fraction, False
        return 0.0, True
    if fraction is not None:
        return fraction, fraction == 0.0
    return 0.75, False


def is_vetoed(player):
    """True when the player cannot be picked: flagged unavailable
    with no published chance of playing."""
    if not isinstance(player, dict):
        # A corrupt row is not a pickable player; crashing
        # here took the whole captain/scout run with it.
        return True
    _, vetoed = availability_for(
        player.get("status"),
        player.get("chance_of_playing_next_round"),
    )
    return vetoed
# Per-90 rates from a tiny sample are shrunk towards zero with
# this many minutes of weight: 90 minutes is the entry bar, and a
# one-game haul is not a 1.00 xGI/90 player.
SHRINKAGE_MINUTES = 450.0
# Form prior for the shrinkage above: a fringe player's form.
# Shrinking form towards zero instead would read a small sample
# as a cold player rather than an unknown one.
FORM_PRIOR = 2.0
# Minutes at which form counts in full (see module docstring).
FORM_SAMPLE_MINUTES = 450.0
# Clean-sheet points by position, as in captain.py.
CLEAN_SHEET_POINTS = {1: 4.0, 2: 4.0, 3: 1.0, 4: 0.0}
# Defensive-contribution thresholds by position (goalkeepers
# are not eligible) and the per-90 prior the season rate is
# shrunk towards with 450 minutes of weight, as xGC shrinks
# towards 1.35. The priors are model inputs, stated here.
DEFCON_THRESHOLD = {2: 10, 3: 12, 4: 12}
DEFCON_PRIOR90 = {2: 8.0, 3: 9.0, 4: 7.0}


def defensive_contribution_term(metrics):
    """Expected defensive-contribution points for one
    fixture: 2 times a Poisson chance of reaching the
    position threshold at the shrunk per-90 rate. Zero
    when the rate is unknown or the position is not
    eligible — unknown is not a certain two points."""
    if not isinstance(metrics, dict):
        return 0.0
    element_type = metrics.get("element_type")
    if isinstance(element_type, bool) \
            or not isinstance(element_type, int):
        return 0.0
    threshold = DEFCON_THRESHOLD.get(element_type)
    if threshold is None:
        return 0.0
    # Plain decimals only, as the dashboard mirror reads
    # it: float() read a "1_2" rate as 12 per 90 and priced
    # a near-certain two points from a corrupt spelling.
    rate = plain_float(metrics.get(
        "defcon90_shrunk", metrics.get("defcon90")))
    if rate is None or rate < 0:
        return 0.0
    rate = min(rate, 30.0)
    term = math.exp(-rate)
    cumulative = term
    for count in range(1, threshold):
        term *= rate / count
        cumulative += term
    return 2.0 * max(0.0, min(1.0, 1.0 - cumulative))
# A pile-up is three league games inside a week (a double gameweek
# plus a midweek round). Two games a week is the normal December
# schedule for every club, so it is not flagged.
CONGESTION_WINDOW_DAYS = 7
CONGESTION_MIN_FIXTURES = 3


def fixture_identity(fixture):
    """Who a fixture row is. The id when carried: the same
    fixture listed twice with an updated difficulty is one
    fixture, not a double gameweek — keying identity on the
    difficulty/kickoff as well invented doubles (and
    congestion) whenever a row was refreshed. Without an id,
    the fixture itself."""
    # Canonical id, like player/club identity: 1, 1.0 and
    # "1" are one fixture, and a duplicated row whose copies
    # disagreed on type invented a double gameweek. An empty
    # or boolean id is no id, not a shared identity.
    fixture_id = _identity_key(fixture.get("id"))
    if fixture_id is not None:
        return ("id", fixture_id)
    # No id: the whole row. A triple gameweek's three fixtures
    # share the event and one club, so difficulty and kickoff
    # are part of telling them apart; an exact repeat of a row
    # still collapses to one. Spelling is not identity here
    # either: event "20", difficulty "2" and a kickoff written
    # with an offset instead of Z split one duplicated row
    # into a double gameweek beside their plain twins.
    kickoff = fixture.get("kickoff_time")
    moment = None
    if isinstance(kickoff, str) and kickoff.strip():
        try:
            parsed = datetime.fromisoformat(
                re.sub(r"[zZ]$", "+00:00", kickoff.strip()))
        except ValueError:
            parsed = None
        if parsed is not None:
            if parsed.tzinfo is None:
                from datetime import timezone

                parsed = parsed.replace(tzinfo=timezone.utc)
            try:
                moment = parsed.timestamp()
            except (OverflowError, OSError, ValueError):
                moment = None
    if moment is None:
        # An unreadable kickoff is no kickoff, however
        # spelled: None beside "" or "  ", and "TBC"
        # beside "tbc ", split one duplicated row into
        # a double gameweek, and a list or dict kickoff
        # crashed the identity set as unhashable. An
        # epoch number is the moment it names.
        if isinstance(kickoff, bool):
            moment = None
        elif isinstance(kickoff, (int, float)):
            moment = float(kickoff) \
                if abs(kickoff) < 10 ** 30 else None
        elif isinstance(kickoff, str) and kickoff.strip():
            moment = kickoff.strip().casefold()
    return ("fixture", _identity_key(fixture.get("event")),
            _identity_key(fixture.get("team_h")),
            _identity_key(fixture.get("team_a")),
            _identity_key(fixture.get("team_h_difficulty")),
            _identity_key(fixture.get("team_a_difficulty")),
            moment)


def team_fixtures(fixtures, team_id):
    """The team's own fixtures from a fixture list, one row
    each. A club cannot play itself, and a fixture neither
    side of which is the club is not the club's fixture —
    both were priced as away fixtures here."""
    seen = set()
    own = []
    for fixture in fixtures:
        identity = fixture_identity(fixture)
        if identity in seen:
            continue
        seen.add(identity)
        team = _identity_key(team_id)
        home = team is not None and \
            _identity_key(fixture.get("team_h")) == team
        away = team is not None and \
            _identity_key(fixture.get("team_a")) == team
        if home == away:
            continue
        # No opponent is no fixture: a missing away club
        # priced the home club against "?" as a scoring
        # chance instead of a blank.
        if _identity_key(fixture.get("team_h")) is None \
                or _identity_key(fixture.get("team_a")) is None:
            continue
        own.append(fixture)
    return own


def _whole_event(value):
    """A gameweek number 1-38, or None. A season has 38
    gameweeks: a window starting at GW37 with three weeks
    invented a blank in GW39 and scaled every score by two
    thirds, and a string event crashed the suspension check
    comparing it with 19."""
    if isinstance(value, bool):
        return None
    if isinstance(value, float):
        return int(value) if value.is_integer() \
            and 1 <= value <= 38 else None
    if isinstance(value, int) and 1 <= value <= 38:
        return value
    return None


def _event_number(value):
    """A gameweek 1-38 from an int or digit string, or None.
    A 5000-digit event string crashed int() on the
    conversion limit in the blank-cover check."""
    key = _identity_key(value)
    if key is None or not key.lstrip("-").isdigit():
        return None
    if len(key.lstrip("-").lstrip("0")) > 2:
        return None
    number = int(key)
    return number if 1 <= number <= 38 else None


def fixture_difficulties(store, team_id, from_event, weeks):
    """Difficulties (1-5) of a team's fixtures inside the next
    `weeks` gameweeks. The window is gameweeks, not fixtures: a
    blank gameweek contributes nothing (and is counted separately
    in player_metrics), a double contributes two difficulties."""
    # weeks * 4, not weeks * 2: a triple gameweek inside the
    # window used to lose its third fixture to the limit.
    # Range before float(): a huge int weeks crashed
    # float() instead of reading as the whole season.
    if isinstance(weeks, int) and not isinstance(weeks, bool) \
            and weeks > 1000000:
        weeks = 1000000
    elif isinstance(weeks, bool) \
            or not isinstance(weeks, (int, float)) \
            or not -1000000 <= weeks <= 1000000 \
            or not float(weeks).is_integer():
        weeks = 0
    weeks = max(0, int(weeks))
    from_event = _whole_event(from_event)
    if not weeks or from_event is None:
        return []
    weeks = min(weeks, 39 - from_event)
    # De-duplicated like every other surface: a repeated row
    # here invented a double gameweek in the scout score
    # (+2 for the phantom fixture) and skewed the ease average.
    fixtures = team_fixtures(
        store.upcoming_fixtures(
            team_id, from_event, limit=weeks * 4,
            max_event=from_event + weeks - 1,
        ), team_id)
    difficulties = []
    per_event = {}
    for fixture in fixtures:
        # The store query bounds the window, but a corrupt
        # row past it (event 99, a 5000-digit string) still
        # priced a fixture outside the window.
        event_number = _event_number(fixture.get("event"))
        if event_number is None or not (
                from_event <= event_number < from_event + weeks):
            continue
        # At most a triple gameweek per event: a fourth row
        # in one gameweek invented a quadruple and scaled
        # the scout score by it.
        event_key = _identity_key(fixture.get("event"))
        if event_key is not None:
            per_event[event_key] = per_event.get(event_key, 0) + 1
            if per_event[event_key] > 3:
                continue
        # Ids arrive as ints from the cache and strings from
        # config; comparing raw read every home fixture as away.
        home = _identity_key(team_id) is not None and _identity_key(fixture["team_h"]) == _identity_key(team_id)
        difficulty = (
            fixture["team_h_difficulty"] if home
            else fixture["team_a_difficulty"]
        )
        # A missing or corrupt difficulty crashed the ease
        # average (None in a sum) or priced as easier than the
        # easiest fixture. Unknown counts as average.
        # True is difficulty 1 (easiest) by isinstance, and 2.5
        # is a half step FDR does not have; both are unknown.
        # Range before isfinite/float: a huge corrupt
        # difficulty crashed both instead of counting as
        # the average unknown.
        difficulties.append(
            int(difficulty) if isinstance(difficulty, (int, float))
            and not isinstance(difficulty, bool)
            and 1 <= difficulty <= 5
            and float(difficulty).is_integer() else 3)
    return difficulties


def fixture_ease(store, team_id, from_event, weeks):
    """6 minus the average difficulty of the next fixtures.

    Returns None when the team has no fixtures in the window.
    """
    difficulties = fixture_difficulties(store, team_id, from_event, weeks)
    if not difficulties:
        return None
    return 6.0 - sum(difficulties) / len(difficulties)


def is_congested(store, team_id, from_event, days=14):
    """True when a club has three league fixtures inside a week in
    the next fortnight — a pile-up that raises rotation risk. Two
    games a week is the normal December schedule for every club, so
    it is not flagged."""
    # Only the club's own fixtures: three other clubs' games
    # in a week marked this club congested and discounted
    # every one of its players.
    fixtures = team_fixtures(
        store.upcoming_fixtures(team_id, from_event, limit=10), team_id)
    kickoffs = []
    for fixture in fixtures:
        kickoff = fixture.get("kickoff_time")
        if not kickoff:
            continue
        try:
            parsed = datetime.fromisoformat(
                kickoff.replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            continue
        if parsed.tzinfo is None:
            # A naive kickoff crashed the comparison against
            # aware ones; treat it as UTC like the rest.
            from datetime import timezone

            parsed = parsed.replace(tzinfo=timezone.utc)
        kickoffs.append(parsed)
    if len(kickoffs) < CONGESTION_MIN_FIXTURES:
        return False
    # Anchor the horizon on the first fixture, not on the wall
    # clock: the answer must not change depending on when the
    # export happens to run relative to kickoff.
    # Range before isfinite: a huge corrupt horizon
    # crashed isfinite instead of clamping to the cap.
    if isinstance(days, bool) or not isinstance(days, (int, float)) \
            or not -1000000 <= days <= 1000000 \
            or not math.isfinite(days):
        days = 14
    days = max(0, min(60, days))
    kickoffs = sorted(kickoffs)
    anchor = kickoffs[0]
    window = timedelta(days=CONGESTION_WINDOW_DAYS)
    horizon = timedelta(days=days)
    for i, start in enumerate(kickoffs):
        if start - anchor > horizon:
            break
        count = sum(1 for k in kickoffs[i:] if k - start <= window)
        if count >= CONGESTION_MIN_FIXTURES:
            return True
    return False


def player_metrics(store, player, from_event, weeks=3, team_cache=None):
    """All scout inputs for one player, from cached data only.
    Pass team_cache (a dict) to reuse each club's fixture
    difficulties, covered gameweeks and congestion flag across
    a ranking run: without it every player re-queried his
    club's fixtures three times, ~700 players per export."""
    if not isinstance(player, dict):
        player = {}
    event = _whole_event(from_event)
    minutes = max(0.0, _number(player.get("minutes")))
    cost = max(0.0, _number(player.get("now_cost"))) / 10.0
    points_per_game = _number(player.get("points_per_game"))
    # Negative season rates are corrupt, not a ranking signal:
    # they dragged value/xGI/ICT below every real player.
    value = (max(0.0, points_per_game) / cost) if cost else 0.0
    xgi = max(0.0, _number(player.get("expected_goal_involvements")))
    xgi90 = (xgi / minutes * 90.0) if minutes else 0.0
    ict = max(0.0, _number(player.get("ict_index")))
    ict_per_game = (ict / (minutes / 90.0)) if minutes else 0.0
    shrink = minutes / (minutes + SHRINKAGE_MINUTES) if minutes else 0.0
    chance = player.get("chance_of_playing_next_round")
    status = status_code(player.get("status"))
    availability, vetoed = availability_for(status, chance)
    yellows = max(0.0, _number(player.get("yellow_cards")))
    reds = max(0.0, _number(player.get("red_cards")))
    cards90 = ((yellows + 3 * reds) / minutes * 90.0) if minutes else 0.0
    # One yellow below a suspension threshold: 5 yellows before
    # GW19, 10 before GW32, 15 before the season ends each bring
    # a ban. Card deductions are already in form/points, so this
    # is flagged, not scored — the ban is the part the score
    # cannot see coming.
    # The deadlines bound the threshold, not the count: a
    # player who reached 9 yellows before GW20 is still one
    # yellow from the 10-yellow ban (due by GW32), and 14
    # yellows is one from a ban whenever it happens. Gating
    # each count to its own window read both as safe.
    suspension_risk = (
        ((event or 39) <= 19 and yellows == 4)
        or ((event or 39) <= 32 and yellows == 9)
        or yellows == 14
    )
    # Expected goals conceded per 90, shrunk towards a
    # league-average 1.35 with 450 minutes of prior weight.
    # Captain/XI scoring turns it into a clean-sheet term;
    # without it a defender's ceiling was understated against
    # a forward's, because xGI only prices attacking output.
    # Missing xGC stays None (unknown), never zero — zero
    # would claim a certain clean sheet.
    raw_xgc = player.get("expected_goals_conceded")
    if (raw_xgc is None or not minutes
            or _number(raw_xgc, None) is None
            or _number(raw_xgc) < 0):
        xgc90_shrunk = None
    else:
        xgc90_shrunk = (
            (max(0.0, _number(raw_xgc)) + 1.35 * 5.0)
            / (minutes / 90.0 + 5.0))
    # Defensive contributions per 90, shrunk towards the
    # position prior. Missing/corrupt stays None (unknown),
    # never zero-as-certain or a certain threshold hit.
    raw_defcon = player.get("defensive_contribution")
    element_type = player.get("element_type")
    if (raw_defcon is None or not minutes
            or isinstance(element_type, bool)
            or not isinstance(element_type, int)
            or element_type not in DEFCON_THRESHOLD
            or _number(raw_defcon, None) is None
            or _number(raw_defcon) < 0):
        defcon_total = None
        defcon90 = None
        defcon90_shrunk = None
    else:
        defcon_total = max(0.0, _number(raw_defcon))
        defcon90 = defcon_total / minutes * 90.0
        defcon90_shrunk = (
            (defcon_total + DEFCON_PRIOR90[element_type] * 5.0)
            / (minutes / 90.0 + 5.0))
    ep_next = (_number(player.get("ep_next"), None)
               if player.get("ep_next") is not None else None)
    ownership = (_number(player.get("selected_by_percent"), None)
                 if player.get("selected_by_percent") is not None
                 else None)
    if ownership is not None:
        ownership = max(0.0, min(100.0, ownership))
    # Range before float(): a huge int weeks crashed
    # float() instead of reading as the whole season.
    if isinstance(weeks, int) and not isinstance(weeks, bool) \
            and weeks > 1000000:
        weeks = 1000000
    elif isinstance(weeks, bool) \
            or not isinstance(weeks, (int, float)) \
            or not -1000000 <= weeks <= 1000000 \
            or not float(weeks).is_integer():
        weeks = 0
    weeks = max(0, int(weeks))
    # The window stops at GW38: weeks past the season are
    # not blanks, they do not exist.
    weeks = min(weeks, 39 - event) if event is not None else 0
    from_event = event
    # A pool row with no club is missing data, not a crash that
    # takes the whole ranking down with it: no fixtures are
    # known for him, so every week in the window is a blank and
    # the fixture scaling prices him accordingly.
    team = player.get("team") if isinstance(player, dict) else None
    cache_key = (_identity_key(team), from_event, weeks)
    cached = (team_cache.get(cache_key)
              if team_cache is not None
              and _identity_key(team) is not None else None)
    if _identity_key(team) is None or from_event is None:
        difficulties, covered_events, congested = [], set(), False
    elif cached is None:
        difficulties = fixture_difficulties(
            store, team, from_event, weeks
        )
        # Only gameweeks inside the window cover a blank: a
        # fixture row dated outside it (or with a corrupt event)
        # counted as cover and drove blanks negative.
        covered_events = set()
        for fixture in team_fixtures(
                store.upcoming_fixtures(
                    team, from_event, limit=weeks * 4,
                    max_event=from_event + weeks - 1,
                ), team):
            fixture_event = _event_number(fixture.get("event"))
            if fixture_event is not None \
                    and from_event <= fixture_event \
                    < from_event + weeks:
                covered_events.add(fixture_event)
        congested = is_congested(store, team, from_event)
        if team_cache is not None:
            team_cache[cache_key] = (difficulties, covered_events, congested)
    else:
        difficulties, covered_events, congested = cached
    blanks = max(0, min(weeks, weeks - len(covered_events)))
    ease = (
        6.0 - sum(difficulties) / len(difficulties)
        if difficulties else None
    )
    form = _number(player.get("form"))
    return {
        "player": player,
        "form": form,
        # Shrunk towards the fringe prior (see module
        # docstring); the raw form above is for display.
        "form_shrunk": (
            min(1.0, minutes / FORM_SAMPLE_MINUTES)
            * max(0.0, min(form, 15.0))
            + (1.0 - min(1.0, minutes / FORM_SAMPLE_MINUTES))
            * FORM_PRIOR),

        "points_per_game": points_per_game,
        "cost": cost,
        "value": value,
        "value_shrunk": value * shrink,
        "xgi90": xgi90,
        "xgi90_shrunk": xgi90 * shrink,
        "ict_per_game": ict_per_game,
        "ict_per_game_shrunk": ict_per_game * shrink,
        "minutes": minutes,
        # Cleaned percent or None: the raw field ("75", True,
        # 999) was published and formatted as-is downstream.
        "chance_of_playing": (
            round(_chance_fraction(chance) * 100)
            if _chance_fraction(chance) is not None else None),
        "availability": availability,
        "vetoed": vetoed,
        "yellow_cards": yellows,
        "red_cards": reds,
        "cards90": cards90,
        # Expected card deduction per 90 (yellow -1, red -3),
        # shrunk like the other per-90 rates so one yellow in
        # 90 minutes is not a 1.0 deduction. Captain/XI scoring
        # subtracts this; it used to be flagged but never scored.
        "cards90_shrunk": cards90 * shrink,
        "suspension_risk": suspension_risk,
        "ep_next": ep_next,
        "element_type": player.get("element_type"),
        "xgc90_shrunk": xgc90_shrunk,
        "defensive_contribution": defcon_total,
        "defcon90": defcon90,
        "defcon90_shrunk": defcon90_shrunk,
        "starts": max(0.0, _number(player.get("starts"))),
        "ownership": ownership,
        "ease": ease,
        "fixtures_found": len(difficulties),
        "fixtures_wanted": weeks,
        "blanks": blanks,
        "congested": congested,
        "status": status,
        "news": (player.get("news").strip()
                 if isinstance(player.get("news"), str) else ""),
    }


def scout_score(metrics, include_value=True):
    """The ranking score. Ease is 0 when a team has no fixtures
    in the window — no fixtures is the worst run, not a neutral
    one. Availability is horizon-blended (see module docstring):
    the chance of playing is next round's, the window is three
    Fixture count scales the score: two fixtures in
    three weeks is two thirds of the per-fixture score, a
    double gameweek four thirds, none at all is zero.

    include_value=False drops the value term for the transfer
    surface: a replacement is bought for the points he scores,
    not his points per pound, and with value in, a cheap worse
    player outscored an expensive better one (27.2 against
    25.0 in the round-21 reproduction) while the bank his
    cheapness freed sat unspent and unmodelled. The scout list
    keeps value — there, price is the question."""
    if not isinstance(metrics, dict):
        # Every sibling scorer reads a corrupt row as no
        # score; this one crashed on metrics.get.
        return 0.0
    # A NaN ease/form poisoned the whole score to the
    # discount floor of 0, flattering a corrupt row above
    # every negative real score. Unknown ease is no ease.
    ease = _number(metrics.get("ease"), 0.0)
    ease = max(0.0, min(5.0, ease))
    # Fixture counts are bounded by the window: a corrupt
    # fixtures_found of 99 added 192 points of phantom
    # double gameweeks, and a string crashed the score. At
    # most a triple gameweek per week is possible.
    fixtures_wanted = max(
        0, min(_number(metrics.get("fixtures_wanted"), 0.0), 38.0))
    fixtures_found = max(
        0.0, min(
            _number(metrics.get(
                "fixtures_found", metrics.get("fixtures_wanted", 0))),
            fixtures_wanted * 3))
    card_deduction = max(0.0, min(
        _number(metrics.get("cards90_shrunk")), 0.5))
    # Rates are clamped to what a footballer can produce, like
    # ICT already was: form 100 scored 216 and a value of 100
    # scored over a thousand, so one corrupt field outranked
    # the whole pool. Form is points per game over a month
    # (15 is beyond any real run), value is season points per
    # game per £m, xGI per 90 rarely passes 1.5 even unshrunk.
    # Clean-sheet term (see module docstring). Unknown or
    # corrupt xGC scores nothing, never a certain clean sheet;
    # a negative xGC is corrupt, not the tightest defence.
    element_type = metrics.get("element_type")
    if isinstance(element_type, bool) \
            or not isinstance(element_type, int):
        element_type = None
    cs_value = CLEAN_SHEET_POINTS.get(element_type, 0.0)
    # Plain decimals only: float() read "0_5" xGC as 5.0
    # (and an Arabic-digit 5 the same), pricing a clean
    # sheet the captain score already read as unknown.
    xgc = plain_float(metrics.get("xgc90_shrunk"))
    if cs_value and xgc is not None and xgc >= 0:
        difficulty = max(1.0, min(5.0, 6.0 - ease))
        clean_sheet = cs_value * math.exp(-xgc * difficulty / 3.0)
    else:
        clean_sheet = 0.0
    score = (
        2.0 * max(0.0, min(_number(
            metrics.get("form_shrunk", metrics.get("form"))), 15.0))
        + (10.0 * max(0.0, min(_number(
            metrics.get("value_shrunk", metrics.get("value"))), 2.0))
           if include_value else 0.0)
        + 2.0 * ease
        + 8.0 * max(0.0, min(_number(
            metrics.get("xgi90_shrunk", metrics.get("xgi90"))), 2.0))
        + 0.15 * max(0.0, min(
            _number(metrics.get(
                "ict_per_game_shrunk", metrics.get("ict_per_game"))),
            20.0))
        + clean_sheet
        + defensive_contribution_term(metrics)
        - card_deduction
    )
    # Fixtures per gameweek in the window scales every
    # per-fixture term (see the module docstring). Metrics
    # handed in without a window keep the unscaled score.
    if fixtures_wanted:
        score *= fixtures_found / fixtures_wanted
    weeks = max(1.0, fixtures_wanted or 3.0)
    availability = max(
        0.0, min(1.0, _number(metrics.get("availability", 1.0), 1.0)))
    if metrics.get("vetoed") is True:
        # A veto is a 0% chance next round whatever the handed-in
        # availability says: the pair disagreed and a ruled-out
        # player kept a near-full score, which also understated
        # the gain from selling him. Later weeks in the window
        # still count through the horizon blend below.
        availability = 0.0
    horizon_availability = (availability + weeks - 1) / weeks
    score = discount_score(score, horizon_availability)
    if metrics.get("congested") is True:
        score = discount_score(score, 0.9)
    return score


def reason(metrics):
    """One-line explanation of why a player ranks where it does."""
    if not isinstance(metrics, dict):
        metrics = {}
    player = metrics.get("player")
    name = (plain_text(player.get("web_name"))
            if isinstance(player, dict)
            and plain_text(player.get("web_name"))
            else "unknown player")
    # Shrunk form: the score uses it, and the raw figure
    # flattered a cameo in the reason line.
    # Reason numbers are the scored numbers: form 100 and
    # ease 99 printed as fact while the score clamped both.
    def _clamped(value, high):
        return max(0.0, min(high, _number(value)))

    parts = ["form %.1f" % _clamped(
        metrics.get("form_shrunk", metrics.get("form")), 15.0)]
    if metrics.get("value"):
        # Shrunk value, like the form and xGI beside it: the
        # score uses value_shrunk, and the raw figure
        # flattered a cameo (2.00 quoted, 0.33 scored).
        parts.append(
            "£%.1fm (%.2f shrunk season pts/£m)"
            % (_clamped(metrics.get("cost"), 20.0),
               _clamped(metrics.get(
                   "value_shrunk", metrics.get("value")), 2.0)))
    if metrics.get("ease") is not None:
        parts.append("fixtures ease %.1f" % _clamped(metrics["ease"], 5.0))
    shrunk_xgi = _clamped(
        metrics.get("xgi90_shrunk", metrics.get("xgi90")), 2.0)
    if shrunk_xgi > 0.05:
        parts.append("%.2f shrunk xGI/90" % shrunk_xgi)
    if metrics.get("minutes") is not None \
            and _number(metrics.get("minutes"), 450.0) < 450:
        parts.append("only %d mins" % _number(metrics.get("minutes")))
    defcon = defensive_contribution_term(metrics)
    if defcon >= 0.4:
        parts.append(
            "defensive-contribution model %.1f pts" % defcon)
    if metrics.get("blanks"):
        # The count of blank weeks, not the window size:
        # one blank in three read as "blank in next 3".
        blanks = int(_number(metrics.get("blanks")))
        parts.append(
            "blank in %d of next %d" % (
                blanks, _number(metrics.get("fixtures_wanted"))))
    if metrics.get("congested") is True:
        parts.append("congested fixtures")
    if metrics.get("suspension_risk"):
        parts.append(
            "one yellow from a suspension (%d yellows this season)"
            % _number(metrics.get("yellow_cards")))
    elif _number(metrics.get("cards90")) >= 0.3 \
            and _number(metrics.get("minutes")) >= 270:
        parts.append(
            "card risk (%d yellows, %d reds this season)"
            % (_number(metrics.get("yellow_cards")),
               _number(metrics.get("red_cards"))))
    if metrics.get("ownership") is not None:
        parts.append("%.1f%% owned overall" % _clamped(
            metrics.get("ownership"), 100.0))
    # The status spelling is the feed's: "A"/"injured" read
    # as unknown here while availability_for scored the
    # same player fit/injured, and an unhashable status
    # crashed the reason outright.
    status = status_code(metrics.get("status"))
    chance = metrics.get("chance_of_playing")
    # Range before isfinite: math.isfinite(10**400) raises
    # OverflowError, so a huge corrupt chance crashed the
    # reason instead of reading unknown.
    chance = (int(max(0.0, min(100.0, chance)))
              if isinstance(chance, (int, float))
              and not isinstance(chance, bool)
              and -1000 <= chance <= 1000
              and math.isfinite(chance) else None)
    if status in UNAVAILABLE_STATUSES and not metrics.get("vetoed"):
        parts.append(
            "flagged %s but %s%% chance of playing — discounted, not excluded"
            % ({"i": "injured", "s": "suspended", "u": "unavailable",
                "n": "not in squad"}[status],
               chance))
    elif status == "a" and _number(
            metrics.get("availability"), 1.0) < 1.0:
        parts.append(
            "flagged available but %s%% chance of playing — discounted"
            % chance)
    elif status not in KNOWN_STATUSES:
        parts.append("status unknown — treated as doubtful")
    elif status != "a":
        parts.append(plain_text(metrics.get("news"))
                     or "not available")
    return "%s — %s" % (name, ", ".join(parts))


def scout(store, from_event, position=None, max_price=None,
          limit=20, weeks=3, min_minutes=MIN_MINUTES, team_cache=None):
    """Ranked scout list.

    Players flagged unavailable with no published chance of
    playing are excluded; a flag with a chance above zero, and
    doubtful players, stay in discounted by that chance. Players
    need at least min_minutes played to rank.
    """
    if _whole_event(from_event) is None:
        # A corrupt next-event id (99, "37") ranked the pool
        # on form alone with no fixtures in the window.
        raise ValueError("Unknown gameweek: %r" % (from_event,))
    wanted_type = None
    if position:
        # "CB"/"Centre-Back"/"ST" filter the same lines as
        # DEF/FWD; only the four codes read before.
        aliases = {
            "G": "GK", "GOALKEEPER": "GK", "KEEPER": "GK",
            "GOALIE": "GK", "D": "DEF", "DF": "DEF",
            "DEFENDER": "DEF", "CB": "DEF", "LB": "DEF",
            "RB": "DEF", "LWB": "DEF", "RWB": "DEF",
            "CENTRE BACK": "DEF", "CENTER BACK": "DEF",
            "LEFT BACK": "DEF", "RIGHT BACK": "DEF",
            "M": "MID", "MF": "MID", "MIDFIELDER": "MID",
            "CDM": "MID", "DM": "MID", "CM": "MID",
            "CAM": "MID", "AM": "MID", "LM": "MID", "RM": "MID",
            "F": "FWD", "FW": "FWD", "FORWARD": "FWD",
            "ST": "FWD", "CF": "FWD", "STRIKER": "FWD",
        }
        key = (" ".join(position.strip().upper()
                        .replace("-", " ").split())
               if isinstance(position, str) else "")
        wanted_type = POSITION_IDS.get(aliases.get(key, key))
        if wanted_type is None:
            raise ValueError("Unknown position: %s" % position)
    # A corrupt cap must not silently stop capping: NaN
    # compared False against every price, so max_price=nan
    # listed the whole pool, and a string cap crashed.
    if max_price is not None:
        parsed_price = _number(max_price, None)
        if parsed_price is None:
            raise ValueError("Unknown max price: %r" % (max_price,))
        max_price = parsed_price
    min_minutes = _number(min_minutes, None)
    if min_minutes is None:
        min_minutes = MIN_MINUTES
    min_minutes = max(0.0, min_minutes)
    if team_cache is None:
        team_cache = {}
    results = []
    seen_ids = set()
    for player in store.players():
        if not isinstance(player, dict):
            continue
        # A duplicated pool row ranked the same player twice.
        # Missing ids are missing data, not one shared player:
        # keying on None dropped every later id-less player.
        player_key = _identity_key(player.get("id"))
        if player_key is not None and player_key in seen_ids:
            continue
        if wanted_type and player.get("element_type") != wanted_type:
            continue
        if max_price is not None and (
                _number(player.get("now_cost")) / 10.0 > max_price):
            continue
        if _number(player.get("minutes")) < min_minutes:
            continue
        if is_vetoed(player):
            continue
        # Marked seen only once a copy actually ranks: a
        # first copy under the minutes bar (or vetoed, or
        # over the price cap) hid his valid second copy.
        if player_key is not None:
            seen_ids.add(player_key)
        metrics = player_metrics(store, player, from_event, weeks=weeks,
                                 team_cache=team_cache)
        metrics["score"] = scout_score(metrics)
        metrics["reason"] = reason(metrics)
        results.append(metrics)
    results.sort(key=lambda m: m["score"], reverse=True)
    # Range before float(): a huge int limit crashed
    # float() instead of reading as every ranked player.
    if isinstance(limit, int) and not isinstance(limit, bool) \
            and limit > 1000000:
        limit = 1000000
    elif isinstance(limit, bool) \
            or not isinstance(limit, (int, float)) \
            or not -1000000 <= limit <= 1000000 \
            or not float(limit).is_integer():
        limit = 0
    return results[:max(0, int(limit))]
