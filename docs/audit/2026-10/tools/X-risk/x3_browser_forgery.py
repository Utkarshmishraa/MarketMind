"""X-risk: can a WEB PAGE (not a local process) forge R-001/R-002 mutations? Header sets a browser really sends,
replayed against the real Tracker and Orchestrator apps in-process (temp SQLite, no ports).
Rows: cross-site form POST (text/plain, Origin foreign), sandboxed/data: page (Origin null), DNS rebinding
(Host = attacker name, Origin = same attacker origin, Sec-Fetch-Site same-origin), rebinding GET read, and the
non-browser control (no Origin). Run: cd D:/Projects/MarketMind/mia && python ../docs/audit/2026-10/tools/X-risk/x3_browser_forgery.py
"""
import dataclasses, importlib, json, os, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[5] / "mia"))
TMP = Path(tempfile.mkdtemp(prefix="xr3_"))
os.environ.update({"MARKET_TELEMETRY_URL": "http://127.0.0.1:1/none", "IDEAS_WORKER_ENABLED": "false",
                   "TRACKER_DB_PATH": str(TMP / "t.sqlite3"), "ATHENA_API_BASE_URL": "http://127.0.0.1:9",
                   "ORCHESTRATOR_API_BASE_URL": "http://127.0.0.1:9", "PERSONAL_TRADES_ENABLED": "false"})
os.environ.pop("MIA_HOST_GUARD", None)
from fastapi.testclient import TestClient  # noqa: E402
import trade_tracker.api as tapi  # noqa: E402
from orchestrator.api import create_app  # noqa: E402
from orchestrator.tests.test_runtime import make_settings  # noqa: E402

PAPER = json.dumps({"instrument": "NIFTY", "direction": "CE", "state": "CLOSED", "lot_size": 65, "entry_price": 100.0,
                    "exit_price": 60.0, "pnl_points": -40.0, "notes": "SIMULATED"})
BAN = json.dumps({"date": "2026-10-06", "symbols": [], "source": "NSE"})
ATK = "rebind.attacker.example"
HEADERS = {
    "A non-browser (no Origin)": {},
    "B cross-site form POST text/plain": {"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site",
                                          "Content-Type": "text/plain"},
    "C sandboxed iframe / data: URL (Origin null)": {"Origin": "null", "Sec-Fetch-Site": "cross-site"},
    "D DNS rebinding POST (same-origin to attacker name)": {"Host": f"{ATK}:8002", "Origin": f"http://{ATK}:8002",
                                                            "Sec-Fetch-Site": "same-origin"},
    "E legacy browser that omits Origin on same-origin POST, rebinding": {"Host": f"{ATK}:8002",
                                                                          "Sec-Fetch-Site": "same-origin"},
    "F page served from an ALLOWED origin (e.g. AIAD UI 127.0.0.1:3100)": {"Origin": "http://127.0.0.1:3100",
                                                                           "Sec-Fetch-Site": "same-site"},
}
out = []
with TestClient(tapi.create_app()) as tc:
    for name, h in HEADERS.items():
        hh = {"Content-Type": "application/json", **h}
        r = tc.post("/api/tracker/trades", content=PAPER, headers=hh)
        out.append({"service": "tracker POST /api/tracker/trades", "case": name, "http": r.status_code})
    r = tc.get("/api/tracker/risk-day", headers={"Host": f"{ATK}:8002", "Sec-Fetch-Site": "same-origin",
                                                 "Sec-Fetch-Mode": "cors"})
    out.append({"service": "tracker GET risk-day", "case": "G DNS rebinding READ (GET)", "http": r.status_code})
settings = make_settings(TMP / "o.sqlite3", insight=False)
with TestClient(create_app(settings)) as oc:
    for name, h in HEADERS.items():
        hh = {"Content-Type": "application/json", **{k: v.replace(":8002", ":8001") for k, v in h.items()}}
        r = oc.post("/api/orchestrator/ban-list", content=BAN, headers=hh)
        out.append({"service": "orchestrator POST ban-list", "case": name, "http": r.status_code,
                    "body": r.text[:90]})
    r = oc.get("/api/orchestrator/inbox", headers={"Host": f"{ATK}:8001", "Sec-Fetch-Site": "same-origin"})
    out.append({"service": "orchestrator GET inbox", "case": "G DNS rebinding READ (GET)", "http": r.status_code})
for row in out:
    print(json.dumps(row))
