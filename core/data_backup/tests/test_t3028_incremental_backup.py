"""T-3028 (owner 6 Nov 2026): the nightly snapshot and the after-close copy were full ~12 GB trees every day. With
``--base`` (the previous verified copy) a file whose source is unchanged is not copied again but hard-linked to the
base's verified file, so the new copy is still a complete, verifiable tree and the restore drill passes; with
``--compress`` databases and text files are stored gzip-compressed and still verified file by file. SIMULATED data
root in temp folders. Old code: every file was written again (no base, no reuse, no compression)."""
from __future__ import annotations

import json
import os
import sqlite3

import pytest

from data_backup import snapshot as sn


def make_root(tmp_path):
    src = tmp_path / "data"
    (src / "replay-data" / "live_sessions" / "2026-11-05").mkdir(parents=True)
    (src / "orchestrator-state").mkdir(parents=True)
    conn = sqlite3.connect(src / "orchestrator-state" / "orchestrator.sqlite3")
    conn.execute("CREATE TABLE ideas (id INTEGER PRIMARY KEY, symbol TEXT)")
    conn.executemany("INSERT INTO ideas (symbol) VALUES (?)", [(f"S{i}" * 20,) for i in range(400)])
    conn.commit()
    conn.close()
    conn = sqlite3.connect(src / "orchestrator-state" / "news.sqlite3")
    conn.execute("CREATE TABLE news (id INTEGER PRIMARY KEY, title TEXT)")
    conn.executemany("INSERT INTO news (title) VALUES (?)", [(f"headline {i} " * 10,) for i in range(300)])
    conn.commit()
    conn.close()
    tape = src / "replay-data" / "live_sessions" / "2026-11-05" / "desk_quotes.ndjson"
    tape.write_text("".join(json.dumps({"r": i, "q": {"bid": 10.5, "ask": 11.0}}) + "\n" for i in range(2000)),
                    encoding="utf-8")
    (src / "replay-data" / "ticks.parquet").write_bytes(os.urandom(4096))    # already compressed: copied as is
    return src


def nlink(path):
    return os.stat(path).st_nlink


def test_an_unchanged_file_is_linked_not_copied_and_the_tree_stays_complete(tmp_path):
    src = make_root(tmp_path)
    first = sn.snapshot(src, tmp_path / "s1", compress=True)
    assert first["reused_files"] == 0 and first["written_bytes"] == first["bytes"]
    # the next day: one database changed, everything else unchanged
    conn = sqlite3.connect(src / "orchestrator-state" / "orchestrator.sqlite3")
    conn.execute("INSERT INTO ideas (symbol) VALUES ('NEW')")
    conn.commit()
    conn.close()
    second = sn.snapshot(src, tmp_path / "s2", base=tmp_path / "s1", compress=True)
    by_path = {e["path"]: e for e in second["files"]}
    assert set(by_path) == {e["path"] for e in first["files"]}                         # a full tree
    assert by_path["orchestrator-state/orchestrator.sqlite3"].get("reused") is None     # changed: copied
    assert by_path["orchestrator-state/orchestrator.sqlite3"]["rows"] == {"ideas": 401}
    reused = {p for p, e in by_path.items() if e.get("reused")}
    assert reused == {"orchestrator-state/news.sqlite3", "replay-data/live_sessions/2026-11-05/desk_quotes.ndjson",
                      "replay-data/ticks.parquet"}
    assert second["linked_files"] == 3 and second["link_fallbacks"] == 0
    old_news = tmp_path / "s1" / "data" / "orchestrator-state" / "news.sqlite3.gz"
    new_news = tmp_path / "s2" / "data" / "orchestrator-state" / "news.sqlite3.gz"
    assert os.path.samefile(old_news, new_news) and nlink(new_news) == 2               # one file on disk, not two
    assert second["written_bytes"] < second["bytes"]
    assert sn.verify(tmp_path / "s2")["ok"] is True
    # deleting the older copy (the D: retention) leaves the newer one whole and restorable
    import shutil
    shutil.rmtree(tmp_path / "s1")
    drill = sn.drill(tmp_path / "s2", tmp_path / "scratch")
    assert drill["ok"] is True and drill["problems"] == [] and drill["databases"] == 2 and drill["rows"] == 701
    restored = tmp_path / "scratch" / "orchestrator-state" / "news.sqlite3"
    assert restored.read_bytes()[:16] == sn.SQLITE_HEADER                               # restored under its own name


