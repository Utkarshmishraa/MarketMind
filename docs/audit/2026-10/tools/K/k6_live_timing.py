"""Agent K / k6: when were LIVE-store events actually received (inbox received_at) vs their stamped time (event_at)."""
import sqlite3, json, collections
from datetime import datetime
c = sqlite3.connect("file:/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3?mode=ro", uri=True)
print("inbox by event day -> received day:")
for r in c.execute("select substr(event_at,1,10), substr(received_at,1,10), count(*) from notification_inbox where source != 'REPLAY' group by 1,2 order by 1"):
    print("  ", r)
print("LIVE ideas: opened_session -> first inbox received day")
types = dict(c.execute("select event_id, type from idea_events").fetchall())
rows = c.execute("select event_id, event_at, received_at, category, source, symbol, title from notification_inbox where event_at like '2026-10-05%'").fetchall()
lag = collections.defaultdict(list)
future = []
for eid, ea, ra, cat, src, sym, title in rows:
    t = types.get(eid, "?")
    d = (datetime.fromisoformat(ra) - datetime.fromisoformat(ea)).total_seconds()
    lag[(src, cat, t)].append(d)
    if d < 0:
        future.append((sym, t, ea[11:19], ra, round(d)))
for k, v in sorted(lag.items()):
    v.sort()
    print("  5Oct", k, "n", len(v), "min", round(v[0]), "median", round(v[len(v)//2]), "max", round(v[-1]), "negative", sum(x < 0 for x in v))
print("events RECEIVED BEFORE their stamped time (future-stamped), 5 Oct:", len(future))
for f in future[:25]:
    print("  ", f)
print("5 Oct live idea payload config/algorithm versions:")
cv = collections.Counter()
for (p,) in c.execute("select payload_json from ideas where opened_session='2026-10-05'"):
    j = json.loads(p); cv[(j.get("config_version"), j.get("algorithm_version"))] += 1
print("  ", dict(cv))
print("voided events:", c.execute("select type, void_reason, count(*) from idea_events where void_reason is not null group by 1,2").fetchall())
