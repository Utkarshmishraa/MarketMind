"""Agent K inventory: read-only listing of live/replay stores (sqlite mode=ro)."""
import sqlite3, sys
DBS = {
 "orch": "/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3",
 "replay": "/opt/marketmind/mia/replay_lab/data/replay.sqlite3",
 "engine": "/opt/marketmind/mia/replay_lab/data/market_minds/state/engine.sqlite3",
}
for name, path in DBS.items():
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    tabs = [r[0] for r in c.execute("select name from sqlite_master where type='table' order by name")]
    print("==", name, path)
    for t in tabs:
        try:
            n = c.execute(f'select count(*) from "{t}"').fetchone()[0]
        except Exception as e:
            n = e
        cols = [r[1] for r in c.execute(f'pragma table_info("{t}")')]
        print(f"  {t} n={n} cols={cols[:14]}")
