"""T-977: GET /api/orchestrator/quote-tape/book answers the recorded best bid / ask of one contract at a moment and the
session's day volume, from the quote tape only (SIMULATED tape lines shaped like IEX OCT 107 PE on 16 Oct 2026)."""
from __future__ import annotations

from datetime import date, datetime, time

from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator import quote_tape_router
from quote_tape import DESK_TAPE_FILE, IST, QuoteTape

DAY = date(2026, 10, 16)
SYM = "IEX26OCT107PE"


def at(hms: str) -> datetime:
    return datetime.combine(DAY, time.fromisoformat(hms), IST)


def body(hms, bid, ask, volume):
    return {"tradingsymbol": SYM, "source": "KITE_LIVE", "timestamp": at(hms).isoformat(),
            "leg": {"bidprice": bid, "askPrice": ask, "lastPrice": 2.05, "totalTradedVolume": volume, "openInterest": 200100}}


def client(tmp_path, monkeypatch):
    tape = QuoteTape(tmp_path, DESK_TAPE_FILE)
    for hms, bid, ask, vol in (("12:05:26", 1.99, 2.05, 21750), ("12:06:30", 1.99, 2.05, 21750),
                               ("12:08:04", 2.05, 2.10, 26100), ("15:29:50", 2.20, 2.26, 56550)):
        assert tape.record(body(hms, bid, ask, vol), at(hms))
    monkeypatch.setenv("ORCH_QUOTE_TAPE_DIR", str(tmp_path))
    monkeypatch.delenv("INSIGHT_QUOTE_TAPE_DIR", raising=False)
    app = FastAPI()
    app.include_router(quote_tape_router.build_router())
    return TestClient(app)


def test_book_at_a_placement_and_the_day_volume(tmp_path, monkeypatch):
    c = client(tmp_path, monkeypatch)
    r = c.get("/api/orchestrator/quote-tape/book", params={"session": "2026-10-16", "symbol": SYM,
                                                           "at": at("12:06:58").isoformat()})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "OK" and out["quote"]["bid"] == 1.99 and out["quote"]["ask"] == 2.05
    assert out["quote"]["gap_s"] == 28.0 and out["quote"]["recorded_at"] == at("12:06:30").isoformat()
    assert out["day"]["volume"] == 56550 and "depth" in out


def test_no_quote_before_the_first_line_stale_and_no_tape(tmp_path, monkeypatch):
    c = client(tmp_path, monkeypatch)
    q = {"session": "2026-10-16", "symbol": SYM}
    assert c.get("/api/orchestrator/quote-tape/book", params={**q, "at": at("10:00:00").isoformat()}).json()["status"] == "NO_QUOTE"
    stale = c.get("/api/orchestrator/quote-tape/book", params={**q, "at": at("14:00:00").isoformat()}).json()
    assert stale["status"] == "STALE" and "more than 120 s" in stale["reason"]
    none = c.get("/api/orchestrator/quote-tape/book", params={**q, "session": "2026-10-15",
                                                              "at": at("12:00:00").isoformat()}).json()
    assert none["status"] == "UNAVAILABLE" and none["quote"] is None
    assert c.get("/api/orchestrator/quote-tape/book", params={**q, "at": "2026-10-16T12:00:00"}).status_code == 422
