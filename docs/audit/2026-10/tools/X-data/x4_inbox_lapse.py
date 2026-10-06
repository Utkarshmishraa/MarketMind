"""X: how did past-dated inbox rows get LAPSED, and what 'mode' do they carry (read-only)."""
import sqlite3, collections, json, datetime as dt
P = "/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3"
c = sqlite3.connect(f"file:{P}?mode=ro", uri=True)
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
def d_ist(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(IST).date().isoformat()
rows = c.execute("select event_id, received_at, event_at, status, decided_at, decision_note, history_json, payload_json from notification_inbox where source='IDEAS'").fetchall()
pd = [r for r in rows if r[2][:10] < d_ist(r[1])]
cur = [r for r in rows if r[2][:10] >= d_ist(r[1])]
print("IDEAS inbox:", len(rows), "past-dated", len(pd), "same-day", len(cur))
print("payload mode values (past-dated):", collections.Counter(json.loads(r[7]).get("mode") for r in pd))
print("payload event_type (past-dated):", collections.Counter(json.loads(r[7]).get("event_type") for r in pd))
print("decision_note (past-dated):", collections.Counter(r[5] for r in pd).most_common(5))
lagd = []
for r in pd:
    if r[4]:
        lagd.append((dt.datetime.fromisoformat(r[4].replace("Z", "+00:00")) - dt.datetime.fromisoformat(r[1].replace("Z", "+00:00"))).total_seconds())
lagd.sort()
print("seconds from received to LAPSED decision: n", len(lagd), "min", lagd[:1], "p50", lagd[len(lagd)//2] if lagd else None, "max", lagd[-1:] if lagd else None)
print("received_at range past-dated:", min(r[1] for r in pd), max(r[1] for r in pd))
print("sample history:", pd[0][6][:600])
print("same-day statuses:", collections.Counter(r[3] for r in cur))
print("idea_events at format sample:", c.execute("select at, bar_time, detected_at from idea_events limit 3").fetchall())
print("ideas payload keys sample:", list(json.loads(c.execute("select payload_json from ideas limit 1").fetchone()[0]).keys())[:60])
