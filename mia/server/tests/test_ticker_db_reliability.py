from src.services import ticker_intelligence_service as ticker_service
from src.services.wealth_db import connect_db as shared_connect_db


def test_watchlist_writes_use_shared_wal_connection(monkeypatch, tmp_path):
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setattr(ticker_service, "_db_initialized", False)
    opened: list[str] = []

    def tracked_connect(path=None, timeout=30):
        opened.append(str(path))
        return shared_connect_db(path, timeout)

    monkeypatch.setattr(ticker_service, "connect_db", tracked_connect)

    result = ticker_service.add_ticker_watchlist("infy", source="test")

    assert result["added"] is True
    assert result["symbol"] == "INFY"
    assert opened
    with shared_connect_db(str(db_path)) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert conn.execute(
            "SELECT COUNT(*) FROM ticker_watchlist WHERE symbol = 'INFY'"
        ).fetchone()[0] == 1
