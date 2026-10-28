"""T-2121 (P0, funnel review 28 Oct 2026, docs/reviews/2026-10-28-idea-blocking-funnel.md): about 300 of the 680
backtest HOLD verdicts of 15-28 Oct were data faults, not evidence (227 CONFIG_VERSION_MISMATCH, 70 NO_CACHE, 70
VIX_UNAVAILABLE).

Root causes (live verdicts 15-28 Oct, read through the front door):
- VIX_UNAVAILABLE (all on 15 Oct, the gate's first day): India VIX was read ONLY from the backtest's own Kite cache,
  which held no VIX yet, and a read error was swallowed into an empty list. The idea store keeps the same Kite daily
  closes (INDIA_VIX, with NIFTY), so the gate now falls back to them and names the source; a VIX that no source holds
  says which sources were tried.
- NO_CACHE (15 Oct) / NO_COMPLETE_RUN (16 Oct): the gate ran before its first nightly build; CONFIG_VERSION_MISMATCH
  (22, 23, 26 Oct): fingerprinted code released after the night build or inside the session (a version change is a
  full replay, refused 08:15-15:45). Both remain possible, so every verdict now says whether it rests on a figure, on
  no evidence, or on a data fault (``evidence_state`` / ``data_faults``).

Synthetic bars and cells only (SIMULATED test data); nothing reaches Kite or any network, nothing places orders.
"""
from orchestrator.ideas import backtest_gate
from orchestrator.ideas.series import Bar
from orchestrator.tests.test_backtest_gate import (bundle, daily, enforce_policy, gate_root, good_cell,  # noqa: F401
                                                   idea, live_store, published_families, regime, verdict)


def _vix_closes():
    return [Bar(b.ts, 12.0, 12.5, 11.5, 30.0 - n * 0.06, 0) for n, b in enumerate(daily(100, 0))]


def test_vix_missing_from_the_backtest_cache_is_read_from_the_idea_store(tmp_path, gate_root, monkeypatch,
                                                                          enforce_policy):
    """Old code: VIX_UNAVAILABLE (only the backtest cache was read). New: the idea store's INDIA_VIX bars, named."""
    monkeypatch.setattr(backtest_gate, "_vix_bars", lambda *_: [])
    store = live_store(tmp_path / "live.sqlite3")
    store.upsert_daily_bars("INDIA_VIX", _vix_closes())
    v = store.save_ideas([idea()])[0]["payload"]["backtest_gate"]
    assert "VIX_UNAVAILABLE" not in {r["code"] for r in v["reasons"]}, v["reasons"]
    assert v["regime"]["market_vol"] in ("NORMAL_VOL", "HIGH_VOL")
    assert v["regime"]["vix_source"] == backtest_gate.VIX_SOURCE_STORE
    assert v["verdict"] == "ELIGIBLE" and v["evidence_state"] == backtest_gate.FIGURE


def test_an_unreadable_vix_cache_is_stated_never_swallowed(tmp_path, gate_root, monkeypatch, enforce_policy):
    def boom(*_a):
        raise OSError("SIMULATED unreadable cache")
    monkeypatch.setattr(backtest_gate, "_vix_bars", boom)
    store = live_store(tmp_path / "live.sqlite3")
    v = store.save_ideas([idea()])[0]["payload"]["backtest_gate"]
    detail = next(r["detail"] for r in v["reasons"] if r["code"] == "VIX_UNAVAILABLE")
    assert "backtest Kite cache: unreadable (OSError)" in detail and "idea store" in detail and "no bars" in detail
    assert v["evidence_state"] == backtest_gate.DATA_FAULT and "VIX_UNAVAILABLE" in v["data_faults"]


def test_the_backtest_cache_stays_the_first_vix_source(tmp_path, gate_root, enforce_policy):
    store = live_store(tmp_path / "live.sqlite3")
    store.upsert_daily_bars("INDIA_VIX", _vix_closes())
    v = store.save_ideas([idea()])[0]["payload"]["backtest_gate"]
    assert v["regime"]["vix_source"] == backtest_gate.VIX_SOURCE_CACHE


def test_every_verdict_says_whether_it_rests_on_a_figure_no_evidence_or_a_data_fault():
    assert verdict()["evidence_state"] == backtest_gate.FIGURE and verdict()["data_faults"] == []
    for bun, reg, code in ((bundle(status="NO_CACHE", run=None), regime(), "NO_CACHE"),
                           (bundle(run=None), regime(), "NO_COMPLETE_RUN"),
                           (bundle(run={"run_id": "r1", "config_version": "OLD"}), regime(), "CONFIG_VERSION_MISMATCH"),
                           (bundle(own=None), regime(market_vol="UNAVAILABLE", codes=["VIX_UNAVAILABLE"]),
                            "VIX_UNAVAILABLE")):
        v = verdict(reg=reg, bun=bun)
        assert v["evidence_state"] == backtest_gate.DATA_FAULT and code in v["data_faults"], (code, v["reasons"])
        assert v.get("expectancy") is None
    no_cell = verdict(bun=bundle(own=None))
    assert no_cell["evidence_state"] == backtest_gate.NO_EVIDENCE and no_cell["data_faults"] == []
    negative = verdict(bun=bundle(own=good_cell(expectancy=-10.0)))
    assert negative["evidence_state"] == backtest_gate.FIGURE
    error = backtest_gate.error_verdict({"kind": "OPTION"}, {"event_id": "e"}, RuntimeError("x"))
    assert error["evidence_state"] == backtest_gate.DATA_FAULT and error["data_faults"] == ["EVALUATION_ERROR"]
