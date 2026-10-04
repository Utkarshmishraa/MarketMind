import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.services import ticker_intelligence_service as tis  # noqa: E402
from src.services.nifty50_universe import NIFTY50_SYMBOLS, parse_nifty50_constituents  # noqa: E402


def _reset_service_state():
    tis._db_initialized = False
    tis._scanner_started = False
    tis._scanner_state["running"] = False
    tis._scanner_state["symbolsProcessed"] = 0
    tis._scanner_state["symbolsTotal"] = 0
    tis._scanner_state["lastError"] = None
    tis._scanner_state["resumeFrom"] = 0
    tis._scanner_state["phase"] = "idle"
    if tis._scan_execution_lock.locked():
        tis._scan_execution_lock.release()


def test_prioritize_scan_rows_prefers_portfolio_then_recent_signal(monkeypatch, tmp_path):
    _reset_service_state()
    holdings_path = tmp_path / "holdings_snapshot.json"
    holdings_path.write_text('{"holdings":[{"symbol":"SBIN"}]}', encoding="utf-8")
    monkeypatch.setattr(tis, "_HOLDINGS_SNAPSHOT_PATH", holdings_path)

    now = datetime.now(timezone.utc)
    rows = [
        ("INFY", "Infosys Limited", "NSE", 1, (now - timedelta(hours=12)).isoformat(), "BUY", 0.81, (now - timedelta(hours=6)).isoformat()),
        ("SBIN", "State Bank of India", "NSE", 1, (now - timedelta(hours=1)).isoformat(), "WATCH", 0.2, None),
        ("TCS", "TCS", "NSE", 1, (now - timedelta(hours=24)).isoformat(), "SELL", 0.88, (now - timedelta(hours=2)).isoformat()),
    ]

    ordered = tis._prioritize_scan_rows(rows)

    assert [row[0] for row in ordered] == ["SBIN", "TCS", "INFY"]


def test_load_portfolio_symbols_ignores_zero_quantity_rows(monkeypatch, tmp_path):
    _reset_service_state()
    holdings_path = tmp_path / "holdings_snapshot.json"
    holdings_path.write_text(
        '{"holdings":[{"symbol":"ABB","quantity":0},{"symbol":"SBIN","quantity":5}]}',
        encoding="utf-8",
    )
    monkeypatch.setattr(tis, "_HOLDINGS_SNAPSHOT_PATH", holdings_path)

    assert tis._load_portfolio_symbols() == {"SBIN"}


def test_non_equity_keyword_filter_excludes_etf_like_rows():
    assert tis._is_excluded_non_equity_instrument("LIQUIDIETF", "ICICI PRUDENTIAL BSE LIQUID RATE ETF") is True
    assert tis._is_excluded_non_equity_instrument("MOM100", "MOTILAL OSWAL NIFTY MIDCAP 100 ETF") is True
    assert tis._is_excluded_non_equity_instrument("GLDCASINAV", "Gold ETF NAV") is True
    assert tis._is_excluded_non_equity_instrument("HALDYNGL-BE", "Haldyn Glass") is True
    assert tis._is_excluded_non_equity_instrument("VIVIDEL-ST", "Vivid Mercantile") is True
    assert tis._is_excluded_non_equity_instrument("INFY", "Infosys Limited") is False


def test_nifty50_constituent_parser_reads_official_csv():
    rows = [
        {"Symbol": f"STOCK{index}", "Company Name": f"Company {index}", "Industry": "Test"}
        for index in range(1, 51)
    ]
    csv_text = "Symbol,Company Name,Industry\n" + "\n".join(
        f'{row["Symbol"]},{row["Company Name"]},{row["Industry"]}' for row in rows
    )

    parsed = parse_nifty50_constituents(csv_text)

    assert len(parsed) == 50
    assert parsed[0] == {
        "symbol": "STOCK1",
        "companyName": "Company 1",
        "exchange": "NSE",
        "assetType": "STOCK",
    }
    assert len(NIFTY50_SYMBOLS) == 50
    assert len({row["symbol"] for row in parsed}) == 50


def test_nifty50_constituent_parser_rejects_incomplete_csv():
    with pytest.raises(ValueError, match="NIFTY 50 constituents"):
        parse_nifty50_constituents("Symbol,Company Name\nINFY,Infosys\n")


def test_adaptive_thresholds_relax_in_high_volatility():
    low_vol = {"price": {"current": 100}, "indicators": {"atr": 1.0, "volumeRatio": 1.4}}
    high_vol = {"price": {"current": 100}, "indicators": {"atr": 6.0, "volumeRatio": 1.4}}

    low_conf_floor = tis._adaptive_confidence_floor("BREAKOUT", low_vol)
    high_conf_floor = tis._adaptive_confidence_floor("BREAKOUT", high_vol)
    low_volume_floor = tis._adaptive_volume_floor("BREAKOUT", low_vol)
    high_volume_floor = tis._adaptive_volume_floor("BREAKOUT", high_vol)

    assert high_conf_floor < low_conf_floor
    assert high_volume_floor < low_volume_floor


def test_trigger_ticker_scan_starts_background_job(monkeypatch):
    _reset_service_state()
    started = {"count": 0}

    class _ImmediateThread:
        def __init__(self, target=None, kwargs=None, **_rest):
            self._target = target
            self._kwargs = kwargs or {}

        def start(self):
            started["count"] += 1
            self._target(**self._kwargs)

    monkeypatch.setattr(tis.threading, "Thread", _ImmediateThread)
    monkeypatch.setattr(
        tis,
        "run_ticker_scan",
        lambda force_universe_refresh=False, max_symbols=None: {
            "symbolsScanned": 3,
            "alertsCreated": 1,
            "durationMs": 25,
            "source": "test",
        },
    )

    result = tis.trigger_ticker_scan(force_universe_refresh=True, max_symbols=5)

    assert result["accepted"] is True
    assert result["source"] == "manual_trigger"
    assert started["count"] == 1


def test_trigger_ticker_scan_returns_in_progress_when_running():
    _reset_service_state()
    tis._scanner_state["running"] = True
    tis._scanner_state["symbolsProcessed"] = 7
    tis._scanner_state["lastDurationMs"] = 123

    result = tis.trigger_ticker_scan(force_universe_refresh=False, max_symbols=None)

    assert result["accepted"] is False
    assert result["running"] is True
    assert result["symbolsScanned"] == 7


