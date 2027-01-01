"""Export the dashboard data file (docs/data.json).

Everything on the dashboard comes from this one file: the team view,
the scout list, captain picks, transfer suggestions and fixture runs.
All values come from the local cache (which comes from the official
FPL API) or the team config — nothing is invented here.
"""

import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .captain import captain_picks, pool_captain_picks
from .config import load_config, plain_float, resolve_team_info
from .fixtures import best_runs, format_run, team_runs, worst_runs
from .scout import player_metrics, reason, scout as scout_players, scout_score
from .team import build_team_view, next_fixture_info
from .transfers import selling_price, transfer_plan


def _price(now_cost):
    """£m from the API's tenths, or 0 for corrupt data. A string
    or infinite price crashed the export (or published as
    invalid JSON) over one bad row."""
    value = plain_float(now_cost)
    # Whole tenths only: 55.5 rounded to a £5.6m price no
    # player had.
    return round(value / 10.0, 1) if value is not None \
        and value >= 0 and value.is_integer() else 0.0


def _count(value):
    number = plain_float(value)
    return (int(number) if number is not None and number > 0
            and number.is_integer() else 0)


def build_dashboard_data(store, config, api=None):
    """Assemble the full dashboard payload from the cache."""
    info = resolve_team_info(store, config, api)
    squad, source, notes = info["squad"], info["source"], info["notes"]
    current = store.current_event()
    nxt = store.next_event()
    from_event = nxt["id"] if nxt else 1

    team_view = build_team_view(store, squad, info["bank"], from_event)
    # One fixture cache for the whole export: scout, the full
    # player pool, captain picks and transfers all ask the same
    # per-club questions.
    team_cache = {}

    scout_rows = []
    for metrics in scout_players(store, from_event, limit=20, weeks=3, team_cache=team_cache):
        player = metrics["player"]
        team = store.team_by_id(player["team"])
        scout_rows.append(
            {
                "id": player.get("id"),
                "name": player["web_name"],
                "team": team["short_name"] if team else "-",
                "position": {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}.get(
                    player["element_type"]
                    if isinstance(player.get("element_type"), int)
                    and not isinstance(player.get("element_type"), bool)
                    else None, "-"
                ),
                "price": metrics["cost"],
                "points": _count(player.get("total_points")),
                "form": metrics["form"],
                "form_shrunk": round(metrics["form_shrunk"], 2),
                "value": round(metrics["value"], 2),
                "ease": metrics["ease"],
                "xgi90": round(metrics["xgi90"], 2),
                "xgi90_shrunk": round(metrics["xgi90_shrunk"], 2),
                "chance_of_playing": metrics["chance_of_playing"],
                "ict_per_game": round(metrics["ict_per_game"], 1),
                # Overall ownership from the API — not rival or
                # league ownership, which FPL does not publish.
                "ownership": metrics["ownership"],
                "yellow_cards": metrics["yellow_cards"],
                "red_cards": metrics["red_cards"],
                "suspension_risk": metrics["suspension_risk"],
                # FPL's own expected-points figure, labelled as
                # theirs in the UI; not part of the scout score.
                "ep_next": metrics["ep_next"],
                "xgc90_shrunk": (round(metrics["xgc90_shrunk"], 2)
                                 if metrics["xgc90_shrunk"] is not None
                                 else None),
                "defcon90_shrunk": (
                    round(metrics["defcon90_shrunk"], 2)
                    if metrics["defcon90_shrunk"] is not None
                    else None),
                "starts": metrics["starts"],
                "score": round(metrics["score"], 1),
                "transfer_score": round(
                    scout_score(metrics, include_value=False), 1),
                "status": metrics["status"],
                "congested": metrics["congested"],
                "blank": bool(metrics.get("blanks")),
                "reason": metrics["reason"],
            }
        )

    # The full player list, with the same form/value/fixture numbers
    # the scout uses. The dashboard ships it so a visitor can load
    # their own team in the browser: their squad is built from these
    # rows, and only the three small entry calls go over the network.
    player_rows = []
    seen_player_ids = set()
    for player in store.players():
        if not isinstance(player, dict):
            continue
        # A duplicated pool row published the same player twice
        # in the load-my-team pool.
        if player.get("id") is not None:
            if player.get("id") in seen_player_ids:
                continue
            seen_player_ids.add(player.get("id"))
        team = store.team_by_id(player["team"])
        metrics = player_metrics(store, player, from_event, weeks=3,
                                 team_cache=team_cache)
        player_rows.append(
            {
                "id": player["id"],
                "name": player["web_name"],
                "team": team["short_name"] if team else "-",
                "position": {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}.get(
                    player["element_type"]
                    if isinstance(player.get("element_type"), int)
                    and not isinstance(player.get("element_type"), bool)
                    else None, "-"
                ),
                "price": metrics["cost"],
                "points": _count(player.get("total_points")),
                "form": metrics["form"],
                "form_shrunk": round(metrics["form_shrunk"], 2),
                "value": round(metrics["value"], 2),
                "ease": metrics["ease"],
                "xgi90": round(metrics["xgi90"], 2),
                "xgi90_shrunk": round(metrics["xgi90_shrunk"], 2),
                "chance_of_playing": metrics["chance_of_playing"],
                "ict_per_game": round(metrics["ict_per_game"], 1),
                "ownership": metrics["ownership"],
                "yellow_cards": metrics["yellow_cards"],
                "red_cards": metrics["red_cards"],
                "suspension_risk": metrics["suspension_risk"],
                "ep_next": metrics["ep_next"],
                "xgc90_shrunk": (round(metrics["xgc90_shrunk"], 2)
                                 if metrics["xgc90_shrunk"] is not None
                                 else None),
                "defcon90_shrunk": (
                    round(metrics["defcon90_shrunk"], 2)
                    if metrics["defcon90_shrunk"] is not None
                    else None),
                "starts": metrics["starts"],
                "score": round(scout_score(metrics), 1),
                "transfer_score": round(
                    scout_score(metrics, include_value=False), 1),
                "status": metrics["status"],
                "news": metrics["news"],
                "congested": metrics["congested"],
                "blank": bool(metrics.get("blanks")),
                "minutes": _count(player.get("minutes")),
                "reason": reason(metrics),
                "next_fixture": next_fixture_info(store, player, from_event),
            }
        )

    def _captain_row(pick):
        player = pick["player"]
        team = store.team_by_id(player.get("team"))
        return {
            # Id and club travel with the name: two players share
            # web names, and a name-only captain row matched the
            # wrong squad row downstream.
            "id": player.get("id"),
            "name": player["web_name"],
            "team": team["short_name"] if team else "-",
            "score": round(pick["captain_score"], 1),
            "reason": pick["captain_reason"],
        }

    runs = team_runs(store, from_event, weeks=5)

    def _run_row(run):
        return {
            "team": run["team"]["short_name"],
            "avg_difficulty": run["avg_difficulty"],
            "fixtures": format_run(run),
            "blanks": run["blanks"],
            "doubles": run["doubles"],
        }

    transfer_rows = []
    for item in transfer_plan(store, squad, info["bank"], from_event,
                        team_cache=team_cache):
        sell = item["sell"]["player"]
        sell_team = store.team_by_id(sell["team"])
        options = []
        for option in item["options"]:
            candidate = option["player"]
            candidate_team = store.team_by_id(candidate["team"])
            options.append(
                {
                    "id": candidate.get("id"),
                    "name": candidate["web_name"],
                    "team": candidate_team["short_name"] if candidate_team else "-",
                    "price": _price(candidate.get("now_cost")),
                    "reason": option["reason"],
                }
            )
        transfer_rows.append(
            {
                "sell_id": sell.get("id"),
                "sell_name": sell["web_name"],
                "sell_team": sell_team["short_name"] if sell_team else "-",
                # What the sale raises, not the current price.
                "sell_price": (
                    selling_price(squad, sell)
                    if selling_price(squad, sell) is not None
                    else _price(sell.get("now_cost"))),
                "sell_reason": item["sell"]["sell_reason"],
                # Replacement gain in scout-score units (not
                # points); negative means every legal
                # replacement scores worse than keeping him.
                "gain": (round(item["sell"]["gain"], 1)
                         if item["sell"].get("gain") is not None
                         else None),
                "options": options,
            }
        )

    return {
        "meta": {
            # When the data was fetched, not when this file was
            # written: stamping export time made a month-old
            # cache look fresh to the dashboard banner and to
            # the workflow freshness guard. exported_at carries
            # the write time separately, as in the UCL export.
            "generated_at": store.get_meta("fetched_at"),
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "current_gameweek": current["id"] if current else None,
            "next_gameweek": nxt["id"] if nxt else None,
            "next_deadline": nxt["deadline_time"] if nxt else None,
            "team_source": source,
            "notes": notes,
        },
        "team": {
            "rows": team_view["rows"],
            "squad_value": team_view["squad_value"],
            "bank": team_view["bank"],
            "total_value": team_view["total_value"],
            "free_transfers": info["free_transfers"],
            "chips": info["chips"],
        },
        "scout": scout_rows,
        "players": player_rows,
        "captain": {
            "squad": [_captain_row(p) for p in captain_picks(store, squad, from_event, team_cache=team_cache)],
            "pool": [_captain_row(p) for p in pool_captain_picks(store, from_event, team_cache=team_cache)],
        },
        "transfers": transfer_rows,
        "fixtures": {
            "best": [_run_row(r) for r in best_runs(runs)],
            "worst": [_run_row(r) for r in worst_runs(runs)],
            "blanks": [
                {"team": r["team"]["short_name"], "gameweeks": r["blanks"]}
                for r in runs if r["blanks"]
            ],
            "doubles": [
                {"team": r["team"]["short_name"], "gameweeks": r["doubles"]}
                for r in runs if r["doubles"]
            ],
        },
    }


