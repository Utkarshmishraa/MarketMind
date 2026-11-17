"""T-3807 (live 17 Nov 2026, market-data in session, 15 times): "Quiet quote bodies not kept: [Errno 2] No such file or
directory: '/var/lib/mia/insight-data/rest_quotes_quiet.tmp' -> '.../rest_quotes_quiet.json'".

Root cause: two quote fetches each handed their save to a worker thread (asyncio.to_thread) and both wrote one fixed
temporary name; the first rename took it, the second found none. The shared atomic save (shared.atomic_file) gives each
writer its own temporary file. These tests run two writers at once, many times: on the old code the second rename
fails with FileNotFoundError."""
import json
import threading
from datetime import datetime, timedelta

import pytest

from market_data.chain import IST, InsightData
from shared.atomic_file import write_text_atomic


def _race(target, rounds=300):
    errors, start = [], threading.Barrier(2)

    def writer(tag):
        start.wait()
        for i in range(rounds):
            try:
                target(tag, i)
            except Exception as exc:   # noqa: BLE001 - collected and asserted below
                errors.append(exc)
    threads = [threading.Thread(target=writer, args=(tag,)) for tag in ("a", "b")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return errors


def test_two_writers_of_one_file_never_fail_and_leave_one_whole_file(tmp_path):
    path = tmp_path / "sub" / "state.json"   # the folder is created
    errors = _race(lambda tag, i: write_text_atomic(path, json.dumps({"writer": tag, "i": i, "pad": "x" * 2000})))
    assert errors == []
    body = json.loads(path.read_text(encoding="utf-8"))
    assert body["writer"] in ("a", "b") and len(body["pad"]) == 2000
    assert [p.name for p in path.parent.iterdir()] == ["state.json"]   # no temporary file left behind


def test_a_failed_save_leaves_the_old_file_and_no_temporary_file(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    write_text_atomic(path, "old")

    def refuse(src, dst):
        raise OSError("disk full")
    monkeypatch.setattr("shared.atomic_file.os.replace", refuse)
    with pytest.raises(OSError):
        write_text_atomic(path, "new")
    assert path.read_text() == "old" and [p.name for p in tmp_path.iterdir()] == ["state.json"]


def test_market_data_quiet_quote_saves_from_two_threads_never_fail(tmp_path, caplog):
    data = object.__new__(InsightData)   # only the quiet-spell bodies and their file (no Kite, no network)
    data._rest_file = tmp_path / "rest_quotes_quiet.json"
    since = datetime(2026, 11, 17, 15, 30, tzinfo=IST)
    wall = since + timedelta(minutes=5)
    data._rest_bodies = {f"NFO:X{i}": (0.0, {"last_price": i}) for i in range(50)}
    data._rest_wall = {name: wall for name in data._rest_bodies}
    errors = _race(lambda tag, i: data._keep_rest_bodies(since), rounds=200)
    assert errors == []
    assert not [r for r in caplog.records if "not_saved" in r.getMessage() or "not kept" in r.getMessage()]
    assert len(json.loads(data._rest_file.read_text(encoding="utf-8"))) == 50
