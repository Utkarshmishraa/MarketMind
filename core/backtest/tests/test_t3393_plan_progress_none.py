"""T-3393 follow-up (12 Nov 2026 22:10): `fetch --only futures_continuous --plan` crashed in backfill_progress because the
continuous rows carry already_complete None. Fails on the old code (TypeError int + None)."""
from backtest.core.cli import backfill_progress


def test_a_plan_row_without_a_complete_count_counts_as_none_complete():
    plan = {"rows": [{"kind": "futures_continuous", "symbols": 4, "already_complete": None, "requests": 8},
                     {"kind": "day", "symbols": 2, "already_complete": 2, "requests": 0}],
            "rate_limit_per_second": 2.5}
    out = backfill_progress(plan, 60)
    assert out["series_total"] == 6 and out["series_complete"] == 2 and out["requests_remaining"] == 8
