"""Red team 2, attack X3: picks lifecycle quote freshness asymmetry. Pure calls on the real picks.yaml/risk.yaml/ideas.yaml.
Run: cd D:/Projects/MarketMind/mia && python ../docs/audit/2026-10/tools/X-red2/x3_picks_tick_age.py
The same frozen quote (ltp 1003 beyond the 1000 trigger, last closed 5m bar 1002.5) arrives two ways:
 (a) from the scanner top list with tick_age_s=900 -> STALE_QUOTE, no state change (correct);
 (b) from the /indicators lookup path, which picks.py:902-904 builds with "tick_age_s": None -> refresh_row treats
     None as fresh (picks.py:346) -> TRIGGERED at the frozen price. /indicators itself carries no tick age
     (signal_engine/service.py:831 copies only ltp/pdc/...; as_of is the engine clock).
"""
import json, sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[5] / "mia"))
from orchestrator.ideas import picks  # noqa: E402
from orchestrator.ideas.series import IST  # noqa: E402

cfg = picks.load_config()
now = datetime(2026, 10, 7, 10, 30, tzinfo=IST)
src = {"symbol": "ABC", "name": "ABC Ltd", "side": "BUY", "trigger": {"kind": "PDH", "level": 1000.0},
       "levels": {"entry": 1000.0, "stop": 980.0, "targets": [1030.0, 1050.0]}, "atr": 20.0, "fno": False,
       "family": "PULLBACK"}
for label, live in (("a-scanner-row-tick_age_900", {"ltp": 1003.0, "tick_age_s": 900, "closed5": 1002.5}),
                    ("b-indicators-lookup-tick_age_None", {"ltp": 1003.0, "tick_age_s": None, "closed5": 1002.5})):
    state = picks.new_state("2026-10-07")
    row = picks.new_row(src, now)
    state["rows"][row["key"]] = row
    picks.refresh_row(row, live, None, cfg)
    picks.advance_row(state, row, live, now, cfg)
    print(json.dumps({"case": label, "status": row["status"], "blocked_by": row["blocked_by"],
                      "triggered_price": row["triggered_price"], "events": [e["event"] for e in state["events"]]}))
