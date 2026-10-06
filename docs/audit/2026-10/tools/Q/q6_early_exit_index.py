"""Agent Q, attack Q6: early-exit cause INDEX_TURNED_AGAINST with the index bars MIA actually has (NIFTY 50 token 256265:
volume 0 on every bar, A-001/C-002). Same price path twice: volume 0 (real index feed) vs volume > 0 (counterfactual).
Run: cd D:/Projects/MarketMind/mia && python ../docs/audit/2026-10/tools/Q/q6_early_exit_index.py
"""
import json, sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[5] / "mia"))
from orchestrator.ideas import early_exit  # noqa: E402
from orchestrator.ideas.series import IST, Bar  # noqa: E402

D = datetime(2026, 10, 7, 9, 15, tzinfo=IST)
ENTRY_AT = D + timedelta(minutes=60)          # 10:15
NOW = D + timedelta(minutes=125)              # 11:20


def index_bars(volume):
    out, px = [], 25000.0
    for i in range(24):                       # 09:15 .. 11:15 (5m)
        px += 6 if i < 12 else -14            # up into the entry, then a sharp turn down through VWAP
        out.append(Bar(D + timedelta(minutes=5 * i), px - 2, px + 3, px - 3, px, volume))
    return out


option = [Bar(D + timedelta(minutes=5 * i), 100, 101, 99, 100 - max(0, i - 12) * 0.6, 5000) for i in range(24)]
trade = {"sign": 1, "usign": 1, "risk": 15.0, "stop": 85.0, "entry": 100.0, "entry_at": ENTRY_AT, "ltp": 94.0,
         "initial_stop": 85.0, "key": "Q6", "symbol": "NIFTY"}
for vol in (0, 1000):
    w, skipped = early_exit.evaluate_detailed(trade, option, {"now": NOW, "index_bars": index_bars(vol),
                                                              "underlying_bars": index_bars(vol), "quiet": False})
    print(json.dumps({"index_volume": vol, "warnings": [x["id"] for x in w],
                      "INDEX_TURNED_AGAINST": early_exit.INDEX_AGAINST in [x["id"] for x in w],
                      "not_evaluated": skipped}, default=str))
