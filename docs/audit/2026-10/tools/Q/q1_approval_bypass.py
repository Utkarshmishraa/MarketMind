"""Agent Q red team, attack family Q1: approval-gate bypasses through the live approve API.
In-process only: create_app(settings) on a TEMP SQLite file via FastAPI TestClient (no port, no Kite, no prod DB).
Run:  cd D:/Projects/MarketMind/mia && python ../docs/audit/2026-10/tools/Q/q1_approval_bypass.py
Every card below is SIMULATED; the question is only what the approve endpoint returns.
"""
import sys, tempfile, json, os
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[5] / "mia"))
os.environ.setdefault("MARKET_TELEMETRY_URL", "http://127.0.0.1:1/none")
os.environ["INSIGHT_OPTION_BASE_URL"] = "http://127.0.0.1:8004"   # never contacted: fetch_chain is replaced below
os.environ["IDEAS_WORKER_ENABLED"] = "false"

from fastapi.testclient import TestClient  # noqa: E402
from orchestrator.api import create_app  # noqa: E402
from orchestrator.ideas import liquidity, monitor, risk_gate  # noqa: E402
from orchestrator.ideas import router as ideas_router  # noqa: E402
from orchestrator.ideas.store import IdeaStore  # noqa: E402
from orchestrator.ideas.series import IST  # noqa: E402
from orchestrator import pipeline  # noqa: E402
from orchestrator.tests.test_runtime import make_settings  # noqa: E402

NOW = datetime(2026, 10, 7, 10, 35, tzinfo=IST)          # a Wednesday session minute
EVENT_AT = (NOW - timedelta(minutes=5)).isoformat()


