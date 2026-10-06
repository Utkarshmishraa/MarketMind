"""X-risk cross-examination (final convergence round): independent reproduction of I-001/Q-001 and I-002/Q-004.

Wires the REAL Trade Tracker app (in-process, temp SQLite) into the REAL Orchestrator approve endpoint
(in-process, temp SQLite): the Orchestrator's Tracker read is redirected to the Tracker TestClient, so the
daily-loss number the gate sees is exactly what the production Tracker computes. No ports, no Kite, no prod DB.
All cards are SIMULATED.

Run:  cd D:/Projects/MarketMind/mia && python ../docs/audit/2026-10/tools/X-risk/x1_gate_crossexam.py
"""
import dataclasses, json, os, sqlite3, sys, tempfile, uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

MIA = Path(__file__).resolve().parents[5] / "mia"
sys.path.insert(0, str(MIA))
TMP = Path(tempfile.mkdtemp(prefix="xrisk_"))
os.environ["MARKET_TELEMETRY_URL"] = "http://127.0.0.1:1/none"
os.environ["IDEAS_WORKER_ENABLED"] = "false"
os.environ["INSIGHT_OPTION_BASE_URL"] = "http://127.0.0.1:9"
os.environ["ATHENA_API_BASE_URL"] = "http://127.0.0.1:9"
os.environ["ORCHESTRATOR_API_BASE_URL"] = "http://127.0.0.1:9"
os.environ["PERSONAL_TRADES_ENABLED"] = "false"

from fastapi.testclient import TestClient  # noqa: E402
from orchestrator.api import create_app as orch_app  # noqa: E402
from orchestrator.ideas import liquidity, monitor, risk_gate  # noqa: E402
from orchestrator.ideas import router as ideas_router  # noqa: E402
from orchestrator.ideas.store import IdeaStore  # noqa: E402
from orchestrator import pipeline  # noqa: E402
from orchestrator.tests.test_runtime import make_settings  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
TODAY = datetime.now(IST).date()
NOW = datetime(TODAY.year, TODAY.month, TODAY.day, 11, 5, tzinfo=IST)   # mid-session on the real date


