"""T-887 (owner 16 Oct 2026: no personal rules, a market standard application): the settings registry must not
describe a 1R, a daily budget, a risk percent, a capital cap, a trades-per-day limit or a cooldown as a live setting.
The trades-per-day key stays null and its entry says the personal limit was removed (T-882). T-1320 / T-1321 (owner
22 Oct 2026, docs/DECISIONS.md): the cool-down, losing-streak and flip values are back as the owner's ADVISORY warning
preferences: their entries must say so, stay DISPLAY / ADVISORY and never claim a VALIDATED market rule (D-006).
The daily-budget alert switch (PERSONAL_DAILY_LIMIT_ALERT) no longer exists."""
from __future__ import annotations

import re

import pytest

from orchestrator import settings_overview as so

LIVE_PERSONAL = re.compile(r"\b1R\b|daily (loss )?budget|risk_pct|risk percent|capital cap|per-trade loss|"
                           r"trades per day|trades-per-day|cooldown", re.I)
REMOVED = re.compile(r"removed \(T-882\)", re.I)
PREFERENCE = re.compile(r"owner preference \(22 Oct 2026", re.I)
ADVISORY_PREFERENCES = ["limits.cooldown_after_stop", "limits.guardrails_enabled", "limits.losses_in_a_row",
                        "limits.flip_window_minutes", "limits.day_loss_rupees"]


@pytest.fixture(scope="module")
def registry() -> dict:
    return so.load_registry()


def _text(entry: dict) -> str:
    return " ".join(str(entry.get(k) or "") for k in ("label", "meaning", "range", "note", "enforcement_evidence"))


def test_no_daily_budget_alert_switch_is_registered(registry):
    ids = {e["id"] for e in registry["settings"]}
    assert "alerts.personal_daily_limit" not in ids
    assert not [e["id"] for e in registry["settings"] if (e.get("source") or {}).get("name") == "PERSONAL_DAILY_LIMIT_ALERT"]


def test_the_trades_per_day_entry_says_the_personal_limit_was_removed(registry):
    entry = next(e for e in registry["settings"] if e["id"] == "limits.max_trades_per_day")
    assert REMOVED.search(entry["label"]) and REMOVED.search(entry["meaning"]), entry["label"]
    assert entry["enforcement"] == "NOT_ENFORCED"


@pytest.mark.parametrize("sid", ADVISORY_PREFERENCES)
def test_loss_warning_entries_are_owner_preferences_that_only_warn(registry, sid):
    """T-1320 / T-1321: an owner preference is never a VALIDATED market rule and never a gate (D-006)."""
    entry = next(e for e in registry["settings"] if e["id"] == sid)
    assert PREFERENCE.search(entry["note"]) and "advisory only" in entry["note"], entry["note"]
    assert entry["enforcement"] == "ADVISORY" and entry["risk_class"] == "DISPLAY"
    assert entry["status"] != "VALIDATED"
    assert "Never blocks" in entry["meaning"] or "nothing is blocked" in entry["meaning"], entry["meaning"]


def test_no_limits_entry_describes_a_personal_rule_as_live(registry):
    """Every `limits` entry (and the group blurb) is free of 1R / daily budget / capital cap / trades-per-day / cooldown
    wording, unless the entry itself says that the personal limit was removed (T-882) or it is one of the owner's
    advisory loss-warning preferences (22 Oct 2026, ADVISORY)."""
    assert not LIVE_PERSONAL.search(registry["groups"]["limits"]["blurb"])
    live = [e["id"] for e in registry["settings"] if e["group"] in ("limits", "alerts")
            and LIVE_PERSONAL.search(_text(e)) and not REMOVED.search(e["label"])
            and not (PREFERENCE.search(e.get("note") or "") and e["enforcement"] == "ADVISORY")]
    assert live == []
