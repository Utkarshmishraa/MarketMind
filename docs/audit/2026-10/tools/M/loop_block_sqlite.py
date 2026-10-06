"""M-003 reproduction: sync SQLite calls made directly inside `async def` stall the whole event loop while another
connection (any process: batch job, session_bundle, a to_thread writer) holds the write lock.
Real orchestrator.ideas.store.IdeaStore on a TEMP database (no service touched). argv[1] = path to extracted mia/ ; argv[2] = lock seconds.
Measures the worst gap of a 50 ms heartbeat coroutine (stands in for every other request, the decision scheduler, SSE) while a
coroutine calls IdeaStore.inbox.accept() exactly like orchestrator/api.py deliver_outbox does (line 149) and
ideas/service.py:_post_index_plan does (line 659)."""
import asyncio, sqlite3, sys, tempfile, time, threading, os
sys.path.insert(0, sys.argv[1]); HOLD = float(sys.argv[2]) if len(sys.argv) > 2 else 4.0
from pathlib import Path
from orchestrator.ideas.store import IdeaStore
tmp = Path(tempfile.mkdtemp()) / "t.sqlite3"
store = IdeaStore(tmp, "LIVE"); store.initialize()
def hold_lock():                     # another writer (another process in production) holds the WAL write lock
    c = sqlite3.connect(tmp, timeout=30); c.execute("BEGIN IMMEDIATE"); time.sleep(HOLD); c.rollback(); c.close()
async def main():
    gaps, stop = [], False
    async def heartbeat():
        last = time.monotonic()
        while not stop:
            await asyncio.sleep(0.05); now = time.monotonic(); gaps.append(now - last - 0.05); last = now
    hb = asyncio.create_task(heartbeat()); await asyncio.sleep(0.3)
    threading.Thread(target=hold_lock, daemon=True).start(); await asyncio.sleep(0.2)
    t = time.monotonic()
    store.inbox.accept(event_id="E1", source="IDEAS", category="TRADE", title="t", message="m", payload={"a": 1})   # sync, on the loop
    took = time.monotonic() - t
    await asyncio.sleep(0.2); stop = True; await hb
    print(f"writer lock held {HOLD:.1f}s; inbox.accept() blocked the loop for {took:.2f}s; worst heartbeat gap {max(gaps):.2f}s")
asyncio.run(main())
