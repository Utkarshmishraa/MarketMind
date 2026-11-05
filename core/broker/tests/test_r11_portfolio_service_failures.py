"""R11-22 (T-2717): the portfolio service says its failed reads in the log (error type only), never a silent pass; the
outcome is unchanged (an unreadable list = no portfolios, a failed lookup falls back to the company name)."""

from __future__ import annotations

import logging

from src.services import offline_data_store, portfolio_service as ps


class _Boom(RuntimeError):
    pass


def _boom(*_args, **_kwargs):
    raise _Boom("raw row secret")


def test_unreadable_portfolio_list_is_logged_and_reads_empty(monkeypatch, tmp_path, caplog):
    meta = tmp_path / "portfolios.json"
    meta.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(ps, "_meta_path", lambda: meta)
    caplog.set_level(logging.WARNING, logger=ps.__name__)
    assert ps._load_meta() == []
    assert "portfolio list unreadable: JSONDecodeError" in caplog.text


def test_failed_symbol_lookups_are_logged_and_the_name_is_used(monkeypatch, caplog):
    monkeypatch.setattr(offline_data_store, "isin_to_symbol", _boom)
    monkeypatch.setattr(offline_data_store, "resolve_symbol_by_name", _boom)
    caplog.set_level(logging.WARNING, logger=ps.__name__)
    rows = ps.parse_csv_holdings("Stock Name,ISIN,Quantity,Average Price\nBLUESTONE JEWEL LFSTL LTD,INE0BOE01014,10,500\n")
    assert [r["symbol"] for r in rows] == ["BLUESTONE JEWEL LFSTL LTD"]
    assert "holdings import: ISIN lookup failed: _Boom" in caplog.text
    assert "holdings import: company-name lookup failed: _Boom" in caplog.text
    assert "secret" not in caplog.text
