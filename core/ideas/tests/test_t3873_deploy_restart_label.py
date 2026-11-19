"""T-3873 (Logs sweep 17 Nov 2026): every in-session web / trades deploy showed in Logs as '<service> restarted on its
own', a warning, although the deploy record knew it was a deploy.

Root cause: operations_logs.restart_rows told a deploy only by "two or more services restarted together"; a one-service
deploy (the in-session lane) restarts one service, and the deploy record (the watchdog's deploys.json) was not read.
Now a one-service restart that a deploy of that service (or of the whole app) explains is that deploy's restart, INFO;
a restart no deploy explains stays a warning. Fixed clock, a real operations store, SIMULATED probe reports."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from ideas import operations_logs as logs
from ideas.operations import Operations
from ideas.storage import Repository

NOW = datetime(2026, 11, 17, 6, 0, tzinfo=timezone.utc)     # 11:30 IST


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    from shared.observability import settings
    monkeypatch.setenv("MARKET_TELEMETRY_URL", "http://127.0.0.1:9/never")
    settings.reload()


@pytest.fixture
def ops(tmp_path):
    return Operations(Repository(tmp_path / "orchestrator.sqlite3"), {})


def restart(ops, service: str, minutes_ago: int) -> None:
    """Two probe reports a minute apart whose process id changed: the service restarted in between."""
    with ops.store.connect() as conn:
        for back, pid in ((minutes_ago + 1, 100), (minutes_ago, 200)):
            at = (NOW - timedelta(minutes=back)).isoformat()
            report = {"captured_at": at, "services": [{"service": service, "status": "UP",
                                                        "runtime": {"pid": pid, "cpu_seconds": 1}}]}
            conn.execute("INSERT INTO operational_reports VALUES (?,?)", (at, json.dumps(report)))


def deploy_record(folder, *rows) -> None:
    (folder / "deploys.json").write_text(json.dumps({"rows": [
        {"at": (NOW - timedelta(minutes=m)).isoformat(), "sha": "1a2b3c4d5", "target": target, "lane": lane,
         "reached": reached, "rollback": False} for m, target, lane, reached in rows]}), encoding="utf-8")


def rows(ops, folder):
    ops.writer.flush()
    return {r["service"]: r for r in logs.read(ops.store.connect, folder, now=NOW, since="1h")["items"]
            if r["kind"] == "restart"}


def test_a_one_service_restart_inside_its_deploy_is_the_deploys_restart(ops, tmp_path):
    restart(ops, "TRACKER", 20)
    deploy_record(tmp_path, (18, "trades", "hotfix", True))    # the deploy finished 2 minutes after the restart was seen
    row = rows(ops, tmp_path)["trades"]
    assert row["message"] == "trades restarted by a deploy (hotfix)"    # old code: 'trades restarted on its own'
    assert row["level"] == "INFO" and row["owner_level"] == "INFO"      # old code: WARNING
    assert row["data"]["deploy"] == {"at": (NOW - timedelta(minutes=18)).isoformat(), "what": "trades",
                                     "lane": "hotfix", "build": "1a2b3c4d5"}


def test_a_restart_no_deploy_explains_stays_a_warning(ops, tmp_path):
    restart(ops, "TRACKER", 20)
    deploy_record(tmp_path, (18, "web", "hotfix", True),        # another service's deploy
                  (19, "trades", "hotfix", False),               # a deploy of it that never reached the stack
                  (58, "trades", "deploy", True))                # one that finished 38 minutes before the restart
    row = rows(ops, tmp_path)["trades"]
    assert row["message"] == "trades restarted on its own" and row["level"] == "WARNING"
    assert row["data"]["deploy"] is None


def test_without_the_deploy_record_a_restart_reads_as_before(ops, tmp_path):
    restart(ops, "TRACKER", 20)
    assert rows(ops, tmp_path)["trades"]["message"] == "trades restarted on its own"
    (tmp_path / "deploys.json").write_text("not json", encoding="utf-8")
    assert rows(ops, tmp_path)["trades"]["level"] == "WARNING"


def test_a_whole_app_deploy_explains_a_single_restart_too(ops, tmp_path):
    restart(ops, "TRACKER", 20)
    deploy_record(tmp_path, (10, "all", "deploy", True))
    assert rows(ops, tmp_path)["trades"]["message"] == "trades restarted by a deploy"
