import sys
from pathlib import Path


AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (AI_APP_ROOT,):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.services import wealth_db  # noqa: E402


def test_resolve_db_path_defaults_to_project_root_data(monkeypatch):
    """Default DB is always at <project-root>/data/news.db regardless of WSL."""
    monkeypatch.delenv("DB_PATH", raising=False)
    path = wealth_db.resolve_db_path("")

    assert path.replace("\\", "/").endswith("server/data/news.db")


def test_resolve_db_path_same_regardless_of_wsl_interop(monkeypatch):
    """WSL_INTEROP must not silently redirect the DB to a hidden home-dir path."""
    monkeypatch.setenv("WSL_INTEROP", "/run/WSL/1_interop")
    monkeypatch.setattr(wealth_db.os, "name", "posix")
    monkeypatch.delenv("DB_PATH", raising=False)

    path = wealth_db.resolve_db_path("")

    assert path.endswith("data/news.db")
    assert ".local/share" not in path


def test_resolve_db_path_converts_windows_path_for_posix(monkeypatch):
    """On Linux/WSL: a Windows-style DB_PATH is translated to its /mnt/<drive>/... mount."""
    monkeypatch.setattr(wealth_db.os, "name", "posix")

    path = wealth_db.resolve_db_path(r"C:\Users\Utkarsh Mishra\data\news.db")

    assert path == "/mnt/c/Users/Utkarsh Mishra/data/news.db"


def test_resolve_db_path_native_windows_no_wsl_conversion(monkeypatch):
    """On Windows (os.name == 'nt'): Windows-style paths are NOT converted to /mnt/... mounts."""
    monkeypatch.setattr(wealth_db.os, "name", "nt")

    path = wealth_db.resolve_db_path(r"D:\server-data\news.db")

    # The critical guarantee: preserve the native Windows path without relying
    # on the test runner itself to be Windows.
    assert path == r"D:\server-data\news.db"


def test_resolve_db_path_keeps_relative_paths_under_project_root(monkeypatch):
    monkeypatch.delenv("DB_PATH", raising=False)
    path = wealth_db.resolve_db_path("./data/news.db")

    # Must resolve under the server root (core/server/data/news.db), not the current directory
    assert path.replace("\\", "/").endswith("server/data/news.db")


def test_resolve_db_path_explicit_absolute_path_used_as_is(monkeypatch):
    monkeypatch.setattr(wealth_db.os, "name", "posix")

    resolved = wealth_db.resolve_db_path("/mnt/d/server-data/news.db")

    assert resolved == "/mnt/d/server-data/news.db"


def test_apply_preferred_sqlite_pragmas_falls_back_from_wal():
    class FakeConnection:
        def __init__(self):
            self.calls = []

        def execute(self, statement):
            self.calls.append(statement)
            if statement == "PRAGMA journal_mode=WAL":
                raise wealth_db.sqlite3.OperationalError("WAL unsupported")

    conn = FakeConnection()

    wealth_db.apply_preferred_sqlite_pragmas(conn)

    assert conn.calls == [
        "PRAGMA journal_mode=WAL",
        "PRAGMA journal_mode=DELETE",
        "PRAGMA busy_timeout=30000",
    ]


def test_apply_preferred_sqlite_pragmas_ignores_unavailable_journal_modes():
    class FakeConnection:
        def __init__(self):
            self.calls = []

        def execute(self, statement):
            self.calls.append(statement)
            raise wealth_db.sqlite3.OperationalError("journal mode unavailable")

    conn = FakeConnection()

    wealth_db.apply_preferred_sqlite_pragmas(conn)

    assert conn.calls == [
        "PRAGMA journal_mode=WAL",
        "PRAGMA journal_mode=DELETE",
        "PRAGMA busy_timeout=30000",
    ]