def test_trigger_ticker_scan_clears_queued_state_when_scan_already_in_progress(monkeypatch):
    _reset_service_state()

    class _ImmediateThread:
        def __init__(self, target=None, kwargs=None, **_rest):
            self._target = target
            self._kwargs = kwargs or {}

        def start(self):
            self._target(**self._kwargs)

    monkeypatch.setattr(tis.threading, "Thread", _ImmediateThread)
    monkeypatch.setattr(
        tis,
        "run_ticker_scan",
        lambda force_universe_refresh=False, max_symbols=None, force_restart=False: {
            "symbolsScanned": 0,
            "alertsCreated": 0,
            "durationMs": 0,
            "source": "in_progress",
            "completed": False,
        },
    )

    result = tis.trigger_ticker_scan(force_universe_refresh=False, max_symbols=None)

    assert result["accepted"] is True
    assert tis._scanner_state["running"] is False
    assert tis._scanner_state["phase"] == "idle"


def test_ticker_scan_generates_deduped_alerts(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))

    tis._ensure_db()

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS market_events (
                event_key TEXT PRIMARY KEY,
                symbol TEXT NOT NULL,
                capture_date TEXT NOT NULL,
                captured_at TEXT NOT NULL,
                headline TEXT NOT NULL,
                ai_summary TEXT NOT NULL DEFAULT '',
                impact TEXT NOT NULL DEFAULT '',
                confidence REAL NOT NULL DEFAULT 0,
                related_companies TEXT NOT NULL DEFAULT '[]',
                tags TEXT NOT NULL DEFAULT '[]',
                source TEXT NOT NULL DEFAULT '',
                payload_json TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO ticker_universe (symbol, company_name, exchange, active, updated_at)
            VALUES ('INFY', 'Infosys Limited', 'NSE', 1, '2026-07-30T00:00:00+00:00')
            """
        )
        conn.execute(
            """
            INSERT INTO market_events
            (event_key, symbol, capture_date, captured_at, headline, ai_summary, impact, confidence, related_companies, tags, source, payload_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "evt-1",
                "INFY",
                "2026-07-30",
                "2026-07-30T10:00:00+00:00",
                "Infosys breaks out after earnings",
                "Strong earnings support momentum",
                "BREAKOUT",
                0.91,
                "[]",
                "[]",
                "test",
                "{}",
            ),
        )
        conn.commit()

    monkeypatch.setattr(tis, "sync_ticker_universe", lambda force_refresh=False: {"active": 1, "total": 1, "source": "test"})
    monkeypatch.setattr(
        tis,
        "_fetch_technical_worker",
        lambda symbol, exchange="NSE": {
            "symbol": symbol,
            "trend": "BULLISH",
            "price": {"current": 100, "pctChange": 0, "dayHigh": 101, "dayLow": 99},
            "avgVolume20d": 2_000_000,
            "dataPoints": 60,
            "indicators": {"volumeRatio": 2.0},
        },
    )

    first = tis.run_ticker_scan(force_universe_refresh=False)
    second = tis.run_ticker_scan(force_universe_refresh=False)

    assert first["symbolsScanned"] == 1
    assert first["alertsCreated"] == 1
    assert second["alertsCreated"] == 0

    alerts = tis.list_ticker_alerts(limit=10)
    assert alerts["count"] == 1
    assert alerts["items"][0]["symbol"] == "INFY"
    assert alerts["items"][0]["signal"] == "BREAKOUT"


def test_ticker_scan_recovers_previously_rejected_unchanged_signal(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    tis._ensure_db()

    with tis._sse_queue_lock:
        tis._sse_alert_queue.clear()
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ticker_universe
            (symbol, company_name, exchange, active, last_signal, last_confidence,
             last_gate_status, last_rejection_reason, updated_at)
            VALUES ('INFY', 'Infosys Limited', 'NSE', 1, 'BUY', 0.54,
                    'rejected', 'confidence_below_threshold', '2026-07-30T00:00:00+00:00')
            """
        )
        conn.commit()

    monkeypatch.setattr(tis, "sync_ticker_universe", lambda force_refresh=False: {"active": 1, "total": 1, "source": "test"})
    monkeypatch.setattr(
        tis,
        "_fetch_technical_worker",
        lambda symbol, exchange="NSE": {
            "symbol": symbol,
            "signal": "BUY",
            "confidence": 0.86,
            "trend": "BULLISH",
            "price": {"current": 100, "pctChange": 0, "dayHigh": 101, "dayLow": 99},
            "avgVolume20d": 2_000_000,
            "dataPoints": 60,
            "indicators": {"atr": 3.0, "volumeRatio": 1.2},
        },
    )

    result = tis.run_ticker_scan(force_universe_refresh=False)
    alerts = tis.list_ticker_alerts(limit=10)
    streamed = tis.get_sse_alerts_since(0)

    assert result["alertsCreated"] == 1
    assert alerts["items"][0]["signal"] == "BUY"
    assert streamed[0]["id"] == alerts["items"][0]["id"]


def test_run_ticker_scan_logs_rejection_reason(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))

    tis._ensure_db()

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ticker_universe (symbol, company_name, exchange, active, updated_at)
            VALUES ('INFY', 'Infosys Limited', 'NSE', 1, '2026-07-30T00:00:00+00:00')
            """
        )
        conn.commit()

    monkeypatch.setattr(tis, "sync_ticker_universe", lambda force_refresh=False: {"active": 1, "total": 1, "source": "test"})
    monkeypatch.setattr(
        tis,
        "_fetch_technical_worker",
        lambda symbol, exchange="NSE": {
            "symbol": symbol,
            "signal": "BREAKOUT",
            "confidence": 0.75,
            "trend": "BULLISH",
            "price": {"current": 100},
            "indicators": {"atr": 1.0, "volumeRatio": 1.0},
        },
    )

    result = tis.run_ticker_scan(force_universe_refresh=False)

    assert result["alertsCreated"] == 0
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT last_gate_status, last_rejection_reason FROM ticker_universe WHERE symbol = 'INFY'"
        ).fetchone()
    assert row == ("rejected", "confidence_below_threshold,liquidity_below_minimum_adtv,volume_below_threshold")


