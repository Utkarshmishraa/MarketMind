import json, sqlite3, collections
c = sqlite3.connect("file:/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3?mode=ro", uri=True)
print("ideas updated_at 5 Oct (UTC hour):", c.execute("select substr(updated_at,1,13), count(*) from ideas where opened_session='2026-10-05' group by 1").fetchall())
print("inbox received 5Oct-session items:", c.execute("select substr(received_at,1,13), count(*) from notification_inbox where event_at like '2026-10-05%' group by 1").fetchall())
print("decisions by UTC hour 5 Oct:", c.execute("select substr(created_at,1,13), count(*) from decisions where created_at like '2026-10-05%' group by 1").fetchall())
print("op events ideas 5 Oct by hour:", c.execute("select substr(timestamp,1,13), count(*) from operational_events where timestamp like '2026-10-05%' and (event like '%idea%' or service like '%idea%') group by 1").fetchall()[:30])
print("op event names sample:", c.execute("select service, event, count(*) from operational_events where timestamp like '2026-10-05T0%' group by 1,2 order by 3 desc limit 25").fetchall())
L = "/opt/marketmind/mia/replay_lab/data/live_sessions/2026-10-05/session_log.jsonl"
rows = [json.loads(l) for l in open(L)]
print("session_log rows", len(rows), "keys", collections.Counter(tuple(sorted(r))[:8] for r in rows).most_common(3))
print(rows[0]); print(rows[len(rows)//2]); print(rows[-1])
