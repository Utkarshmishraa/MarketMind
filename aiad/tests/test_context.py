import hashlib
import os
from threading import Event

import pytest

from aiad.context import GitSnapshot, IndexFailure, RepositoryIndex


@pytest.fixture
def repository(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "tests").mkdir()
    (root / "module.py").write_bytes(b"def alpha():\r\n    return 42\r\n")
    (root / "tests" / "test_module.py").write_bytes(
        b"def test_alpha():\n    assert 42 == 42\n"
    )
    index = RepositoryIndex(tmp_path / "state")
    project = index.attach(root)
    yield root, index, project
    index.close()


def test_attachment_is_idempotent_and_no_git_data_fabricated(repository):
    root, index, project = repository
    assert index.attach(root).project_id == project.project_id
    assert project.git is None and project.warnings
    assert (index.data_dir / "repository-index.sqlite3").exists()
    assert not (root / "repository-index.sqlite3").exists()


def test_explicit_git_metadata_is_recorded(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    index = RepositoryIndex(tmp_path / "state")
    try:
        supplied = GitSnapshot(
            head="abc",
            branch="main",
            status=(" M module.py",),
            provenance="trusted backend snapshot",
        )
        project = index.attach(root, git_snapshot=supplied)
        assert index.project(project.project_id).git == supplied
    finally:
        index.close()


def test_storage_inside_attached_root_rejected_without_writing(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    state = root / "private-state"
    index = RepositoryIndex(state)
    with pytest.raises(IndexFailure, match="INDEX_STORAGE_INSIDE_REPOSITORY"):
        index.attach(root)
    assert not state.exists()
    index.close()


@pytest.mark.parametrize("suffix", ["", "-journal", "-wal", "-shm"])
def test_hardlinked_database_and_sidecars_rejected_without_modifying_target(
    tmp_path, suffix
):
    root = tmp_path / "repo"
    root.mkdir()
    state = tmp_path / "state"
    state.mkdir()
    outside = tmp_path / "unrelated.txt"
    outside.write_bytes(b"must remain intact")
    os.link(outside, state / ("repository-index.sqlite3" + suffix))
    index = RepositoryIndex(state)
    try:
        with pytest.raises(IndexFailure, match="INVALID_INDEX_"):
            index.attach(root)
        assert outside.read_bytes() == b"must remain intact"
        assert index._conn is None
    finally:
        index.close()


def test_linked_storage_parent_rejected_before_creating_state(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    link = tmp_path / "linked"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Windows symlink privilege unavailable")
    index = RepositoryIndex(link / "state")
    with pytest.raises(IndexFailure, match="LINKED_INDEX_STORAGE"):
        index.attach(root)
    assert not (outside / "state").exists()


def test_closed_index_reopens_and_preserves_exact_snapshot(repository):
    _, index, project = repository
    index.index(project.project_id)
    expected = index.snippet(project.project_id, "module.py")
    index.close()
    assert index.snippet(project.project_id, "module.py") == expected


def test_corrupt_database_failure_closes_connection_and_can_retry(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    state = tmp_path / "state"
    state.mkdir()
    database = state / "repository-index.sqlite3"
    database.write_bytes(b"not a sqlite database")
    index = RepositoryIndex(state)
    with pytest.raises(IndexFailure, match="INDEX_DATABASE_ERROR"):
        index.attach(root)
    assert index._conn is None
    assert database.read_bytes() == b"not a sqlite database"
    database.unlink()
    try:
        project = index.attach(root)
        assert index.project(project.project_id) == project
    finally:
        index.close()


def test_corrupt_cached_source_is_not_returned_with_original_hash(repository):
    _, index, project = repository
    index.index(project.project_id)
    with index.conn:
        index.conn.execute(
            "UPDATE files SET content=? WHERE project_id=? AND path=?",
            (b"tampered alpha", project.project_id, "module.py"),
        )
    with pytest.raises(IndexFailure, match="CORRUPT_SOURCE_SNAPSHOT"):
        index.snippet(project.project_id, "module.py")
    with pytest.raises(IndexFailure, match="CORRUPT_SOURCE_SNAPSHOT"):
        index.search(project.project_id, "tampered")
    assert index.index(project.project_id).updated == 1
    assert index.search(project.project_id, "tampered") == []
    assert "def alpha" in index.snippet(project.project_id, "module.py").content


def test_source_lines_preserve_unicode_separators_and_mixed_endings(repository):
    root, index, project = repository
    raw = "first\u2028still first\vstill first\r\nsecond\rthird\nfourth".encode()
    (root / "mixed.txt").write_bytes(raw)
    report = index.index(project.project_id)
    assert report.search_backend == "literal"
    first = index.snippet(project.project_id, "mixed.txt", 1, 1)
    assert first.content == "first\u2028still first\vstill first\r\n"
    assert (
        index.snippet(project.project_id, "mixed.txt", 2, 3).content
        == "second\rthird\n"
    )
    assert index.snippet(project.project_id, "mixed.txt").content.encode() == raw
    assert index.search(project.project_id, "first\u2028still")[0].start_line == 1
    assert index.snippet(project.project_id, "mixed.txt").end_line == 4


def test_exact_source_hash_lines_symbols_and_test_hint(repository):
    root, index, project = repository
    report = index.index(project.project_id)
    assert report.updated == 2 and report.deleted == 0
    snippet = index.snippet(project.project_id, "module.py", 1, 2)
    assert snippet.content.encode() == (root / "module.py").read_bytes()
    assert (
        snippet.source_sha256
        == hashlib.sha256((root / "module.py").read_bytes()).hexdigest()
    )
    assert snippet.language == "python" and snippet.symbols == ("alpha",)
    assert index.snippet(project.project_id, "tests/test_module.py").test_hint


def test_incremental_index_only_writes_changed_file_and_removes_deleted(repository):
    root, index, project = repository
    index.index(project.project_id)
    report = index.index(project.project_id)
    assert report.updated == 0 and report.unchanged == 2
    old_rowid = index.conn.execute(
        "SELECT rowid FROM files WHERE path='tests/test_module.py'"
    ).fetchone()[0]
    (root / "module.py").write_bytes(b"def beta():\n    return 99\n")
    report = index.index(project.project_id)
    assert report.updated == 1 and report.unchanged == 1
    assert (
        index.conn.execute(
            "SELECT rowid FROM files WHERE path='tests/test_module.py'"
        ).fetchone()[0]
        == old_rowid
    )
    (root / "module.py").unlink()
    report = index.index(project.project_id)
    assert report.deleted == 1 and index.search(project.project_id, "beta") == []
    with pytest.raises(IndexFailure, match="UNKNOWN_SOURCE"):
        index.snippet(project.project_id, "module.py")


def test_sensitive_binary_generated_oversized_and_redacted_files_reported(repository):
    root, index, project = repository
    (root / ".env").write_text("password=never-read", encoding="utf-8")
    (root / "ordinary.txt").write_text("password=never-persisted", encoding="utf-8")
    (root / "binary.dat").write_bytes(b"a\x00b")
    (root / "dist").mkdir()
    (root / "dist" / "bundle.js").write_text("huge generated", encoding="utf-8")
    (root / "huge.txt").write_bytes(b"x" * (index.max_file_bytes + 1))
    report = index.index(project.project_id)
    reasons = {item.path: item.reason for item in report.skipped}
    assert reasons[".env"] == "SENSITIVE_PATH"
    assert reasons["ordinary.txt"] == "REDACTED_CONTENT"
    assert (
        reasons["binary.dat"] == "BINARY_FILE" and reasons["huge.txt"] == "BYTE_LIMIT"
    )
    assert "dist" in reasons
    payload = b"".join(
        row[0] for row in index.conn.execute("SELECT content FROM files")
    )
    assert b"never-read" not in payload and b"never-persisted" not in payload


@pytest.mark.parametrize("fts", [True, False])
def test_search_returns_exact_snippet_and_fts_fallback(tmp_path, fts):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_bytes(b"first\r\nneedle\r\nlast\r\n")
    index = RepositoryIndex(tmp_path / "state", enable_fts=fts)
    try:
        project = index.attach(root)
        index.index(project.project_id)
        result = index.search(project.project_id, "needle")
        assert len(result) == 1 and result[0].path == "source.py"
        assert result[0].content == "first\r\nneedle\r\nlast\r\n"
        assert index.search(project.project_id, '" OR *') == []
    finally:
        index.close()


def test_project_isolation_and_unknown_ids(repository, tmp_path):
    _, index, project = repository
    second = tmp_path / "second"
    second.mkdir()
    (second / "private.py").write_text("otheronly", encoding="utf-8")
    other = index.attach(second)
    index.index(project.project_id)
    index.index(other.project_id)
    assert index.search(project.project_id, "otheronly") == []
    with pytest.raises(IndexFailure, match="UNKNOWN_SOURCE"):
        index.snippet(project.project_id, "private.py")
    with pytest.raises(IndexFailure, match="UNKNOWN_PROJECT"):
        index.search("invented", "alpha")


@pytest.mark.parametrize("fts", [True, False])
def test_literal_search_handles_identifiers_punctuation_unicode_and_limits(
    tmp_path, fts
):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "a.txt").write_bytes(b"prefix\r\nfoo bar\r\nsuffix\r\n")
    (root / "b.txt").write_text(
        "header\nheader\nheader\nheader\nfoo_bar Straße 100% [x]\n", encoding="utf-8"
    )
    (root / "c.txt").write_text("foo_bar\n", encoding="utf-8")
    index = RepositoryIndex(tmp_path / "state", enable_fts=fts)
    try:
        project = index.attach(root)
        index.index(project.project_id)
        result = index.search(project.project_id, "foo_bar", limit=1)
        assert len(result) == 1 and result[0].path == "b.txt"
        assert result[0].start_line == 3 and result[0].end_line == 5
        assert "foo_bar" in result[0].content
        for query in ("STRASSE", "100%", "[x]", "oo_b"):
            assert index.search(project.project_id, query)[0].path == "b.txt"
        assert index.search(project.project_id, "foo-bar") == []
        assert index.search(project.project_id, "foo\nbar") == []
    finally:
        index.close()


def test_cancelled_index_preserves_previous_snapshot(repository):
    root, index, project = repository
    index.index(project.project_id)
    old_hash = index.snippet(project.project_id, "module.py").source_sha256
    (root / "module.py").write_text("changed", encoding="utf-8")
    cancel = Event()
    cancel.set()
    with pytest.raises(IndexFailure, match="CANCELLED"):
        index.index(project.project_id, cancel=cancel)
    assert index.snippet(project.project_id, "module.py").source_sha256 == old_hash


def test_incomplete_scan_and_budget_do_not_remove_old_files(repository):
    _, index, project = repository
    index.index(project.project_id)
    index.max_entries = 1
    with pytest.raises(IndexFailure, match="INDEX_ENTRY_LIMIT"):
        index.index(project.project_id)
    assert index.conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 2
    index.max_entries = 5000
    index.max_total_bytes = 1
    with pytest.raises(IndexFailure, match="INDEX_BYTE_LIMIT"):
        index.index(project.project_id)
    assert index.conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 2


def test_symlink_escape_excluded(repository, tmp_path):
    root, index, project = repository
    outside = tmp_path / "outside.txt"
    outside.write_text("external", encoding="utf-8")
    try:
        (root / "link.txt").symlink_to(outside)
    except OSError:
        pytest.skip("Windows symlink privilege unavailable")
    report = index.index(project.project_id)
    assert any(
        s.path == "link.txt" and s.reason == "LINK_OR_REPARSE" for s in report.skipped
    )


def test_fts_rebuilt_when_reopening_fallback_index(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.txt").write_text("persistedneedle", encoding="utf-8")
    state = tmp_path / "state"
    index = RepositoryIndex(state, enable_fts=False)
    project = index.attach(root)
    index.index(project.project_id)
    index.close()
    reopened = RepositoryIndex(state, enable_fts=True)
    try:
        assert len(reopened.search(project.project_id, "persistedneedle")) == 1
        assert reopened.index(project.project_id).updated == 0
    finally:
        reopened.close()


def test_all_reads_go_through_runner_and_missing_source_clears_no_snapshot(
    repository, monkeypatch
):
    _, index, project = repository
    original = index.runner.run
    operations = []

    def observe(request, cancel=None):
        operations.append(request.operation)
        return original(request, cancel)

    monkeypatch.setattr(index.runner, "run", observe)
    index.index(project.project_id)
    assert set(operations) == {"list_directory", "read_file"}
    assert not index.runner._grants


def test_cancellation_during_database_update_rolls_back_entire_snapshot(repository):
    root, index, project = repository
    index.index(project.project_id)
    old_hash = index.snippet(project.project_id, "module.py").source_sha256
    (root / "module.py").write_bytes(b"new version")
    cancel = Event()

    def cancel_on_insert(statement):
        if statement.startswith("INSERT OR REPLACE INTO files"):
            cancel.set()

    index.conn.set_trace_callback(cancel_on_insert)
    with pytest.raises(IndexFailure, match="CANCELLED"):
        index.index(project.project_id, cancel=cancel)
    index.conn.set_trace_callback(None)
    assert index.snippet(project.project_id, "module.py").source_sha256 == old_hash


def test_incorrect_source_hash_cannot_enter_index(repository, monkeypatch):
    _, index, project = repository
    original = index.runner.run

    def corrupted(request, cancel=None):
        result = original(request, cancel)
        if request.operation == "read_file" and result.status == "ok":
            return result.model_copy(update={"source_sha256": "incorrect"})
        return result

    monkeypatch.setattr(index.runner, "run", corrupted)
    with pytest.raises(IndexFailure, match="INCOMPLETE_SOURCE_READ"):
        index.index(project.project_id)
    assert index.conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 0


def test_disappearing_file_cannot_trigger_partial_deletion(repository, monkeypatch):
    from aiad.tools import ToolResult

    _, index, project = repository
    index.index(project.project_id)
    original = index.runner.run

    def disappear(request, cancel=None):
        if request.operation == "read_file":
            return ToolResult(status="error", code="FILESYSTEM_ERROR")
        return original(request, cancel)

    monkeypatch.setattr(index.runner, "run", disappear)
    with pytest.raises(IndexFailure, match="FILESYSTEM_ERROR"):
        index.index(project.project_id)
    assert index.conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 2


# ---- T-156 detach and indexed_at ----

def test_index_records_indexed_at_and_detach_removes_entry(repository):
    root, index, project = repository
    assert project.indexed_at is None
    index.index(project.project_id)
    assert index.project(project.project_id).indexed_at is not None
    removed = index.detach(root)
    assert removed.project_id == project.project_id
    for table in ("projects", "files", "skips"):
        assert index.conn.execute(
            f"SELECT COUNT(*) FROM {table} WHERE project_id=?", (project.project_id,)
        ).fetchone()[0] == 0
    if index.fts:
        assert index.conn.execute(
            "SELECT COUNT(*) FROM file_search WHERE project_id=?", (project.project_id,)
        ).fetchone()[0] == 0
    with pytest.raises(IndexFailure, match="UNKNOWN_PROJECT"):
        index.project(project.project_id)
    assert (root / "module.py").exists()  # the repository itself is untouched
    with pytest.raises(IndexFailure, match="UNKNOWN_PROJECT"):
        index.detach(root)


def test_detach_stale_root_that_no_longer_exists_and_by_project_id(tmp_path):
    index = RepositoryIndex(tmp_path / "state")
    try:
        gone = tmp_path / "gone"
        gone.mkdir()
        stale = index.attach(gone)
        gone.rmdir()
        assert index.detach(str(gone)).project_id == stale.project_id
        other = tmp_path / "other"
        other.mkdir()
        kept = index.attach(other)
        third = tmp_path / "third"
        third.mkdir()
        by_id = index.attach(third)
        assert index.detach(by_id.project_id).root == by_id.root
        assert index.project(kept.project_id).root == kept.root
    finally:
        index.close()


def test_cli_detach(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from aiad.cli import main

    monkeypatch.setenv("AIAD_DATA_DIR", str(tmp_path / "data"))
    root = tmp_path / "repo"
    root.mkdir()
    (root / "a.py").write_bytes(b"x = 1\n")
    runner = CliRunner()
    missing = runner.invoke(main.app, ["detach", str(root)])
    assert missing.exit_code == 1
    assert runner.invoke(main.app, ["attach", str(root)]).exit_code == 0
    result = runner.invoke(main.app, ["detach", str(root)])
    assert result.exit_code == 0, result.output
    assert "Detached" in result.output
    again = runner.invoke(main.app, ["detach", str(root)])
    assert again.exit_code == 1 and "UNKNOWN_PROJECT" in again.output
    listing = runner.invoke(main.app, ["projects"])
    assert str(root) not in listing.output