def test_run_ticker_scan_downgrades_near_miss_to_watch_alert(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))

    tis._ensure_db()

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ticker_universe (symbol, company_name, exchange, active, updated_at)
            VALUES ('INFY', 'Infosys Limited', 'NSE', 1, '2026-07-30T00:00:00+00:00')
            """
        )
        conn.commit()

    monkeypatch.setattr(tis, "sync_ticker_universe", lambda force_refresh=False: {"active": 1, "total": 1, "source": "test"})
    monkeypatch.setattr(
        tis,
        "_fetch_technical_worker",
        lambda symbol, exchange="NSE": {
            "symbol": symbol,
            "signal": "BREAKOUT",
            "confidence": 0.78,
            "trend": "BULLISH",
            "price": {"current": 100, "pctChange": 0, "dayHigh": 101, "dayLow": 99},
            "avgVolume20d": 2_000_000,
            "dataPoints": 60,
            "indicators": {"atr": 6.0, "volumeRatio": 1.15},
        },
    )

    result = tis.run_ticker_scan(force_universe_refresh=False)

    assert result["alertsCreated"] == 1
    alerts = tis.list_ticker_alerts(limit=10)
    assert alerts["items"][0]["signal"] == "BUY WATCH"
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT last_gate_status, last_rejection_reason FROM ticker_universe WHERE symbol = 'INFY'"
        ).fetchone()
    assert row == ("downgraded", "volume_below_threshold")


def test_evaluate_alert_gate_rejects_breakout_below_confidence_floor():
    """A BREAKOUT with confidence below the floor must be rejected by the gate."""
    gate = tis._evaluate_alert_gate(
        "BREAKOUT",
        0.40,  # well below the default BREAKOUT confidence floor (0.75)
        {
            "trend": "BULLISH",
            "indicators": {"atr": 1.0, "volumeRatio": 2.2},
        },
        "",
    )

    assert gate["gateStatus"] == "rejected"
    assert "confidence_below_threshold" in gate["reasons"]


def test_evaluate_alert_gate_rejects_low_turnover_buy():
    gate = tis._evaluate_alert_gate(
        "BUY",
        0.90,
        {
            "trend": "BULLISH",
            "price": {"current": 100.0, "pctChange": 0.0, "dayHigh": 101.0, "dayLow": 99.0},
            "avgVolume20d": 1_999_999,
            "dataPoints": 60,
            "indicators": {"volumeRatio": 2.0},
        },
        "WATCH",
    )

    assert gate["gateStatus"] == "rejected"
    assert "liquidity_below_minimum_adtv" in gate["reasons"]


def test_evaluate_alert_gate_allows_buy_at_turnover_floor():
    gate = tis._evaluate_alert_gate(
        "BUY",
        0.90,
        {
            "trend": "BULLISH",
            "price": {"current": 100.0, "pctChange": 0.0, "dayHigh": 101.0, "dayLow": 99.0},
            "avgVolume20d": 2_000_000,
            "dataPoints": 60,
            "indicators": {"volumeRatio": 2.0},
        },
        "WATCH",
    )

    assert gate["gateStatus"] == "passed"


def test_evaluate_alert_gate_rejects_buy_during_adverse_day_move():
    gate = tis._evaluate_alert_gate(
        "BUY",
        0.86,
        {
            "trend": "SIDEWAYS",
            "price": {"pctChange": -5.0},
            "indicators": {"volumeRatio": 1.8},
        },
        "WATCH",
    )

    assert gate["gateStatus"] == "rejected"
    assert "adverse_day_move" in gate["reasons"]


def test_evaluate_alert_gate_rejects_breakout_when_trend_is_bearish():
    """A BREAKOUT on a bearish-trending stock must be rejected as trend-misaligned."""
    gate = tis._evaluate_alert_gate(
        "BREAKOUT",
        0.86,
        {
            "trend": "BEARISH",
            "indicators": {"atr": 1.0, "volumeRatio": 2.5},
        },
        "",
    )

    assert gate["gateStatus"] == "rejected"
    assert "trend_misaligned" in gate["reasons"]


def test_list_ticker_universe_exposes_gate_diagnostics(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))

    tis._ensure_db()

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ticker_universe
            (symbol, company_name, exchange, active, last_signal, last_confidence, last_gate_status, last_rejection_reason, updated_at, is_pending_rescan)
            VALUES ('INFY', 'Infosys Limited', 'NSE', 1, 'BUY WATCH', 0.78, 'downgraded', 'volume_below_threshold', '2026-07-30T00:00:00+00:00', 1)
            """
        )
        conn.commit()

    payload = tis.list_ticker_universe(relevant_only=False)

    assert payload["items"][0]["lastGateStatus"] == "downgraded"
    assert payload["items"][0]["lastRejectionReason"] == "volume_below_threshold"
    assert payload["items"][0]["isPendingRescan"] is True


def test_list_ticker_universe_maps_downgraded_breakout_to_watch_signal(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))

    tis._ensure_db()

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ticker_universe
            (symbol, company_name, exchange, active, last_signal, last_confidence, last_gate_status, last_rejection_reason, updated_at)
            VALUES ('INFY', 'Infosys Limited', 'NSE', 1, 'BREAKOUT', 0.82, 'downgraded', 'market_breadth_weak', '2026-07-30T00:00:00+00:00')
            """
        )
        conn.commit()

    payload = tis.list_ticker_universe(relevant_only=False)

    assert payload["items"][0]["lastSignal"] == "BUY WATCH"
    assert payload["items"][0]["rawSignal"] == "BREAKOUT"


def test_reset_ticker_history_clears_persisted_alerts_and_snapshots(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    tis._ensure_db()

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ticker_universe
            (symbol, company_name, exchange, active, last_signal, last_confidence, last_event_at, current_price, day_change_pct, updated_at)
            VALUES ('INFY', 'Infosys Limited', 'NSE', 1, 'BREAKOUT', 0.91, '2026-07-30T10:00:00+00:00', 1500, 2.5, '2026-07-30T00:00:00+00:00')
            """
        )
        conn.execute(
            """
            INSERT INTO ticker_alerts
            (symbol, alert_type, severity, signal, confidence, message, event_at, created_at, strategy_id)
            VALUES ('INFY', 'signal', 'high', 'BREAKOUT', 0.91, 'INFY: BREAKOUT', '2026-07-30', '2026-07-30T10:00:00+00:00', '')
            """
        )
        conn.execute(
            """
            INSERT INTO ticker_scan_runs(started_at, finished_at, symbols_scanned, alerts_created, source)
            VALUES ('2026-07-30T09:00:00+00:00', '2026-07-30T10:00:00+00:00', 1, 1, 'test')
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS rag_documents (
                document_id TEXT PRIMARY KEY,
                source_type TEXT NOT NULL,
                source_key TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL,
                body TEXT NOT NULL,
                url TEXT NOT NULL DEFAULT '',
                symbol TEXT NOT NULL DEFAULT '',
                source_name TEXT NOT NULL DEFAULT '',
                published_at TEXT NOT NULL DEFAULT '',
                content_hash TEXT NOT NULL,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                chunk_count INTEGER NOT NULL DEFAULT 0,
                indexed_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS rag_chunks (
                chunk_id INTEGER PRIMARY KEY AUTOINCREMENT,
                document_id TEXT NOT NULL,
                chunk_index INTEGER NOT NULL,
                chunk_text TEXT NOT NULL,
                chunk_hash TEXT NOT NULL,
                symbol TEXT NOT NULL DEFAULT '',
                source_type TEXT NOT NULL,
                source_name TEXT NOT NULL DEFAULT '',
                url TEXT NOT NULL DEFAULT '',
                published_at TEXT NOT NULL DEFAULT '',
                metadata_json TEXT NOT NULL DEFAULT '{}',
                embedding_json TEXT NOT NULL,
                token_count INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                UNIQUE(document_id, chunk_index)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS rag_query_cache (
                cache_key TEXT PRIMARY KEY,
                query_text TEXT NOT NULL,
                filters_json TEXT NOT NULL,
                result_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO rag_documents
            (document_id, source_type, source_key, title, body, content_hash, metadata_json, chunk_count, indexed_at, updated_at)
            VALUES ('ticker_snapshot:INFY:snapshot:2026-07-30', 'ticker_snapshot', 'INFY:snapshot:2026-07-30', 'INFY snapshot', 'body', 'hash', '{}', 1, '2026-07-30T10:00:00+00:00', '2026-07-30T10:00:00+00:00')
            """
        )
        conn.execute(
            """
            INSERT INTO rag_chunks
            (document_id, chunk_index, chunk_text, chunk_hash, source_type, embedding_json, updated_at)
            VALUES ('ticker_snapshot:INFY:snapshot:2026-07-30', 0, 'chunk', 'hash', 'ticker_snapshot', '[]', '2026-07-30T10:00:00+00:00')
            """
        )
        conn.execute(
            """
            INSERT INTO rag_query_cache
            (cache_key, query_text, filters_json, result_json, created_at, expires_at)
            VALUES ('cache1', 'infy', '{}', '{}', '2026-07-30T10:00:00+00:00', '2026-07-31T10:00:00+00:00')
            """
        )
        conn.commit()

    with tis._sse_queue_lock:
        tis._sse_alert_queue[:] = [{"id": 1, "symbol": "INFY"}]

    payload = tis.reset_ticker_history(clear_rag_snapshots=True)

    assert payload["reset"] is True
    assert payload["deleted"]["alerts"] == 1
    assert payload["deleted"]["ragDocuments"] == 1
    assert payload["deleted"]["sseQueueItems"] == 1
    # The in-memory single-ticker cache was removed; count is reported as 0
    assert payload["deleted"]["singleTickerCacheEntries"] == 0

    with sqlite3.connect(db_path) as conn:
        alert_count = conn.execute("SELECT COUNT(1) FROM ticker_alerts").fetchone()[0]
        rag_doc_count = conn.execute("SELECT COUNT(1) FROM rag_documents").fetchone()[0]
        universe_row = conn.execute(
            "SELECT last_signal, last_confidence, last_event_at, current_price, day_change_pct FROM ticker_universe WHERE symbol = 'INFY'"
        ).fetchone()

    assert alert_count == 0
    assert rag_doc_count == 0
    assert universe_row == ("", 0.0, None, None, None)


