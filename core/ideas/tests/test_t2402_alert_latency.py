"""T-2402 / T-1429 (owner 2 Nov 2026: "alerts reach half an hour or an hour later - we are losing daily").

Nothing measured bar close -> Desk per alert across restarts, and a late heads-up looked fresh. Every inbox row now carries
its latency, the session summary is read from the rows themselves, and a late early notice says how late.
Fixed clock, SIMULATED rows; no Kite, no network, no orders."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from ideas import inbox as inbox_module
from ideas.ideas.lifecycle import Idea
from ideas.ideas.pacing import PassTuning
from ideas.ideas.series import IST
from ideas.ideas.store import IdeaStore

UTC = timezone.utc


# ── bar close -> Desk on every row, per group, across restarts ────────────────────────────────────────────────────────
DAY = date(2026, 11, 2)


def at2(hm: str, s: int = 0) -> datetime:
    return datetime.combine(DAY, time.fromisoformat(hm), IST) + timedelta(seconds=s)


def _row(store, event_id, kind, bar: datetime, got: datetime, category="OPTION_IDEA", idea_id=None, monkeypatch=None):
    monkeypatch.setattr(inbox_module, "_now", lambda: got.astimezone(UTC).isoformat())
    return store.inbox.accept(event_id=event_id, source="IDEAS", category=category, title=kind, message=kind,
                              payload={"event_type": kind, "idea_id": idea_id}, symbol="SIM", event_at=bar.isoformat(),
                              status="ALERT_ONLY")


def test_every_row_carries_its_latency_and_the_session_summary_survives_a_restart(tmp_path, monkeypatch):
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    with store.connect() as conn:
        conn.execute("INSERT INTO ideas (idea_id, mode, kind, symbol, side, family, status, payload_json)"
                     " VALUES ('i1','LIVE','OPTION','SIM','BUY','STAGED_BREAKOUT','ACTIVE','{}')")
    row = _row(store, "e1", "ACTIVATED", at2("10:00"), at2("10:00", 7), idea_id="i1", monkeypatch=monkeypatch)
    assert inbox_module.latency_seconds(row["received_at"], row["event_at"]) == 7.0   # the field /api/ideas/inbox adds
    _row(store, "e2", "WATCHLIST", at2("09:45"), at2("12:31", 20), category="WATCHLIST", idea_id="i1",
         monkeypatch=monkeypatch)                                       # HAVELLS-like: 166 min
    _row(store, "e3", "STOP_HIT", at2("11:00"), at2("11:00", 6), idea_id="i1", monkeypatch=monkeypatch)
    _row(store, "e4", "TRACKING_ENDED", at2("15:15"), at2("18:33"), idea_id="i1", monkeypatch=monkeypatch)
    _row(store, "e0", "ACTIVATED", at2("10:00") - timedelta(days=3), at2("10:00", 9) - timedelta(days=3),
         idea_id="i1", monkeypatch=monkeypatch)                          # an earlier session: not today's
    from types import SimpleNamespace

    from ideas.ideas.service import IdeasService
    fake = SimpleNamespace(store=store, sessions=None, tuning=PassTuning(), clock=lambda: at2("12:40"))
    view = IdeasService.alert_latency_view(fake, at2("12:40"))
    assert view["state"] == "OK" and view["session"] == "2026-11-02" and view["in_session"] is True
    assert view["all"]["events"] == 3                                   # the sweep row is left out
    assert view["groups"]["staged notice"]["max_seconds"] == 9980.0
    assert view["groups"]["staged entry"]["p50_seconds"] == 7.0 and view["groups"]["exit"]["events"] == 1
    assert view["worst"][0]["event_type"] == "WATCHLIST" and view["all"]["within_target_pct"] == 66.7
    night = IdeasService.alert_latency_view(fake, at2("21:00"))         # off-market: the same session, labelled
    assert night["session"] == "2026-11-02" and night["in_session"] is False and night["all"]["events"] == 3


def test_a_late_early_notice_says_how_late(tmp_path, monkeypatch):
    from ideas import aiad_validation
    monkeypatch.setattr(aiad_validation, "submit_idea", lambda *a, **k: None)
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()

    def watch(idea_id: str, hm: str) -> Idea:
        contract = {"tradingsymbol": f"{idea_id}26NOV100CE", "instrument_token": 7, "expiry": "2026-11-24",
                    "exchange": "NFO", "label": "SIM 100 CE", "display_name": "SIM 100 CE", "option_type": "CE",
                    "lot_size": 100, "strike": 100.0, "underlying": "SIM", "strike_display": "100",
                    "expiry_display": "24 Nov 2026"}
        idea = Idea(idea_id=idea_id, kind="OPTION", symbol=idea_id, side="BUY", family="STAGED_BREAKOUT",
                    horizon="OPTION", entry=0.0, entry_at=at2(hm), stop=0.0, targets=[], reasons=["SIMULATED"],
                    opened_session=DAY, contract=contract, status="WATCH_ONLY")
        idea.emit("WATCHLIST", at2(hm), None, level=100.0, spot=100.6, reasons=["above previous-day high (SIMULATED)"])
        return idea
    late, fresh = watch("LATE", "09:45"), watch("FRESH", "12:30")
    store.save_ideas([late, fresh], verdicts=None, detected_at=at2("12:31"), live_session=DAY)
    rows = {r["payload"]["idea_id"]: r for r in store.inbox.items(limit=50)}
    assert "LATE 166 min" in rows["LATE"]["title"]                     # old: shown like a fresh heads-up
    assert rows["LATE"]["payload"]["late_notice"]["minutes"] == 166.0
    assert "LATE" not in rows["FRESH"]["title"] and "late_notice" not in rows["FRESH"]["payload"]


def test_the_inbox_read_returns_each_rows_latency(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from ideas.api import create_app
    from ideas.tests.test_runtime import make_settings
    settings = make_settings(tmp_path / "orchestrator.sqlite3", insight=False)
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    _row(store, "e1", "STOP_HIT", at2("11:00"), at2("11:00", 6), monkeypatch=monkeypatch)
    with TestClient(create_app(settings)) as client:
        items = client.get("/api/ideas/inbox").json()["items"]
    assert [(i["event_id"], i["latency_s"]) for i in items] == [("e1", 6.0)]   # old: no latency on the row
