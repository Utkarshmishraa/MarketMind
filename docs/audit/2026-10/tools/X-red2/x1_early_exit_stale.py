"""Red team 2, attack X1: early-exit warnings on STALE inputs (quote and bars). Pure calls, no I/O, no services.
Run: cd D:/Projects/MarketMind/mia && python ../docs/audit/2026-10/tools/X-red2/x1_early_exit_stale.py
X1a: the /monitor row says quote_stale=True (Tracker sync 900 s old) with an ltp 1.0 above the stop -> NEAR_STOP warning
     is produced from that stale ltp (_annotate_one / trade_from never read quote_stale).
X1b: the bar cache stopped at 10:00 (feed died); now 14:00 -> VWAP/EMA reclaim fires from a 4-hour-old bar; the
     warning is stamped at=now and filed once forever (PRIMARY KEY position_key, cause).
X1c: the same position, live ltp moved well away from the stop: no warning (control).
"""
import json, sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[5] / "mia"))
from orchestrator.ideas import early_exit  # noqa: E402
from orchestrator.ideas.series import IST, Bar  # noqa: E402

cfg = early_exit.load_config()
D = datetime(2026, 10, 7, 9, 15, tzinfo=IST)


def row(ltp, stale):
    return {"key": "P1", "position_id": "P1", "name": "RELIANCE", "tradingsymbol": "RELIANCE", "kind": "EQUITY",
            "side": "BUY", "quantity": 10, "avg_price": 100.0, "stop": 90.0, "current_stop": None, "trailing_stop": None,
            "ltp": ltp, "quote_stale": stale, "quote_age_seconds": 900 if stale else 3, "status": "OPEN", "closing": False,
            "opened_at": (D + timedelta(minutes=10)).isoformat(), "targets": [110, 120], "alerts": []}


# X1a: bars fresh and falling; stale ltp 91 (1.0 above the 90 stop = 10% of risk)
falling = [Bar(D + timedelta(minutes=5 * i), 100 - i * .3, 100 - i * .3 + .2, 100 - i * .3 - .5, 100 - i * .3 - .3, 1000)
           for i in range(20)]
now_a = D + timedelta(minutes=101)
for stale, ltp in ((True, 91.0), (False, 99.0)):
    w, s = early_exit.evaluate_detailed(row(ltp, stale), falling, {"now": now_a, "cfg": cfg, "quiet": False})
    print(json.dumps({"case": "X1a" if stale else "X1c-control", "quote_stale": stale, "ltp_used": ltp,
                      "warnings": [(x["id"], x["severity"], x["reason"][:90]) for x in w]}))

# X1b: bars up to 10:00 only (cache frozen); the last closed bar dips back below VWAP and EMA20; now = 14:00
bars = [Bar(D + timedelta(minutes=5 * i), 100 + i, 101 + i, 99.5 + i, 100.8 + i, 1000) for i in range(8)]
bars.append(Bar(D + timedelta(minutes=40), 107, 107, 100, 100.5, 3000))     # 09:55 bar closes back through VWAP/EMA
now_b = D + timedelta(hours=4, minutes=45)                                   # 14:00 IST
r = row(104.0, False)
r["opened_at"] = (D + timedelta(minutes=30)).isoformat()                     # entered 09:45
w, s = early_exit.evaluate_detailed(r, bars, {"now": now_b, "cfg": cfg, "quiet": False})
print(json.dumps({"case": "X1b", "now": now_b.isoformat(), "last_bar_open": bars[-1].ts.isoformat(),
                  "warnings": [(x["id"], x["at"], x["reason"][:110]) for x in w], "not_evaluated": s}))
print("annotate reads quote_stale:", "quote_stale" in Path(early_exit.__file__).read_text(encoding="utf-8"))
