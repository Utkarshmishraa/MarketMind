"""M-005 measurement: server cost of ONE GET /api/orchestrator/monitor (orchestrator/ideas/monitor.py build_monitor), which runs entirely
as synchronous SQLite + JSON work on the event loop (it is `async def` but all store calls are sync) and is polled by TWO scripts per tab
(alerts-fx.js and ideas-view.js, 15 s each). Temp DB, real IdeaStore/Inbox/build_monitor, synthetic inbox rows. argv: mia_dir pending alert_only"""
import asyncio, sys, tempfile, time, json
sys.path.insert(0, sys.argv[1]); PEND = int(sys.argv[2]); ALERTS = int(sys.argv[3])
from pathlib import Path
from orchestrator.ideas.store import IdeaStore
from orchestrator.ideas import monitor
from orchestrator.inbox import ALERT_ONLY
tmp = Path(tempfile.mkdtemp()) / "t.sqlite3"; store = IdeaStore(tmp, "LIVE"); store.initialize()
payload = {"event_type": "X", "idea_id": "i", "contract": {"tradingsymbol": "RELIANCE26OCT1400CE"}, "evidence": {"k": "v" * 1500}}
with store.inbox.connect() as c:
    for i in range(PEND):
        store.inbox.accept_in(c, event_id=f"P{i}", source="IDEAS", category="OPTION_IDEA", title="t", message="m" * 400, payload={**payload, "n": i}, symbol="RELIANCE", event_at="2026-10-06T10:00:00+05:30")
    for i in range(ALERTS):
        store.inbox.accept_in(c, event_id=f"A{i}", source="ORCHESTRATOR", category="PERSONAL_TRADE", title="t", message="m" * 300, payload={**payload, "n": i}, symbol="X", event_at="2026-10-06T10:00:00+05:30", status=ALERT_ONLY)
async def annotate(items): return None
async def once():
    t = time.perf_counter(); await monitor.build_monitor(store, None, (None, None), annotate); return time.perf_counter() - t
runs = [asyncio.run(once()) for _ in range(5)]
print(f"pending={PEND} alert_only={ALERTS}: build_monitor {1000*min(runs):.0f}-{1000*max(runs):.0f} ms per call (sync on the loop). 2 pollers x 4/min/tab = 8 calls/min/tab -> {8*sum(runs)/len(runs):.1f} s of loop time per minute per tab")
