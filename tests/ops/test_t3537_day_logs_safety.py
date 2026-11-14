"""T-3537 (review 14 Nov 2026) on the whole-day log copy (deploy/docker/log_copy.py, T-3477):
- a crash between the hour-part write and the cursor save copied the same lines again on the next run;
- lines sharing the last copied line's timestamp were skipped for good (strict ns > cursor);
- no byte ceiling (age only);
- personal data (e-mail, phone, account / client ids) reached the copy (the shared redaction covers credentials).
Fake docker, fixed clock, a temporary data root; Docker is never called."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from test_t3477_day_logs import IST, NOW, FakeDocker, container, lc, read, step, wd


def budget_step(tmp_path, budget, now=NOW):
    return lc.copy_step([], tmp_path / "watchdog", tmp_path / "logs", now, docker=FakeDocker({}),
                        redactor=lambda t: t, tz=IST, keep=14, budget=budget)


def test_a_crash_after_the_write_and_before_the_cursor_save_never_duplicates(tmp_path, monkeypatch):
    docker = FakeDocker({"a1": [("2026-11-13T17:10:00Z", "out", "first"), ("2026-11-13T17:10:01Z", "out", "second")]})
    real = lc._write_state

    def crash(*_a, **_k):
        raise KeyboardInterrupt("SIMULATED crash before the cursor save")
    monkeypatch.setattr(lc, "_write_state", crash)
    with pytest.raises(KeyboardInterrupt):
        step(tmp_path, [container("a1", "ideas")], docker)
    assert read(tmp_path, "2026-11-13", "ideas", "22") == "22:40:00.000 first\n22:40:01.000 second\n"   # written
    monkeypatch.setattr(lc, "_write_state", real)
    (tmp_path / "watchdog" / lc.LOCK_FILE).unlink(missing_ok=True)   # a dead copy's lock (stale after LOCK_STALE_S)
    note = step(tmp_path, [container("a1", "ideas")], docker, now=NOW + 60)
    assert read(tmp_path, "2026-11-13", "ideas", "22") == "22:40:00.000 first\n22:40:01.000 second\n"   # old: twice
    assert note["lines"] == 0 and note["recovered"]["id"] == "a1"
    assert not (tmp_path / "watchdog" / lc.JOURNAL_FILE).exists()


def test_a_crash_before_the_parts_were_written_finishes_them_once(tmp_path, monkeypatch):
    docker = FakeDocker({"a1": [("2026-11-13T17:10:00Z", "out", "only")]})

    def crash(*_a, **_k):
        raise KeyboardInterrupt("SIMULATED crash after the journal")
    monkeypatch.setattr(lc, "apply_parts", crash)
    with pytest.raises(KeyboardInterrupt):
        step(tmp_path, [container("a1", "ideas")], docker)
    monkeypatch.undo()
    (tmp_path / "watchdog" / lc.LOCK_FILE).unlink(missing_ok=True)
    step(tmp_path, [container("a1", "ideas")], docker, now=NOW + 60)
    assert read(tmp_path, "2026-11-13", "ideas", "22") == "22:40:00.000 only\n"


def test_lines_sharing_the_last_copied_time_are_copied_once_each(tmp_path):
    lines = [("2026-11-13T17:10:00.5Z", "out", "A")]
    docker = FakeDocker({"a1": lines})
    step(tmp_path, [container("a1", "ideas")], docker)
    lines += [("2026-11-13T17:10:00.5Z", "err", "B same time"), ("2026-11-13T17:10:00.5Z", "out", "A")]
    note = step(tmp_path, [container("a1", "ideas")], docker, now=NOW + 60)
    # old code: ns > cursor skipped both later lines at 17:10:00.5 for good
    # (Docker gives stdout and stderr apart, so lines of one instant keep stdout-then-stderr order)
    assert read(tmp_path, "2026-11-13", "ideas", "22") == "22:40:00.500 A\n22:40:00.500 A\n22:40:00.500 B same time\n"
    assert note["lines"] == 2
    assert step(tmp_path, [container("a1", "ideas")], docker, now=NOW + 120)["lines"] == 0


def test_a_cursor_written_before_t3537_keeps_its_meaning(tmp_path):
    state = tmp_path / "watchdog"
    state.mkdir()
    ns = lc.stamp_ns("2026-11-13T17:10:00Z")
    (state / lc.STATE_FILE).write_text(json.dumps({"cursors": {"a1": {"service": "ideas", "name": "x", "ns": ns}}}),
                                       encoding="utf-8")
    docker = FakeDocker({"a1": [("2026-11-13T17:10:00Z", "out", "old"), ("2026-11-13T17:10:05Z", "out", "new")]})
    assert step(tmp_path, [container("a1", "ideas")], docker)["lines"] == 1
    assert read(tmp_path, "2026-11-13", "ideas", "22") == "22:40:05.000 new\n"


def test_personal_data_is_redacted_at_the_copy_boundary(tmp_path):
    docker = FakeDocker({"a1": [("2026-11-13T17:10:00Z", "out",
                                 'login by owner.name+x@example.co.in phone +91 9876543210 client_id=AB1234 '
                                 '{"user_id": "ZX9876", "account_id": "ACC-7"} token=secret-token qty 9876543210.5 '
                                 'epoch 1794590827 ok')]})
    step(tmp_path, [container("a1", "ideas")], docker)
    text = read(tmp_path, "2026-11-13", "ideas", "22")
    for leaked in ("owner.name", "example.co.in", "9876543210 ", "AB1234", "ZX9876", "ACC-7", "secret-token"):
        assert leaked not in text, leaked
    assert "[EMAIL]" in text and "[PHONE]" in text and "client_id=[REDACTED]" in text
    assert '"user_id": "[REDACTED]' in text and "epoch 1794590827 ok" in text and "9876543210.5" in text


def test_over_the_byte_budget_old_hours_keep_only_their_error_lines_and_today_stays(tmp_path):
    logs = tmp_path / "logs"
    today = datetime.fromtimestamp(NOW, IST).date()
    old, older = (today - timedelta(days=1)).isoformat(), (today - timedelta(days=2)).isoformat()
    for day in (older, old, today.isoformat()):
        (logs / day / "ideas").mkdir(parents=True)
        (logs / day / "ideas" / "10.log").write_text("10:00:00.000 INFO  fine\n" * 400 + "10:00:01.000 ERROR boom\n",
                                                     encoding="utf-8")
    size = (logs / older / "ideas" / "10.log").stat().st_size
    budget = 2 * size + 100                                   # one old hour must go
    note = budget_step(tmp_path, budget)
    assert (logs / older / "ideas" / "10.log").read_text(encoding="utf-8") == "10:00:01.000 ERROR boom\n"
    assert (logs / old / "ideas" / "10.log").stat().st_size == size                  # the newer old hour untouched
    assert (logs / today.isoformat() / "ideas" / "10.log").stat().st_size == size    # today never cut
    assert note["budget"]["trimmed"] == [f"{older}/ideas/10.log"] and note["budget"]["over_budget"] is False
    tiny = budget_step(tmp_path, 10, now=NOW + 60)
    assert tiny["budget"]["over_budget"] is True                                     # errors and today still kept
    assert "ERROR boom" in (logs / old / "ideas" / "10.log").read_text(encoding="utf-8")
    assert lc.storage_body(tiny)["over_budget"] is True


def test_the_budget_comes_from_ops_conf_and_the_watchdog_passes_it():
    assert lc.max_bytes({"LOG_COPY_MAX_MB": "10"}) == 10 * 1_048_576
    assert lc.max_bytes({"LOG_COPY_MAX_MB": "x"}) == lc.MAX_MB_DEFAULT * 1_048_576
    conf = (wd.ROOT / "deploy" / "ops.conf").read_text(encoding="utf-8")
    assert "\nLOG_COPY_MAX_MB=4096\n" in conf
    source = (wd.ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    assert "budget=LOGCOPY.max_bytes(conf)" in source


def test_copy_logs_exits_1_when_a_container_was_not_copied(monkeypatch, capsys):
    monkeypatch.setattr(wd, "inspect_project", lambda: [])
    monkeypatch.setattr(wd, "log_copy_step", lambda *a, **k: {"lines": 0, "errors": ["ideas: TimeoutExpired"]})
    assert wd.main(["--copy-logs"]) == 1                     # old code: always 0, so the caller never retried
    monkeypatch.setattr(wd, "log_copy_step", lambda *a, **k: {"lines": 3, "errors": []})
    assert wd.main(["--copy-logs"]) == 0
    monkeypatch.setattr(wd, "log_copy_step", lambda *a, **k: {"skipped": "another copy is running"})
    assert wd.main(["--copy-logs"]) == 1
    assert "another copy is running" in capsys.readouterr().out
