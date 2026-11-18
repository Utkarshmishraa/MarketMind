"""T-3805 (owner 17 Nov 2026 07:55 on the rebuild's jobs log: "it says unknown alot"): every universe cell read
[UNPROVEN], many rows read "DEV n=0 (no development span: holdout only)" and the run ended on a block of raw reason codes.
The owner log is now a few plain lines: the run, each family's grade as the Research page gives it (the page's own
grader, read after the cache is written), a holdout-only layer said once, and what could not be tested, one line per
reason in words with its count. The per-row tables and raw codes go to the run's detail file. Fixed inputs, fixed clock;
the counts are the 17 Nov rebuild's."""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from backtest.core import engine, run_report
from backtest.research_rules import MIN_N
from ideas import backtest_view_parts as parts
from shared.session import IST

FINISHED = datetime(2026, 11, 17, 7, 54, tzinfo=IST)
BY_REASON = {"CONTRACT_NOT_CAPTURED": 311, "FO_MEMBER_NO_BARS": 94771, "LOT_NOT_KNOWN": 60890,
             "NOT_LISTED_AT_SESSION": 371292, "NO_POINT_IN_TIME_CATALOGUE": 518470, "NO_POINT_IN_TIME_FO_LIST": 526,
             "NO_POINT_IN_TIME_UNIVERSE": 1096560, "NO_REPLAY_BARS": 229, "NO_VOLUME_HISTORY": 15647,
             "PREVIOUS_SESSION_MISSING": 2022}
GAPS = {"symbol_sessions": 2160718, "symbols": 1320, "by_reason": BY_REASON,
        "reasons": {c: engine.NOT_EVALUATED_REASONS[c] for c in BY_REASON}}
# 18 Nov 2026 review: the 18 Nov rebuild's stats.json not_evaluated rows, per kind and reason (one row each here)
LAYER_ROWS = {"EQUITY": {"NO_POINT_IN_TIME_UNIVERSE": 1096350, "PREVIOUS_SESSION_MISSING": 1552, "NO_REPLAY_BARS": 229},
              "MODELLED": {"NOT_LISTED_AT_SESSION": 391001, "FO_MEMBER_NO_BARS": 92090, "NO_VOLUME_HISTORY": 15500,
                           "NO_POINT_IN_TIME_FO_LIST": 556, "PREVIOUS_SESSION_MISSING": 476, "LOT_NOT_KNOWN": 42},
              "REAL_OPTION": {"CONTRACT_NOT_CAPTURED": 313, "NO_POINT_IN_TIME_CATALOGUE": 205, "NO_VOLUME_HISTORY": 165,
                              "NOT_LISTED_AT_SESSION": 7}}
GAPS_18_NOV = engine.not_evaluated_summary(
    [{"layer": layer, "symbol": f"S{i}", "reason_code": code, "reason": "", "sessions": n, "from": "2018-01-01",
      "to": "2026-11-17", "status": "NOT_EVALUATED"}
     for layer, reasons in LAYER_ROWS.items() for i, (code, n) in enumerate(reasons.items())])
FO_SPAN = ("2016-06-01", "2026-11-13")
NONE = {"from": None, "to": None, "sessions": 0}
STATS = {"horizon_sessions": 2, "split": {"holdout": {"from": "2024-08-27", "to": "2026-11-13", "sessions": 546}},
         "layers": {"EQUITY|15minute": {"trades": 812, "development": NONE, "embargo": NONE,
                                        "holdout": {"from": "2025-10-01", "to": "2026-11-13", "sessions": 272}},
                    "MODELLED|5minute": {"trades": 40000, "development": {"from": "2018-01-01", "to": "2024-08-22",
                                                                          "sessions": 1636},
                                         "holdout": {"from": "2024-08-27", "to": "2026-11-13", "sessions": 543}}},
         "universe": {"BREAKOUT|BUY": {"EQUITY|15minute": {"development": {"n": 0}, "holdout": {"n": 0}}}}}
# any internal code: an upper- or lower-case word joined by underscores (the web's screen guard, ui-core/plain-words.js)
CODE = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b|\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")


