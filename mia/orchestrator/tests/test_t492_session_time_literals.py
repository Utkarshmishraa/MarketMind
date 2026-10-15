"""T-492: exchange session times come from config/session_schedule.yaml (market_schedule), never a new literal in the
services. This is a ratchet: every literal that exists today is listed with its reason and count; a new one (or a
changed count) fails. Research and replay tools (replay_lab) are out of scope: they are offline studies, not services.

Reasons in the allowlist:
  ANCHOR  - Kite candles are 09:15-anchored; used as a bucket anchor or as the start of a history fetch range
  FALLBACK- only when the schedule has no answer, and the fallback errs on the safe side (more caution, not less)
  RULE    - a strategy rule window (an idea family's own parameter), not an exchange time
  DEFAULT - an overridable default of a configured value (env / settings)
"""
from __future__ import annotations

import re
from pathlib import Path

MIA = Path(__file__).resolve().parents[2]
SCOPE = ["orchestrator", "signal_engine", "insight_data", "trade_tracker", "batch_scheduler", "data_quality",
         "strategy_lab", "athena/app/ai/src"]
LITERAL = re.compile(r"""["'](?:0?9:(?:00|08|15|30)|15:(?:15|20|25|30|35|40))["']|"""
                     r"""time\(\s*(?:9|15)\s*,\s*(?:0|8|15|20|25|30|35|40)\s*\)""")

ALLOWED = {   # path relative to mia/ -> (count, reason)
    "orchestrator/ideas/service.py": (6, "ANCHOR: history fetch range starts (daily, 21-day, 7-day) and the staged pass's bar anchor; RULE: the NIFTY 09:30 opening-range plan (2)"),
    "orchestrator/ideas/levels.py": (1, "ANCHOR: daily history fetch start"),
    "orchestrator/ideas/picks.py": (1, "FALLBACK: session-open estimate only while the signal engine is unreachable"),
    "orchestrator/ideas/staged.py": (2, "RULE: opening-range bar >= 09:20; docstring names the removed literal"),
    "orchestrator/session.py": (1, "FALLBACK: expiry-day caution window start when the schedule has no open time (more caution)"),
    "orchestrator/signal_router.py": (1, "RULE: observe-only engine window from 09:30 (strategy parameter)"),
    "orchestrator/nifty_context.py": (1, "RULE: notice time for the INDEX frozen window (comment names the schedule source)"),
    "signal_engine/bars.py": (1, "ANCHOR: 09:15 bucket anchor of every schedule era"),
    "signal_engine/scanner.py": (1, "ANCHOR: same anchor as bars.py"),
    "signal_engine/service.py": (1, "ANCHOR: a tick before 09:15 is pre-open (bucket anchor)"),
    "insight_data/chain.py": (1, "ANCHOR: history fetch range start"),
    "insight_data/options.py": (1, "FALLBACK: expiry instant when the schedule has no row (index options settle at the close)"),
    "batch_scheduler/jobs.py": (2, "DEFAULT: live_window_start_ist setting default"),
    "batch_scheduler/loop.py": (1, "DEFAULT: recorder stop, mirrors the recorder's --stop"),
    "data_quality/validate.py": (1, "ANCHOR: candle bucket anchor for validation"),
    "strategy_lab/strategies.py": (1, "ANCHOR: the first bar of a session must be the 09:15 bar"),
    "athena/app/ai/src/controllers/session_controller.py": (1, "DEFAULT: SESSION_RECORDER_STOP_IST default"),
    "athena/app/ai/src/services/market_state_service.py": (1, "RULE: pre-open label from 09:00"),
}


def literal_counts() -> dict[str, int]:
    out = {}
    for scope in SCOPE:
        for path in (MIA / scope).rglob("*.py"):
            rel = path.relative_to(MIA).as_posix()
            if "/tests/" in f"/{rel}" or rel.endswith("conftest.py"):
                continue
            n = len(LITERAL.findall(path.read_text(encoding="utf-8")))
            if n:
                out[rel] = n
    return out


def test_no_new_session_time_literal_in_the_services():
    found = literal_counts()
    new = {p: n for p, n in found.items() if p not in ALLOWED}
    changed = {p: (n, ALLOWED[p][0]) for p, n in found.items() if p in ALLOWED and n != ALLOWED[p][0]}
    assert not new, f"session times must come from market_schedule (config/session_schedule.yaml): {new}"
    assert not changed, f"literal count changed (found, allowed): {changed}; update ALLOWED with the reason"


def test_the_allowlist_has_no_stale_entries():
    found = literal_counts()
    assert not [p for p in ALLOWED if p not in found], "a literal was removed: delete its ALLOWED entry"
