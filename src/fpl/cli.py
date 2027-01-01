"""Command-line interface for FPL Scout.

Usage (from the repository root):
    python run.py refresh
    python run.py team
    python run.py scout [--position POS] [--max-price N] [--limit N] [--weeks N]
    python run.py transfers
    python run.py captain
    python run.py fixtures [--weeks N]
    python run.py export
"""

import argparse
import sys
from pathlib import Path

from . import api as api_mod
from .captain import captain_picks, pool_captain_picks
from .config import load_config, resolve_team_info
from .export import export as export_dashboard
from .fixtures import best_runs, format_run, team_runs, worst_runs
from .scout import scout as scout_players
from .store import Store
from .team import build_team_view
from .transfers import transfer_plan, validate_squad

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / "data" / "fpl.db"
CONFIG_PATH = ROOT / "config" / "team.yaml"


def _store():
    return Store(DB_PATH)


def _warn_if_stale(store):
    """Say so when the cache is old. The dashboard has a stale
    banner; the CLI printed captain and transfer picks from a
    frozen cache with no warning at all."""
    from datetime import datetime, timedelta, timezone

    fetched = store.get_meta("fetched_at")
    now = datetime.now(timezone.utc)
    if fetched is not None and not isinstance(fetched, str):
        print("Warning: cache fetch timestamp %r is unreadable — "
              "run `python run.py refresh`." % (fetched,))
        return
    if not fetched:
        print("Warning: cache has no fetch timestamp — run "
              "`python run.py refresh` before acting on this.")
        return
    try:
        at = datetime.fromisoformat(fetched.replace("Z", "+00:00"))
    except ValueError:
        print("Warning: cache fetch timestamp %r is unreadable — "
              "run `python run.py refresh`." % fetched)
        return
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    nxt = store.next_event()
    deadline_passed = False
    if nxt and isinstance(nxt.get("deadline_time"), str) \
            and nxt.get("deadline_time"):
        try:
            deadline = datetime.fromisoformat(
                nxt["deadline_time"].replace("Z", "+00:00"))
            if deadline.tzinfo is None:
                deadline = deadline.replace(tzinfo=timezone.utc)
            deadline_passed = deadline < now
        except ValueError:
            pass
    if at - now > timedelta(hours=1):
        print("Warning: cache timestamp %s is in the future — "
              "its age cannot be trusted." % fetched)
    elif now - at >= timedelta(hours=48) or deadline_passed:
        print("Warning: stale data — cache fetched %s%s. Run "
              "`python run.py refresh` before acting on this."
              % (fetched,
                 " and its deadline has passed" if deadline_passed
                 else ""))


def _print_table(headers, rows):
    """Plain fixed-width table (no dependencies)."""
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(str(cell)))
    fmt = "  ".join("{:<%d}" % w for w in widths)
    print(fmt.format(*headers))
    print(fmt.format(*["-" * w for w in widths]))
    for row in rows:
        print(fmt.format(*[str(c) for c in row]))


def cmd_refresh(args):
    """Fetch the bootstrap and fixtures into the local cache.

    The cache is only replaced when the fetched data looks complete.
    A truncated or empty response fails loudly instead of wiping the
    last good data — the dashboard keeps serving the previous export
    until a good refresh lands.
    """
    print("Fetching bootstrap-static ...")
    bootstrap = api_mod.bootstrap_static()
    print("Fetching fixtures ...")
    fixtures = api_mod.fixtures()
    # Types first: a 200-character string "elements" passed the
    # length check and a string "fixtures" was truthy, so a
    # garbled response replaced the last good cache.
    if not isinstance(bootstrap, dict):
        bootstrap = {}
    if not isinstance(fixtures, list):
        fixtures = []
    for key in ("elements", "teams", "events"):
        if not isinstance(bootstrap.get(key), list):
            bootstrap[key] = []

    def _unique_ids(rows):
        # Count distinct usable ids, not rows: 200 copies of one
        # element, one garbage team and one fixture used to pass
        # as a complete refresh and replace the cache. A real
        # Premier League season is 20 clubs, 38 gameweeks and
        # 380 fixtures.
        ids = set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            row_id = row.get("id")
            if isinstance(row_id, bool) \
                    or not isinstance(row_id, (int, float)) \
                    or row_id != row_id or row_id in (float("inf"),) \
                    or row_id != int(row_id) or row_id <= 0:
                continue
            ids.add(int(row_id))
        return len(ids)

    counts = (
        _unique_ids(bootstrap.get("elements", [])),
        _unique_ids(bootstrap.get("teams", [])),
        _unique_ids(bootstrap.get("events", [])),
        _unique_ids(fixtures),
    )
    if counts[0] < 100 or counts[1] < 20 or counts[2] < 38 \
            or counts[3] < 380:
        raise SystemExit(
            "Bootstrap or fixtures look incomplete "
            "(%d players, %d teams, %d gameweeks, %d fixtures) — "
            "keeping the last good cache." % counts
        )
    store = _store()
    n_teams, n_events, n_players = store.upsert_bootstrap(bootstrap)
    n_fixtures = store.upsert_fixtures(fixtures)
    current = store.current_event()
    nxt = store.next_event()
    print(
        "Cached %d players, %d teams, %d gameweeks, %d fixtures."
        % (n_players, n_teams, n_events, n_fixtures)
    )
    if current:
        print("Current: %s" % current["name"])
    if nxt:
        print(
            "Next: %s — deadline %s"
            % (nxt["name"], nxt["deadline_time"])
        )
    store.close()
    return 0