def row(family, side, n, mean, ci, **extra):
    return {"family": family, "side": side, "trades": n, "expectancy_rs": mean, "expectancy_ci": ci,
            "certification": "NOT_CERTIFIED", **extra}


def summary() -> dict:
    """A page summary: a losing family, a positive unproven one, one with too few trades, a certified one and a
    recent-only row (the page's peers for the false-discovery check)."""
    return {"state": "OK", "families": [
        row("INTRADAY_44EMA_PULLBACK", "CE", 900, -150.0, [-260.0, -40.0]),
        row("STAGED_BREAKOUT", "CE", 400, 35.0, [-60.0, 130.0]),
        row("TRIAL_NIFTY_ORB60", "CE", 12, 300.0, None),
        row("STAGED_BREAKDOWN", "PE", 600, 420.0, [300.0, 540.0], certification="CERTIFIED",
            certified_layer="REAL_OPTION|minute")],
        "recent_only_families": [{"family": "BREAKOUT", "side": "BUY", "basis": "RECENT_ONLY", "trades": 80,
                                  "expectancy_rs": -20.0, "certification": "NOT_CERTIFIED"}]}


NO_LIBRARY = {"state": "UNAVAILABLE", "reason": "the research rules could not be read"}


def owner_log(grades: dict) -> list[str]:
    return run_report.owner_lines(finished_at=FINISHED, seconds=3 * 3600 + 12 * 60, trades=48210, stats=STATS,
                                  gaps=GAPS, grades=grades, detail_path=Path("/data/backtest/run-detail.txt"),
                                  data_as_of="2026-11-16")


def test_the_log_gives_the_research_page_grade_word_for_every_family():
    s, research = summary(), NO_LIBRARY
    page = {(r["family"], r["side"]): r["grade"]["grade"]
            for r in parts.families_tab(s, None, None, None, research)["rows"]}
    got = run_report.page_grades(lambda: s, lambda: research)
    assert got["state"] == "OK" and {(r["family"], r["side"]): r["grade"] for r in got["rows"]} == page
    why = {r["family"]: r["why"] for r in got["rows"]}
    assert why == {"INTRADAY_44EMA_PULLBACK": run_report.LOSES, "STAGED_BREAKOUT": run_report.NOT_PROVEN,
                   "TRIAL_NIFTY_ORB60": run_report.FEW, "STAGED_BREAKDOWN": run_report.EDGE,
                   "BREAKOUT": run_report.LOSES}
    text = "\n".join(run_report.grade_lines(got))
    assert "Has an edge: Staged breakdown · PE (proven)" in text
    assert "No edge, loses money: 44 EMA pullback (intraday) · CE −₹150" in text
    assert "Breakout · BUY (recent sessions only)" in text
    assert "No edge yet (makes money, not proven): Staged breakout · CE" in text
    assert f"Too few trades to say (needs {MIN_N}): NIFTY 60-min opening range (trial) · CE has 12" in text


def test_owner_log_is_short_plain_words_with_each_reason_once():
    lines = owner_log(run_report.page_grades(summary, lambda: NO_LIBRARY))
    text = "\n".join(lines)
    assert len(lines) <= 22                                                    # one screen
    assert not CODE.findall(text), CODE.findall(text)                         # no internal code
    assert "UNPROVEN" not in text and "DEV" not in text and "n=0" not in text
    assert lines[0] == "Backtest run finished 17 Nov 07:54 IST, took 3 h 12 min: 48,210 trades replayed, data up to 2026-11-16."
    assert "Could not be tested, data missing: 1,773,779 stock-days:" in lines   # 2,160,718 less the two rule reasons
    for code, n in BY_REASON.items():
        said = run_report.NOT_A_GAP_WORDS.get(code) or run_report.reason_words(code, run_report.fo_history_span())
        assert f"  {said}: {n:,}" in lines, code
    assert "  lot size not known for that day: 60,890" in lines
    assert "Counted apart, the rule does not apply (not a data gap): 386,939 stock-days:" in lines
    # the holdout-only layer: one line with its count, never a row per family
    holdout = [x for x in lines if "holdout" in x]
    assert holdout == ["Trades only after the holdout start, nothing earlier to test on: 1 layer (stocks, 15-min bars, 812 trades)."]