def test_get_ticker_scan_status_exposes_gate_counts(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))

    tis._ensure_db()

    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO ticker_universe
            (symbol, company_name, exchange, active, last_gate_status, last_rejection_reason, updated_at)
            VALUES (?, ?, 'NSE', 1, ?, ?, '2026-07-30T00:00:00+00:00')
            """,
            [
                ("INFY", "Infosys Limited", "rejected", "confidence_below_threshold"),
                ("SBIN", "State Bank of India", "downgraded", "volume_below_threshold"),
                ("TCS", "TCS", "passed", ""),
            ],
        )
        conn.commit()

    payload = tis.get_ticker_scan_status()

    assert payload["exchangeCounts"]["NSE"] == 3
    assert payload["gateStatusCounts"] == {"downgraded": 1, "passed": 1, "rejected": 1}
    assert payload["rejectedTickers"] == 1
    assert payload["downgradedTickers"] == 1


def test_run_ticker_scan_respects_priority_before_max_symbols(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setattr(tis, "_HOLDINGS_SNAPSHOT_PATH", tmp_path / "holdings_snapshot.json")
    (tmp_path / "holdings_snapshot.json").write_text('{"holdings":[{"symbol":"SBIN"}]}', encoding="utf-8")

    tis._ensure_db()

    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO ticker_universe
            (symbol, company_name, exchange, active, last_analyzed_at, last_signal, last_confidence, last_event_at, updated_at)
            VALUES (?, ?, 'NSE', 1, ?, ?, ?, ?, ?)
            """,
            [
                ("INFY", "Infosys Limited", "2026-07-30T00:00:00+00:00", "BUY", 0.81, "2026-07-30T08:00:00+00:00", "2026-07-30T00:00:00+00:00"),
                ("SBIN", "State Bank of India", "2026-07-30T00:00:00+00:00", "WATCH", 0.20, None, "2026-07-30T00:00:00+00:00"),
                ("TCS", "TCS", "2026-07-30T00:00:00+00:00", "SELL", 0.88, "2026-07-30T10:00:00+00:00", "2026-07-30T00:00:00+00:00"),
            ],
        )
        conn.commit()

    monkeypatch.setattr(tis, "sync_ticker_universe", lambda force_refresh=False: {"active": 3, "total": 3, "source": "test"})

    call_order: list[str] = []

    def fake_fetch(symbol, exchange="NSE"):
        call_order.append(symbol)
        return {"symbol": symbol, "signal": "WATCH", "confidence": 0.2, "trend": "SIDEWAYS", "indicators": {"volumeRatio": 1.0}}

    monkeypatch.setattr(tis, "_fetch_technical_worker", fake_fetch)
    monkeypatch.setattr(tis, "_MAX_SCAN_WORKERS", 1)

    result = tis.run_ticker_scan(force_universe_refresh=False, max_symbols=2)

    assert result["symbolsScanned"] == 2
    assert call_order == ["SBIN", "TCS"]