def cmd_team(args):
    """Show the squad with current prices, form, status and next fixtures."""
    store = _store()
    _warn_if_stale(store)
    config = load_config(CONFIG_PATH)
    info = resolve_team_info(store, config, api_mod)
    squad, source, notes = info["squad"], info["source"], info["notes"]
    nxt = store.next_event()
    from_event = nxt["id"] if nxt else 1
    view = build_team_view(store, squad, info["bank"], from_event)
    if nxt:
        print(
            "Your team — %s (deadline %s)"
            % (nxt["name"], nxt["deadline_time"])
        )
    print("Source: %s squad" % source)
    for note in notes:
        print("Note: %s" % note)
    print()
    headers = ["Player", "Team", "Pos", "Price", "Pts", "Form", "Next", "Status"]
    rows = []
    for row in view["rows"]:
        fixture = row["next_fixture"]
        if fixture:
            next_text = "%s (%s) d%d" % (
                fixture["opponent"],
                "H" if fixture["home"] else "A",
                fixture["difficulty"],
            )
        else:
            next_text = "-"
        rows.append(
            [
                row["web_name"],
                row["team_short"] or "-",
                row["position"] or "-",
                ("£%.1fm" % row["cost"]) if row["cost"] is not None else "-",
                row["total_points"] if row["total_points"] is not None else "-",
                ("%.1f" % row["form"]) if row["form"] is not None else "-",
                next_text,
                row["status"],
            ]
        )
    _print_table(headers, rows)
    print()
    print(
        "Squad value £%.1fm  |  Bank £%.1fm  |  Total £%.1fm  |  %d players"
        % (
            view["squad_value"],
            view["bank"],
            view["total_value"],
            view["count"],
        )
    )
    print(
        "Free transfers: %d  |  Chips: %s"
        % (
            info["free_transfers"],
            ", ".join(
                "%s: %s" % (name.replace("_", " "), state)
                for name, state in info["chips"].items()
            ),
        )
    )
    if view["missing"]:
        print("Warning: %d player(s) have no live data." % view["missing"])
    store.close()
    return 0