def test_every_replay_reason_has_owner_words():
    assert set(engine.NOT_EVALUATED_REASONS) == set(run_report.REASON_WORDS)
    lines = run_report.not_tested_lines({"symbol_sessions": 5, "symbols": 1, "by_reason": {"NEW_CODE_X": 5}})
    assert lines[1] == f"  {run_report.OTHER_REASON}: 5" and not CODE.findall("\n".join(lines))
    assert not CODE.findall(run_report.not_tested_line(GAPS))   # the job result's line


STATS_18_NOV = {"layers": {
    "EQUITY|15minute": {"development": NONE, "embargo": NONE, "holdout": {"from": "2025-10-01", "to": "2026-11-17"}},
    "MODELLED|5minute": {"development": {"from": "2018-01-01", "to": "2024-08-23"},
                         "embargo": {"from": "2024-08-26", "to": "2024-08-27"},
                         "holdout": {"from": "2024-08-28", "to": "2026-11-17"}},
    "MODELLED|minute": {"development": {"from": "2018-01-01", "to": "2024-08-23"}, "embargo": NONE,
                        "holdout": {"from": "2024-08-28", "to": "2026-11-17"}},
    "REAL_OPTION|minute": {"development": NONE, "embargo": NONE, "holdout": {"from": "2026-10-05", "to": "2026-11-17"}}}}


def test_the_untested_days_are_said_per_kind_with_its_period_and_rule_reasons_apart():
    """18 Nov review: one combined total mixed stocks and options and counted 'not in F&O that day' (no option exists)
    and 'no index volume' (the 44 EMA rule does not apply) as data gaps. Now per kind, its tested period, rules apart."""
    lines = run_report.not_tested_lines(GAPS_18_NOV, STATS_18_NOV, FO_SPAN)
    assert lines == [
        "Could not be tested, data missing: 1,191,813 stock-days:",
        "  Stocks (tested 1 Oct 2025 to 17 Nov 2026): 1,098,131 stock-days",
        "    no list of tradable stocks was saved for that day: 1,096,350",
        "    the previous day's prices are missing: 1,552",
        "    the stock's prices for that day were never kept: 229",
        "  Options on modelled prices (tested 1 Jan 2018 to 17 Nov 2026): 93,164 stock-days",
        "    in F&O that day, but its prices were never kept: 92,090",
        "    no F&O list covers that day (the dated NSE F&O list covers 1 Jun 2016 to 13 Nov 2026; a day it has no file "
        "for, or a stock it marks unsure that day, is not tested): 556",
        "    the previous day's prices are missing: 476",
        "    lot size not known for that day: 42",
        "  Options on recorded prices (tested 5 Oct 2026 to 17 Nov 2026): 518 stock-days",
        "    the option the rule picked was never recorded: 313",
        "    no list of option contracts was saved for that day: 205",
        "Counted apart, the rule does not apply (not a data gap): 406,673 stock-days:",
        "  not in F&O on that day (outside the F&O list, no option to test): 391,008",
        "  the 44 EMA rule needs volume, and index prices carry none: 15,665"]
    assert not CODE.findall("\n".join(lines))
    # the gap total and the counted-apart total add up to the run's total
    assert 1191813 + 406673 == GAPS_18_NOV["symbol_sessions"]


