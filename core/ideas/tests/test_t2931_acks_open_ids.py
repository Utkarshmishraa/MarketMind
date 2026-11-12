"""T-2931 / T-3276 (acks read 0.62-0.72 s at the close and at night while it answers in ~25 ms otherwise): the unkeyed
acks read took every open alert's whole row (detail JSON decoded, every field shaped) only for its id. Counting test:
alert rows shaped by one acks read. SIMULATED alerts, fixed clock, no network."""
from __future__ import annotations

from ideas.alert_acks import AlertAcks
from ideas.alerts import service as alert_service
from ideas.ideas.persistence_migrations import ensure_persistence_schema
from ideas.storage import Repository
from ideas.tests.test_t2130_ack_window import CRIT, Clock, _open_alert, ist


def test_the_acks_read_shapes_no_open_alert_row(tmp_path, monkeypatch):
    repo = Repository(tmp_path / "o.sqlite3")
    ensure_persistence_schema(repo.database_path)
    for n in range(40):
        _open_alert(repo, f"alert-open-{n}")
    clock = Clock(ist(26, 11))
    acks = AlertAcks(repo, clock=clock, critical_events=CRIT)
    acks.ack("alert-open-3", kind="STOP_HIT")
    shaped = []
    real = alert_service.view
    monkeypatch.setattr(alert_service, "view", lambda row, now: shaped.append(row["alert_id"]) or real(row, now))
    listed = {a["key"]: a for a in acks.current()["acks"]}
    assert listed["alert-open-3"]["acked"] is True
    assert shaped == []                                  # old code: 40 rows decoded for their ids


def test_open_ids_are_the_open_reads_ids_in_its_order(tmp_path):
    repo = Repository(tmp_path / "o.sqlite3")
    ensure_persistence_schema(repo.database_path)
    for n in range(5):
        _open_alert(repo, f"alert-open-{n}")
    now = ist(26, 11)
    with repo.connect() as c:
        c.execute("UPDATE alerts SET state='RESOLVED' WHERE alert_id='alert-open-2'")
        c.execute("UPDATE alerts SET expires_at='2026-10-01T00:00:00+00:00' WHERE alert_id='alert-open-4'")
        assert alert_service.open_ids(c, now) == [a["alert_id"] for a in alert_service.read(c, open_only=True, now=now,
                                                                                             limit=5000)]
        assert set(alert_service.open_ids(c, now)) == {"alert-open-0", "alert-open-1", "alert-open-3"}
