"""M-002 reproduction (a): ledger commit and alert filing are two separate transactions (early_exit.record). If filing the alert raises
anything other than ValueError (e.g. sqlite3.OperationalError 'database is locked' after the 30 s busy timeout, disk full), the cause is
already marked as fired (INSERT OR IGNORE committed) and the NEXT evaluation returns first=False -> the alert is never filed.
Real orchestrator.ideas.early_exit on a temp DB. argv[1] = extracted mia/ dir."""
import sys, sqlite3, tempfile
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from orchestrator.ideas import early_exit as ee
from orchestrator.ideas.store import IdeaStore
from orchestrator.tests.test_early_exit import row, FALLING, ctx, at
store = IdeaStore(Path(tempfile.mkdtemp()) / "o.sqlite3", "LIVE"); store.initialize(); ee.ensure_schema(store)
trade = ee.trade_from(row(8.6), {"option_type": "CE"}); warning = ee.evaluate(trade, FALLING, ctx("10:15"))[0]
real = store.inbox.accept
def boom(**k): raise sqlite3.OperationalError("database is locked")
store.inbox.accept = boom
try: ee.record(store, trade, warning, at("10:15"))
except Exception as e: print("1st evaluation: exception escapes record():", type(e).__name__, e, "(annotate_positions swallows it as 'evaluation failed')")
store.inbox.accept = real
print("2nd evaluation, DB healthy again: record() returned", ee.record(store, trade, warning, at("10:20")))
print("ledger rows:", len(ee.history(store, "p1")), "| alerts in the feed:", len(store.inbox.select(statuses=["ALERT_ONLY"], limit=50)))