def test_the_f_and_o_list_span_is_read_from_the_dated_history_file(tmp_path):
    import json
    coverage = json.loads(run_report.FO_HISTORY_FILE.read_text(encoding="utf-8"))["history"]["coverage"]
    assert run_report.fo_history_span() == (min(c["first"] for c in coverage.values()),
                                            max(c["last"] for c in coverage.values()))
    moved = tmp_path / "fo.json"
    moved.write_text(json.dumps({"history": {"coverage": {"A": {"first": "2017-02-01", "last": "2026-12-04"}}}}))
    said = run_report.reason_words("NO_POINT_IN_TIME_FO_LIST", run_report.fo_history_span(moved))
    assert "covers 1 Feb 2017 to 4 Dec 2026" in said
    assert run_report.fo_history_span(tmp_path / "missing.json") is None
    assert run_report.reason_words("NO_POINT_IN_TIME_FO_LIST", None) == run_report.REASON_WORDS["NO_POINT_IN_TIME_FO_LIST"]
    # the replay's own explanation names no stale start date (it said "monthly NSE F&O lists 1 Oct 2025")
    assert "1 Oct 2025" not in engine.NOT_EVALUATED_REASONS["NO_POINT_IN_TIME_FO_LIST"]


def test_grades_not_read_are_said_in_words():
    lines = owner_log({"state": "UNAVAILABLE", "reason": "the results read EMPTY"})
    assert "Grades: not read (the results read EMPTY); the Research page shows them." in lines
    broken = run_report.page_grades(lambda: (_ for _ in ()).throw(OSError("x")), lambda: NO_LIBRARY)
    assert broken["state"] == "UNAVAILABLE" and "could not be read (OSError)" in broken["reason"]


def test_finish_writes_the_raw_detail_and_prints_only_the_owner_log(tmp_path):
    out = run_report.RunOutput(tmp_path, {"data": {"stats_file": "backtest/stats.json"}}, 100.0,
                               clock=lambda: 100.0 + 125, now=lambda: FINISHED)
    out.detail(run_report.report(STATS))
    printed: list[str] = []
    lines = out.finish(STATS, GAPS, 48210, gate=True, data_as_of="2026-11-16",
                       grades=lambda: run_report.page_grades(summary, lambda: NO_LIBRARY), out=printed.append)
    assert printed == lines and lines[0].startswith("Backtest run finished 17 Nov 07:54 IST, took 2 min")
    detail = (tmp_path / "backtest" / run_report.DETAIL_FILE).read_text(encoding="utf-8")
    assert "NO_POINT_IN_TIME_UNIVERSE 1096560" in detail and "DEV" in detail and "INTRADAY_44EMA_PULLBACK" in detail
    assert lines[-1] == f"Full detail: {tmp_path / 'backtest' / run_report.DETAIL_FILE}"
    assert not CODE.findall("\n".join(lines[:-1]))   # the test's own tmp folder name may carry underscores


def test_a_run_without_the_gate_says_the_grades_were_not_read(tmp_path):
    out = run_report.RunOutput(tmp_path, {}, 0.0, clock=lambda: 30.0, now=lambda: FINISHED)
    lines = out.finish(STATS, GAPS, 0, gate=False, out=lambda _: None)
    assert any(x.startswith("Grades: not read (this run did not write the results") for x in lines)
    assert "took 30 s: 0 trades replayed." in lines[0]


WEB_MAP = Path(__file__).resolve().parents[2] / "web" / "lib" / "ui-core" / "plain-words.js"


def test_family_names_are_the_research_page_names():
    text = WEB_MAP.read_text(encoding="utf-8")
    for key, words in run_report.FAMILY_WORDS.items():
        assert re.search(rf"\b{key}: '{re.escape(words)}'", text), key     # the web map's own entry
    assert run_report.family_name("STAGED_BREAKOUT") == "Staged breakout"
    assert run_report.family_name("INTRADAY_44EMA_PULLBACK") == "44 EMA pullback (intraday)"
    # familyName's steps (core/web/lib/plain-words.ts), its own doc example included
    assert run_report.family_name("trial_banknifty_st30_ce") == "BANKNIFTY Supertrend 30 min, call (trial)"
    assert run_report.family_name("TRIAL_NIFTY_ORB60") == "NIFTY 60-min opening range (trial)"
    assert run_report.family_name("TRIAL_NIFTY_GAPDOWN_GO") == "NIFTY Gap-down follow-through (trial)"
    assert run_report.family_name("BREAKOUT") == "Breakout"
    assert run_report.family_name("my_dema_10_20_15") == "My DEMA 10 / 20 / 15"