def test_select_scan_rows_rotates_non_protected_symbols(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setattr(tis, "_HOLDINGS_SNAPSHOT_PATH", tmp_path / "holdings_snapshot.json")
    (tmp_path / "holdings_snapshot.json").write_text('{"holdings":[{"symbol":"SBIN"}]}', encoding="utf-8")
    monkeypatch.setattr(tis, "_SCAN_SYMBOL_BUDGET", 2)

    tis._ensure_db()

    now = datetime.now(timezone.utc).isoformat()
    rows = [
        ("SBIN", "State Bank of India", "NSE", 1, now, "WATCH", 0.20, None),
        ("AAA", "AAA", "NSE", 1, now, "WATCH", 0.20, None),
        ("BBB", "BBB", "NSE", 1, now, "WATCH", 0.20, None),
        ("CCC", "CCC", "NSE", 1, now, "WATCH", 0.20, None),
    ]

    with sqlite3.connect(db_path) as conn:
        first = tis._select_scan_rows(rows, conn)
        conn.execute(
            """
            INSERT INTO ticker_scan_runs (started_at, finished_at, symbols_scanned, alerts_created, source)
            VALUES (?, ?, ?, ?, ?)
            """,
            (now, now, 2, 0, "test"),
        )
        second = tis._select_scan_rows(rows, conn)

    assert [row[0] for row in first] == ["SBIN", "AAA"]
    assert [row[0] for row in second] == ["SBIN", "BBB"]


def test_run_ticker_scan_rotates_budgeted_non_priority_symbols(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setattr(tis, "_HOLDINGS_SNAPSHOT_PATH", tmp_path / "holdings_snapshot.json")
    (tmp_path / "holdings_snapshot.json").write_text('{"holdings":[{"symbol":"SBIN"}]}', encoding="utf-8")
    monkeypatch.setattr(tis, "_SCAN_SYMBOL_BUDGET", 2)

    tis._ensure_db()

    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO ticker_universe
            (symbol, company_name, exchange, active, last_analyzed_at, last_signal, last_confidence, last_event_at, updated_at)
            VALUES (?, ?, 'NSE', 1, ?, ?, ?, ?, ?)
            """,
            [
                ("SBIN", "State Bank of India", "2026-07-30T00:00:00+00:00", "WATCH", 0.20, None, "2026-07-30T00:00:00+00:00"),
                ("AAA", "AAA", "2026-07-30T00:00:00+00:00", "WATCH", 0.20, None, "2026-07-30T00:00:00+00:00"),
                ("BBB", "BBB", "2026-07-30T00:00:00+00:00", "WATCH", 0.20, None, "2026-07-30T00:00:00+00:00"),
                ("CCC", "CCC", "2026-07-30T00:00:00+00:00", "WATCH", 0.20, None, "2026-07-30T00:00:00+00:00"),
            ],
        )
        conn.commit()

    monkeypatch.setattr(tis, "sync_ticker_universe", lambda force_refresh=False: {"active": 4, "total": 4, "source": "test"})
    monkeypatch.setattr(tis, "_MAX_SCAN_WORKERS", 1)

    call_order: list[str] = []

    def fake_fetch(symbol, exchange="NSE"):
        call_order.append(symbol)
        return {"symbol": symbol, "signal": "WATCH", "confidence": 0.2, "trend": "SIDEWAYS", "indicators": {"volumeRatio": 1.0}}

    monkeypatch.setattr(tis, "_fetch_technical_worker", fake_fetch)

    first = tis.run_ticker_scan(force_universe_refresh=False)
    first_order = call_order[:]
    call_order.clear()
    second = tis.run_ticker_scan(force_universe_refresh=False)
    second_order = call_order[:]

    assert first["symbolsScanned"] == 2
    assert second["symbolsScanned"] == 2
    assert first_order == ["SBIN", "AAA"]
    assert second_order == ["SBIN", "BBB"]


def test_run_ticker_scan_resumes_interrupted_progress(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setattr(tis, "_MAX_SCAN_WORKERS", 1)

    tis._ensure_db()
    now = "2026-07-31T00:00:00+00:00"
    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO ticker_universe
            (symbol, company_name, exchange, active, last_analyzed_at, last_signal, last_confidence, last_event_at, updated_at)
            VALUES (?, ?, 'NSE', 1, ?, ?, ?, ?, ?)
            """,
            [
                ("AAA", "AAA Ltd", now, "WATCH", 0.2, None, now),
                ("BBB", "BBB Ltd", now, "WATCH", 0.2, None, now),
                ("CCC", "CCC Ltd", now, "WATCH", 0.2, None, now),
            ],
        )
        conn.execute(
            """
            INSERT INTO ticker_scan_progress
            (run_id, status, started_at, updated_at, source, total_symbols, next_index,
             symbols_json, last_error, algorithm_version)
            VALUES (1, 'interrupted', ?, ?, 'test', 3, 1, '["AAA","BBB","CCC"]',
                    'test interruption', ?)
            """,
            (now, now, tis._SCAN_ALGORITHM_VERSION),
        )
        conn.commit()

    sync_calls = []

    def sync_current_universe(force_refresh=False):
        sync_calls.append(force_refresh)
        return {"active": 3, "total": 3, "source": "test"}

    monkeypatch.setattr(tis, "sync_ticker_universe", sync_current_universe)
    calls: list[str] = []

    def fake_fetch(symbol, exchange="NSE"):
        calls.append(symbol)
        return {"symbol": symbol, "signal": "WATCH", "confidence": 0.2, "trend": "SIDEWAYS", "indicators": {"volumeRatio": 1.0}}

    monkeypatch.setattr(tis, "_fetch_technical_worker", fake_fetch)
    result = tis.run_ticker_scan(force_universe_refresh=False)

    assert result["completed"] is True
    assert result["resumed"] is True
    assert sync_calls == [False]
    assert calls == ["BBB", "CCC"]
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT status, total_symbols, next_index, symbols_json, last_error FROM ticker_scan_progress WHERE run_id = 1"
        ).fetchone()
    assert row[0] == "completed"
    assert int(row[1]) == 3
    assert int(row[2]) == 3
    assert row[3] == '["AAA", "BBB", "CCC"]'
    assert row[4] == ""


def test_run_ticker_scan_rebuilds_progress_outside_current_universe(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setattr(tis, "_MAX_SCAN_WORKERS", 1)
    tis._ensure_db()

    now = "2026-07-31T00:00:00+00:00"
    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO ticker_universe
            (symbol, company_name, exchange, active, updated_at)
            VALUES (?, ?, 'NSE', 1, ?)
            """,
            [("INFY", "Infosys Limited", now), ("PENNY", "Old broad-universe row", now)],
        )
        conn.execute(
            """
            INSERT INTO ticker_scan_progress
            (run_id, status, started_at, updated_at, source, total_symbols, next_index,
             symbols_json, last_error, algorithm_version)
            VALUES (1, 'interrupted', ?, ?, 'legacy', 2, 1, '["INFY","PENNY"]', '', ?)
            """,
            (now, now, tis._SCAN_ALGORITHM_VERSION),
        )
        conn.commit()

    def sync_current_universe(force_refresh=False):
        with sqlite3.connect(db_path) as conn:
            conn.execute("UPDATE ticker_universe SET active = 0")
            conn.execute("UPDATE ticker_universe SET active = 1 WHERE symbol = 'INFY'")
            conn.commit()
        return {"active": 1, "total": 1, "source": "test_nifty50"}

    monkeypatch.setattr(tis, "sync_ticker_universe", sync_current_universe)
    calls = []
    monkeypatch.setattr(
        tis,
        "_fetch_technical_worker",
        lambda symbol, exchange="NSE": (
            calls.append(symbol)
            or {"symbol": symbol, "signal": "WATCH", "confidence": 0.2, "trend": "SIDEWAYS", "indicators": {"volumeRatio": 1.0}}
        ),
    )

    result = tis.run_ticker_scan(force_universe_refresh=False)

    assert result["completed"] is True
    assert result["resumed"] is False
    assert calls == ["INFY"]
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT active FROM ticker_universe WHERE symbol = 'PENNY'").fetchone()[0] == 0


def test_run_ticker_scan_restarts_progress_from_older_algorithm(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setattr(tis, "_MAX_SCAN_WORKERS", 1)
    tis._ensure_db()

    now = "2026-07-31T00:00:00+00:00"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ticker_universe
            (symbol, company_name, exchange, active, updated_at)
            VALUES ('AAA', 'AAA Ltd', 'NSE', 1, ?)
            """,
            (now,),
        )
        conn.execute(
            """
            INSERT INTO ticker_scan_progress
            (run_id, status, started_at, updated_at, source, total_symbols, next_index,
             symbols_json, last_error, algorithm_version)
            VALUES (1, 'interrupted', ?, ?, 'old', 2, 1, '["OLD","STALE"]', '', ?)
            """,
            (now, now, tis._SCAN_ALGORITHM_VERSION - 1),
        )
        conn.commit()

    monkeypatch.setattr(
        tis,
        "sync_ticker_universe",
        lambda force_refresh=False: {"active": 1, "total": 1, "source": "test"},
    )
    calls: list[str] = []

    def fake_fetch(symbol, exchange="NSE"):
        calls.append(symbol)
        return {"symbol": symbol, "signal": "WATCH", "confidence": 0.2, "trend": "SIDEWAYS", "indicators": {"volumeRatio": 1.0}}

    monkeypatch.setattr(tis, "_fetch_technical_worker", fake_fetch)

    result = tis.run_ticker_scan(force_universe_refresh=False)

    assert result["resumed"] is False
    assert calls == ["AAA"]


