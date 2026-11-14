"""T-3561 (P0, 14 Nov): a failed Kite holdings read must never empty the book. Old code: when the Kite REST read
failed and the account had an MCP server, Kite MCP's 'please log in' text came back as {"text": ...}; sync_holdings
read it as zero holdings and overwrote holdings_snapshot.json with []. A malformed REST answer ({} for a missing
``data``) was also read as []. Now only a holdings LIST is a read: anything else leaves the last good snapshot untouched
and labels it stale; an empty book is written only from a verified empty Kite REST list. The day-candle MCP fallback
can only add bars. SIMULATED Kite and MCP only (no network, no Kite call)."""
from __future__ import annotations

import json

import pytest

from src.services import broker_positions as bp
from src.services import candle_sync
from src.services import data_fetcher
from src.services import holdings_sync_service as svc
from src.services import kite_auth_service as auth
from src.services import mcp_sse_client

MCP = "https://mcp.kite.trade/sse"
LOGIN_TEXT = {"text": "Please log in first: https://kite.zerodha.com/connect/login?api_key=SIMULATED"}
GOOD = {"holdings": [{"symbol": "INFY", "avgPrice": 1500.0, "quantity": 4}], "mutual_funds": [],
        "syncedAt": "2026-11-13T10:00:00+00:00", "broker": "zerodha", "account": "Main"}


@pytest.fixture
def book(monkeypatch, tmp_path):
    """The primary account with an MCP server set, a last good snapshot on disk, no cache or failure memory."""
    from shared.contracts import gateway_reads
    monkeypatch.setitem(svc._SYNC_CACHE, "result", None)
    monkeypatch.setitem(svc._SYNC_CACHE, "at", 0)
    monkeypatch.setattr(svc, "_FAILURES", auth.FailureMemory())
    monkeypatch.setattr(svc.kite_auth_service, "current_fingerprint", lambda *a: "fp-simulated")
    monkeypatch.setattr(svc.market_state_service, "settled_since", lambda _now: None)
    monkeypatch.setattr(gateway_reads, "on", lambda: False)
    account = {"id": "acc-1", "broker": "zerodha", "mcpServer": MCP, "nickname": "Main"}
    monkeypatch.setattr(svc.broker_config_service, "list_accounts", lambda: [account])
    monkeypatch.setattr(svc.broker_config_service, "get_active_account", lambda: account)
    monkeypatch.setattr("src.services.kite_auth_service.get_status", lambda: {"connected": True})
    monkeypatch.setattr(bp, "_headers", lambda *a: {"Authorization": "token SIMULATED:SIMULATED"})
    monkeypatch.setattr("src.services.offline_data_store.update_isin_map_from_holdings", lambda _rows: None)
    snap = tmp_path / "holdings_snapshot.json"
    snap.write_text(json.dumps(GOOD), encoding="utf-8")
    monkeypatch.setattr(svc, "_HOLDINGS_SNAPSHOT", snap)
    monkeypatch.setattr(svc, "_CANDLE_DIR", tmp_path)
    return snap


def _rest(monkeypatch, answer=None, error=None):
    def get_json(_client, path, _headers, *_account):
        assert path == "/portfolio/holdings"
        if error is not None:
            raise error
        return answer
    monkeypatch.setattr(bp, "_get_json", get_json)


def _mcp(monkeypatch, answer):
    calls: list[str] = []
    monkeypatch.setattr(mcp_sse_client, "call_tool", lambda _url, tool, _args: calls.append(tool) or answer)
    return calls


def _assert_kept_and_stale(out, snap, reason_part):
    assert json.loads(snap.read_text(encoding="utf-8")) == GOOD          # the last good book, byte for byte as data
    assert out["error"] and out["synced"] == 0
    assert out["stale"] is True and reason_part in out["staleReason"]
    assert out["lastGoodSyncedAt"] == GOOD["syncedAt"] and out["failedAt"]


def test_mcp_login_text_after_a_failed_rest_read_keeps_the_snapshot_and_labels_it_stale(monkeypatch, book):
    _rest(monkeypatch, error=bp.KiteUnavailable("Kite rejected the read"))
    calls = _mcp(monkeypatch, LOGIN_TEXT)
    out = svc.sync_holdings()
    assert calls == ["get_holdings"]
    _assert_kept_and_stale(out, book, "not a holdings list")
    assert "Kite's holdings read failed" in out["staleReason"]


