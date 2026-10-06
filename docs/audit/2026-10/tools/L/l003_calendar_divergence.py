"""L-003: the same exchange calendar (mia/config/market_calendar.json) is interpreted by independent parsers that
disagree. Run: PYTHONPATH=<checkout>/mia python l003_calendar_divergence.py
Compares, for chosen instants, whether each component thinks the market is OPEN."""
from datetime import datetime, timezone, timedelta
import json, pathlib
IST = timezone(timedelta(hours=5, minutes=30))

from orchestrator.session import MarketSessionEngine, MarketSession
from signal_engine.service import session_open as engine_open, load_calendar
from insight_data.chain import market_session as insight_session
from trade_tracker.personal_trades import market_open as tracker_open, PersonalConfig

cal = load_calendar()
cfg = PersonalConfig()
orch = MarketSessionEngine()

cases = {
 "normal Tue 11:00 (2026-10-06)": datetime(2026, 10, 6, 11, 0, tzinfo=IST),
 "exchange holiday Tue 11:00 (2026-10-20)": datetime(2026, 10, 20, 11, 0, tzinfo=IST),
 "special session, times pending Sun 18:30 (2026-11-08)": datetime(2026, 11, 8, 18, 30, tzinfo=IST),
 "weekday 2027-01-05 11:00 (calendar year 2026 only)": datetime(2027, 1, 5, 11, 0, tzinfo=IST),
 "exactly 15:30:00 (2026-10-06)": datetime(2026, 10, 6, 15, 30, 0, tzinfo=IST),
 "15:29:59 (2026-10-06)": datetime(2026, 10, 6, 15, 29, 59, tzinfo=IST),
 "09:00 pre-open (2026-10-06)": datetime(2026, 10, 6, 9, 0, tzinfo=IST),
}
print(f"{'instant':58} {'orchestrator':14} {'signal_engine':14} {'insight_data':14} {'tracker':10}")
for label, t in cases.items():
    o = orch.current_session(t).value
    e = engine_open(t, cal)
    i = insight_session(t)["session_state"]
    k, why = tracker_open(t, cfg)
    print(f"{label:58} {o:14} {str(e):14} {i:14} {why:10}")

# an unreadable / missing calendar
class Empty: pass
print("\nunreadable calendar (cal={}):")
t = datetime(2026, 10, 6, 11, 0, tzinfo=IST)
print("  signal_engine session_open ->", engine_open(t, {}))
import insight_data.chain as ch
orig = ch.CONFIG_DIR
ch.CONFIG_DIR = pathlib.Path("/nonexistent")
print("  insight_data market_session ->", ch.market_session(t)["session_state"], "(fail-OPEN if OPEN)")
ch.CONFIG_DIR = orig
