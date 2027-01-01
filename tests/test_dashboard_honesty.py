"""The dashboard must not present frozen data as live.

A stale export once kept showing a spent chip as available with no
warning, prices were called "live" when they refresh daily, and a
failed proxy load left the default team on screen without saying so.
These checks pin the honest wording and the stale banner.
"""

import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
HTML = (ROOT / "docs" / "index.html").read_text(encoding="utf-8") + (ROOT / "docs" / "captain.js").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")


class DashboardHonestyTest(unittest.TestCase):
    def test_stale_banner_exists_and_triggers_on_age_or_deadline(self):
        self.assertIn('id="stale-banner"', HTML)
        self.assertIn("48 * 60 * 60 * 1000", HTML)
        self.assertIn("deadline.getTime() < Date.now()", HTML)
        self.assertIn("Stale data: this dashboard was generated", HTML)
        self.assertIn("check the FPL app before acting", HTML)

    def test_future_generated_at_is_stale_not_fresh(self):
        self.assertIn("ageMs < -60 * 60 * 1000", HTML)
        self.assertIn("in the future", HTML)
        self.assertIn('fetch("data.json?v=" + Date.now())', HTML)

    def test_prices_are_not_called_live(self):
        self.assertNotIn("Live prices", HTML)
        self.assertNotIn("live prices", HTML)
        self.assertIn("daily data refresh", HTML)

    def test_failed_load_says_default_team_is_still_showing(self):
        self.assertIn("Still showing the default team", HTML)
        self.assertIn("was not loaded", HTML)

    def test_readme_does_not_claim_a_frozen_gameweek_is_live(self):
        self.assertNotIn("Live data, Gameweek 13 next", README)
        self.assertIn("stale-data banner", README)

    def test_transfer_cap_is_five_everywhere(self):
        for path in ("src/fpl/config.py", "docs/decisions.js",
                     "docs/foreign.js"):
            text = (ROOT / path).read_text(encoding="utf-8")
            self.assertIn("MAX_BANKED_TRANSFERS = 5", text, path)
            self.assertNotIn("MAX_BANKED_TRANSFERS = 4", text, path)
        self.assertNotIn("banked up to four", README)

    def test_stale_banner_sits_above_the_countdown(self):
        self.assertLess(HTML.index('id="stale-banner"'),
                        HTML.index('id="countdown"'))
        self.assertIn("days ago", HTML)

    def test_workflow_rejects_future_timestamps(self):
        workflow = (ROOT / ".github/workflows/refresh.yml").read_text(
            encoding="utf-8")
        self.assertIn("timedelta(minutes=-15) < age", workflow)
        self.assertIn("has already passed", workflow)

    def test_licence_covers_code_not_data(self):
        self.assertIn("not affiliated", README)
        self.assertIn("not affiliated", HTML)
        self.assertIn("covers", README)

    def test_export_ages_data_from_fetch_not_write_time(self):
        export = (ROOT / "src/fpl/export.py").read_text(encoding="utf-8")
        self.assertIn('"generated_at": store.get_meta("fetched_at")', export)
        self.assertIn('"exported_at"', export)
        cli = (ROOT / "src/fpl/cli.py").read_text(encoding="utf-8")
        self.assertIn("_warn_if_stale(store)", cli)
        self.assertIn("Warning: stale data", cli)

    def test_readme_xi_claims_match_the_picker(self):
        # The picker does not force an injured/blank captain,
        # benches the keeper last and reads xGI from the pool;
        # the README used to claim the opposite of each.
        self.assertNotIn("is always among the starters", README)
        self.assertIn("never forced in", README)
        self.assertIn("bench goalkeeper last", README)
        self.assertNotIn("xGI/90 comes from the scout list", README)
        self.assertIn("replacement gain", README)
        self.assertNotIn("Model total \" + view.total.toFixed(1) + \" pts", HTML)

    def test_esc_escapes_apostrophes_for_option_values(self):
        # O'Brien is a real player in the pool and names go inside
        # single-quoted option values; a raw apostrophe truncates
        # the value the page reads back.
        self.assertIn('"&#39;"', HTML)
        self.assertNotIn("Triple Captain doubles", HTML)
        self.assertIn("points ×3", HTML)

    def test_licence_file_present(self):
        licence = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT License", licence)


class FormulaLabelTest(unittest.TestCase):
    def test_dashboard_formula_matches_the_model(self):
        # The label omitted shrinkage, fixture count, cards,
        # congestion and horizon discounting — five terms the
        # score actually carries.
        for needle in ("shrunk value", "shrunk expected goal",
                       "expected card deduction",
                       "horizon-availability discounted",
                       "expected clean-sheet points"):
            self.assertIn(needle, HTML)
        cli = (ROOT / "src/fpl/cli.py").read_text(encoding="utf-8")
        self.assertIn("10x shrunk value", cli)
        self.assertIn("horizon-availability discounted", cli)
        # The scout paragraph itself, not another section that
        # happens to mention clean sheets: it carried the old
        # flat +2/-2 fixture term long after the score moved
        # to scaling by fixtures per gameweek, and omitted the
        # clean-sheet term and form shrinkage.
        scout_para = HTML[HTML.index("Score ="):HTML.index(
            "Rotation flags cover")]
        self.assertIn("2× shrunk form", scout_para)
        self.assertIn("expected clean-sheet points", scout_para)
        self.assertIn("fixtures per gameweek", scout_para)
        self.assertNotIn("+2 per fixture", scout_para)
        self.assertNotIn("+2 per fixture", cli)
        # The XI note omitted the fixture factor on xGI.
        self.assertIn(
            "2 × shrunk xGI/90 × (6 − difficulty) / 3", HTML)

    def test_captain_rows_carry_identity_and_controls_are_named(self):
        export = (ROOT / "src/fpl/export.py").read_text(encoding="utf-8")
        self.assertIn('"id": player.get("id")', export)
        self.assertIn("top.team", HTML)
        self.assertIn("aria-pressed='\" + (st.state", HTML)
        self.assertIn("for='xi-swap-select'", HTML)
        self.assertIn("aria-labelledby='mw-chips-label'", HTML)

    def test_corrupt_export_numbers_are_missing_data(self):
        import sys
        sys.path.insert(0, str(ROOT / "src"))
        from fpl.export import _count, _price
        self.assertEqual(_price(55), 5.5)
        for bad in ("x", None, True, float("inf"), -10):
            self.assertEqual(_price(bad), 0.0, bad)
            self.assertEqual(_count(bad), 0, bad)

