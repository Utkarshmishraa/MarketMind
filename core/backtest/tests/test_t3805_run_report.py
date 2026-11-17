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
    assert "Could not be tested: 2,160,718 stock-days across 1,320 symbols, because:" in lines
    for code, n in BY_REASON.items():
        assert f"  {run_report.REASON_WORDS[code]}: {n:,}" in lines, code
    assert "  not in F&O on that day: 371,292" in lines and "  lot size not known for that day: 60,890" in lines
    # the holdout-only layer: one line with its count, never a row per family
    holdout = [x for x in lines if "holdout" in x]
    assert holdout == ["Trades only after the holdout start, nothing earlier to test on: 1 layer (stocks, 15-min bars, 812 trades)."]


def test_every_replay_reason_has_owner_words():
    assert set(engine.NOT_EVALUATED_REASONS) == set(run_report.REASON_WORDS)
    lines = run_report.not_tested_lines({"symbol_sessions": 5, "symbols": 1, "by_reason": {"NEW_CODE_X": 5}})
    assert lines[1] == f"  {run_report.OTHER_REASON}: 5" and not CODE.findall("\n".join(lines))
    assert not CODE.findall(run_report.not_tested_line(GAPS))   # the job result's line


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
    # familyName's steps (core/web/lib/plain-words.js), its own doc example included
    assert run_report.family_name("trial_banknifty_st30_ce") == "BANKNIFTY Supertrend 30 min, call (trial)"
    assert run_report.family_name("TRIAL_NIFTY_ORB60") == "NIFTY 60-min opening range (trial)"
    assert run_report.family_name("TRIAL_NIFTY_GAPDOWN_GO") == "NIFTY Gap-down follow-through (trial)"
    assert run_report.family_name("BREAKOUT") == "Breakout"
    assert run_report.family_name("my_dema_10_20_15") == "My DEMA 10 / 20 / 15"
