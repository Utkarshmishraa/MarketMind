"""Agent B: share of backtest option trades whose exit/first touch falls on a later session (overnight holds)."""
import json, collections
from datetime import date
rows = [json.loads(l) for l in open('/opt/marketmind/mia/replay_lab/data/backtest/trades.jsonl')]
c = collections.Counter()
for r in rows:
    ft = r.get('first_touch_at')
    later = bool(ft) and ft[:10] > r['session']
    neither = r['outcome'] == 'NEITHER'
    fri = date.fromisoformat(r['session']).weekday() == 4
    idx = r['symbol'] in ('NIFTY', 'BANKNIFTY')
    c[(r['layer'], 'index' if idx else 'stock', 'later_session' if later else ('NEITHER(horizon)' if neither else 'same_session'))] += 1
    if idx and fri:
        c[(r['layer'], 'index-FRIDAY', r['outcome'], 'later' if later else 'same')] += 1
for k in sorted(c, key=str): print(k, c[k])