def test_compression_stores_databases_and_text_smaller_and_verifies_them(tmp_path):
    src = make_root(tmp_path)
    m = sn.snapshot(src, tmp_path / "s", compress=True)
    by_path = {e["path"]: e for e in m["files"]}
    db = by_path["orchestrator-state/orchestrator.sqlite3"]
    tape = by_path["replay-data/live_sessions/2026-11-05/desk_quotes.ndjson"]
    parquet = by_path["replay-data/ticks.parquet"]
    assert db["stored"].endswith(".gz") and db["bytes"] < db["raw_bytes"] and db["integrity"] == "ok"
    assert tape["stored"].endswith(".gz") and tape["bytes"] * 5 < tape["raw_bytes"]
    assert "stored" not in parquet                                                     # already compressed: as is
    assert sn.verify(tmp_path / "s")["ok"] is True
    # a damaged compressed copy is caught by verify and by the drill
    packed = tmp_path / "s" / "data" / db["stored"]
    packed.write_bytes(packed.read_bytes()[:-20])
    assert not sn.verify(tmp_path / "s")["ok"]


def test_a_changed_source_with_the_same_size_is_copied_again(tmp_path):
    src = make_root(tmp_path)
    sn.snapshot(src, tmp_path / "s1")
    tape = src / "replay-data" / "live_sessions" / "2026-11-05" / "desk_quotes.ndjson"
    body = tape.read_bytes()
    tape.write_bytes(body.replace(b"10.5", b"10.6"))                                    # same size, new content
    m = sn.snapshot(src, tmp_path / "s2", base=tmp_path / "s1")
    entry = next(e for e in m["files"] if e["path"].endswith("desk_quotes.ndjson"))
    assert entry.get("reused") is None and (tmp_path / "s2" / "data" / entry["path"]).read_bytes() == tape.read_bytes()


def test_an_unfinished_base_is_never_reused(tmp_path):
    src = make_root(tmp_path)
    sn.snapshot(src, tmp_path / "s1")
    (tmp_path / "s1" / "COMPLETE").unlink()
    m = sn.snapshot(src, tmp_path / "s2", base=tmp_path / "s1")
    assert m["reused_files"] == 0 and m["base"] is None


def test_a_link_that_cannot_be_made_falls_back_to_a_copy(tmp_path, monkeypatch):
    src = make_root(tmp_path)
    sn.snapshot(src, tmp_path / "s1")

    def no_link(a, b):
        raise OSError("links not supported here")
    monkeypatch.setattr(sn.os, "link", no_link)
    m = sn.snapshot(src, tmp_path / "s2", base=tmp_path / "s1")
    assert m["linked_files"] == 0 and m["link_fallbacks"] == 4 and sn.verify(tmp_path / "s2")["ok"] is True


def test_the_cli_takes_base_and_compress(tmp_path, capsys):
    src = make_root(tmp_path)
    assert sn.main(["snapshot", "--source", str(src), "--dest", str(tmp_path / "s1"), "--compress"]) == 0
    assert sn.main(["snapshot", "--source", str(src), "--dest", str(tmp_path / "s2"), "--compress",
                    "--base", str(tmp_path / "s1")]) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["reused_files"] == 4 and out["written_bytes"] == 0


def test_a_stored_gz_name_never_takes_another_source_files_name(tmp_path):
    """Lead review 6 Nov: notes.json next to notes.json.gz: compressing the first would overwrite the second's copy."""
    src = make_root(tmp_path)
    folder = src / "orchestrator-state"
    (folder / "notes.json").write_text('{"a": 1}' * 50, encoding="utf-8")
    import gzip as gz
    (folder / "notes.json.gz").write_bytes(gz.compress(b"the other file"))
    m = sn.snapshot(src, tmp_path / "s1", compress=True)
    by_path = {e["path"]: e for e in m["files"]}
    assert "stored" not in by_path["orchestrator-state/notes.json"]                  # kept as it is, not compressed
    assert gz.decompress((tmp_path / "s1" / "data" / "orchestrator-state" / "notes.json.gz").read_bytes()) == b"the other file"
    assert sn.verify(tmp_path / "s1")["ok"] is True
    m2 = sn.snapshot(src, tmp_path / "s2", base=tmp_path / "s1", compress=True)
    assert sn.verify(tmp_path / "s2")["ok"] is True and m2["reused_files"] == len(m2["files"])
    assert sn.drill(tmp_path / "s2", tmp_path / "scratch")["ok"] is True


@pytest.mark.parametrize("name",["client-cache", "watchdog", "archive-outbox"])
def test_the_archive_outbox_is_left_out_like_the_caches(tmp_path, name):
    src = make_root(tmp_path)
    (src / name).mkdir()
    (src / name / "x.json").write_text("{}", encoding="utf-8")
    m = sn.snapshot(src, tmp_path / "s")
    assert not [e for e in m["files"] if e["path"].startswith(name + "/")]
