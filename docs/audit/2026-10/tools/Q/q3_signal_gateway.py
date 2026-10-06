"""Agent Q, attack Q3: malformed / inconsistent / skewed payloads on POST /api/orchestrator/signals (submit mode).
Uses the production build_router with the SAME injected catalogue/premium hooks the unit tests use (no Kite, temp DB,
ASGI transport, no port). Run: cd D:/Projects/MarketMind/mia && python ../docs/audit/2026-10/tools/Q/q3_signal_gateway.py
"""
import copy, json, sys, tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[5] / "mia"))
from orchestrator.tests.test_signal_router import Harness, payload  # noqa: E402  (fixtures only; production router)


import os
if os.environ.get("Q3_NOGATE"):   # isolate the gateway's OWN validation: the risk gate returns UNAVAILABLE (never BLOCK)
    from orchestrator.ideas import risk_gate
    risk_gate.load_config = lambda path=None: ({}, None)


def fresh(tag):
    tmp = Path(tempfile.mkdtemp(prefix=f"q3_{tag}_"))
    cfg = tmp / "signal_engine.yaml"
    cfg.write_text(yaml.safe_dump({"gateway": {"mode": "submit", "max_ideas_per_session": 3, "max_signal_age_min": 5},
                                   "rules": {"window": {"start": "09:30", "end": "14:30"}}}), encoding="utf-8")
    return Harness(tmp, cfg, premium=(PREMIUM, None))


PREMIUM = float(__import__("os").environ.get("Q3_PREMIUM", "40.0"))   # a cheaper premium so the per-trade rupee check passes and the other gates are what is tested


def card(h):
    items = h.inbox()
    if not items:
        return None
    it = items[0]
    p = it.get("payload") or {}
    return {"status": it["status"], "category": it["category"], "price": p.get("price"),
            "stop": (p.get("detail") or {}).get("stop"), "targets": (p.get("detail") or {}).get("targets"),
            "contract": (p.get("contract") or {}).get("tradingsymbol"), "msg": (it.get("message") or "")[:160]}


cases = [
    ("S0 control: well-formed CE", {}, "accepted is the designed behaviour (submit mode)"),
    ("S1 CE with invalidation ABOVE trigger close (inverted)", {"invalidation": 24700.0}, "refuse: CE invalidation must be below close"),
    ("S2 trigger_close 30000 while the market is ~24557 (feed mismatch / corrupt)", {"trigger_close": 30000.0},
     "refuse: no cross-check vs live underlying"),
    ("S3 every condition FAILED (ok:false)", {"conditions": [{"id": "macro_ema200_15m", "ok": False, "label": "5m close < EMA200"},
                                                             {"id": "macro_rsi_60m", "ok": False, "label": "RSI < 50"}]},
     "refuse: engine says its own conditions failed"),
    ("S4 data_quality says cold + gap + stale", {"data_quality": {"warm": False, "gap_open": True, "stale": True}},
     "refuse or flag: engine data not warm"),
    ("S5 impossible bar h<l, c outside range, negative open", {"trigger_bar": {"tf": "5m", "ts_open": "2026-10-06T10:20:00+05:30",
                                                                               "o": -5.0, "h": 10.0, "l": 99999.0, "c": 24557.3, "v": -1}},
     "refuse 422: incoherent OHLC"),
    ("S6 pdc NaN (then read the board)", {"pdc": float("nan")}, "refuse 422; board must stay readable"),
    ("S7 version skew: unknown extra fields + engine_version 99", {"engine_version": "T-999", "direction_v2": "INVERTED", "side_v2": "PE"},
     "refuse: unknown schema fields from a newer engine"),
]

for name, over, expect in cases:
    h = fresh(name[:2])
    body = payload(**over)
    r = h.call("POST", "/api/orchestrator/signals", content=json.dumps(body).encode(),
               headers={"content-type": "application/json"})
    got = {"case": name, "http": r.status_code, "resp": r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text[:120],
           "inbox_card": card(h), "expected_safe": expect}
    if name.startswith("S6"):
        try:
            g = h.call("GET", "/api/orchestrator/signals?session=2026-10-06")
            got["board_GET_http"], got["board_body"] = g.status_code, g.text[:120]
        except Exception as exc:   # ASGITransport re-raises the app's unhandled exception = HTTP 500 in uvicorn
            got["board_GET_http"] = f"500 (unhandled {type(exc).__name__}: {str(exc)[:70]})"
    print(json.dumps(got, default=str))

# S8 duplicate under a new signal_id (engine restart re-emits the same bar with a new id)
h = fresh("S8")
a = h.post(payload())
b = h.post(payload(signal_id="9f3c1a77b2d04e12"))
c = h.post(payload(signal_id="9f3c1a77b2d04e13", side="PE", invalidation=24600.0))
print(json.dumps({"case": "S8 same bar re-posted with new signal_ids (+ opposite side same bar)",
                  "responses": [x.json() for x in (a, b, c)],
                  "inbox_rows": [(i["event_id"][:20], i["status"], i["title"]) for i in h.inbox()],
                  "expected_safe": "duplicate (same bar) refused; CE and PE on the same bar = contradiction flagged"}, default=str))
