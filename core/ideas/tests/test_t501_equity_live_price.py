"""T-501 (audit K4 / ML Q-005..14: "equity cards approvable with no live price; EQUITY checks have no quote check"): a
live stock entry card is approved only on its live NSE price checked against the card (risk.yaml idea_gate.checks
EQUITY quote_vs_levels, non-overridable, T-1775). No fresh price, or a price already through the stop, refuses even
with a written reason, and the refusal says in plain words why and what to do. Before, a stock card was approvable
with no price at all. SIMULATED cards, temp SQLite, the Insight read stubbed."""
from __future__ import annotations

import asyncio
from datetime import timedelta

from ideas.ideas import liquidity
from ideas.tests.test_t362_fail_closed import NOW, OVERRIDE, app, verify, card, seed  # noqa: F401 (fixture)


def stock(store, eid):
    seed(store, eid, category="STOCK_IDEA", kind="EQUITY", entry=100.0, stop=97.0, targets=(106.0, 109.0))


def price(monkeypatch, ltp, age_s=5):
    async def quotes(symbols, client_factory=None):
        assert list(symbols) == ["XYZ"]
        if ltp is None:
            return {"XYZ": (None, "no live price was returned for it")}
        return {"XYZ": ({"ltp": ltp, "as_of": (NOW["t"] - timedelta(seconds=age_s)).isoformat(), "source": "TEST"},
                        None)}
    monkeypatch.setattr(liquidity, "equity_quotes", quotes)


def test_a_stock_card_with_a_fresh_price_inside_its_levels_passes_the_price_check(app, monkeypatch):
    client, store, _ = app
    price(monkeypatch, 100.5)
    stock(store, "ok")
    shown = card(client, "ok")
    checks = {c["name"]: c for c in shown["risk_gate"]["checks"]}
    assert "quote_vs_levels" in checks, (shown["risk_gate"], shown.get("approval"))
    check = checks["quote_vs_levels"]
    assert check["status"] == "PASS"
    assert not any("live price" in line for line in shown["approval"]["never"]), shown["approval"]


def test_no_live_price_refuses_with_plain_words_even_with_a_reason(app, monkeypatch):
    client, store, _ = app
    price(monkeypatch, None)
    stock(store, "none")
    for body in (None, OVERRIDE):
        refused = verify(client, "none", body)
        detail = refused.json()["detail"]
        assert refused.status_code == 409
        assert "No fresh live price for XYZ (no live price was returned for it)" in detail
        assert "Try again in a minute, in market hours" in detail
        assert "quote_vs_levels" not in detail          # said once, in plain words, not again as the gate code


def test_a_stale_price_or_one_through_the_stop_is_never_approvable(app, monkeypatch):
    client, store, _ = app
    price(monkeypatch, 100.5, age_s=300)                  # 5 min old: beyond ideas.yaml max_quote_age_seconds
    stock(store, "stale")
    assert "stale" in verify(client, "stale", OVERRIDE).json()["detail"]
    price(monkeypatch, 96.0)                              # already through the stop 97
    stock(store, "void")
    refused = verify(client, "void", OVERRIDE)
    assert refused.status_code == 409 and "has moved away from this card" in refused.json()["detail"]


def test_equity_quote_reads_kites_own_time_and_fails_closed(monkeypatch):
    bodies = {"ok": (200, {"quotes": {"NSE:XYZ": {"last_price": 101.25, "timestamp": "2026-10-07 10:34:58",
                                                  "feed": "KITE_WEBSOCKET"}}}),
              "pending": (200, {"quotes": {}, "pending": ["NSE:XYZ"]}),
              "zero": (200, {"quotes": {"NSE:XYZ": {"last_price": 0, "timestamp": "2026-10-07 10:34:58"}}})}
    for name, answer in bodies.items():
        async def get(factory, timeout, url, a=answer, **_kw):
            assert url.endswith("/api/market/quotes?symbols=NSE%3AXYZ")
            return a
        monkeypatch.setattr(liquidity, "_get_json", get)
        quote, why = asyncio.run(liquidity.equity_quote("xyz"))
        if name == "ok":
            assert why is None and quote == {"ltp": 101.25, "as_of": "2026-10-07T10:34:58+05:30",
                                             "source": "KITE_WEBSOCKET"}
        else:
            assert quote is None and why in ("the live price is still being fetched", "the live price is missing or zero")
    assert asyncio.run(liquidity.equity_quote("BAD SYMBOL!")) == (None, "the card names no NSE stock")
