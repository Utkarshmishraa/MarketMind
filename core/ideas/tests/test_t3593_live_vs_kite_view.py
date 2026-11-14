"""T-3593: the Backtest page's research read carries the nightly live-vs-Kite bar check per live stock family, as the
nightly job wrote it, or UNAVAILABLE with its reason (never an empty block). Fixed data; no clock, no network."""
from __future__ import annotations

from ideas import backtest_view as bv

SUMMARY = {"state": "CURRENT", "run": {"run_id": "r1"}}
RESEARCH = {"state": "OK", "rules": []}
BLOCK = {"state": "OK", "label": "RESEARCH: ...", "sessions": ["2026-11-12"],
         "families": {"S01_ORB": {"title": "Opening-range breakout", "fired_live": 3, "fires_on_kite": 2, "both": 2, "agreement": 0.667}}}


def test_the_research_tab_carries_the_live_vs_kite_block(tmp_path):
    view = bv.BacktestView(tmp_path / "trading.sqlite3", None, summary=lambda: SUMMARY, research=lambda: RESEARCH,
                           live_vs_kite=lambda: BLOCK)
    body = view._tab("research-rules", SUMMARY)
    assert body["live_vs_kite"] == BLOCK                                   # old code: no such block


def test_without_a_night_run_the_block_says_why(tmp_path, monkeypatch):
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(tmp_path))
    view = bv.BacktestView(tmp_path / "trading.sqlite3", None, summary=lambda: SUMMARY, research=lambda: RESEARCH)
    got = view._tab("research-rules", SUMMARY)["live_vs_kite"]
    assert got["state"] == "UNAVAILABLE" and "bar_parity" in got["reason"]
