"""C-09 / T-767: the laptop archive receiver pulls snapshot batches resumably, verifies every SHA-256, acknowledges only
verified batches, stays above the free-space floor and never follows a path out of the inbox. SIMULATED data roots."""
import json
import sqlite3

import pytest

from data_backup import receiver, snapshot


def make_batch(outbox, name, files):
    """A real snapshot batch (manifest + COMPLETE) from a small data root."""
    root = outbox.parent / f"src-{name}"
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    con = sqlite3.connect(root / "state.sqlite3")
    con.execute("CREATE TABLE t (v TEXT)")
    con.executemany("INSERT INTO t VALUES (?)", [("x",), ("y",)])
    con.commit()
    con.close()
    snapshot.snapshot(root, outbox / name)
    return outbox / name


class CountingSource(receiver.DirSource):
    def __init__(self, root):
        super().__init__(root)
        self.read_bytes = 0

    def read(self, batch, path, offset):
        for block in super().read(batch, path, offset):
            self.read_bytes += len(block)
            yield block


PLENTY = lambda _p: 10**15   # noqa: E731


def test_pull_verifies_marks_and_acknowledges_then_is_a_no_op(tmp_path):
    outbox, inbox = tmp_path / "outbox", tmp_path / "inbox"
    make_batch(outbox, "20261015-200000", {"bars/a.parquet": b"A" * 5000, "notes.txt": b"hello"})
    src = CountingSource(outbox)
    out = receiver.pull(src, inbox, floor_bytes=0, free=PLENTY)
    assert out["received"] == ["20261015-200000"] and out["problems"] == [] and out["refused"] is None
    assert (inbox / "20261015-200000" / "data" / "bars" / "a.parquet").read_bytes() == b"A" * 5000
    assert snapshot.verify(inbox / "20261015-200000")["ok"]                 # the received copy passes the drill check
    ack = json.loads((outbox / "20261015-200000" / "ACK").read_text())
    assert ack["files"] == 3 and ack["batch"] == "20261015-200000"
    first = src.read_bytes
    again = receiver.pull(src, inbox, floor_bytes=0, free=PLENTY)
    assert again["received"] == [] and src.read_bytes == first and again["pending_bytes"] == 0


def test_an_interrupted_file_resumes_from_its_part(tmp_path):
    outbox, inbox = tmp_path / "outbox", tmp_path / "inbox"
    make_batch(outbox, "b1", {"big.bin": bytes(range(256)) * 400})          # 102,400 bytes
    target = inbox / "b1" / "data" / "big.bin"
    target.parent.mkdir(parents=True)
    (target.parent / "big.bin.part").write_bytes((bytes(range(256)) * 400)[:60_000])
    src = CountingSource(outbox)
    assert receiver.status(src, inbox)["pending"][0]["bytes_left"] < 102_400 + 10_000   # the part counts as fetched
    out = receiver.pull(src, inbox, floor_bytes=0, free=PLENTY)
    assert out["received"] == ["b1"]
    assert target.read_bytes() == bytes(range(256)) * 400
    big_read = src.read_bytes - sum(e["bytes"] for e in src.manifest("b1")["files"] if e["path"] != "big.bin")
    assert big_read == 102_400 - 60_000                                      # only the missing tail was read


def test_a_corrupted_source_file_is_never_acknowledged(tmp_path):
    outbox, inbox = tmp_path / "outbox", tmp_path / "inbox"
    batch = make_batch(outbox, "b1", {"a.bin": b"good" * 100})
    (batch / "data" / "a.bin").write_bytes(b"evil" * 100)                    # same size, different content
    out = receiver.pull(receiver.DirSource(outbox), inbox, floor_bytes=0, free=PLENTY)
    assert out["received"] == [] and any("SHA-256" in p for p in out["problems"])
    assert not (batch / "ACK").exists() and not (inbox / "b1" / "RECEIVED").exists()
    assert not list((inbox / "b1").rglob("*.part"))                         # the bad copy is not kept


def test_the_free_space_floor_stops_the_download_and_reports_what_is_pending(tmp_path):
    outbox, inbox = tmp_path / "outbox", tmp_path / "inbox"
    make_batch(outbox, "b1", {"a.bin": b"1" * 4000})
    make_batch(outbox, "b2", {"b.bin": b"2" * 4000})
    out = receiver.pull(receiver.DirSource(outbox), inbox, floor_bytes=10_000, free=lambda _p: 12_000)
    assert out["received"] == [] and "floor" in out["refused"]
    assert [p["batch"] for p in out["pending"]] == ["b1", "b2"] and out["pending_bytes"] > 8000
    assert not (outbox / "b1" / "ACK").exists() and not list(inbox.rglob("*.bin"))


@pytest.mark.parametrize("evil", ["../escape.txt", "/etc/passwd", "a/../../escape.txt", "C:/x.txt", "a\\..\\x.txt"])
def test_a_manifest_path_outside_the_batch_rejects_the_batch(tmp_path, evil):
    outbox, inbox = tmp_path / "outbox", tmp_path / "inbox"
    batch = make_batch(outbox, "b1", {"a.bin": b"x"})
    m = json.loads((batch / "manifest.json").read_text())
    m["files"].append({"path": evil, "kind": "file", "bytes": 1, "sha256": "0" * 64})
    (batch / "manifest.json").write_text(json.dumps(m))
    out = receiver.pull(receiver.DirSource(outbox), inbox, floor_bytes=0, free=PLENTY)
    assert out["received"] == [] and any("unsafe path" in p for p in out["problems"])
    assert not (tmp_path / "escape.txt").exists() and not (batch / "ACK").exists()


def test_incomplete_batches_and_unsafe_batch_names_are_skipped(tmp_path):
    outbox, inbox = tmp_path / "outbox", tmp_path / "inbox"
    batch = make_batch(outbox, "b1", {"a.bin": b"x"})
    (batch / "COMPLETE").unlink()                                            # the snapshot is still being written
    assert receiver.pull(receiver.DirSource(outbox), inbox, floor_bytes=0, free=PLENTY)["received"] == []

    class Evil(receiver.DirSource):
        def batches(self):
            return ["../outside"]
    out = receiver.pull(Evil(outbox), inbox, floor_bytes=0, free=PLENTY)
    assert any("unsafe batch name" in p for p in out["problems"])


def test_a_lost_ack_is_sent_again_without_downloading(tmp_path):
    outbox, inbox = tmp_path / "outbox", tmp_path / "inbox"
    make_batch(outbox, "b1", {"a.bin": b"x" * 10})
    src = CountingSource(outbox)
    receiver.pull(src, inbox, floor_bytes=0, free=PLENTY)
    (outbox / "b1" / "ACK").unlink()
    before = src.read_bytes
    out = receiver.pull(src, inbox, floor_bytes=0, free=PLENTY)
    assert out["acknowledged"] == ["b1"] and (outbox / "b1" / "ACK").exists() and src.read_bytes == before


def test_cli_status_and_pull(tmp_path, capsys):
    outbox, inbox = tmp_path / "outbox", tmp_path / "inbox"
    make_batch(outbox, "b1", {"a.bin": b"x" * 10})
    assert receiver.main(["status", "--source", str(outbox), "--inbox", str(inbox)]) == 0
    assert json.loads(capsys.readouterr().out)["pending"][0]["batch"] == "b1"
    assert receiver.main(["pull", "--source", str(outbox), "--inbox", str(inbox), "--floor-gb", "0"]) == 0
    assert json.loads(capsys.readouterr().out)["received"] == ["b1"]