def export(store, config, api, path):
    """Build the dashboard data and write it to path. Returns the data.

    Refuses to write a broken export: an empty scout list, no team
    rows or no next gameweek means the cache or the API response was
    bad, and the previous data.json stays in place.
    """
    data = build_dashboard_data(store, config, api)
    if not data.get("scout"):
        raise ValueError("Refusing to export: scout list is empty.")
    if not data.get("team", {}).get("rows"):
        raise ValueError("Refusing to export: team has no rows.")
    if not any(row.get("status") != "no live data"
               for row in data["team"]["rows"]):
        # Fifteen rows of Nones passed the old guard: a squad
        # that matched nobody in the cache published a blank
        # team with no captain picks and no transfers.
        raise ValueError(
            "Refusing to export: no squad player matched the "
            "cached player data.")
    if not data.get("players"):
        # The full pool drives load-my-team, the XI xGI lookup
        # and foreign transfers; an empty pool used to publish
        # a dashboard that silently scored everyone xGI 0.
        raise ValueError("Refusing to export: player pool is empty.")
    if data.get("meta", {}).get("next_gameweek") is None:
        raise ValueError("Refusing to export: no next gameweek.")
    # Never republish a stale cache as a fresh export: the
    # previous data.json stays, honestly labelled stale by the
    # dashboard, until a refresh actually lands.
    generated_at = data.get("meta", {}).get("generated_at")
    try:
        fetched = datetime.fromisoformat(
            str(generated_at).replace("Z", "+00:00"))
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        fetched = None
    now = datetime.now(timezone.utc)
    if fetched is None:
        raise ValueError(
            "Refusing to export: no usable fetched_at timestamp.")
    if fetched - now > timedelta(hours=1):
        raise ValueError(
            "Refusing to export: fetched_at %s is in the future."
            % generated_at)
    if now - fetched > timedelta(hours=48):
        raise ValueError(
            "Refusing to export: data fetched at %s is more "
            "than 48h old — refresh first." % generated_at)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Write beside the target and rename, so a crash mid-write
    # never leaves a truncated data.json live. allow_nan=False:
    # NaN/Infinity are not JSON and would break the dashboard's
    # parser outright rather than degrade one number.
    fd, tmp_name = tempfile.mkstemp(
        dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, allow_nan=False)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return data