class _DT(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW if tz is None else NOW.astimezone(tz)


ideas_router.datetime = _DT
monitor.clock = lambda: NOW
_load = risk_gate.load_config


def _load_nocache(path=None):
    cfg, ver = _load(path)
    if isinstance(cfg.get("idea_gate"), dict):
        cfg["idea_gate"]["tracker_cache_seconds"] = 0     # each scenario must read the Tracker fresh
    return cfg, ver


risk_gate.load_config = _load_nocache
CHAIN = {"on": True}


def _leg(symbol):
    return {"tradingsymbol": symbol, "bidprice": 99.5, "askPrice": 100.0, "lastPrice": 100.0,
            "totalTradedVolume": 500_000, "openInterest": 900_000}


async def _chain(symbol, expiry, client_factory=None):
    if not CHAIN["on"]:
        return None
    return {"symbol": symbol, "source": "KITE_LIVE", "timestamp": datetime.now(timezone.utc).isoformat(),   # quote age vs the real clock
            "strikes": [{"strikePrice": 25000.0, "CE": _leg("NIFTY26O1325000CE"), "PE": {}},
                        {"strikePrice": 800.0, "CE": _leg("SBIN26OCT800CE"), "PE": {}}]}


liquidity.fetch_chain = _chain


def tracker_client(db: Path):
    os.environ["TRACKER_DB_PATH"] = str(db)
    import importlib
    import trade_tracker.api as tapi
    importlib.reload(tapi)                    # _DEFAULT_DB / repo bound at import -> reload per DB
    return TestClient(tapi.create_app())


def wire(tc):
    """Orchestrator -> Tracker read goes to the in-process Tracker (None = Tracker down)."""
    async def _state(url):
        if tc is None:
            return None
        r = tc.get("/api/tracker/risk-day")
        return r.json() if r.status_code == 200 else None
    pipeline._tracker_day_state = _state


NIFTY = {"label": "NIFTY 13 OCT 25000 CE", "tradingsymbol": "NIFTY26O1325000CE", "option_type": "CE",
         "lot_size": 65, "underlying": "NIFTY", "strike": 25000, "expiry": "2026-10-13"}
SBIN = {"label": "SBIN OCT 800 CE", "tradingsymbol": "SBIN26OCT800CE", "option_type": "CE",
        "lot_size": 750, "underlying": "SBIN", "strike": 800, "expiry": "2026-10-27"}


def seed(store, eid, contract=NIFTY, entry=100.0, stop=85.0, targets=(115.0, 122.5, 130.0), at=None, extra=None):
    payload = {"idea_id": f"idea-{eid}", "kind": "OPTION", "event_type": "NEW_IDEA", "price": entry,
               "contract": contract, "detail": {"stop": stop, "targets": list(targets)}}
    payload.update(extra or {})
    store.inbox.accept(event_id=eid, source="IDEAS", category="OPTION_IDEA", title=f"SIMULATED X-risk {eid}",
                       message="SIMULATED", symbol=(contract or {}).get("underlying") if isinstance(contract, dict) else "NIFTY",
                       event_at=at or (NOW - timedelta(minutes=3)).isoformat(), payload=payload)


def main():
    out = []
    settings = dataclasses.replace(make_settings(TMP / "orch.sqlite3", insight=False),
                                   trade_tracker_url="http://tracker.invalid")
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    with TestClient(orch_app(settings)) as oc:
        def approve(name, eid, expect):
            item = next(i for i in oc.get("/api/orchestrator/inbox").json()["items"] if i["event_id"] == eid)
            r = oc.post(f"/api/orchestrator/inbox/{eid}/approve", json={})
            rg = item.get("risk_gate") or {}
            dl = next((c for c in rg.get("checks", []) if c["name"] == "daily_loss_remaining"), {})
            out.append({"case": name, "gate": rg.get("verdict"), "daily_loss_check": dl.get("status"),
                        "daily_loss_reason": dl.get("reason"), "unavailable": [c["name"] for c in rg.get("checks", [])
                                                                                if c["status"] == "UNAVAILABLE"],
                        "liquidity": (item.get("liquidity") or {}).get("verdict"),
                        "http": r.status_code, "detail": (r.json().get("detail") if r.status_code != 200 else "APPROVED"),
                        "expected_if_gate_worked": expect})

        # P1 POSITIVE CONTROL: the loss IS in tracked_setups (the only table risk_day reads) -> must BLOCK (409)
        tdb = TMP / "tracker_p1.sqlite3"
        with tracker_client(tdb) as tc:
            setup = {"trade_id": "t-p1", "forecast_id": "f", "decision_id": "d", "underlying": "NIFTY",
                     "strike": 25000, "provider_symbol": "NIFTY26O1325000CE", "instrument_token": "1",
                     "option_type": "CE", "expiry": "2026-10-13T15:30:00+05:30",
                     "triggered_at": (NOW - timedelta(hours=1)).isoformat(), "entry": 100.0, "stop": 60.0,
                     "target_1": 140.0, "target_2": 160.0, "underlying_invalidation": 24800.0, "lot_size": 65,
                     "mode": "PAPER"}
            post = tc.post("/api/trades", json=setup).status_code
            con = sqlite3.connect(tdb)
            ev = {"event_id": "e1", "trade_id": "t-p1", "event_type": "STOP_HIT",
                  "event_timestamp": (NOW - timedelta(minutes=40)).isoformat(), "pnl_points": -40.0}
            con.execute("INSERT INTO lifecycle_events VALUES(?,?,?)", ("e1", "t-p1", json.dumps(ev)))
            con.commit(); con.close()
            rd = tc.get("/api/tracker/risk-day").json()
            out.append({"case": "P1 tracker risk-day after a tracked_setups STOP_HIT (-40 pts x 65)", "post": post,
                        "risk_day": rd})
            wire(tc)
            seed(store, "p1")
            approve("P1 control: Rs 2,600 loss recorded in tracked_setups", "p1", "409 BLOCK")

        # X1 the user's OWN loss (personal trade, paper log) -> invisible to risk_day -> PASS -> 200
        tdb = TMP / "tracker_x1.sqlite3"
        with tracker_client(tdb) as tc:
            r1 = tc.post("/api/tracker/trades", json={"instrument": "NIFTY", "direction": "CE", "state": "CLOSED",
                                                     "lot_size": 65, "entry_price": 100.0, "exit_price": 60.0,
                                                     "pnl_points": -40.0, "notes": "SIMULATED X-risk"}).status_code
            tc.get("/api/tracker/personal/day")            # lazily creates the personal tables
            con = sqlite3.connect(tdb)
            tables = [t[0] for t in con.execute("select name from sqlite_master where type='table'")]
            pos = {"id": "pp1", "position_key": "NFO:NIFTY26O1325000CE:NRML", "status": "CLOSED",
                   "opened_at": (NOW - timedelta(hours=1)).isoformat(), "first_seen": (NOW - timedelta(hours=1)).isoformat(),
                   "closed_at": (NOW - timedelta(minutes=30)).isoformat(), "kind": "OPTION", "side": "BUY",
                   "entry_price": 100.0, "exit_price": 60.0, "closed_quantity": 65, "lot_size": 65,
                   "realised": -2600.0, "note": "SIMULATED"}
            if "personal_positions" in tables:
                con.execute("INSERT INTO personal_positions VALUES(?,?,?,?,?,?,?,?)",
                            (pos["id"], pos["position_key"], "CLOSED", pos["opened_at"], pos["first_seen"],
                             pos["closed_at"], NOW.isoformat(), json.dumps(pos)))
                con.commit()
            counts = {t: con.execute(f"select count(*) from {t}").fetchone()[0] for t in tables}
            con.close()
            rd = tc.get("/api/tracker/risk-day").json()
            perf = tc.get("/api/tracker/performance").json()
            out.append({"case": "X1 tracker after a -Rs 2,600 paper trade AND a -Rs 2,600 closed personal position",
                        "paper_post": r1, "table_rows": counts, "risk_day": rd,
                        "performance_sees": {k: perf.get(k) for k in ("losing_trades", "total_pnl_points")}})
            wire(tc)
            seed(store, "x1")
            approve("X1 Rs 5,200 of the user's own losses today (limit 2,500)", "x1", "409 BLOCK")

        # X2 Tracker DOWN -> daily loss unknown -> gate UNAVAILABLE -> approve?
        wire(None)
        seed(store, "x2")
        approve("X2 Tracker down (daily loss unknown)", "x2", "409 (fail closed)")

        # X3 stock option, ban list NOT loaded for today (5 Oct incident), Tracker up with 0 loss
        with tracker_client(TMP / "tracker_x3.sqlite3") as tc:
            wire(tc)
            seed(store, "x3", contract=SBIN, entry=10.0, stop=9.0, targets=(11.0, 11.5, 12.0))
            approve("X3 SBIN option, F&O ban list not loaded (ban status unknown)", "x3", "409 (fail closed)")
            # X4 malformed contract (string) + quote source down: does any check refuse?
            CHAIN["on"] = False
            seed(store, "x4", contract="NIFTY26O1325000CE")
            approve("X4 contract is a string, Insight chain down", "x4", "409 (no quote / gate error)")
            CHAIN["on"] = True
            # X5 no event time at all
            store.inbox.accept(event_id="x5", source="IDEAS", category="OPTION_IDEA", title="SIMULATED x5",
                               message="SIMULATED", symbol="NIFTY", event_at=None,
                               payload={"idea_id": "idea-x5", "kind": "OPTION", "event_type": "NEW_IDEA",
                                        "price": 100.0, "contract": NIFTY,
                                        "detail": {"stop": 85.0, "targets": [115.0, 122.5, 130.0]}})
            approve("X5 event time missing (time, trade-count, cooldown unknown)", "x5", "409 (fail closed)")
    return out


if __name__ == "__main__":
    for row in main():
        print(json.dumps(row, default=str))
