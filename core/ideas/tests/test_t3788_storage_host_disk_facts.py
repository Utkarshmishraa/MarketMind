"""T-3788 follow-up: when the host watchdog cannot write D:'s free space for the raw capture's disk guard it puts a plain
line in status.json ``host_disk_facts``; System > Storage (GET /api/ideas/operations/storage) shows it as a check row,
so the guard can never be off with nothing on screen. Fixture files in a temporary folder, fixed clock."""
from __future__ import annotations

import asyncio
import json

from ideas import storage_view as sv
from ideas.tests.test_t1516_storage_view import NOW, body

LINE = ("the host drive's free space for the raw capture's disk guard could not be written to /data/archive-outbox/"
        "host-disk.json (PermissionError: denied): the collector judges raw capture on its own disk view")


def _view(tmp_path, status: dict | str | None) -> dict:
    (tmp_path / "storage.json").write_text(json.dumps(body()), encoding="utf-8")
    if status is not None:
        (tmp_path / "status.json").write_text(status if isinstance(status, str) else json.dumps(status), encoding="utf-8")
    return asyncio.run(sv.StorageView(tmp_path / "storage.json", now=lambda: NOW).get())


def test_an_unwritten_disk_facts_file_is_a_check_row_in_plain_words(tmp_path):
    view = _view(tmp_path, {"host_disk_facts": LINE})
    row = next(p for p in view["problems"] if p.get("id") == "host_disk_facts")
    assert row == {"level": "check", "id": "host_disk_facts", "text": LINE}
    assert view["level"] == "check" and LINE in view["headline"]


def test_written_facts_or_no_status_file_add_nothing(tmp_path):
    assert _view(tmp_path, {"host_disk_facts": None})["level"] == "ok"
    (tmp_path / "none").mkdir()
    assert _view(tmp_path / "none", None)["problems"] == []
    assert _view(tmp_path, "{not json")["problems"] == []   # the watchdog card reports an unreadable status file
