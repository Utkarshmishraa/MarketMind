"""X: were 5 Oct live ideas detected in-session? received_at - event_at for 5 Oct inbox items; ideas updated_at range."""
import sqlite3, datetime as dt, collections, json
c = sqlite3.connect("file:/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3?mode=ro", uri=True)
P = lambda s: dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
rows = c.execute("select received_at, event_at, category, payload_json from notification_inbox where source='IDEAS' and event_at like '2026-10-05%'").fetchall()
lags = sorted(((P(r[0]) - P(r[1])).total_seconds() / 60, r[2], json.loads(r[3]).get("event_type"), r[1][11:16]) for r in rows)
print("5 Oct inbox items", len(lags))
for l in lags: print("  lag_min %.1f" % l[0], l[1:])
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
u = c.execute("select min(updated_at), max(updated_at), count(*) from ideas where opened_session='2026-10-05'").fetchone()
print("5 Oct ideas updated_at range", u)
first = c.execute("select min(updated_at) from ideas where opened_session<'2026-10-05' and updated_at like '2026-10-05%'").fetchone()
print("past-session ideas first written on 5 Oct at", first)
print("past-session ideas by updated date:", c.execute("select substr(updated_at,1,10), count(*) from ideas where opened_session<'2026-10-05' group by 1").fetchall())