def cmd_scout(args):
    """Rank the best players to watch by form, value, fixtures and output."""
    store = _store()
    _warn_if_stale(store)
    if isinstance(args.weeks, bool) \
            or not isinstance(args.weeks, int) or args.weeks <= 0 \
            or isinstance(args.limit, bool) \
            or not isinstance(args.limit, int) or args.limit <= 0:
        print("Scout --weeks and --limit must be positive whole "
              "numbers (got weeks=%r, limit=%r)."
              % (args.weeks, args.limit))
        store.close()
        return 1
    nxt = store.next_event()
    from_event = nxt["id"] if nxt else 1
    results = scout_players(
        store,
        from_event,
        position=args.position,
        max_price=args.max_price,
        limit=args.limit,
        weeks=args.weeks,
    )
    if nxt:
        print(
            "Scout — best players for %s onwards (next %d gameweeks)"
            % (nxt["name"], args.weeks)
        )
    print(
        "Score = (2x shrunk form + 10x shrunk value + 2x fixture "
        "ease + 8x shrunk xGI/90 + 0.15x shrunk ICT/90 + expected "
        "clean-sheet points per fixture - expected card deduction "
        "per fixture) x fixtures per gameweek in the window, "
        "horizon-availability discounted, x0.9 if congested. "
        "Flagged with no published chance excluded; "
        "flagged with a chance discounted, not excluded."
    )
    print()
    headers = ["#", "Player", "Team", "Pos", "Price", "Form", "Val", "Ease", "xGI/90", "ICT/90", "Flags"]
    rows = []
    for i, metrics in enumerate(results, start=1):
        player = metrics["player"]
        team = store.team_by_id(player["team"])
        flags = []
        if metrics["status"] != "a":
            flags.append(metrics["status"])
        if metrics["congested"]:
            flags.append("congested")
        if metrics.get("blanks"):
            flags.append("blank")
        rows.append(
            [
                i,
                player["web_name"],
                team["short_name"] if team else "-",
                {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}.get(
                    player["element_type"], "-"
                ),
                "£%.1fm" % metrics["cost"],
                "%.1f" % metrics["form"],
                "%.2f" % metrics["value"],
                ("%.1f" % metrics["ease"]) if metrics["ease"] is not None else "-",
                "%.2f" % metrics["xgi90"],
                "%.1f" % metrics["ict_per_game"],
                ",".join(flags) if flags else "-",
            ]
        )
    _print_table(headers, rows)
    print()
    for metrics in results[:5]:
        print("  " + metrics["reason"])
    print()
    print(
        "Note: rotation flags cover league fixture congestion only — "
        "European and cup fixtures are not published by the FPL API."
    )
    store.close()
    return 0


def cmd_transfers(args):
    """Transfer suggestions: who to consider selling, and rule-checked
    replacements."""
    store = _store()
    _warn_if_stale(store)
    config = load_config(CONFIG_PATH)
    info = resolve_team_info(store, config, api_mod)
    squad, source, notes = info["squad"], info["source"], info["notes"]
    nxt = store.next_event()
    from_event = nxt["id"] if nxt else 1
    bank = info["bank"]
    free = info["free_transfers"]
    problems = validate_squad(squad)
    if nxt:
        print("Transfers — ahead of %s (deadline %s)" % (nxt["name"], nxt["deadline_time"]))
    print("Free transfers: %d  |  Bank: £%.1fm" % (free, bank))
    if free == 0:
        print("Any transfer costs 4 points (no free transfer left).")
    for note in notes:
        print("Note: %s" % note)
    for problem in problems:
        print("Squad problem: %s" % problem)
    print()
    plan = transfer_plan(store, squad, bank, from_event, weeks=3)
    for item in plan:
        sell = item["sell"]
        player = sell["player"]
        team = store.team_by_id(player["team"])
        print(
            "SELL? %s (%s, £%.1fm) — %s"
            % (
                player["web_name"],
                team["short_name"] if team else "-",
                player["now_cost"] / 10.0,
                sell["sell_reason"]
                + (" · best replacement gain %+.1f scout-score units"
                   % sell["gain"] if sell.get("gain") is not None
                   else " · no legal replacement found"),
            )
        )
        if not item["options"]:
            print("  No affordable, rule-legal replacement found.")
        for option in item["options"]:
            candidate = option["player"]
            team = store.team_by_id(candidate["team"])
            print(
                "  -> %s (%s, £%.1fm) — %s"
                % (
                    candidate["web_name"],
                    team["short_name"] if team else "-",
                    candidate["now_cost"] / 10.0,
                    option["reason"],
                )
            )
        print()
    print(
        "Replacement prices are the API prices at the last refresh; the "
        "outgoing player is priced at his FPL selling price where the "
        "squad data carries one, else his current price."
    )
    store.close()
    return 0


def cmd_captain(args):
    """Captain picks for the next gameweek, from the squad and the pool."""
    store = _store()
    _warn_if_stale(store)
    config = load_config(CONFIG_PATH)
    info = resolve_team_info(store, config, api_mod)
    squad = info["squad"]
    nxt = store.next_event()
    from_event = nxt["id"] if nxt else 1
    if nxt:
        print("Captain — %s (deadline %s)" % (nxt["name"], nxt["deadline_time"]))
    print()
    print("From your squad:")
    for pick in captain_picks(store, squad, from_event):
        print("  %.1f  %s" % (pick["captain_score"], pick["captain_reason"]))
    print()
    print("From the wider pool:")
    for pick in pool_captain_picks(store, from_event):
        print("  %.1f  %s" % (pick["captain_score"], pick["captain_reason"]))
    store.close()
    return 0