if __name__ == "__main__":
    unittest.main()


class NumericEscapingTest(unittest.TestCase):
    def test_numeric_fields_are_escaped_too(self):
        # Scores/gains/points come from data.json (and foreign
        # teams through a public proxy); markup in one rendered
        # as live HTML while names were escaped.
        for needle in ("formatScore(top.score)", "formatScore(c.score)",
                       "esc(t.gain)", "esc(p.score)",
                       "esc(r.total_points)"):
            self.assertIn(needle, HTML)
        self.assertNotIn('"<span class=\'score\'>" + c.score', HTML)


class PlainEnglishDashboardTest(unittest.TestCase):
    def test_scores_are_explained_in_plain_terms(self):
        self.assertIn("higher is better", HTML)
        self.assertIn("not a prediction of points", HTML)
        self.assertIn("does not predict how many points", HTML)

    def test_fixture_difficulty_is_a_number_not_colour_only(self):
        self.assertIn("1 (easiest) to 5 (hardest)", HTML)
        self.assertIn('" · d" + m[3]', HTML)
        self.assertIn('esc(fx.difficulty)', HTML)
        self.assertIn("avg difficulty ", HTML)

    def test_empty_sections_say_so_instead_of_going_blank(self):
        for needle in ("No squad in this export",
                       "No captain pick available yet",
                       "No scout picks in this export",
                       "No fixture runs in this export"):
            self.assertIn(needle, HTML)

    def test_load_failure_and_no_js_say_so_everywhere(self):
        # A failed fetch used to set one line telling visitors to
        # run a shell command, leaving every section blank; with
        # JS off the page sat on "Loading…" with no explanation.
        self.assertIn("<noscript>", HTML)
        self.assertIn("needs JavaScript to load its data", HTML)
        self.assertIn("Do not make transfers or chip decisions",
                      HTML)
        self.assertIn("Unavailable — data failed to load", HTML)
        self.assertNotIn("python run.py refresh", HTML)

    def test_status_messages_are_announced_and_stats_explained(self):
        # Load/decision results changed text silently for screen
        # readers, and Ease/xGI/ICT were never spelled out.
        self.assertIn('id="load-msg" role="status"', HTML)
        self.assertIn("id='mw-msg' role='status'", HTML)
        self.assertIn("id='mw-chip-msg' role='status'", HTML)
        self.assertIn("higher means easier fixtures", HTML)
        self.assertIn("expected goal involvements per 90 minutes",
                      HTML)
        self.assertIn("influence, creativity and threat", HTML)
        self.assertIn('class="tiles" aria-hidden="true"', HTML)

    def test_footer_dates_the_data_in_readable_form(self):
        self.assertIn("function generatedLabel(value)", HTML)
        self.assertIn("treat it as stale", HTML)
        self.assertNotIn('"Generated " + esc(m.generated_at)', HTML)


class Round59DashboardTest(unittest.TestCase):
    def test_buy_list_uses_full_pool_and_preview_uses_applied(self):
        self.assertIn("viewData.players || []", HTML)
        self.assertIn(
            "nextTransferCost(viewData.team, v.decisions)", HTML)
        self.assertNotIn(
            "nextTransferCost(viewData.team, decisions)", HTML)
        # A string/null price crashed fmtPrice and the render.
        self.assertIn('typeof v === "string"', HTML)

    def test_string_numeric_fields_do_not_crash_the_render(self):
        # Form/value/xGI spelled as text in a corrupt export
        # crashed the scout render on .toFixed.
        self.assertIn("function fmtNum(v, digits)", HTML)
        self.assertIn("fmtNum(p.form, 1)", HTML)
        self.assertNotIn("p.form.toFixed", HTML)
        self.assertNotIn("p.xgi90.toFixed", HTML)


class InvalidDeadlineTest(unittest.TestCase):
    def test_unreadable_deadline_is_stale_not_nan_countdown(self):
        # new Date("garbage") is truthy: tiles counted NaN,
        # the date line read "Invalid Date" and the stale
        # comparison against NaN never fired.
        self.assertIn("var deadlineInvalid = Boolean(deadline && isNaN(deadline));", HTML)
        self.assertIn("if (deadlineInvalid) { deadline = null; }", HTML)
        self.assertIn("deadlineInvalid ||", HTML)
        self.assertIn("its deadline cannot be read", HTML)

    def test_deadline_passing_while_open_raises_the_banner(self):
        # The stale check ran once at load, so a page left
        # open across the deadline kept its advice looking
        # current; the countdown tick must raise the banner.
        self.assertIn("the deadline has ", HTML)
        self.assertIn("passed since this page loaded", HTML)
        self.assertIn(
            'if (!banner.classList.contains("show"))', HTML)
