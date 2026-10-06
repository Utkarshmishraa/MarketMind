"""Agent I (W2-I): API-level reproduction of approval paths that bypass a gate.

Read-only use of production code: imports orchestrator.* from mia/ and drives the real FastAPI app with a
TestClient against a throwaway SQLite file in a temp dir. No network (liquidity.fetch_chain is stubbed), no Kite,
no service started. Run: python approve_bypass.py   (cwd anywhere; PYTHONDONTWRITEBYTECODE recommended)
"""
from __future__ import annotations

import dataclasses
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

MIA = Path(__file__).resolve().parents[5] / "mia"
sys.path.insert(0, str(MIA))
os.environ.setdefault("IDEAS_WORKER_ENABLED", "false")

from fastapi.testclient import TestClient  # noqa: E402

from orchestrator.api import create_app  # noqa: E402
from orchestrator.ideas import liquidity, monitor  # noqa: E402
from orchestrator.ideas.series import IST  # noqa: E402
from orchestrator.ideas.store import IdeaStore  # noqa: E402
from orchestrator.tests.test_runtime import make_settings  # noqa: E402

CONTRACT = {"label": "X 27 OCT 100 CE", "tradingsymbol": "X26OCT100CE", "option_type": "CE", "lot_size": 100,
            "underlying": "X", "expiry": "2026-10-27"}
NOW_CLOCK = datetime(2026, 10, 5, 10, 35, tzinfo=IST)


def good_chain():
    return {"symbol": "X", "source": "KITE_LIVE", "timestamp": datetime.now(timezone.utc).isoformat(), "lot_size": 100,
            "strikes": [{"strikePrice": 100.0, "CE": {"tradingsymbol": "X26OCT100CE", "bidprice": 9.95, "askPrice": 10.0,
                                                      "lastPrice": 10.0, "totalTradedVolume": 10_000_000,
                                                      "openInterest": 10_000_000}, "PE": {}}]}


CASES = [
    # (event_id, description, category, payload, event_at, clock, override)
    ("A", "valid option idea, liquid quote, Tracker not configured (daily-loss UNKNOWN)", "OPTION_IDEA",
     {"idea_id": "iA", "kind": "OPTION", "event_type": "IDEA", "price": 10.0, "contract": CONTRACT,
      "detail": {"stop": 8.0, "targets": [12.0, 13.0, 15.0]}}, "2026-10-05T10:30:00+05:30", NOW_CLOCK, ""),
    ("B", "option card with no 'kind' and no stored idea", "OPTION_IDEA",
     {"idea_id": "iB", "event_type": "IDEA", "price": 10.0, "contract": CONTRACT,
      "detail": {"stop": 8.0, "targets": [12.0, 13.0, 15.0]}}, "2026-10-05T10:30:00+05:30", NOW_CLOCK, ""),
    ("C", "option card whose detail is malformed (string)", "OPTION_IDEA",
     {"idea_id": "iC", "kind": "OPTION", "event_type": "IDEA", "price": 10.0, "contract": CONTRACT,
      "detail": "garbage"}, "2026-10-05T10:30:00+05:30", NOW_CLOCK, ""),
    ("D", "option card with no event time", "OPTION_IDEA",
     {"idea_id": "iD", "kind": "OPTION", "event_type": "IDEA", "price": 10.0, "contract": CONTRACT,
      "detail": {"stop": 8.0, "targets": [12.0, 13.0, 15.0]}}, None, NOW_CLOCK, ""),
    ("E", "option card after 14:45 cut-off (BLOCK) approved with a 10-char override", "OPTION_IDEA",
     {"idea_id": "iE", "kind": "OPTION", "event_type": "NEW_IDEA", "price": 10.0, "contract": CONTRACT,
      "detail": {"stop": 8.0, "targets": [12.0, 13.0, 15.0]}}, "2026-10-05T14:50:00+05:30",
     datetime(2026, 10, 5, 14, 55, tzinfo=IST), "xxxxxxxxxx"),
    ("F", "NEW_IDEA at 14:44 approved at 15:13 (event-time cut-off passes)", "OPTION_IDEA",
     {"idea_id": "iF", "kind": "OPTION", "event_type": "NEW_IDEA", "price": 10.0, "contract": CONTRACT,
      "detail": {"stop": 8.0, "targets": [12.0, 13.0, 15.0]}}, "2026-10-05T14:44:00+05:30",
     datetime(2026, 10, 5, 15, 13, tzinfo=IST), ""),
    ("G", "per-trade risk Rs 1,500 exceeded by 10x, contract lot_size negative", "OPTION_IDEA",
     {"idea_id": "iG", "kind": "OPTION", "event_type": "IDEA", "price": 200.0,
      "contract": {**CONTRACT, "lot_size": -100}, "detail": {"stop": 50.0, "targets": [425.0, 450.0, 500.0]}},
     "2026-10-05T10:30:00+05:30", NOW_CLOCK, ""),
    ("H", "stock idea, stop = 0, R:R huge, no liquidity/time/daily checks", "STOCK_IDEA",
     {"idea_id": "iH", "kind": "EQUITY", "event_type": "NEW_IDEA", "price": 100.0, "side": "BUY",
      "detail": {"stop": 99.0, "targets": [102.0, 103.0]}}, "2026-10-05T15:25:00+05:30",
     datetime(2026, 10, 5, 15, 26, tzinfo=IST), ""),
    ("I", "staged APPROACHING card (monitor entry event, not an idea_gate entry event)", "OPTION_IDEA",
     {"idea_id": "iI", "kind": "OPTION", "event_type": "APPROACHING", "price": 250.0, "contract": CONTRACT,
      "detail": {"level": 251.0}}, "2026-10-05T10:31:00+05:30", NOW_CLOCK, ""),
]


CASES.sort(key=lambda c: c[5])   # run in clock order so the lapse sweep of a later clock does not pre-empt a case


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="auditI_"))
    settings = make_settings(tmp / "orchestrator.sqlite3", insight=False)
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    for eid, _, cat, payload, at, _, _ in CASES:
        store.inbox.accept(event_id=eid, source="IDEAS", category=cat, title=f"AUDIT {eid}",
                           message="SIMULATED audit card", symbol="X", payload=payload, event_at=at)

    async def fake_chain(symbol, expiry, client_factory=None):
        return good_chain()
    liquidity.fetch_chain = fake_chain
    rows = []
    with TestClient(create_app(settings)) as client:
        for eid, desc, _, _, _, clock, override in CASES:
            monitor.clock = lambda c=clock: c
            listed = {i["event_id"]: i for i in client.get("/api/orchestrator/inbox").json()["items"]}
            card = listed.get(eid, {})
            gate = card.get("risk_gate") or {}
            r = client.post(f"/api/orchestrator/inbox/{eid}/approve", json={"note": "", "override_reason": override})
            after = store.inbox.get(eid)["status"]
            rows.append((eid, desc, gate.get("verdict"), "; ".join(gate.get("reasons") or [])[:160],
                         (card.get("liquidity") or {}).get("verdict"), card.get("blocked_by"), r.status_code,
                         after, (r.json().get("detail") if r.status_code != 200 else "")))
    for row in rows:
        print("|".join(str(x) for x in row))


if __name__ == "__main__":
    main()