def test_ticker_watchlist_crud(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    tis._ensure_db()

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ticker_universe (symbol, company_name, exchange, active, updated_at)
            VALUES ('INFY', 'Infosys Limited', 'NSE', 1, '2026-07-30T00:00:00+00:00')
            """
        )
        conn.commit()

    added = tis.add_ticker_watchlist("infy", source="ticker_signal")
    assert added["added"] is True
    assert added["count"] == 1
    assert added["items"][0]["symbol"] == "INFY"
    assert added["items"][0]["companyName"] == "Infosys Limited"
    assert added["items"][0]["exchange"] == "NSE"

    listed = tis.list_ticker_watchlist()
    assert listed["count"] == 1
    assert listed["items"][0]["symbol"] == "INFY"

    removed = tis.remove_ticker_watchlist("INFY")
    assert removed["removed"] is True
    assert removed["count"] == 0


def test_run_ticker_scan_emits_sell_only_for_tracked_symbols(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setattr(tis, "_MAX_SCAN_WORKERS", 1)
    tis._ensure_db()

    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO ticker_universe
            (symbol, company_name, exchange, active, last_signal, last_confidence, updated_at)
            VALUES (?, ?, 'NSE', 1, 'WATCH', 0.2, '2026-07-30T00:00:00+00:00')
            """,
            [
                ("AAA", "AAA Ltd"),
                ("BBB", "BBB Ltd"),
            ],
        )
        conn.execute(
            """
            INSERT INTO ticker_watchlist(symbol, company_name, exchange, source, created_at, updated_at)
            VALUES ('BBB', 'BBB Ltd', 'NSE', 'manual', '2026-07-30T00:00:00+00:00', '2026-07-30T00:00:00+00:00')
            """
        )
        conn.commit()

    monkeypatch.setattr(tis, "sync_ticker_universe", lambda force_refresh=False: {"active": 2, "total": 2, "source": "test"})
    monkeypatch.setattr(
        tis,
        "_fetch_technical_worker",
        lambda symbol, exchange="NSE": {
            "symbol": symbol,
            "signal": "SELL",
            "confidence": 0.88,
            "trend": "BEARISH",
            "price": {"current": 100, "pctChange": 0, "dayHigh": 101, "dayLow": 99},
            "avgVolume20d": 2_000_000,
            "dataPoints": 60,
            "indicators": {"atr": 1.0, "volumeRatio": 1.6},
            "freshCrossovers": [{"signal": "SELL", "strategyId": "macd", "strategy": "MACD", "note": "crossed", "price": 100, "date": "2026-07-30"}],
        },
    )

    result = tis.run_ticker_scan(force_universe_refresh=False)
    assert result["completed"] is True
    alerts = tis.list_ticker_alerts(limit=10)
    assert alerts["count"] == 1
    assert alerts["items"][0]["symbol"] == "BBB"
    assert alerts["items"][0]["signal"] in {"SELL", "BOOK PROFIT WATCH"}
    assert alerts["items"][0]["isTracked"] is True
    assert alerts["items"][0]["inWatchlist"] is True
    assert alerts["items"][0]["currentPrice"] == 100.0
    assert alerts["items"][0]["currentSignal"] in {"SELL", "BOOK PROFIT WATCH"}
    assert alerts["items"][0]["isInvalidated"] is False


