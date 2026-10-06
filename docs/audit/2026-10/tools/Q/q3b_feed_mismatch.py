"""Agent Q, attack Q3b: the engine's trigger_close disagrees with the market by 2-4 percent (mismatched feed / stale
engine state / wrong symbol mapping). The gateway has no live cross-check of trigger_close against any independent
price; it chooses the strike from trigger_close and solves IV from it. Full NIFTY strike ladder 23,000-26,500 step 50.
Run: cd D:/Projects/MarketMind/mia && python ../docs/audit/2026-10/tools/Q/q3b_feed_mismatch.py
"""
import json, sys, tempfile
from datetime import date
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[5] / "mia"))
from orchestrator.ideas.options import Contract  # noqa: E402
from orchestrator.tests.test_signal_router import Harness, payload  # noqa: E402

ladder = [Contract(f"NIFTY26OCT{k}{t}", 1000 + i, "NIFTY", date(2026, 10, 13), float(k), t, 65)
          for i, k in enumerate(range(23000, 26550, 50)) for t in ("CE", "PE")]
for spot_claim in (24557.3, 25050.0, 25500.0):
    tmp = Path(tempfile.mkdtemp(prefix="q3b_"))
    cfg = tmp / "se.yaml"
    cfg.write_text(yaml.safe_dump({"gateway": {"mode": "submit", "max_ideas_per_session": 3, "max_signal_age_min": 5},
                                   "rules": {"window": {"start": "09:30", "end": "14:30"}}}), encoding="utf-8")
    # the option premium the gateway reads is the REAL premium of whatever strike it picked; model: real NIFTY 24,557,
    # so an OTM strike K has a real premium of roughly max(3, 60 - 0.12*(K-24600)) (illustrative, decays with distance)
    def premium_for(k):
        return round(max(3.0, 60 - 0.12 * (k - 24600)), 1)
    h = Harness(tmp, cfg, premium=None, contracts={"NIFTY": ladder})

    async def prem(contract, at, _k=None):
        from datetime import timedelta
        return premium_for(contract.strike), at - timedelta(seconds=30)
    # rebuild with the per-strike premium hook
    from orchestrator.signal_router import build_router
    from fastapi import FastAPI
    from orchestrator.tests.test_signal_router import FakeService, NOW

    async def catalogue():
        return {}, {"NIFTY": ladder}
    h.app = FastAPI()
    h.app.include_router(build_router(None, FakeService(), h.live, now=lambda: NOW, catalogue=catalogue, premium=prem,
                                      settings_path=cfg, engine_url="http://engine.invalid", loopback_only=True))
    inv = spot_claim - 69.2
    r = h.post(payload(trigger_close=spot_claim, invalidation=inv,
                       trigger_bar={"tf": "5m", "ts_open": "2026-10-06T10:20:00+05:30", "o": spot_claim - 40,
                                    "h": spot_claim + 5, "l": spot_claim - 45, "c": spot_claim, "v": 1}))
    items = h.inbox()
    p = (items[0].get("payload") or {}) if items else {}
    print(json.dumps({"engine_close": spot_claim, "market": 24557.3, "gap_pct": round((spot_claim / 24557.3 - 1) * 100, 2),
                      "gateway": r.json(), "card": {"status": items[0]["status"], "price": p.get("price"),
                                                     "stop": (p.get("detail") or {}).get("stop"),
                                                     "targets": (p.get("detail") or {}).get("targets"),
                                                     "contract": (p.get("contract") or {}).get("tradingsymbol")} if items else None}))
