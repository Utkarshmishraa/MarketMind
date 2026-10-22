"""T-1342 study helpers: summary (Wilson, net) and the idea-by-idea pairing. Synthetic rows, offline."""
from __future__ import annotations

from replay_lab.tools import staged_activation_study as study


def trade(i, outcome, net, at="2026-10-16T10:00:00+05:30", entered=True):
    return {"id": i, "session": "2026-10-16", "symbol": "X", "family": "STAGED_BREAKDOWN", "entered": entered,
            "outcome": outcome, "entry_at": at if entered else None, "net": net}


def test_staged_breakdown_study_summary_counts_labelled_trades_only():
    rows = [trade("a", "T1_BEFORE_STOP", 100.0), trade("b", "STOP_FIRST", -300.0), trade("c", "NEITHER", 20.0),
            trade("d", "NOT_TRIGGERED", None, entered=False), trade("e", "NO_DATA", None)]
    s = study.summarise(rows)
    assert (s["activated"], s["labelled"], s["t1"], s["net_rupees"], s["net_per_trade"]) == (4, 3, 1, -180.0, -60.0)
    assert s["t1_rate"] == round(1 / 3, 4) and s["t1_wilson95"][0] < 1 / 3 < s["t1_wilson95"][1]
    assert s["small_sample"] is True


def test_staged_breakdown_study_pairing_finds_dropped_deferred_and_added():
    current = [trade("a", "STOP_FIRST", -300.0), trade("b", "T1_BEFORE_STOP", 200.0), trade("c", "NEITHER", 5.0)]
    candidate = [trade("b", "STOP_FIRST", -250.0, at="2026-10-16T11:00:00+05:30"), trade("c", "NEITHER", 5.0),
                 trade("z", "T1_BEFORE_STOP", 90.0)]
    p = study.paired(current, candidate)
    assert [r["id"] for r in p["dropped"]] == ["a"] and p["dropped_net"] == -300.0 and p["dropped_t1"] == 0
    assert [d["current"]["id"] for d in p["deferred"]] == ["b"]
    assert [r["id"] for r in p["added"]] == ["z"]


def test_staged_breakdown_study_current_is_every_filter_off():
    assert study.VARIANTS["CURRENT"] == {}
    from orchestrator.ideas.staged import ACTIVATION_FILTER_KEYS
    for filters in study.VARIANTS.values():
        assert set(filters) <= set(ACTIVATION_FILTER_KEYS)
