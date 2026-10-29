"""T-2079 (live 27-29 Oct): the Desk said "Backtest results from 28 Oct · not current" while every data layer held the last
session (28 Oct) and only 7 stock series were 1-3 bars short of 75, and gave no reason; the Backtest page said "older
rules" (the rules changed since the last run) with no word on the rebuild.

Old code: any short series made the verdict PARTIAL + stale; the verdict carried nothing about the rules version or the
rebuild. Now: a few short series in the newest session = current with a note (PARTIAL_CURRENT_MAX_SHORT_SERIES,
UNCALIBRATED), the verdict names them, and ``rules`` says whether the rules changed and when a running rebuild is done.
SIMULATED records, fixed clock; read-only.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from orchestrator import backtest_freshness as bf

NOW = datetime(2026, 10, 28, 22, 5, tzinfo=timezone.utc)   # 03:35 IST Thu 29 Oct
RUN = {"run_id": "r1", "status": "COMPLETE", "started_at": "2026-10-28T11:33:51+00:00",
       "finished_at": "2026-10-28T11:33:52+00:00", "as_of": None}
SHORT = ["COROMANDEL", "CUB", "DATAPATTNS", "KARURVYSYA", "NAVINFLUOR", "RESPONIND", "SYRMA"]


def _record(short: list[str], behind_layer: bool = False) -> dict:
    series = [{"symbol": s, "session": "2026-10-28", "bars": 72, "expected": 75} for s in short]
    layers = {"index_day": {"label": "index daily bars", "as_of_session": "2026-10-28"},
              "stock_5minute": {"label": "stock 5-minute bars", "as_of_session": "2026-10-28",
                                "partial": {"count": len(series), "series": series}}}
    if behind_layer:
        layers["options"] = {"label": "option prices", "as_of_session": "2026-10-27"}
    return {"written_at": "2026-10-28T11:34:00+00:00", "newest_session": "2026-10-28", "as_of_session": "2026-10-28",
            "layers": layers}


def _assess(record):
    return bf.assess(now=NOW, expected=date(2026, 10, 27), latest_complete=RUN, latest_any=None, state={},
                     coverage=record)


def test_a_few_short_series_in_the_last_session_are_current_with_a_note():
    v = _assess(_record(SHORT))
    # before T-2079: state PARTIAL, stale True ("not current" on the Desk)
    assert v["state"] == "PARTIAL" and v["stale"] is False
    assert v["partial_series"] == {"symbols": sorted(SHORT), "count": 7, "layers": ["stock 5-minute bars"], "minor": True}
    assert v["message"].startswith("Backtest results are current (through Wed 28 Oct 2026); 7 series are a few bars short")


def test_more_short_series_than_the_threshold_or_a_layer_behind_stay_not_current():
    many = [f"S{i}" for i in range(bf.PARTIAL_CURRENT_MAX_SHORT_SERIES + 1)]
    assert _assess(_record(many))["stale"] is True
    v = _assess(_record(SHORT, behind_layer=True))
    assert v["state"] == "PARTIAL" and v["stale"] is True and v["partial_series"]["minor"] is False


def test_the_rebuild_finish_time_is_estimated_at_the_pace_so_far():
    progress = {"state": "RUNNING", "started_at": "2026-10-29T00:00:00+00:00", "updated_at": "2026-10-29T00:10:00+00:00",
                "fo": {"done": 40, "total": 100}, "equity": {"done": 10, "total": 100}}
    # 50 of 200 done in 10 min: 150 left at 12 s each = 30 min more
    assert bf.rebuild_eta(progress) == "2026-10-29T00:40:00+00:00"
    assert bf.rebuild_eta({**progress, "fo": {"done": 0, "total": 100}, "equity": None}) is None
    assert bf.rebuild_eta(None) is None


def test_rules_status_says_changed_with_the_rebuild(monkeypatch):
    progress = {"state": "RUNNING", "started_at": "2026-10-29T00:00:00+00:00", "updated_at": "2026-10-29T00:10:00+00:00",
                "fo": {"done": 50, "total": 100}, "equity": None}
    monkeypatch.setattr(bf, "version_status", lambda: {"state": "STALE", "built_for": "old", "finished_at": RUN["finished_at"],
                                                        "changed": ["config/ideas.yaml"], "rebuild": progress})
    r = bf.rules_status(NOW)
    assert r["state"] == "CHANGED" and r["changed"] == ["config/ideas.yaml"]
    assert r["rebuild"] == {"started_at": progress["started_at"], "done": 50, "total": 100, "eta": "2026-10-29T00:20:00+00:00"}
    monkeypatch.setattr(bf, "version_status", lambda: {"state": "STALE", "built_for": "old", "rebuild": None})
    assert bf.rules_status(NOW)["rebuild"] is None
    monkeypatch.setattr(bf, "version_status", lambda: {"state": "CURRENT"})
    assert bf.rules_status(NOW) == {"state": "CURRENT"}

    def boom():
        raise OSError("cache gone")
    monkeypatch.setattr(bf, "version_status", boom)
    assert bf.rules_status(NOW)["state"] == "UNKNOWN"
