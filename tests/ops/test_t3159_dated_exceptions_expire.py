"""T-3159 / T-3247: a dated one-day exception in deploy/ops.conf is emptied once its day has passed.

The owner's one-day exceptions (COLLECTOR_SESSION_DEPLOY_ON, JOBS_CPUS_OFF_MARKET_ON) expire by themselves in the code,
but a past date left in the file reads as a live decision, and the next owner date would be a quiet edit of it. Every
``*_ON`` key holding a date must be empty or not yet past (IST), and the collector's words go with its date. A new date
is a new owner decision: this check only refuses a stale one, never a future one.
"""
from __future__ import annotations

import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import mm_policy as policy  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def stale_exceptions(conf: dict[str, str], today: date) -> list[str]:
    stale = []
    for key, value in conf.items():
        value = str(value or "").strip().strip('"')
        if key.endswith("_ON") and DATE.match(value) and date.fromisoformat(value) < today:
            stale.append(f"{key}={value}")
    return stale


def test_the_rule_names_a_past_date_and_leaves_today_future_and_empty_alone():
    today = date(2026, 11, 12)
    conf = {"COLLECTOR_SESSION_DEPLOY_ON": "2026-11-08", "JOBS_CPUS_OFF_MARKET_ON": "2026-11-12",
            "OTHER_ON": "", "MORNING_START": "08:00", "LATER_ON": "2026-12-01"}
    assert stale_exceptions(conf, today) == ["COLLECTOR_SESSION_DEPLOY_ON=2026-11-08"]


def test_no_expired_dated_exception_stays_in_ops_conf():
    conf = policy.load_conf(root=ROOT)
    assert stale_exceptions(conf, datetime.now(IST).date()) == [], "empty the expired one-day exceptions in deploy/ops.conf"


def test_the_collector_words_go_with_their_date():
    conf = policy.load_conf(root=ROOT)
    if not str(conf.get("COLLECTOR_SESSION_DEPLOY_ON") or "").strip():
        assert not str(conf.get("COLLECTOR_SESSION_DEPLOY_WHY") or "").strip().strip('"')
