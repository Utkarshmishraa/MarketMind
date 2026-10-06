"""Agent F: does staged.find_breakout_at (live fast pass on 'today's closed 1m bars') treat the FORMING 5-minute
bucket as complete and stamp the event at a time later than 'now'? Also: live vs full-day replay divergence."""
import sys
from datetime import datetime, timedelta

sys.path.insert(0, r"D:\Projects\MarketMind\mia")
from orchestrator.ideas.series import IST, Bar  # noqa: E402
from orchestrator.ideas.equity import DailyContext  # noqa: E402
from orchestrator.ideas import staged  # noqa: E402

D = datetime(2026, 10, 1, 9, 15, tzinfo=IST)
prev = DailyContext("X", D.date() - timedelta(days=1), 100, 101, 99, 100, 1e6, 100, 100, 100, 100, 50, 1.0, 0, 1.0,
                    1e6, 100.0, 101, 101, 101, 99, 99, 99, 101, 0.0, 300)
bars = []
px = 100.0
for i in range(0, 60):                       # 09:15 .. 10:14, quiet, below PDH 101
    bars.append(Bar(D + timedelta(minutes=i), px, px + 0.05, px - 0.05, px, 1000))
# 10:15 and 10:16 closed minutes: a spike above PDH with big volume; minutes 10:17-10:19 of that bucket not yet formed
bars.append(Bar(D + timedelta(minutes=60), 100.0, 102.0, 100.0, 101.9, 40000))
bars.append(Bar(D + timedelta(minutes=61), 101.9, 102.2, 101.8, 102.1, 40000))
now = D + timedelta(minutes=62)              # 10:17:00 IST: only 10:15 and 10:16 are closed
params = {"earliest": "09:45", "at_volume_ratio": 3.0}
res = staged.find_breakout_at(prev, bars, "CE", params)
print("now (live pass clock):", now.strftime("%H:%M"))
print("find_breakout_at ->", (res[0].strftime("%H:%M"), res[1]) if res else None)
if res and res[0] > now:
    print("CONFIRMED: event stamped", res[0].strftime("%H:%M"), "after the pass clock", now.strftime("%H:%M"),
          "and decided on a 2-of-5-minute (forming) bucket")
# full-day replay: the rest of the bucket fades back below the bucket's prior extreme
full = bars + [Bar(D + timedelta(minutes=62 + k), 102.1, 102.1, 100.5, 100.6, 1000) for k in range(3)]
res2 = staged.find_breakout_at(prev, full, "CE", params)
print("replay on the completed bucket ->", (res2[0].strftime("%H:%M"), res2[1]) if res2 else None,
      "(live and replay disagree)" if (res2 is None) != (res is None) or (res and res2 and res2[1] != res[1]) else "")
