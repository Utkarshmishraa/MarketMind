"""Seeded synthetic personal closed-trade rows (T-353c) for analytics tests. NOT real trades; no broker data.

Rows have the Tracker `_closed_view` shape. Patterns with known answers can be injected:
  * revenge:   after a losing exit, an entry 10 min later with 3x the usual lots;
  * opening:   entries at 09:16 IST;
  * oversize:  occasional 4x-lot trades.
Same seed -> identical rows (determinism test checks a sha256 of the JSON).
"""
from __future__ import annotations

import json
import random
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256

IST = timezone(timedelta(hours=5, minutes=30))


def _row(i: int, entry: datetime, hold_min: float, gross: float, costs: float | None, lots: int,
         underlying: str = "NIFTY", option_type: str = "CE", r: float | None = None) -> dict:
    exit_ = entry + timedelta(minutes=hold_min)
    return {"id": f"SYN{i:04d}", "source": "SYNTHETIC", "tradingsymbol": f"{underlying}SYN{option_type}", "kind": "OPTION",
            "underlying": underlying, "option_type": option_type, "side": "BUY", "product": "NRML",
            "entry_at": entry.astimezone(timezone.utc).isoformat(), "exit_at": exit_.astimezone(timezone.utc).isoformat(),
            "gross_pnl": round(gross, 2), "costs": None if costs is None else {"total": round(costs, 2)},
            "net_pnl": None if costs is None else round(gross - costs, 2), "r_multiple": r, "lots": lots,
            "quantity": lots * 75, "lot_size": 75, "hold_minutes": hold_min,
            "expiry": (entry.date() + timedelta(days=(3 - entry.weekday()) % 7)).isoformat()}


def generate(seed: int = 7, days: int = 30, start: date = date(2026, 8, 3), revenge: bool = False,
             opening: bool = False, oversize: bool = False) -> list[dict]:
    rng = random.Random(seed)
    rows, i, d = [], 0, start
    sessions = 0
    while sessions < days:
        if d.weekday() < 5:
            sessions += 1
            t = datetime(d.year, d.month, d.day, 9, 30, tzinfo=IST) + timedelta(minutes=rng.randrange(0, 60))
            for _ in range(rng.randrange(1, 4)):
                lots = 4 if oversize and rng.random() < 0.15 else rng.choice([1, 1, 2])
                gross = rng.gauss(150, 900) * lots
                if opening and rng.random() < 0.3:
                    t = datetime(d.year, d.month, d.day, 9, 16, tzinfo=IST)
                    gross = -abs(gross)
                hold = rng.choice([5, 12, 25, 40, 70])
                rows.append(_row(i, t, hold, gross, 45.0 * lots, lots, rng.choice(["NIFTY", "BANKNIFTY"]),
                                 rng.choice(["CE", "PE"]), round(gross / (600 * lots), 2)))
                i += 1
                exit_ = t + timedelta(minutes=hold)
                if revenge and gross < 0 and exit_.hour < 14:
                    rt = exit_ + timedelta(minutes=10)
                    rows.append(_row(i, rt, 15, -abs(rng.gauss(900, 200)) * 3, 135.0, 3, "NIFTY", "PE", -1.2))
                    i += 1
                    exit_ = rt + timedelta(minutes=15)
                t = exit_ + timedelta(minutes=rng.randrange(20, 90))
                if t.hour >= 15:
                    break
        d += timedelta(days=1)
    return rows


def digest(rows: list[dict]) -> str:
    return sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
