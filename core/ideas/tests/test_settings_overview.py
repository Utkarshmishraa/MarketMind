"""R-091 settings overview: effective values, secrets never leak, differs-from-default, snapshots, endpoint."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import settings_overview as so

IST = timezone(timedelta(hours=5, minutes=30))
FAKE_TOKEN = "kite-TOP-SECRET-token-9f8e7d6c5b4a"
FAKE_KEY = "kite-API-KEY-should-never-appear"


@pytest.fixture
def mini(tmp_path: Path):
    """A tiny repository: one config file, one ops.conf, a three-entry registry (one secret)."""
    root = tmp_path / "repo"
    (root / "core" / "config").mkdir(parents=True)
    (root / "deploy").mkdir()
    (root / "core" / "config" / "risk.yaml").write_text("trading:\n  daily_limit_r: 3\n  max_trades_per_day: 2\n", encoding="utf-8")
    (root / "core" / "config" / "market_calendar.json").write_text(json.dumps({"year": 2026, "sources": ["https://nsearchives.nseindia.com/content/circulars/FAOP71777.pdf"], "holidays": ["2026-10-20"]}), encoding="utf-8")
    (root / "deploy" / "ops.conf").write_text('FREEZE_START=08:30\nADVISORY_BATCH_JOBS="market_events"\n', encoding="utf-8")
    registry = {"schema_version": 1, "groups": {"limits": {"title": "Your limits", "blurb": "b"}, "safety": {"title": "Safety", "blurb": "b"}},
                "settings": [
                    {"id": "limits.daily_limit_r", "group": "limits", "default": 3, "glance": "capital_base", "label": "Daily", "meaning": "m",
                     "unit": "rupees", "range": "> 0", "risk_class": "SAFETY_LIMIT", "status": "VALIDATED", "decided_by": "USER",
                     "how_to_change": "ask", "source": {"kind": "yaml", "file": "core/config/risk.yaml", "path": "trading.daily_limit_r"}},
                    {"id": "limits.max_trades", "group": "limits", "default": 2, "label": "Trades", "meaning": "m", "unit": "n", "range": "1-5",
                     "risk_class": "SAFETY_LIMIT", "status": "UNVALIDATED", "decided_by": "USER", "how_to_change": "ask",
                     "source": {"kind": "yaml", "file": "core/config/risk.yaml", "path": "trading.max_trades_per_day"}},
                    {"id": "safety.token", "group": "safety", "label": "Token", "meaning": "secret", "unit": "secret", "range": "set",
                     "risk_class": "SAFETY_LIMIT", "status": "NOT_APPLICABLE", "decided_by": "USER", "how_to_change": "ask",
                     "source": {"kind": "env", "name": "ZERODHA_ACCESS_TOKEN", "secret": True, "service": "orchestrator"}},
                    {"id": "safety.switch", "group": "safety", "default": "false", "label": "Switch", "meaning": "m", "unit": "yes/no",
                     "range": "true|false", "risk_class": "SAFETY_LIMIT", "status": "DECISION_PENDING", "decided_by": "USER", "how_to_change": "ask",
                     "source": {"kind": "env", "name": "ORCHESTRATOR_SAFETY_SWITCH", "service": "orchestrator"}},
                    {"id": "safety.personal", "group": "safety", "default": "25", "label": "Personal", "meaning": "m", "unit": "pct",
                     "range": "10-50", "risk_class": "TRADING_RULE", "status": "UNVALIDATED", "decided_by": "ARCHITECT", "how_to_change": "ask",
                     "source": {"kind": "env", "name": "PERSONAL_STOP_NEAR_PCT_OF_RISK", "service": "tracker"}},
                    {"id": "ops.freeze", "group": "safety", "default": "08:30", "label": "Freeze", "meaning": "m", "unit": "t", "range": "t",
                     "risk_class": "OPERATIONS", "status": "VALIDATED", "decided_by": "USER", "how_to_change": "ask",
                     "source": {"kind": "conf", "file": "deploy/ops.conf", "key": "FREEZE_START"}},
                ], "ignored": []}
    return SimpleNamespace(root=root, registry=registry, files=lambda: so.Files(root))


ENV = {"ZERODHA_ACCESS_TOKEN": FAKE_TOKEN, "ZERODHA_API_KEY": FAKE_KEY, "PERSONAL_STOP_NEAR_PCT_OF_RISK": "40"}
NOW = datetime(2026, 10, 6, 10, 0, tzinfo=IST)   # Tuesday


def test_effective_values_come_from_the_files_and_the_environment(mini):
    data = so.build_overview(mini.registry, mini.files(), {"ORCHESTRATOR_SAFETY_SWITCH": "true"}, now=NOW)
    rows = {r["id"]: r for r in data["settings"]}
    assert rows["limits.daily_limit_r"]["value"] == 3 and rows["limits.daily_limit_r"]["origin"] == "file"
    assert rows["ops.freeze"]["display"] == "08:30"
    assert rows["safety.switch"]["value"] == "true" and rows["safety.switch"]["origin"] == "environment"
    assert rows["safety.switch"]["differs_from_default"] is True
    assert data["read_only"] is True and "validated route" in data["notice"]


def test_unset_environment_shows_the_default_and_is_not_a_difference(mini):
    rows = {r["id"]: r for r in so.build_overview(mini.registry, mini.files(), {}, now=NOW)["settings"]}
    assert rows["safety.switch"]["origin"] == "default (not set)"
    assert rows["safety.switch"]["value"] == "false" and rows["safety.switch"]["differs_from_default"] is False


def test_another_services_variable_is_not_pretended_visible(mini):
    rows = {r["id"]: r for r in so.build_overview(mini.registry, mini.files(), ENV, now=NOW)["settings"]}
    row = rows["safety.personal"]
    assert row["observable"] is False and row["origin"] == "not visible here" and row["differs_from_default"] is False
    assert "40" not in row["display"]
    cli = {r["id"]: r for r in so.build_overview(mini.registry, mini.files(), ENV, environ_scope="any", now=NOW)["settings"]}
    assert cli["safety.personal"]["value"] == "40" and cli["safety.personal"]["differs_from_default"] is True


def test_a_yaml_edit_is_flagged_as_different_from_the_documented_default(mini):
    (mini.root / "core" / "config" / "risk.yaml").write_text("trading:\n  daily_limit_r: 2\n  max_trades_per_day: 2\n", encoding="utf-8")
    rows = {r["id"]: r for r in so.build_overview(mini.registry, mini.files(), {}, now=NOW)["settings"]}
    assert rows["limits.daily_limit_r"]["differs_from_default"] is True
    assert rows["limits.max_trades"]["differs_from_default"] is False


def test_secrets_never_leak_into_any_response_or_snapshot(mini, tmp_path):
    data_dir = tmp_path / "data"
    overview = so.build_overview(mini.registry, mini.files(), ENV, data_dir=data_dir, write_snapshots=True, now=NOW)
    row = next(r for r in overview["settings"] if r["id"] == "safety.token")
    assert row["display"] == "set" and row["value"] is None and row["secret_set"] is True
    blob = json.dumps(overview, default=str)
    for path in data_dir.rglob("*"):
        if path.is_file():
            blob += path.read_text(encoding="utf-8")
    assert FAKE_TOKEN not in blob and FAKE_KEY not in blob
    unset = next(r for r in so.build_overview(mini.registry, mini.files(), {}, now=NOW)["settings"] if r["id"] == "safety.token")
    assert unset["display"] == "not set"


def test_glance_strip_lists_the_tagged_settings_with_their_meaning(mini):
    glance = so.build_overview(mini.registry, mini.files(), {}, now=NOW)["glance"]
    assert [g["tag"] for g in glance] == ["capital_base"]   # T-887: the daily_budget tile no longer exists
    assert glance[0]["value"] == "3" and glance[0]["meaning"] == "m" and glance[0]["decided_by"] == "USER"


def test_snapshot_rotation_keeps_the_previous_different_one(mini, tmp_path):
    data_dir = tmp_path / "data"
    rows = so.build_rows(mini.registry, mini.files(), {})
    first = so.rotate_snapshot(data_dir, so.values_map(rows), {}, NOW)
    assert first["rotated"] is False and (data_dir / so.SNAPSHOT_NAME).exists() and not (data_dir / so.PREV_SNAPSHOT_NAME).exists()
    same = so.rotate_snapshot(data_dir, so.values_map(rows), {}, NOW + timedelta(hours=1))
    assert same["rotated"] is False and not (data_dir / so.PREV_SNAPSHOT_NAME).exists()   # unchanged: nothing replaced
    (mini.root / "core" / "config" / "risk.yaml").write_text("trading:\n  daily_limit_r: 2\n  max_trades_per_day: 2\n", encoding="utf-8")
    rows2 = so.build_rows(mini.registry, so.Files(mini.root), {})
    assert so.rotate_snapshot(data_dir, so.values_map(rows2), {}, NOW + timedelta(days=1))["rotated"] is True
    current, prev = so.read_snapshots(data_dir)
    assert prev["values"]["limits.daily_limit_r"] == "3" and current["values"]["limits.daily_limit_r"] == "2"


def test_changed_since_last_release_compares_with_the_previous_snapshot(mini, tmp_path):
    data_dir = tmp_path / "data"
    so.build_overview(mini.registry, mini.files(), {}, data_dir=data_dir, write_snapshots=True, now=NOW)
    first = so.build_overview(mini.registry, mini.files(), {}, data_dir=data_dir, now=NOW)
    assert first["changed_since_last_release"] == [] and first["baseline"]["previous_snapshot_at"] is None
    (mini.root / "core" / "config" / "risk.yaml").write_text("trading:\n  daily_limit_r: 2\n  max_trades_per_day: 2\n", encoding="utf-8")
    # edited but not restarted: visible as changed since start, not yet since release
    pending = so.build_overview(mini.registry, so.Files(mini.root), {}, data_dir=data_dir, now=NOW)
    assert [r["id"] for r in pending["changed_since_start"]] == ["limits.daily_limit_r"]
    assert pending["changed_since_last_release"] == []
    # the next start records the new values; the old ones become the baseline
    so.build_overview(mini.registry, so.Files(mini.root), {}, data_dir=data_dir, write_snapshots=True, now=NOW + timedelta(days=1))
    after = so.build_overview(mini.registry, so.Files(mini.root), {}, data_dir=data_dir, now=NOW + timedelta(days=1))
    changed = after["changed_since_last_release"]
    assert [r["id"] for r in changed] == ["limits.daily_limit_r"] and changed[0]["previous_value"] == "3"
    assert after["changed_since_start"] == []


def test_daily_snapshot_is_written_once_per_trading_day_only(mini, tmp_path):
    data_dir = tmp_path / "data"
    rows = so.build_rows(mini.registry, mini.files(), ENV)
    path = so.write_daily_snapshot(data_dir, rows, {"risk_config_version": "abc"}, mini.files(), NOW)
    assert path and path.name == "settings-2026-10-06.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["day"] == "2026-10-06" and payload["versions"]["risk_config_version"] == "abc"
    assert FAKE_TOKEN not in path.read_text(encoding="utf-8")
    assert so.write_daily_snapshot(data_dir, rows, {}, mini.files(), NOW + timedelta(hours=2)) is None   # once a day
    assert so.write_daily_snapshot(data_dir, rows, {}, mini.files(), datetime(2026, 10, 10, 10, 0, tzinfo=IST)) is None   # Saturday
    assert so.write_daily_snapshot(data_dir, rows, {}, mini.files(), datetime(2026, 10, 20, 10, 0, tzinfo=IST)) is None   # holiday


def _app(mini, tmp_path):
    app = FastAPI()
    settings = SimpleNamespace(database_path=tmp_path / "data" / "orchestrator.sqlite3", config_dir=mini.root / "core" / "config")
    app.include_router(so.router(settings))
    return TestClient(app)


def test_endpoint_is_read_only_and_filters(mini, tmp_path, monkeypatch):
    monkeypatch.setattr(so, "REPO_ROOT", mini.root)
    monkeypatch.setattr(so, "load_registry", lambda path=None: mini.registry)
    monkeypatch.setenv("ZERODHA_ACCESS_TOKEN", FAKE_TOKEN)
    client = _app(mini, tmp_path)
    body = client.get("/api/orchestrator/settings-overview")
    assert body.status_code == 200 and FAKE_TOKEN not in body.text
    assert body.json()["count"] == len(mini.registry["settings"])
    limits = client.get("/api/orchestrator/settings-overview?group=limits").json()
    assert {r["group"] for r in limits["settings"]} == {"limits"}
    assert client.get("/api/orchestrator/settings-overview?group=bogus").status_code == 422
    for method in ("post", "put", "delete", "patch"):
        assert getattr(client, method)("/api/orchestrator/settings-overview").status_code == 405
    assert (tmp_path / "data" / so.SNAPSHOT_NAME).exists()   # written at start


def test_the_real_registry_builds_against_the_real_files():
    data = so.build_overview(environ={"ZERODHA_ACCESS_TOKEN": FAKE_TOKEN, "ZERODHA_API_KEY": FAKE_KEY})
    # T-882: the one_r, daily_budget, max_trades and no_trade_window glance tiles are removed (no personal rules)
    assert data["count"] >= 60 and len(data["glance"]) == 5   # T-1183: no forwarding tile; T-2122: no trading-mode tile
    assert FAKE_TOKEN not in json.dumps(data, default=str) and FAKE_KEY not in json.dumps(data, default=str)
    tags = {g["tag"]: g for g in data["glance"]}
    risk = yaml.safe_load((so.MIA_DIR / "config" / "risk.yaml").read_text(encoding="utf-8"))
    budget = yaml.safe_load((so.MIA_DIR / "config" / "risk_budget.yaml").read_text(encoding="utf-8"))["risk_budget"]
    assert "trading" not in risk and "daily_loss" not in tags and "per_trade_loss" not in tags
    # T-882: no personal risk percent or daily R anywhere: neither in the file nor on the glance
    assert "risk_pct" not in budget and "daily_limit_r" not in budget
    assert not {"one_r", "daily_budget", "max_trades", "no_trade_window"} & set(tags)
    assert [g["tag"] for g in data["glance"]][:2] == ["capital_base", "last_entry"]
    assert tags["backtest_gate"]["value"] == risk["backtest_gate"]["mode"]


def test_schedule_anchors_resolve_to_the_next_session_time_on_a_weekend():
    # Owner 17 Oct (Saturday): Settings showed 'INDEX.close' as the last-entry value. The overview now carries the time it
    # means for the next session (Monday 19 Oct, CAS era: index continuous close 15:15), resolved by shared.session.
    saturday = datetime(2026, 10, 17, 11, 12, tzinfo=IST)
    data = so.build_overview(environ={}, now=saturday)
    rows = {r["id"]: r for r in data["settings"]}
    last = rows["limits.last_entry_time"]
    assert last["value"] == "INDEX.close" and last["display"] == "INDEX.close"   # the value itself is unchanged
    assert last["resolved"]["session_date"] == "2026-10-19" and last["resolved"]["session_is_today"] is False
    assert last["resolved"]["fields"][""] == {"anchor": "INDEX.close", "time": "15:15"}
    stop = rows["alerts.early_exit.time_stop"]["resolved"]
    assert stop["fields"]["last_exit_ist"] == {"anchor": "INDEX.close", "time": "15:15"}
    # a trading day resolves for itself; the pre-CAS era resolves INDEX.close to 15:30
    friday = {r["id"]: r for r in so.build_overview(environ={}, now=datetime(2026, 10, 16, 10, 0, tzinfo=IST))["settings"]}
    assert friday["limits.last_entry_time"]["resolved"]["session_date"] == "2026-10-16"
    old = {r["id"]: r for r in so.build_overview(environ={}, now=datetime(2026, 7, 1, 10, 0, tzinfo=IST))["settings"]}
    assert old["limits.last_entry_time"]["resolved"]["fields"][""]["time"] == "15:30"
    assert old["limits.last_entry_time"]["resolved"]["session_is_today"] is True
