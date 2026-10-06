"""X: quantify past-dated rows in the LIVE store and whether they reached the inbox (read-only)."""
import sqlite3, collections, json
P = "/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3"
c = sqlite3.connect(f"file:{P}?mode=ro", uri=True)
q = lambda s: c.execute(s).fetchall()
print("idea_events detected_at null/notnull:", q("select sum(detected_at is null), sum(detected_at is not null), sum(bar_time is null) from idea_events"))
print("idea_events by date(at) x detected-date:", q("select substr(at,1,10) d, substr(detected_at,1,10) dd, count(*) from idea_events group by 1,2 order by 1,2"))
# past-dated: bar_time/at session date earlier than detection date (detected_at in UTC: compare IST date)
rows = q("select event_id, idea_id, type, at, bar_time, detected_at from idea_events")
import datetime as dt
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
def d_ist(s):
    if not s: return None
    t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    if t.tzinfo is None: return None
    return t.astimezone(IST).date().isoformat()
past = [r for r in rows if r[5] and d_ist(r[5]) and (r[4] or r[3]) and (r[4] or r[3])[:10] < d_ist(r[5])]
print("events with no detected_at:", sum(1 for r in rows if not r[5]))
print("past-dated events (event session date < IST detection date):", len(past), collections.Counter((p[3][:10], d_ist(p[5])) for p in past).most_common(30))
print("past-dated by type:", collections.Counter(p[2] for p in past))
lag = [ (dt.datetime.fromisoformat(r[5].replace('Z','+00:00')) - dt.datetime.fromisoformat((r[4] or r[3]).replace('Z','+00:00'))).total_seconds() for r in rows if r[5] and (r[4] or r[3]) and 'T' in (r[4] or r[3])]
lag.sort()
if lag: print("detected - bar_time seconds: n", len(lag), "min", lag[0], "p50", lag[len(lag)//2], "p95", lag[int(.95*len(lag))], "neg count", sum(x < 0 for x in lag))
print("ideas opened_session counts:", q("select opened_session, count(*) from ideas group by 1 order by 1"))
# inbox
print("inbox cols sample sources:", q("select source, category, test, count(*) from notification_inbox group by 1,2,3"))
inb = q("select event_id, received_at, event_at, source, category, status, test, payload_json from notification_inbox")
pi = [r for r in inb if r[1] and r[2] and r[2][:10] < d_ist(r[1])]
print("inbox rows:", len(inb), "past-dated (event_at date < IST received date):", len(pi))
print("  by (event date, received date, status):", collections.Counter((r[2][:10], d_ist(r[1]), r[5]) for r in pi).most_common(40))
print("  by source/category:", collections.Counter((r[3], r[4]) for r in pi))
print("  forwarded/decided among past-dated:", q("select count(*) from notification_inbox where forwarded_at is not null"), collections.Counter(r[5] for r in pi))
keys = collections.Counter()
for r in inb:
    try:
        p = json.loads(r[7] or "{}")
        for k in p: keys[k] += 1
    except Exception: pass
print("inbox payload keys:", keys.most_common(60))
print("delivery_outbox:", q("select count(*) from delivery_outbox"), "forwarding_state:", q("select * from forwarding_state"))
