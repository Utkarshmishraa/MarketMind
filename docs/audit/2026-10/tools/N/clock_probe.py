"""Agent N: do risk tests depend on the wall clock? Patches the `datetime` name inside orchestrator.risk (the engine's own
clock: RiskContext.now default, _today, record_trade_*), then runs the risk test files at several fake IST times.
Usage (cwd = <archive>/mia): python clock_probe.py HH:MM [files...]   (fake time = today's IST date at HH:MM)
Prints pytest's summary line. Throwaway; production untouched."""
import sys
from datetime import datetime as _dt, timedelta, timezone

hh, mm = sys.argv[1].split(":")
IST = timezone(timedelta(hours=5, minutes=30))
FIXED = _dt(2026, 10, 6, int(hh), int(mm), tzinfo=IST)


class _Meta(type):
    def __instancecheck__(cls, obj):
        return isinstance(obj, _dt)


class FakeDT(_dt, metaclass=_Meta):
    @classmethod
    def now(cls, tz=None):
        return FIXED.astimezone(tz) if tz else FIXED.astimezone(timezone.utc).replace(tzinfo=None)


import orchestrator.risk as risk  # noqa: E402
risk.datetime = FakeDT
import pytest  # noqa: E402

files = sys.argv[2:] or ["orchestrator/tests/test_risk_entry_evidence.py", "orchestrator/tests/test_daily_risk_state.py",
                         "orchestrator/tests/test_stock_risk.py", "orchestrator/tests/test_t220_index_risk.py",
                         "orchestrator/tests/test_risk_today.py", "orchestrator/tests/test_review_regressions.py"]
sys.exit(pytest.main([*files, "-q", "-p", "no:cacheprovider", "-W", "ignore", "--no-header"]))
