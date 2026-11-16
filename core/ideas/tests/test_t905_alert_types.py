"""T-905 / SSOT-04: config/alerts.yaml is the one home of the alert tiers and the retired alert types.
(1) alert_acks' fallback when the tier config is unreadable was a stale literal {STOP_HIT, LIMIT_LOSS_EXIT, EXIT,
DAILY_LIMIT_HIT}: two retired types, and TRAILING_STOP_HIT / PLAN_EXIT_REACHED / TIME_EXIT / EXPIRY_EXIT could then be
snoozed. It now fails closed: every type is critical (ack works, snooze is refused, nothing hidden).
(2) The Tracker's LEGACY / RETIRED_EVENT_TYPES copies and the desk's RETIRED_ALERT_TYPES are replaced by alerts.yaml
retired.events (read through shared.contracts.alert_types; the desk copy is checked by tests/test_t905_alert_types.js).
No Kite, no network, no orders; SIMULATED rows."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

from shared.contracts import alert_types
from ideas import alert_acks
from ideas.alert_acks import AlertAcks, CriticalSnoozeRefused
from ideas.alert_budget import load_config
from ideas.storage import Repository

CORE = Path(__file__).resolve().parents[2]
YAML = yaml.safe_load((CORE / "config" / "alerts.yaml").read_text(encoding="utf-8"))


def _acks(tmp_path):
    return AlertAcks(Repository(tmp_path / "o.sqlite3"), clock=lambda: datetime(2026, 10, 17, 5, 0, tzinfo=timezone.utc))


def test_with_a_readable_config_the_critical_tier_comes_from_the_yaml(tmp_path):
    acks = _acks(tmp_path)
    for kind in YAML["tiers"]["critical"]["events"]:
        assert acks.is_critical(kind, None), kind
    assert not acks.is_critical("TARGET_1_HIT", None)
    # T-2132: the system tier (SERVICE_DOWN) is critical whatever you hold, so it is never snoozable either
    assert alert_acks._critical_events() == {str(e).upper() for e in YAML["tiers"]["critical"]["events"] + YAML["tiers"]["system"]["events"]}


@pytest.mark.parametrize("kind", ["TIME_EXIT", "EXPIRY_EXIT", "TRAILING_STOP_HIT", "PLAN_EXIT_REACHED", "TARGET_1_HIT",
                                  "SOMETHING_NEW"])
def test_unreadable_tier_config_fails_closed_every_type_is_critical(tmp_path, monkeypatch, kind):
    """Old code: TIME_EXIT / EXPIRY_EXIT / TRAILING_STOP_HIT / PLAN_EXIT_REACHED were not in the fallback (snoozable)."""
    import ideas.alert_budget as ab

    def broken(*a, **k):
        raise ab.AlertConfigError("alerts config unreadable")
    monkeypatch.setattr(ab, "load_config", broken)
    assert alert_acks._critical_events() is None
    acks = _acks(tmp_path)
    assert acks.is_critical(kind, None)
    with pytest.raises(CriticalSnoozeRefused):
        acks.snooze("k1", 15, kind=kind)
    assert acks.ack("k1", kind=kind)["action"] == "ACK"      # acknowledging still works


def test_the_fallback_is_never_a_retired_literal():
    src = (CORE / "ideas" / "alert_acks.py").read_text(encoding="utf-8")
    assert '"LIMIT_LOSS_EXIT", "EXIT", "DAILY_LIMIT_HIT"' not in src


def test_one_retired_list_in_alerts_yaml_read_by_the_loader_and_alert_budget():
    listed = {str(e).upper() for e in YAML["retired"]["events"]}
    assert {"LIMIT_STOP_ADVISED", "LIMIT_LOSS_EXIT", "DAILY_LIMIT_HIT", "DAILY_LIMIT_REACHED", "DAILY_BUDGET_USED",
            "DAILY_BUDGET_LOW", "DAILY_LIMIT_NEAR"} <= listed
    assert alert_types.retired_alert_types() == listed
    cfg = load_config()
    assert cfg["retired_events"] == listed
    live = cfg["critical_events"] | cfg["action_events"] | cfg["idea_action_events"]
    assert not listed & live, sorted(listed & live)     # LIMIT_STOP_ADVISED was retired AND an action tier


def test_the_loader_raises_on_a_missing_list(tmp_path):
    path = tmp_path / "alerts.yaml"
    path.write_text("tiers: {}\n", encoding="utf-8")
    with pytest.raises(alert_types.AlertTypesError):
        alert_types.retired_alert_types(path)
    path.write_text("retired: {events: [1, '']}\n", encoding="utf-8")
    with pytest.raises(alert_types.AlertTypesError):
        alert_types.retired_alert_types(path)


def test_the_tracker_reads_the_one_list():
    from trades import personal_trades as pt
    from trades import personal_config
    assert personal_config.retired_event_types() == alert_types.retired_alert_types()
    assert not hasattr(pt, "RETIRED_EVENT_TYPES") and not hasattr(pt, "LEGACY_EVENT_TYPES")   # the copies are gone


def test_the_tracker_label_degrades_to_no_label_never_an_error(monkeypatch):
    from trades import personal_config

    def broken(path=None):
        raise alert_types.AlertTypesError("unreadable")
    monkeypatch.setattr(alert_types, "retired_alert_types", broken)
    assert personal_config.retired_event_types() == frozenset()
