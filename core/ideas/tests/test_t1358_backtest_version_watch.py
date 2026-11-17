"""T-1358: a deploy that changes the backtest code version makes today's entry checks blind (CONFIG_VERSION_MISMATCH,
no expectancy figure, so enforce_negative holds nothing). The share is reported on the Operations batch-health alerts
and at startup; before T-1358 nothing said so."""
from __future__ import annotations

from backtest.core import live_verdict
import json
import logging
from datetime import date, datetime, timezone

from ideas import backtest_version_watch as watch
from ideas import batch_health
from ideas.ideas import backtest_gate
from ideas.ideas.store import IdeaStore
from ideas.tests.test_batch_health import EVENTS_CONFIG, job, settings_for

NOW = datetime(2026, 10, 22, 6, 0, tzinfo=timezone.utc)   # 11:30 IST, Thursday 22 Oct 2026
SESSION = date(2026, 10, 22)
STALE = {"state": "STALE", "version": "new222", "built_for": "old111"}
CURRENT = {"state": "CURRENT", "version": "new222", "built_for": "new222"}


def mismatch_verdict() -> dict:
    """A real gate verdict for a cache built for another version (the 22 Oct case)."""
    gate = {"mode": "enforce_negative", "applies_to": ["EQUITY"], "layers": {"EQUITY": "EQUITY|day"}}
    return live_verdict.evaluate(
        {"kind": "EQUITY", "symbol": "SAIL", "side": "BUY", "family": "STAGED_BREAKOUT"},
        {"event_id": "e1", "type": "IDEA"}, {"session": SESSION.isoformat()},
        {"status": "OK", "run": {"config_version": "old111", "run_id": "r1"}, "live_config_version": "new222"},
        {"gate": gate, "library": {}})


def figured_verdict(expectancy: float) -> dict:
    return {"verdict": "HOLD", "code": "NEGATIVE_EXPECTANCY", "expectancy": expectancy,
            "reasons": [{"code": "NEGATIVE_EXPECTANCY"}]}


def store_with(tmp_path, rows: list[tuple[str, str, dict | None]]) -> IdeaStore:
    store = IdeaStore(tmp_path / "ideas.sqlite3", "LIVE")
    store.initialize()
    with store.connect() as conn:
        for n, (at, kind, gate) in enumerate(rows):
            detail = {"backtest_gate": gate} if gate is not None else {"note": "no verdict"}
            conn.execute("INSERT INTO idea_events (event_id, idea_id, mode, type, at, price, detail_json, message) "
                         "VALUES (?,?,?,?,?,?,?,?)", (f"e{n}", f"i{n}", "LIVE", kind, at, 1.0, json.dumps(detail), "m"))
    return store


def test_a_version_mismatch_verdict_has_no_figure_and_says_it_is_a_data_fault():
    verdict = mismatch_verdict()
    assert watch.is_blind(verdict) and verdict.get("expectancy") is None
    assert verdict["evidence_state"] == backtest_gate.DATA_FAULT
    assert not watch.is_blind(figured_verdict(-211.0))


def test_todays_share_counts_only_todays_ist_verdicts_and_skips_not_applicable(tmp_path):
    store = store_with(tmp_path, [
        ("2026-10-22T10:05:00+05:30", "IDEA", mismatch_verdict()),
        ("2026-10-22T10:06:00+05:30", "IDEA", {**mismatch_verdict(), "older_version": {"expectancy": -211.0}}),
        ("2026-10-21T19:00:00+00:00", "ACTIVATED", mismatch_verdict()),     # 00:30 IST on the 22nd: today
        ("2026-10-22T11:00:00+05:30", "IDEA", figured_verdict(-211.0)),
        ("2026-10-22T11:10:00+05:30", "IDEA", {"verdict": "N/A", "code": "N/A"}),
        ("2026-10-22T11:20:00+05:30", "TARGET_HIT", None),                 # no verdict: not an entry check
        ("2026-10-21T14:00:00+05:30", "IDEA", mismatch_verdict()),          # yesterday
    ])
    counts = watch.todays_share(watch.todays_verdicts(store.connect, SESSION))
    assert counts == {"checked": 4, "blind": 3, "with_figure": 1, "blind_share": 0.75}


def test_stale_version_is_blind_and_says_how_many_had_no_figure():
    counts = {"checked": 222, "blind": 119, "with_figure": 103, "blind_share": 0.536}
    out = watch.assess(session=SESSION, version=STALE, counts=counts, mode="advisory", observed_at=NOW)
    assert out["state"] == watch.BLIND
    assert "119 of 222" in out["message"] and "54%" in out["message"] and "no backtest figure" in out["message"]
    assert "old111" in out["message"] and "new222" in out["message"]
    alert = watch.alert(out)
    assert alert["kind"] == "BACKTEST_VERSION_MISMATCH" and alert["severity"] == "WARNING"