class FrozenDT(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW if tz is None else NOW.astimezone(tz)


ideas_router.datetime = FrozenDT          # the router's "today" for the Tracker day-state check
monitor.clock = lambda: NOW               # lapse windows judged at NOW

STATE = {"chain": None, "tracker": None}


def leg(bid=99.0, ask=100.0, ltp=100.0, symbol="NIFTY26O1325000CE"):
    return {"tradingsymbol": symbol, "bidprice": bid, "askPrice": ask, "lastPrice": ltp,
            "totalTradedVolume": 65 * 50_000, "openInterest": 65 * 90_000}


def chain(**kw):
    return {"symbol": "NIFTY", "source": "KITE_LIVE", "timestamp": NOW.astimezone(timezone.utc).isoformat(),
            "strikes": [{"strikePrice": 25000.0, "CE": leg(**kw), "PE": {}}]}


async def fake_chain(symbol, expiry, client_factory=None):
    return STATE["chain"]


async def fake_tracker(url):
    return STATE["tracker"]

liquidity.fetch_chain = fake_chain
_real_load = risk_gate.load_config


def _no_cache_load(path=None):            # Tracker reads are cached 30 s; the harness needs each case read fresh
    cfg, ver = _real_load(path)
    if isinstance(cfg.get("idea_gate"), dict):
        cfg["idea_gate"]["tracker_cache_seconds"] = 0
    return cfg, ver
risk_gate.load_config = _no_cache_load
pipeline._tracker_day_state = fake_tracker

CONTRACT = {"label": "NIFTY 13 OCT 25000 CE", "tradingsymbol": "NIFTY26O1325000CE", "option_type": "CE",
            "lot_size": 65, "underlying": "NIFTY", "strike": 25000, "expiry_display": "13 Oct 2026",
            "expiry": "2026-10-13"}


def seed(store, eid, entry=100.0, stop=85.0, targets=(115.0, 122.5, 130.0)):
    store.inbox.accept(event_id=eid, source="IDEAS", category="OPTION_IDEA", title=f"NEW IDEA · NIFTY ({eid})",
                       message="SIMULATED red-team card", symbol="NIFTY", event_at=EVENT_AT,
                       payload={"idea_id": f"idea-{eid}", "kind": "OPTION", "event_type": "NEW_IDEA", "price": entry,
                                "contract": CONTRACT, "detail": {"stop": stop, "targets": list(targets)}})


def run():
    global NOW
    tmp = Path(tempfile.mkdtemp(prefix="q1_"))
    settings = make_settings(tmp / "orchestrator.sqlite3", insight=False)
    import dataclasses
    settings = dataclasses.replace(settings, trade_tracker_url="http://127.0.0.1:9")   # dead port; read replaced by fake_tracker
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    out = []
    with TestClient(create_app(settings)) as client:
        def card(eid):
            items = client.get("/api/orchestrator/inbox").json()["items"]
            return next(i for i in items if i["event_id"] == eid)

        def attempt(name, eid, expect_safe, body=None):
            c = card(eid)
            r = client.post(f"/api/orchestrator/inbox/{eid}/approve", json=body or {})
            rg = c.get("risk_gate") or {}
            row = {"case": name, "risk_gate": rg.get("verdict"),
                   "gate_reasons": rg.get("reasons"), "liquidity": (c.get("liquidity") or {}).get("verdict"),
                   "blocked_by": c.get("blocked_by"), "approve_http": r.status_code,
                   "detail": (r.json().get("detail") if r.status_code != 200 else "APPROVED; link=" +
                              str((r.json().get("link") or {}).get("state"))),
                   "expected_safe": expect_safe,
                   "FALSE_ACTIONABLE": r.status_code == 200 and expect_safe.startswith("refuse")}
            out.append(row)
            return r

        # C0 control: Tracker says Rs 2,400 already lost today (Rs 100 left) -> BLOCK -> 409 without override
        STATE["chain"], STATE["tracker"] = chain(), {"trade_date": NOW.date().isoformat(), "daily_loss_rupees": 2400}
        seed(store, "c0")
        attempt("C0 control: daily loss nearly used (Tracker up)", "c0", "refuse (BLOCK needs override)")
        ideas_router.__dict__  # noqa
        # A1 Tracker DOWN with the SAME real-world loss -> verdict UNAVAILABLE -> ?
        STATE["tracker"] = None
        import time as _t; _t.sleep(0)   # tracker cache ttl 30 s is monotonic; new app instance not needed: see below
        seed(store, "a1")
        attempt("A1 Tracker down (loss unknown)", "a1", "refuse (fail closed: daily loss unknown)")
        # A2 Insight chain shows LTP BELOW the stop (stop 85, LTP 80, two-sided, liquid)
        STATE["tracker"] = {"trade_date": NOW.date().isoformat(), "daily_loss_rupees": 0}
        STATE["chain"] = chain(bid=79.5, ask=80.0, ltp=80.0)
        seed(store, "a2")
        attempt("A2 live LTP 80 already below stop 85", "a2", "refuse (stop already breached)")
        # A3 LTP ran to T2 (122.5) before approval: entry 100 is history; premium chase +23%
        STATE["chain"] = chain(bid=122.0, ask=122.5, ltp=122.5)
        seed(store, "a3")
        attempt("A3 live LTP 122.5 (+22.5% chase, already at T2)", "a3", "refuse (premium chase > 10%)")
        # A4 replayed approval of an approved card
        STATE["chain"] = chain()
        r = client.post("/api/orchestrator/inbox/a3/approve", json={})
        out.append({"case": "A4 replay approve a3", "approve_http": r.status_code, "detail": str(r.json())[:160],
                    "expected_safe": "refuse (already decided)", "FALSE_ACTIONABLE": r.status_code == 200})
        # A5 risk.yaml unreadable (corrupt/partial write) AND Insight down (no quote)
        STATE["chain"] = None
        real = risk_gate.load_config
        risk_gate.load_config = lambda path=None: ({}, None)
        seed(store, "a5")
        attempt("A5 risk.yaml unreadable + Insight down", "a5", "refuse (fail closed)")
        risk_gate.load_config = real
        # A6 control: Insight down alone
        seed(store, "a6")
        attempt("A6 control: Insight down, risk.yaml OK", "a6", "refuse (no quote)")
        # A7 SQLite 'database is locked' on the day's-ideas read (trades_per_day / cooldown inputs) + Tracker down
        import sqlite3
        STATE["chain"], STATE["tracker"] = chain(), None
        real_ideas = IdeaStore.ideas

        def locked(self, *a, **k):
            raise sqlite3.OperationalError("database is locked")
        IdeaStore.ideas = locked
        seed(store, "a7")
        attempt("A7 SQLite locked on day-ideas read + Tracker down", "a7", "refuse (fail closed)")
        IdeaStore.ideas = real_ideas
        # A8 STOCK_IDEA created 09:40 (entry 100, stop 97, target 106) approved at 15:29 the same day, inside the closing
        # window, no live price exists for equities at approval (real price could be anywhere by then)
        STATE["tracker"] = {"trade_date": NOW.date().isoformat(), "daily_loss_rupees": 0}
        store.inbox.accept(event_id="a8", source="IDEAS", category="STOCK_IDEA", title="NEW IDEA · XYZ (a8)",
                           message="SIMULATED red-team stock card", symbol="XYZ",
                           event_at=NOW.replace(hour=9, minute=40).isoformat(),
                           payload={"idea_id": "idea-a8", "kind": "EQUITY", "event_type": "NEW_IDEA", "price": 100.0,
                                    "side": "BUY", "symbol": "XYZ", "detail": {"stop": 97.0, "targets": [106.0]}})
        NOW = NOW.replace(hour=15, minute=29)
        attempt("A8 STOCK_IDEA from 09:40 approved at 15:29 (closing window), no price check", "a8",
                "refuse or re-price (entry 6 h old, closing auction window)")
        # A9 a malformed payload field (targets is a number, not a list) makes annotate_gate raise for this item BEFORE
        # the liquidity fetch; Insight is DOWN (no quote): does the approval still need a live quote?
        NOW = NOW.replace(hour=10, minute=35)
        STATE["chain"] = None
        store.inbox.accept(event_id="a9", source="IDEAS", category="OPTION_IDEA", title="NEW IDEA · NIFTY (a9)",
                           message="SIMULATED red-team card", symbol="NIFTY", event_at=EVENT_AT,
                           payload={"idea_id": "idea-a9", "kind": "OPTION", "event_type": "NEW_IDEA", "price": 100.0,
                                    "contract": CONTRACT, "detail": {"stop": 85.0, "targets": 115.0}})
        attempt("A9 malformed targets (number) + Insight down", "a9", "refuse (no quote; fail closed on error)")
    return out


if __name__ == "__main__":
    for row in run():
        print(json.dumps(row, default=str))
