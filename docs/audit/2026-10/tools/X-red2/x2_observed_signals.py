"""Red team 2, attack X2: observed-signals board on sparse / frozen prices. Temp SQLite, fake ltp_fetch, no services.
Run: cd D:/Projects/MarketMind/mia && python ../docs/audit/2026-10/tools/X-red2/x2_observed_signals.py
X2a gap: samples at 10:01 (entry), then the board is not polled until 10:40; truth path hit the stop at 10:20 and
    recovered to +1.2R by 10:40. Board: R1_HIT, stopped False, partial False (only a late FIRST sample is flagged).
X2b frozen feed: the engine's price.ltp is the last tick (engine /indicators returns ltp without tick age; as_of=now).
    The board stamps each repeat of the frozen price with the Orchestrator clock: price_at = now, no 'stale' flag.
"""
import asyncio, json, sqlite3, sys, tempfile
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[5] / "mia"))
from orchestrator import observed_signals as osg  # noqa: E402

IST = osg.IST
DAY = datetime(2026, 10, 7, tzinfo=IST)


class Live:
    def __init__(self, path):
        self.path = path

    def connect(self):
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        return c


def make_store():
    p = Path(tempfile.mkdtemp()) / "live.db"
    with sqlite3.connect(p) as c:
        c.execute("CREATE TABLE engine_signals (signal_id TEXT, session TEXT, status TEXT, bar_open TEXT, symbol TEXT,"
                  " side TEXT, payload_json TEXT, received_at TEXT)")
        payload = {"trigger_bar": {"ts_open": "2026-10-07T09:55:00+05:30"}, "trigger_close": 100.0, "invalidation": 98.0,
                   "conditions": []}
        c.execute("INSERT INTO engine_signals VALUES (?,?,?,?,?,?,?,?)",
                  ("S1", "2026-10-07", "observed", "2026-10-07T09:55:00+05:30", "INFY", "CE", json.dumps(payload),
                   "2026-10-07T10:00:01+05:30"))
    return Live(p)


async def scenario(times_prices, label):
    clock = {"now": None}
    price = {"v": None}

    async def fetch(sym):
        return price["v"], None
    obs = osg.ObservedSignals(make_store(), clock=lambda: clock["now"], ltp_fetch=fetch)
    out = None
    for t, p in times_prices:
        clock["now"], price["v"] = t, p
        osg.MEMO_SECONDS = 0
        out = await obs.view("2026-10-07")
    s = out["signals"][0]
    tr = s["tracking"] or {}
    print(json.dumps({"case": label, "status": s["status"], "stopped": tr.get("stopped"), "partial": tr.get("partial"),
                      "price_now": tr.get("price_now"), "price_at": tr.get("price_at"), "stale": tr.get("stale"),
                      "samples": tr.get("samples"), "engine": out["engine"]}))


# X2a: polled at 10:01 (100.2) and 10:40 (102.4 = +1.2R); the unseen 10:20 low was 97.5 (stop 98)
asyncio.run(scenario([(DAY.replace(hour=10, minute=1), 100.2), (DAY.replace(hour=10, minute=40), 102.4)], "X2a-gap"))
# X2b: feed froze at 100.5 at 10:05; the engine keeps answering 100.5 until 13:00
asyncio.run(scenario([(DAY.replace(hour=10, minute=1) + timedelta(minutes=20 * i), 100.5) for i in range(9)], "X2b-frozen"))