def test_sync_ticker_universe_keeps_existing_active_when_universe_degraded(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    tis._ensure_db()

    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO ticker_universe(symbol, company_name, exchange, active, updated_at)
            VALUES (?, ?, 'NSE', 1, '2026-07-30T00:00:00+00:00')
            """,
            [("AAA", "AAA Ltd"), ("BBB", "BBB Ltd")],
        )
        conn.commit()

    monkeypatch.setattr(tis, "_load_universe_cache", lambda: None)
    # Never let a test write into the real production universe cache file.
    monkeypatch.setattr(tis, "_UNIVERSE_CACHE_PATH", tmp_path / "nifty50_universe.json")
    monkeypatch.setattr(tis, "_load_universe_cache", lambda: None)
    monkeypatch.setattr(
        tis,
        "_fetch_nifty50_equities",
        lambda: (_ for _ in ()).throw(RuntimeError("nse down")),
    )

    payload = tis.sync_ticker_universe(force_refresh=True)

    assert payload["source"] == "static_nifty50_fallback"
    assert payload["active"] == 50
    with sqlite3.connect(db_path) as conn:
        active_symbols = {
            row[0] for row in conn.execute("SELECT symbol FROM ticker_universe WHERE active = 1")
        }
    assert active_symbols == NIFTY50_SYMBOLS


def test_list_ticker_alerts_prefers_recent_valid_rows_and_hides_rejected_history(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    tis._ensure_db()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    recent_day = now.date().isoformat()
    first_triggered = (now - timedelta(minutes=25)).isoformat()
    newer_updated = (now - timedelta(minutes=5)).isoformat()
    older_updated = (now - timedelta(minutes=30)).isoformat()
    rejected_updated = (now - timedelta(minutes=15)).isoformat()
    etf_updated = (now - timedelta(minutes=10)).isoformat()

    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO ticker_universe
            (symbol, company_name, exchange, active, last_analyzed_at, last_signal, last_confidence,
             last_event_at, last_gate_status, current_price, support, resistance, updated_at)
            VALUES (?, ?, 'NSE', 1, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    "NEWER",
                    "Newer Limited",
                    newer_updated,
                    "BUY",
                    0.78,
                    recent_day,
                    "passed",
                    125.0,
                    123.0,
                    0.0,
                    newer_updated,
                ),
                (
                    "OLDER",
                    "Older Limited",
                    older_updated,
                    "BREAKOUT",
                    0.95,
                    recent_day,
                    "passed",
                    210.0,
                    205.0,
                    215.0,
                    older_updated,
                ),
                (
                    "REJECTED",
                    "Rejected Limited",
                    rejected_updated,
                    "BUY",
                    0.91,
                    recent_day,
                    "rejected",
                    98.0,
                    96.0,
                    99.0,
                    rejected_updated,
                ),
                (
                    "MID150BEES",
                    "NIPPON INDIA ETF NIFTY MIDCAP 150",
                    etf_updated,
                    "BUY",
                    0.99,
                    recent_day,
                    "passed",
                    150.0,
                    149.5,
                    0.0,
                    etf_updated,
                ),
            ],
        )
        conn.executemany(
            """
            INSERT INTO ticker_alerts
            (symbol, alert_type, severity, signal, confidence, message, event_at, created_at, strategy_id)
            VALUES (?, 'signal', ?, ?, ?, ?, ?, ?, '')
            """,
            [
                ("NEWER", "high", "BUY", 0.78, "NEWER: BUY", recent_day, first_triggered),
                ("OLDER", "critical", "BREAKOUT", 0.95, "OLDER: BREAKOUT", recent_day, older_updated),
                ("REJECTED", "critical", "BUY", 0.91, "REJECTED: BUY", recent_day, rejected_updated),
                ("MID150BEES", "critical", "BUY", 0.99, "MID150BEES: BUY", recent_day, etf_updated),
            ],
        )
        conn.commit()

    alerts = tis.list_ticker_alerts(limit=10)

    assert [item["symbol"] for item in alerts["items"][:2]] == ["NEWER", "OLDER"]
    assert all(item["symbol"] != "REJECTED" for item in alerts["items"])
    assert all(item["symbol"] != "MID150BEES" for item in alerts["items"])
    assert alerts["items"][0]["resistance"] is None
    assert alerts["items"][0]["createdAt"] == newer_updated
    assert alerts["items"][0]["firstTriggeredAt"] == first_triggered


def test_get_ticker_scan_status_uses_persisted_progress_when_idle(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    tis._ensure_db()

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ticker_scan_progress
            (run_id, status, started_at, updated_at, source, total_symbols, next_index, symbols_json, last_error)
            VALUES (1, 'interrupted', '2026-07-31T00:00:00+00:00', '2026-07-31T00:10:00+00:00', 'test', 100, 45, '[]', 'worker restart')
            """
        )
        conn.commit()

    payload = tis.get_ticker_scan_status()

    assert payload["running"] is False
    assert payload["symbolsProcessed"] == 45
    assert payload["symbolsTotal"] == 100
    assert payload["lastError"] == "worker restart"


def test_get_ticker_scan_status_ignores_persisted_progress_while_running(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    tis._ensure_db()

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ticker_scan_progress
            (run_id, status, started_at, updated_at, source, total_symbols, next_index, symbols_json, last_error)
            VALUES (1, 'interrupted', '2026-07-31T00:00:00+00:00', '2026-07-31T00:10:00+00:00', 'test', 6349, 6349, '[]', 'worker restart')
            """
        )
        conn.execute(
            """
            INSERT INTO ticker_universe(symbol, company_name, exchange, active, updated_at)
            VALUES ('INFY', 'Infosys Limited', 'NSE', 1, '2026-08-04T00:00:00+00:00')
            """
        )
        conn.commit()

    tis._scanner_state["running"] = True
    tis._scanner_state["symbolsProcessed"] = 0
    tis._scanner_state["symbolsTotal"] = 0

    payload = tis.get_ticker_scan_status()

    assert payload["running"] is True
    assert payload["symbolsProcessed"] == 0
    assert payload["symbolsTotal"] == 1
    assert payload["progressPct"] == 0.0


def test_sync_ticker_universe_seeds_when_all_sources_empty(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    tis._ensure_db()

    monkeypatch.setattr(tis, "_load_universe_cache", lambda: None)
    monkeypatch.setattr(
        tis,
        "_fetch_nifty50_equities",
        lambda: (_ for _ in ()).throw(RuntimeError("NSE unavailable")),
    )
    monkeypatch.setattr(tis, "_UNIVERSE_CACHE_PATH", tmp_path / "nifty50_universe.json")

    payload = tis.sync_ticker_universe(force_refresh=True)

    assert payload["source"] == "static_nifty50_fallback"
    assert payload["active"] == 50


def test_run_ticker_scan_force_resyncs_when_plan_empty(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setattr(tis, "_MAX_SCAN_WORKERS", 1)
    tis._ensure_db()

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ticker_scan_progress
            (run_id, status, started_at, updated_at, source, total_symbols, next_index, symbols_json, last_error)
            VALUES (1, 'interrupted', '2026-07-31T00:00:00+00:00', '2026-07-31T00:10:00+00:00', 'test', 3, 0, '["AAA","BBB","CCC"]', 'old')
            """
        )
        conn.commit()

    monkeypatch.setattr(tis, "_fetch_technical_worker", lambda symbol, exchange="NSE": {"symbol": symbol, "signal": "WATCH", "confidence": 0.2, "trend": "SIDEWAYS", "indicators": {"volumeRatio": 1.0}})
    def fake_sync(force_refresh=False):
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO ticker_universe(symbol, company_name, exchange, active, updated_at) VALUES ('INFY','Infosys Limited','NSE',1,'2026-07-31T00:00:00+00:00')"
            )
            conn.commit()
        return {"active": 1, "total": 1, "source": "test"}

    monkeypatch.setattr(tis, "sync_ticker_universe", fake_sync)

    result = tis.run_ticker_scan(force_universe_refresh=False)
    assert result["completed"] is True
    assert result["symbolsScanned"] == 1