def test_current_version_after_a_blind_morning_still_reports_the_share_then_ok_when_clean():
    earlier = watch.assess(session=SESSION, version=CURRENT, mode="advisory", observed_at=NOW,
                           counts={"checked": 10, "blind": 4, "with_figure": 6, "blind_share": 0.4})
    assert earlier["state"] == watch.BLIND_EARLIER and watch.alert(earlier) is not None
    clean = watch.assess(session=SESSION, version=CURRENT, mode="enforce_negative", observed_at=NOW,
                         counts={"checked": 10, "blind": 0, "with_figure": 10, "blind_share": 0.0})
    assert clean["state"] == watch.OK and watch.alert(clean) is None
    unknown = watch.assess(session=SESSION, version=None, counts=None, mode=None, observed_at=NOW, error="OSError")
    assert unknown["state"] == watch.UNKNOWN and watch.alert(unknown) is None


def test_current_reads_the_store_and_never_raises(tmp_path, monkeypatch):
    store = store_with(tmp_path, [("2026-10-22T10:05:00+05:30", "IDEA", mismatch_verdict())])
    monkeypatch.setattr(watch, "version_status", lambda: STALE)
    monkeypatch.setattr(watch, "gate_mode", lambda: "enforce_negative")
    out = watch.current(store.connect, NOW)
    assert out["state"] == watch.BLIND and out["blind"] == 1 and out["checked"] == 1

    def broken():
        raise OSError("gate cache unreadable")
    monkeypatch.setattr(watch, "version_status", broken)
    assert watch.current(store.connect, NOW)["state"] == watch.UNKNOWN


def test_startup_logs_a_warning_when_blind(tmp_path, monkeypatch, caplog):
    store = store_with(tmp_path, [("2026-10-22T10:05:00+05:30", "IDEA", mismatch_verdict())])
    monkeypatch.setattr(watch, "version_status", lambda: STALE)
    monkeypatch.setattr(watch, "gate_mode", lambda: "enforce_negative")
    with caplog.at_level(logging.WARNING, logger=watch.__name__):
        watch.log_at_startup(store.connect)
    # T-4065: the warning is the plain sentence (no event code on the owner's line)
    warned = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warned) == 1 and warned[0].startswith("Backtest results were built for another code version")


def test_t4065_a_running_rebuild_is_said_as_expected_not_warned(tmp_path, monkeypatch, caplog):
    """Old code: 'backtest_version_mismatch' WARN (state BLIND) while the rebuild for the new code ran. Now one INFO
    sentence saying the rebuild runs, as expected after a deploy."""
    store = store_with(tmp_path, [("2026-10-22T10:05:00+05:30", "IDEA", mismatch_verdict())])
    monkeypatch.setattr(watch, "version_status", lambda: {**STALE, "rebuild": {
        "state": "RUNNING", "fo": {"done": 12, "total": 200}, "version": STALE.get("version")}})
    monkeypatch.setattr(watch, "gate_mode", lambda: "enforce_negative")
    with caplog.at_level(logging.INFO, logger=watch.__name__):
        watch.log_at_startup(store.connect)
    lines = [(r.levelno, r.getMessage()) for r in caplog.records]
    assert not [m for level, m in lines if level >= logging.WARNING]
    said = [m for level, m in lines if level == logging.INFO]
    assert len(said) == 1 and "being rebuilt for this code version" in said[0] and "12 of 200 symbols" in said[0]


def test_batch_health_carries_the_alert_only_when_blind(tmp_path):
    s = settings_for(tmp_path, [job("scoreboard", "mod.s")])

    def snap(version_watch):
        return batch_health.build_snapshot(settings=s, state={}, events_config=EVENTS_CONFIG, source_status=[],
                                           ban_loaded=lambda d: True, is_trading_day=lambda d: d.weekday() < 5,
                                           today=SESSION, observed_at=NOW, backtest_version=version_watch)
    blind = watch.assess(session=SESSION, version=STALE, mode="enforce_negative", observed_at=NOW,
                         counts={"checked": 2, "blind": 1, "with_figure": 1, "blind_share": 0.5})
    body = snap(blind)
    assert "BACKTEST_VERSION_MISMATCH" in {a["kind"] for a in body["alerts"]}
    assert body["backtest_version"]["blind"] == 1
    assert "BACKTEST_VERSION_MISMATCH" not in {a["kind"] for a in snap(None)["alerts"]}