@pytest.mark.parametrize("answer", [{"error": "TokenException"}, [], "not json", [1, 2]])
def test_any_other_non_book_mcp_answer_is_a_failure_never_an_empty_book(monkeypatch, book, answer):
    _rest(monkeypatch, error=bp.KiteUnavailable("Kite rejected the read"))
    _mcp(monkeypatch, answer)
    _assert_kept_and_stale(svc.sync_holdings(), book, "Kite MCP")


@pytest.mark.parametrize("answer", [{}, {"error": "x"}, [{"tradingsymbol": "A"}, "junk"]])
def test_a_malformed_rest_answer_keeps_the_snapshot(monkeypatch, book, answer):
    _rest(monkeypatch, answer=answer)
    _mcp(monkeypatch, None)                                              # MCP unreachable too
    out = svc.sync_holdings()
    _assert_kept_and_stale(out, book, "not a holdings list")
    assert svc._try_kite_api_direct() == (None, "malformed")


def test_a_verified_empty_rest_list_writes_the_empty_book(monkeypatch, book):
    _rest(monkeypatch, answer=[])
    calls = _mcp(monkeypatch, LOGIN_TEXT)
    out = svc.sync_holdings()
    assert out["error"] is None and out["synced"] == 0 and out["source"] == "kite_api" and calls == []
    assert json.loads(book.read_text(encoding="utf-8"))["holdings"] == []


def test_a_real_mcp_holdings_list_still_fills_the_book(monkeypatch, book):
    _rest(monkeypatch, error=bp.KiteUnavailable("Kite rejected the read"))
    _mcp(monkeypatch, [{"tradingsymbol": "TCS", "quantity": 2, "average_price": 3000, "last_price": 3100}])
    out = svc.sync_holdings()
    assert out["error"] is None and out["source"] == "mcp" and out["symbols"] == ["TCS"]


def test_other_account_malformed_rest_answer_keeps_its_snapshot(monkeypatch, book):
    path = book.with_name("holdings_snapshot.second.json")
    path.write_text(json.dumps(GOOD), encoding="utf-8")
    monkeypatch.setattr(svc, "snapshot_path", lambda _acc=None: path)
    monkeypatch.setattr(svc.kite_auth_service, "account_label", lambda _acc: "Second")
    monkeypatch.setattr(svc, "_try_kite_api_direct", lambda _acc=None: (None, "malformed"))
    out = svc._sync_other_account("second", "fp-simulated", None, {})
    _assert_kept_and_stale(out, path, "not a holdings list")


# --- day candles: the MCP fallback only ever adds ---------------------------------------------------------------

def _candle_setup(monkeypatch, mcp_answer, existing):
    saved: list[list[dict]] = []
    monkeypatch.setattr(candle_sync, "_fetch_via_kite_api", lambda *a: [])
    monkeypatch.setattr("src.services.broker_config_service.get_active_mcp_server", lambda _b: MCP)
    _mcp(monkeypatch, mcp_answer)
    monkeypatch.setattr(data_fetcher, "_load_cached", lambda _s: list(existing))
    monkeypatch.setattr(data_fetcher, "_save_candles", lambda _s, rows: saved.append(rows))
    return saved


def test_mcp_login_text_gives_no_candles_and_writes_nothing(monkeypatch):
    saved = _candle_setup(monkeypatch, LOGIN_TEXT, [])
    out = candle_sync.sync_symbol("INFY", instrument_token=408065)
    assert out["status"] == "skipped" and saved == []


def test_mcp_candles_never_replace_a_stored_day(monkeypatch):
    stored = {"date": "2026-11-10", "open": 100.0, "high": 110.0, "low": 95.0, "close": 105.0, "volume": 10}
    answer = {"data": {"candles": [["2026-11-10T00:00:00+0530", 1, 1, 1, 1, 0],
                                   ["2026-11-11T00:00:00+0530", 106, 112, 104, 111, 20],
                                   ["2026-11-12T00:00:00+0530", 0, 0, 0, 0, 0]]}}
    monkeypatch.setattr(data_fetcher, "final_day", lambda: __import__("datetime").date(2026, 11, 13))
    monkeypatch.setattr(data_fetcher, "final_bars_only", lambda rows: rows)
    saved = _candle_setup(monkeypatch, answer, [stored])
    out = candle_sync.sync_symbol("INFY", instrument_token=408065)
    assert out["status"] == "ok" and out["source"] == "mcp" and out["added"] == 1
    assert saved[0][0] == stored and [c["date"] for c in saved[0]] == ["2026-11-10", "2026-11-11"]
