"""T-887 (owner 16 Oct 2026: no personal rules, a market standard application): the settings registry must not
describe a 1R, a daily budget, a risk percent, a capital cap, a trades-per-day limit or a cooldown as a live setting.
The guardrails.yaml keys still exist (null, enabled false), so their entries stay for the R-091 guard but say the
personal limit was removed (T-882). The daily-budget alert switch (PERSONAL_DAILY_LIMIT_ALERT) no longer exists."""
from __future__ import annotations

import re

import pytest

from orchestrator import settings_overview as so

LIVE_PERSONAL = re.compile(r"\b1R\b|daily (loss )?budget|risk_pct|risk percent|capital cap|per-trade loss|"
                           r"trades per day|trades-per-day|cooldown", re.I)
REMOVED = re.compile(r"removed \(T-882\)", re.I)


@pytest.fixture(scope="module")
def registry() -> dict:
    return so.load_registry()


def _text(entry: dict) -> str:
    return " ".join(str(entry.get(k) or "") for k in ("label", "meaning", "range", "note", "enforcement_evidence"))


def test_no_daily_budget_alert_switch_is_registered(registry):
    ids = {e["id"] for e in registry["settings"]}
    assert "alerts.personal_daily_limit" not in ids
    assert not [e["id"] for e in registry["settings"] if (e.get("source") or {}).get("name") == "PERSONAL_DAILY_LIMIT_ALERT"]


@pytest.mark.parametrize("sid", ["limits.max_trades_per_day", "limits.cooldown_after_stop", "limits.guardrails_enabled"])
def test_guardrail_entries_say_the_personal_limit_was_removed(registry, sid):
    entry = next(e for e in registry["settings"] if e["id"] == sid)
    assert REMOVED.search(entry["label"]) and REMOVED.search(entry["meaning"]), entry["label"]
    assert entry["enforcement"] == "NOT_ENFORCED"


def test_no_limits_entry_describes_a_personal_rule_as_live(registry):
    """Every `limits` entry (and the group blurb) is free of 1R / daily budget / capital cap / trades-per-day / cooldown
    wording, unless the entry itself says that the personal limit was removed (T-882)."""
    assert not LIVE_PERSONAL.search(registry["groups"]["limits"]["blurb"])
    live = [e["id"] for e in registry["settings"] if e["group"] in ("limits", "alerts")
            and LIVE_PERSONAL.search(_text(e)) and not REMOVED.search(e["label"])]
    assert live == []
