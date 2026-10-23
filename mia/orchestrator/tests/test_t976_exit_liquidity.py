"""T-976 (from T-973, IEX 107 PE on 16 Oct 2026: 13 lots traded all day; liquidity.py rated it THIN but that only
blocked APPROVE and the IDEA alert went out with no liquidity facts; the open position showed the last traded price).

Lead decision 17 Oct: (1) option cards carry best bid, best ask, spread % of premium, day volume, OI and the minutes since
the last trade, each with its as-of, UNAVAILABLE with a reason when missing; (2) a THIN contract (the existing
risk.yaml option_quality limits, UNVALIDATED, calibration T-496: no new number here) carries a plain
'hard to exit: <reason>' line; owner 22 Oct 2026 (docs/DECISIONS.md): it is an entry card again (alerts, approvable
with a written reason), no longer watch-only; (3) an open option position's exit is valued at the fresh best bid,
the LTP only as a labelled fallback; (4) the minutes since the last trade are shown, never gated on.

Every quote, card and position here is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import pytest

from orchestrator.ideas import liquidity, monitor, ws_quotes
from orchestrator.tests.test_monitor_links import at, position
from orchestrator.tests.test_t566_monitor_desk_diet import seed_desk
from orchestrator.tests.test_t602_monitor_diet import realistic  # noqa: F401  (pytest fixture)

MONITOR = "/api/orchestrator/monitor"
LIMITS = {"max_bid_ask_spread_percent": 2.0, "min_option_volume": 100, "min_option_oi": 500}   # risk.yaml option_quality
PREFETCH_CONTRACT_QUOTES = liquidity.prefetch_contract_quotes


def _chain(tradingsymbol: str, quoted: datetime, lot: int, **leg) -> dict:
    side = tradingsymbol[-2:]
    base = {"tradingsymbol": tradingsymbol, "bidprice": 2.25, "askPrice": 2.33, "lastPrice": 2.31,
            "totalTradedVolume": 2 * lot, "openInterest": 48 * lot,
            "lastTradeTime": (quoted - timedelta(minutes=10, seconds=29)).isoformat()}
    return {"source": "KITE_LIVE", "timestamp": quoted.isoformat(), "lot_size": lot,
            "strikes": [{"strikePrice": 107.0, side: {**base, **leg}}]}


IEX = {"tradingsymbol": "IEX26OCT107PE", "strike": 107.0, "option_type": "PE", "lot_size": 4350}


def test_iex_like_quote_is_thin_with_every_exit_fact_and_its_as_of():
    """Old code: no `facts`, no minutes since the last trade, no hard-to-exit line."""
    quoted = at("10:54:41")
    q = liquidity.build_quote(_chain("IEX26OCT107PE", quoted, 4350), IEX, LIMITS, now=at("10:55"))
    assert q["verdict"] == liquidity.THIN
    facts = {f["key"]: f for f in q["facts"]}
    assert list(facts) == ["bid", "ask", "spread_pct", "volume_lots", "oi_lots", "minutes_since_last_trade"]
    assert all(f["state"] == "OK" and f["as_of"] == quoted.isoformat() for f in facts.values()), facts
    assert (facts["bid"]["value"], facts["ask"]["value"], facts["volume_lots"]["value"], facts["oi_lots"]["value"]) == \
        (2.25, 2.33, 2.0, 48.0)
    assert facts["spread_pct"]["value"] == pytest.approx(3.49, abs=0.01)
    assert facts["minutes_since_last_trade"]["value"] == 10.5
    assert facts["minutes_since_last_trade"]["last_trade_at"] == (quoted - timedelta(minutes=10, seconds=29)).isoformat()
    w = liquidity.hard_to_exit(q)
    assert w["code"] == "LIQUIDITY_THIN" and w["line"].startswith("hard to exit: ")
    for words in ("spread", "volume 2 lots below minimum 100", "open interest 48 lots below minimum 500"):
        assert words in w["line"], w["line"]
    assert liquidity.hard_to_exit(liquidity.build_quote(
        _chain("IEX26OCT107PE", quoted, 4350, bidprice=2.30, askPrice=2.31, totalTradedVolume=500 * 4350,
               openInterest=900 * 4350), IEX, LIMITS, now=at("10:55"))) is None   # an OK quote is an entry


def test_missing_facts_are_unavailable_with_the_reason_never_a_stale_number():
    stale = liquidity.build_quote(_chain("IEX26OCT107PE", at("10:50"), 4350), IEX, LIMITS, now=at("10:55"))
    assert stale["verdict"] == liquidity.NO_QUOTE
    assert all(f["state"] == "UNAVAILABLE" and f["value"] is None and "stale" in f["reason"] for f in stale["facts"])
    assert liquidity.hard_to_exit(stale) is None   # NO_QUOTE stays never approvable (block_reason), no warning line
    nolt = liquidity.build_quote(_chain("IEX26OCT107PE", at("10:54:41"), 4350, lastTradeTime=None), IEX, LIMITS,
                                 now=at("10:55"))
    fact = {f["key"]: f for f in nolt["facts"]}["minutes_since_last_trade"]
    assert fact["state"] == "UNAVAILABLE" and "carries no last-trade time" in fact["reason"]
    none = liquidity.build_quote(None, IEX, LIMITS)
    assert all(f["state"] == "UNAVAILABLE" and "Insight chain not reachable" in f["reason"] for f in none["facts"])


def test_websocket_and_insight_quotes_carry_the_last_trade_time():
    tick = {"ltp": 2.05, "bid": 1.99, "ask": 2.05, "volume": 21750, "oi": 208800, "age_s": 1.0,
            "exchange_ts": "2026-10-16T06:36:30+00:00", "last_trade_ts": "2026-10-16T06:26:12+00:00"}
    q = ws_quotes.to_quote("IEX26OCT107PE", IEX, tick, 10)
    assert q["leg"]["lastTradeTime"] == "2026-10-16T06:26:12+00:00"
    assert ws_quotes.to_quote("IEX26OCT107PE", IEX, {**tick, "last_trade_ts": None}, 10)["leg"].get("lastTradeTime") is None
    from datetime import date
    from insight_data.options import option_side
    leg = option_side({"last_price": 2.05, "last_trade_time": "2026-10-16 11:56:12", "timestamp": "2026-10-16 12:06:30"},
                      strike=107, expiry=date(2026, 10, 27), spot=None, now=None, call=False)
    assert leg["lastTradeTime"] == "2026-10-16T11:56:12+05:30"
    assert option_side({}, strike=107, expiry=date(2026, 10, 27), spot=None, now=None, call=False)["lastTradeTime"] is None


def test_held_off_chain_contract_uses_cached_catalogue_token_for_websocket_quote(monkeypatch):
    """A held Tracker row may omit its token; exact catalogue resolution lets the tick feed quote off-chain strikes."""
    held = {"tradingsymbol": "NIFTY26OCT23200PE", "kind": "OPTION"}
    catalogue = [{"tradingsymbol": held["tradingsymbol"], "instrument_token": 987654,
                  "lot_size": 75, "strike": 23200.0, "instrument_type": "PE"}]
    contract = {"tradingsymbol": held["tradingsymbol"], **monitor._position_quote_contract(held, catalogue)}
    captured = []

    async def fixture_fetch(contracts, client_factory=None, ws_factory=None, **_kw):   # T-1148: quiet=True on display
        captured.append(contracts)
        return {held["tradingsymbol"]: {"tradingsymbol": held["tradingsymbol"], "source": "KITE_WS_LIVE",
                                        "timestamp": "2026-10-19T05:00:00+00:00", "leg": {
                                            "bidprice": 12.1, "askPrice": 12.3, "lastPrice": 12.2}}}

    monkeypatch.setattr(ws_quotes, "fetch", fixture_fetch)
    result = asyncio.run(PREFETCH_CONTRACT_QUOTES([contract]))

    assert captured == [{held["tradingsymbol"]: contract}]
    assert result[held["tradingsymbol"]][0]["source"] == "KITE_WS_LIVE"


def _answer(bid=1.99, ask=2.05, ltp=2.05, at_=None, source="KITE_WS_LIVE"):
    return ({"tradingsymbol": "IEX26OCT107PE", "source": source, "timestamp": (at_ or at("10:04:50")).isoformat(),
             "lot_size": 4350, "strike": 107.0, "option_type": "PE",
             "leg": {"tradingsymbol": "IEX26OCT107PE", "bidprice": bid, "askPrice": ask, "lastPrice": ltp,
                     "totalTradedVolume": 21750, "openInterest": 208800,
                     "lastTradeTime": at("09:56:12").isoformat()}}, None)


def test_exit_value_is_the_fresh_best_bid_and_the_ltp_only_as_a_labelled_fallback():
    pos = {"tradingsymbol": "IEX26OCT107PE", "side": "BUY", "quantity": 4350, "ltp": 2.05}
    now = at("10:05")
    ev = liquidity.exit_value(pos, _answer(), now)
    assert (ev["basis"], ev["price"], ev["side"], ev["vs_ltp"], ev["value"]) == ("BEST_BID", 1.99, "bid", -0.06, 8656.5)
    assert ev["as_of"] == at("10:04:50").isoformat() and ev["reason"] is None
    short = liquidity.exit_value({**pos, "side": "SELL", "quantity": -4350}, _answer(), now)
    assert (short["basis"], short["price"], short["side"]) == ("BEST_ASK", 2.05, "ask")
    stale = liquidity.exit_value(pos, _answer(at_=at("10:02")), now)
    assert stale["basis"] == "LTP" and stale["price"] == 2.05 and "old (limit 60s)" in stale["reason"]
    nobid = liquidity.exit_value(pos, _answer(bid=0), now)
    assert nobid["basis"] == "LTP" and "nobody is buying now" in nobid["reason"]
    missing = liquidity.exit_value(pos, (None, "Kite returned no quote for this contract"), now)
    assert missing["basis"] == "LTP" and "Kite returned no quote" in missing["reason"]
    assert liquidity.exit_value({**pos, "tradingsymbol": "IEX"}, _answer(), now) is None   # not an option leg


def _thin_for(thin_symbol: str):
    async def quote(symbol, contract_, limits, client_factory=None):
        ts = contract_["tradingsymbol"]
        thin = ts == thin_symbol
        chain = _chain(ts, at("10:04:41"), 100, **({} if thin else {"bidprice": 10.2, "askPrice": 10.3,
                                                                   "totalTradedVolume": 900 * 100,
                                                                   "openInterest": 9000 * 100}))
        chain["strikes"] = [{"strikePrice": 100.0, "CE": chain["strikes"][0][ts[-2:]]}]
        return liquidity.build_quote(chain, contract_, limits, now=at("10:05"))
    return quote


def test_thin_contract_is_an_approvable_entry_card_with_its_warning(realistic, monkeypatch):  # noqa: F811
    """Owner 22 Oct 2026 (docs/DECISIONS.md: thin contracts approvable with a written reason). Old code (T-976): the
    THIN card left the entry lanes for queue.watch_only, carried blocked_by LIQUIDITY_THIN and approval REFUSED."""
    c, store = realistic
    entry_ids, _ = seed_desk(store, entry=2, watch=0)
    monkeypatch.setattr(liquidity, "option_quote", _thin_for("X26OCT100CE"))
    for view in ("desk", None):
        body = c.get(MONITOR, params={"view": view} if view else {}).json()
        queue = body["queue"]
        assert "watch_only" not in queue and "watch_only" not in queue["counts"]
        cards = {i["event_id"]: i for i in queue["items"] + queue["blocked"] + queue["held"]}
        assert set(cards) == set(entry_ids)                                   # both cards are entries
        card = cards[entry_ids[0]]
        # its spread / volume / OI checks BLOCK, and so does quote_vs_levels (the 2.31 premium is below the 8.00 stop):
        # T-1334 lifts only a thin-ONLY card into items (entry_alert; test_t1334_hard_to_exit), this one stays blocked
        assert card["event_id"] in {i["event_id"] for i in queue["blocked"]}
        assert "entry_alert" not in card["hard_to_exit"]
        assert card["hard_to_exit"]["line"].startswith("hard to exit: ")
        assert "volume 2 lots below minimum" in card["hard_to_exit"]["line"]
        assert card["status"] == "PENDING_APPROVAL" and "blocked_by" not in card and "watch_only" not in card
        # thin liquidity is never a REFUSED reason (this fixture's card is refused for its levels, quote_vs_levels,
        # which stays never-approvable); the approvable-with-a-reason path: test_liquidity_quote
        assert not any(r.startswith("Liquidity") for r in card["approval"]["never"]), card["approval"]
        if view is None:
            assert any(r.startswith("Liquidity THIN: ") and "hard to exit" in r for r in card["approval"]["override"])
            hard = set(card["risk_gate"].get("hard_failures") or [])
            assert not hard & {"bid_ask_spread", "option_volume", "option_oi"}, hard
        facts = {f["key"]: f for f in card["liquidity"]["facts"]}
        assert facts["minutes_since_last_trade"]["value"] == 10.5 and facts["bid"]["as_of"] == at("10:04:41").isoformat()
        ok = cards[entry_ids[1]]
        assert "hard_to_exit" not in ok and {f["key"] for f in ok["liquidity"]["facts"]} >= {"bid", "ask", "oi_lots"}


def test_open_option_position_exit_is_valued_at_the_best_bid_with_its_basis(realistic, monkeypatch):  # noqa: F811
    """Old code: an open option leg carried only the LTP (KITE_WS_TICK), never what a sell would get now."""
    c, _store = realistic
    leg = {**position("pI", "IEX26OCT107PE", "09:30", ltp=2.05), "lot_size": 4350, "quantity": 4350}

    async def tracker(url, timeout):
        return {"items": [dict(leg)], "day": {"trades": 0}, "sync": {"last_sync_at": at("10:04:55").isoformat()}}, None
    asked = []

    async def prefetch(contracts, client_factory=None, ws_factory=None, wait=True):
        asked.append([x["tradingsymbol"] for x in contracts])
        return {"IEX26OCT107PE": _answer()}
    monkeypatch.setattr(monitor, "tracker_positions", tracker)
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", prefetch)
    row = c.get(MONITOR, params={"view": "desk"}).json()["active"][0]
    assert row["exit_value"]["basis"] == "BEST_BID" and row["exit_value"]["price"] == 1.99
    assert row["exit_value"]["ltp"] == 2.05 and row["exit_value"]["as_of"] == at("10:04:50").isoformat()
    facts = {f["key"]: f for f in row["exit_liquidity"]["facts"]}
    assert facts["bid"]["value"] == 1.99 and facts["minutes_since_last_trade"]["value"] == pytest.approx(8.6, abs=0.05)
    assert asked and asked[0][0] == "IEX26OCT107PE"   # one batched read for the open legs (and the cards)

    async def nothing(contracts, client_factory=None, ws_factory=None, wait=True):
        return {}
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", nothing)
    from orchestrator.ideas import router as ideas_router   # T-1267: full and desk share a build inside the window
    from orchestrator.tests.test_t1380_monitor_snapshot import every_read_rebuilds
    every_read_rebuilds(monkeypatch)   # the quote stub changed without a hint
    row = c.get(MONITOR).json()["active"][0]
    assert row["exit_value"]["basis"] == "LTP" and row["exit_value"]["price"] == 2.05
    assert "no live quote came back" in row["exit_value"]["reason"]
    assert all(f["state"] == "UNAVAILABLE" for f in row["exit_liquidity"]["facts"])