def cmd_fixtures(args):
    """Fixture difficulty for the next few gameweeks, best and worst runs."""
    store = _store()
    _warn_if_stale(store)
    nxt = store.next_event()
    from_event = nxt["id"] if nxt else 1
    weeks = args.weeks
    if isinstance(weeks, bool) or not isinstance(weeks, int) \
            or weeks <= 0:
        print("Fixtures window must be a positive whole number "
              "of gameweeks (got %r)." % (weeks,))
        store.close()
        return 1
    runs = team_runs(store, from_event, weeks=weeks)
    if nxt:
        # The window stops at GW38: from GW37 a five-week ask
        # headed itself "to Gameweek 41", a gameweek that does
        # not exist, while the runs underneath capped at 38.
        print(
            "Fixtures — %s to Gameweek %d"
            % (nxt["name"], min(38, from_event + weeks - 1))
        )
    print()
    print("Easiest runs:")
    for run in best_runs(runs):
        print(
            "  %-4s avg %.2f  %s"
            % (
                run["team"]["short_name"],
                run["avg_difficulty"],
                format_run(run),
            )
        )
    print()
    print("Hardest runs:")
    for run in worst_runs(runs):
        print(
            "  %-4s avg %.2f  %s"
            % (
                run["team"]["short_name"],
                run["avg_difficulty"],
                format_run(run),
            )
        )
    print()
    blanks = [r for r in runs if r["blanks"]]
    doubles = [r for r in runs if r["doubles"]]
    if blanks:
        print(
            "Blanks: %s"
            % ", ".join(
                "%s (GW%d)" % (r["team"]["short_name"], gw)
                for r in blanks for gw in r["blanks"]
            )
        )
    else:
        print("Blanks: none in this window.")
    if doubles:
        print(
            "Doubles: %s"
            % ", ".join(
                "%s (GW%d)" % (r["team"]["short_name"], gw)
                for r in doubles for gw in r["doubles"]
            )
        )
    else:
        print("Doubles: none in this window.")
    print()
    print("Fixture data covers Premier League games only.")
    store.close()
    return 0


def cmd_export(args):
    """Build the dashboard data file (docs/data.json)."""
    store = _store()
    _warn_if_stale(store)
    config = load_config(CONFIG_PATH)
    data = export_dashboard(store, config, api_mod, ROOT / "docs" / "data.json")
    print("Wrote docs/data.json")
    print(
        "Gameweek %s next, deadline %s; %d scout picks, %d team players."
        % (
            data["meta"]["next_gameweek"],
            data["meta"]["next_deadline"],
            len(data["scout"]),
            len(data["team"]["rows"]),
        )
    )
    store.close()
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog="fpl", description="FPL Scout — form, fixtures, value, transfers, captain."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_refresh = sub.add_parser("refresh", help="Fetch latest FPL data into the cache.")
    p_refresh.set_defaults(func=cmd_refresh)

    p_team = sub.add_parser("team", help="Show your squad with current prices and fixtures.")
    p_team.set_defaults(func=cmd_team)

    p_scout = sub.add_parser("scout", help="Rank the best players to watch.")
    p_scout.add_argument("--position", choices=["GK", "DEF", "MID", "FWD"], default=None)
    p_scout.add_argument("--max-price", type=float, default=None, help="Max price in £m.")
    p_scout.add_argument("--limit", type=int, default=20)
    p_scout.add_argument("--weeks", type=int, default=3, help="Fixture window in gameweeks.")
    p_scout.set_defaults(func=cmd_scout)

    p_transfers = sub.add_parser("transfers", help="Transfer suggestions for your squad.")
    p_transfers.set_defaults(func=cmd_transfers)

    p_captain = sub.add_parser("captain", help="Captain picks for the next gameweek.")
    p_captain.set_defaults(func=cmd_captain)

    p_fixtures = sub.add_parser("fixtures", help="Fixture difficulty for the next gameweeks.")
    p_fixtures.add_argument("--weeks", type=int, default=5, help="Fixture window in gameweeks.")
    p_fixtures.set_defaults(func=cmd_fixtures)

    p_export = sub.add_parser("export", help="Write the dashboard data file (docs/data.json).")
    p_export.set_defaults(func=cmd_export)

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
