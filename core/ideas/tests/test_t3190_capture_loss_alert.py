"""T-3190: a capture loss is its own alert kind, CAPTURE_LOSS, in the data tier (ACTION whatever you hold: urgency watch), that
says which symbols lost data, how many minutes, and whether tonight's archive read can repair it, and never carries a
restart. Old code: ops_facts.report_capture_in raised a SERVICE_DOWN (CRITICAL, a fake collector service block), the feed
never listed it (producer capture_check was not a service-only producer) and the contract had no CAPTURE_LOSS. Simulated
reports, a fixed clock."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from ideas import alert_budget
from ideas.alerts import feed, ops_facts, service
from ideas.alerts.kinds import spec_kind_of
from ideas.alerts.model import Fact
from ideas.ideas import read_views
from ideas.ideas.store import IdeaStore
from shared.contracts import alert_types

T0 = datetime(2026, 11, 6, 12, 0, tzinfo=timezone.utc)   # 17:30 IST, after the close, SIMULATED
LOSS = {"session": "2026-11-06", "verdict": "LOSS", "plain": "SIMULATED Data lost on Fri 6 Nov.",
        "indices": {"absent": [], "lost": {"NIFTY 50": ["10:01", "10:02"]}, "minutes_each": 360},
        "stocks": {"absent": ["SIMA"], "lost": {"SIMB": ["10:01", "10:02", "10:03"], "SIMC": ["10:05"]}, "minutes_each": 360}}


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _open(conn, now):
    return [a for a in service.read(conn, open_only=True, now=now) if a["producer"] == ops_facts.CAPTURE_CHECK]


def test_the_contract_names_the_kind_and_the_data_tier_holds_it():
    assert alert_types.CAPTURE_LOSS == "CAPTURE_LOSS"
    assert alert_types.data_alert_types() == frozenset({"CAPTURE_LOSS", "BACKUP_DRIVE_MISSING"})   # T-3353 joined the data tier
    assert "CAPTURE_LOSS" not in alert_types.retired_alert_types()
    assert spec_kind_of("CAPTURE_LOSS") == "capture_loss" and spec_kind_of("SERVICE_DOWN") == "service_failure"
    cfg = alert_budget.load_config()
    row = {"event_type": "CAPTURE_LOSS", "category": "DATA", "status": "ALERT_ONLY", "event_at": T0.isoformat()}
    assert alert_budget.tier_of(row, cfg) == "action"   # watch, whatever you hold; never the CRITICAL siren of a service down


def test_a_loss_is_one_capture_loss_alert_with_symbols_minutes_and_repair_and_no_restart(store):
    with store.connect() as conn:
        assert ops_facts.report_capture_in(conn, LOSS, T0)["fired"] == 1
        assert ops_facts.report_capture_in(conn, LOSS, T0 + timedelta(seconds=30))["fired"] == 0
        (alert,) = _open(conn, T0 + timedelta(minutes=1))
    assert alert["kind"] == "CAPTURE_LOSS" and alert["severity"] == "action" and alert["category"] == "DATA"
    detail = alert["detail"]
    # 360 minutes of the absent stock + 2 + 3 + 1 lost minutes
    assert detail["minutes"] == 366 and detail["symbol_count"] == 4 and detail["whole_day"] == ["SIMA"]
    assert detail["symbols"] == ["SIMA", "SIMB", "NIFTY 50", "SIMC"]
    assert detail["repair_tonight"] is True and "repaired tonight" in detail["repair"]
    assert alert["title"] == ("Live data lost on Fri 6 Nov: SIMA, SIMB, NIFTY 50 and SIMC, 366 minutes in all "
                              "(1 missing the whole day). Nothing was restarted.")
    for key in ("service", "restart_offer", "restarted", "stage"):
        assert key not in detail


def test_the_feed_lists_it_with_its_capture_block_and_never_a_service_block(store):
    with store.connect() as conn:
        ops_facts.report_capture_in(conn, LOSS, T0)
        (row,) = [r for r in feed.service_only(conn, T0) if r["event_type"] == "CAPTURE_LOSS"]
    assert "service" not in row
    assert row["capture"] == {"session": "2026-11-06", "symbols": ["SIMA", "SIMB", "NIFTY 50", "SIMC"], "symbol_count": 4,
                              "minutes": 366, "whole_day": ["SIMA"], "repair_tonight": True,
                              "repair": row["capture"]["repair"], "spans": "the whole session, 10:01-10:03, 10:05",
                              "source": "gaps in those names' own ticks; the stream itself kept running",
                              "deploying": False, "why": row["capture"]["why"]}   # T-3342: its reason
    assert "10:01-10:03" in row["capture"]["why"] and "Nothing was restarted" in row["capture"]["why"]
    shown = read_views.alerts_view({"alerts": [row]})["alerts"][0]
    assert shown["capture"] == row["capture"] and shown["event_type"] == "CAPTURE_LOSS" and "service" not in shown


def test_a_recovery_that_cannot_fill_it_says_so_on_the_same_alert_next_day(store):
    with store.connect() as conn:
        ops_facts.report_capture_in(conn, LOSS, T0)
        (first,) = _open(conn, T0)
        later = T0 + timedelta(days=1)   # the overnight recovery ran: Kite returned nothing for two names
        partly = {**LOSS, "recovery": {"state": "PARTLY", "not_recovered": ["SIMA", "SIMB"]}}
        assert ops_facts.report_capture_in(conn, partly, later)["fired"] == 0
        (alert,) = _open(conn, later)
    assert alert["alert_id"] == first["alert_id"]   # restaged, never a second alert
    assert alert["detail"]["repair_tonight"] is False
    assert alert["detail"]["repair"].startswith("Cannot be repaired from the archive tonight") and "2 of them" in alert["detail"]["repair"]


def test_an_open_alert_of_the_old_service_down_kind_resolves(store):
    old = Fact(kind="SERVICE_DOWN", subject="capture:2026-11-06", severity="critical", producer=ops_facts.CAPTURE_CHECK,
               producer_ref="capture_check:2026-11-06", at=T0, category="SERVICE", title="SIMULATED old capture alert",
               detail={"service": "collector", "restart_offer": False})
    with store.connect() as conn:
        service.report_in(conn, old, T0)
        out = ops_facts.report_capture_in(conn, LOSS, T0 + timedelta(minutes=1))
        kinds = [a["kind"] for a in _open(conn, T0 + timedelta(minutes=2))]
    assert out == {"fired": 1, "resolved": 1} and kinds == ["CAPTURE_LOSS"]
