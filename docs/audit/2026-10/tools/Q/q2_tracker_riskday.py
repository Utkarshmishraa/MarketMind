"""Agent Q, attack Q2: does the Tracker risk-day (the ONLY live source of 'today's realised loss' for the idea risk
gate, risk.yaml idea_gate.daily_loss_source.live = TRACKER) ever see a real loss?
In-process Trade Tracker on a TEMP SQLite file (TestClient), no ports, no Athena, no Kite.
Run: cd D:/Projects/MarketMind/mia && python ../docs/audit/2026-10/tools/Q/q2_tracker_riskday.py
"""
import os, sys, sqlite3, tempfile, json
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[5] / "mia"))
tmp = Path(tempfile.mkdtemp(prefix="q2_"))
os.environ["TRACKER_DB_PATH"] = str(tmp / "tracker.sqlite3")
os.environ["MARKET_TELEMETRY_URL"] = "http://127.0.0.1:1/none"
os.environ["ATHENA_API_BASE_URL"] = "http://127.0.0.1:9"     # dead: the personal worker cannot read positions
os.environ["ORCHESTRATOR_API_BASE_URL"] = "http://127.0.0.1:9"

from fastapi.testclient import TestClient  # noqa: E402
from trade_tracker.api import create_app  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
today = datetime.now(IST).date().isoformat()
with TestClient(create_app()) as c:
    before = c.get("/api/tracker/risk-day").json()
    # the user records a losing CLOSED option trade (paper/manual log): entry 100 -> exit 60, 65 units = -Rs 2,600
    r = c.post("/api/tracker/trades", json={"instrument": "NIFTY", "direction": "CE", "state": "CLOSED", "lot_size": 65,
                                             "entry_price": 100.0, "exit_price": 60.0, "pnl_points": -40.0,
                                             "notes": "SIMULATED red-team loss"})
    after = c.get("/api/tracker/risk-day").json()
    perf = c.get("/api/tracker/performance").json()
print("POST /api/tracker/trades ->", r.status_code)
print("risk-day before:", json.dumps(before))
print("risk-day after a Rs 2,600 recorded loss:", json.dumps(after))
print("performance (same Tracker) sees:", json.dumps(perf)[:300])
con = sqlite3.connect(tmp / "tracker.sqlite3")
print("tables:", [r[0] for r in con.execute("select name from sqlite_master where type='table'")])
print("tracked_setups rows (the only risk-day input):", con.execute("select count(*) from tracked_setups").fetchone()[0])
print("VERDICT:", "FALSE REASSURANCE: realised loss invisible to the daily-loss gate"
      if after.get("daily_loss_rupees", 0) == 0 else "loss seen")