def test_sync_ticker_universe_recovers_when_no_active_symbols(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    tis._ensure_db()

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ticker_universe(symbol, company_name, exchange, active, updated_at)
            VALUES ('INFY', 'Infosys Limited', 'NSE', 0, '2026-07-30T00:00:00+00:00')
            """
        )
        conn.commit()

    monkeypatch.setattr(tis, "_load_universe_cache", lambda: [])
    monkeypatch.setattr(tis, "_fetch_nse_equities", lambda: [])
    monkeypatch.setattr(tis, "_fetch_bse_equities", lambda: [])
    monkeypatch.setattr(tis, "_fallback_universe", lambda: [{"symbol": "INFY", "companyName": "Infosys Limited", "exchange": "NSE"}])

    payload = tis.sync_ticker_universe(force_refresh=True)

    assert payload["active"] >= 1
    with sqlite3.connect(db_path) as conn:
        active = conn.execute("SELECT COUNT(1) FROM ticker_universe WHERE active = 1").fetchone()[0]
    assert active >= 1


def test_run_ticker_scan_recovers_from_all_inactive_universe(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setattr(tis, "_MAX_SCAN_WORKERS", 1)
    tis._ensure_db()

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ticker_universe
            (symbol, company_name, exchange, active, last_signal, last_confidence, updated_at)
            VALUES ('INFY', 'Infosys Limited', 'NSE', 0, 'WATCH', 0.2, '2026-07-31T00:00:00+00:00')
            """
        )
        conn.commit()

    monkeypatch.setattr(
        tis,
        "sync_ticker_universe",
        lambda force_refresh=False: {"active": 0, "total": 0, "source": "test"},
    )
    monkeypatch.setattr(
        tis,
        "_fetch_technical_worker",
        lambda symbol, exchange="NSE": {
            "symbol": symbol,
            "signal": "WATCH",
            "confidence": 0.2,
            "trend": "SIDEWAYS",
            "indicators": {"volumeRatio": 1.0},
        },
    )

    result = tis.run_ticker_scan(force_universe_refresh=False)

    assert result["completed"] is True
    assert result["symbolsScanned"] >= 1


def test_run_ticker_scan_handles_zero_worker_configuration(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setattr(tis, "_MAX_SCAN_WORKERS", 0)
    tis._ensure_db()

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ticker_universe
            (symbol, company_name, exchange, active, last_signal, last_confidence, updated_at)
            VALUES ('INFY', 'Infosys Limited', 'NSE', 1, 'WATCH', 0.2, '2026-07-31T00:00:00+00:00')
            """
        )
        conn.commit()

    monkeypatch.setattr(
        tis,
        "sync_ticker_universe",
        lambda force_refresh=False: {"active": 1, "total": 1, "source": "test"},
    )
    monkeypatch.setattr(
        tis,
        "_fetch_technical_worker",
        lambda symbol, exchange="NSE": {
            "symbol": symbol,
            "signal": "WATCH",
            "confidence": 0.2,
            "trend": "SIDEWAYS",
            "indicators": {"volumeRatio": 1.0},
        },
    )

    result = tis.run_ticker_scan(force_universe_refresh=False)

    assert result["completed"] is True
    assert result["symbolsScanned"] == 1


def test_run_ticker_scan_build_plan_does_not_self_lock_on_universe_sync(monkeypatch, tmp_path):
    _reset_service_state()
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setattr(tis, "_MAX_SCAN_WORKERS", 1)
    tis._ensure_db()

    # Ensure initial pass has no resumable progress so sync path executes.
    with sqlite3.connect(db_path) as conn:
        conn.execute("DELETE FROM ticker_scan_progress")
        conn.commit()

    def sync_with_db_write(force_refresh=False):
        with sqlite3.connect(db_path, timeout=30) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO ticker_universe
                (symbol, company_name, exchange, active, updated_at)
                VALUES ('INFY', 'Infosys Limited', 'NSE', 1, '2026-07-31T00:00:00+00:00')
                """
            )
            conn.commit()
        return {"active": 1, "total": 1, "source": "test"}

    monkeypatch.setattr(tis, "sync_ticker_universe", sync_with_db_write)
    monkeypatch.setattr(
        tis,
        "_fetch_technical_worker",
        lambda symbol, exchange="NSE": {
            "symbol": symbol,
            "signal": "WATCH",
            "confidence": 0.2,
            "trend": "SIDEWAYS",
            "indicators": {"volumeRatio": 1.0},
        },
    )

    result = tis.run_ticker_scan(force_universe_refresh=False)

    assert result["completed"] is True
    assert result["symbolsScanned"] == 1


# ---------------------------------------------------------------------------
# _build_evidence_snippet
# ---------------------------------------------------------------------------

def test_build_evidence_snippet_includes_key_indicators():
    tech = {
        "price": {"current": 500.0, "pctChange": 1.5},
        "trend": "BULLISH",
        "indicators": {
            "rsi": 57.0,
            "volumeRatio": 2.1,
            "macd": {"line": 0.5, "signal": 0.3, "histogram": 0.2},
            "sma20": 495.0,
            "sma50": 488.0,
            "sma200": 460.0,
        },
        "levels": {"support": 490.0, "resistance": 520.0},
    }
    snippet = tis._build_evidence_snippet(tech, "BUY", 0.82)

    assert "BUY (82%)" in snippet
    assert "RSI 57" in snippet
    assert "Vol" in snippet
    assert "MACD+" in snippet
    assert "SMA 20>50>200" in snippet
    assert "S:490" in snippet
    assert "R:520" in snippet
    assert len(snippet) <= 300


def test_build_evidence_snippet_includes_live_quote_context():
    tech = {
        "price": {"current": 500.0, "pctChange": 1.5},
        "trend": "BULLISH",
        "indicators": {
            "rsi": 57.0,
            "volumeRatio": 2.1,
            "macd": {"line": 0.5, "signal": 0.3, "histogram": 0.2},
            "sma20": 495.0,
            "sma50": 488.0,
            "sma200": 460.0,
        },
        "levels": {"support": 490.0, "resistance": 520.0},
        "liveQuote": {"ltp": 503.5, "snapshotLtp": 500.0, "ltpDiffPct": 0.7, "source": "kite_api"},
    }
    snippet = tis._build_evidence_snippet(tech, "BUY", 0.82)

    assert "Live Rs 503.5" in snippet
    assert "vs snapshot" in snippet
    assert len(snippet) <= 300


def test_build_evidence_snippet_negative_macd_and_no_sma200():
    tech = {
        "price": {"current": 200.0, "pctChange": -0.8},
        "trend": "BEARISH",
        "indicators": {
            "rsi": 42.0,
            "volumeRatio": 0.6,
            "macd": {"histogram": -0.4},
            "sma20": 198.0,
            "sma50": 202.0,
        },
        "levels": {},
    }
    snippet = tis._build_evidence_snippet(tech, "SELL", 0.71)

    assert "SELL (71%)" in snippet
    assert "MACD" in snippet
    assert "Trend: BEARISH" in snippet


def test_build_evidence_snippet_handles_missing_fields():
    snippet = tis._build_evidence_snippet({}, "WATCH", 0.55)
    assert "WATCH (55%)" in snippet
    assert len(snippet) <= 300