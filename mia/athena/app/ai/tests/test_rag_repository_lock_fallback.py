import sqlite3

from src.services import rag_repository as rag


class _LockedConn:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, *_args, **_kwargs):
        raise sqlite3.OperationalError("database is locked")


def _locked_connect(*_args, **_kwargs):
    return _LockedConn()


def test_get_metrics_returns_fallback_when_db_locked(monkeypatch):
    monkeypatch.setattr(rag, "_connect_db", _locked_connect)
    monkeypatch.setattr(rag, "_ensure_db", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(rag, "_bootstrap_from_existing_data", lambda: False)

    payload = rag.get_metrics()

    assert payload["documents"]["count"] == 0
    assert payload["offline"] is True
    assert payload["locked"] is True


def test_list_documents_returns_fallback_when_db_locked(monkeypatch):
    monkeypatch.setattr(rag, "_connect_db", _locked_connect)
    monkeypatch.setattr(rag, "_ensure_db", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(rag, "_bootstrap_from_existing_data", lambda: False)

    payload = rag.list_documents(limit=20)

    assert payload["count"] == 0
    assert payload["items"] == []
    assert payload["offline"] is True
    assert payload["locked"] is True
