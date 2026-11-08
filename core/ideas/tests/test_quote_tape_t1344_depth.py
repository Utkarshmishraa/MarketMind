"""T-1344 (from T-1336): the quote tape records market depth (top 5 levels a side, Kite /quote shape
https://kite.trade/docs/connect/v3/market-quotes/, read 22 Oct 2026) and the last-trade time, and an entered THIN option
idea keeps being quoted (and taped) on the desk tape until its exit event, then stops. Research data only: no gate,
verdict or approval reads the depth. SIMULATED quotes, fixed clock, no network, no Kite."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

from ideas.ideas import liquidity, ws_quotes
from ideas.ideas.service import IdeasService
from ideas.ideas.stop_watch import stop_watch_incidents
from ideas.ideas.pacing import PassTuning
import quote_tape
from quote_tape import DESK_TAPE_FILE, MAX_LINES_PER_DAY, QuoteTape, TapeReplay, book_depth

IST = quote_tape.IST
NOW = datetime(2026, 10, 23, 11, 0, tzinfo=IST)
SYMBOL = "AAA26NOV100PE"
REAL_PREFETCH = liquidity.prefetch_contract_quotes   # bound at import, before the conftest stub replaces it


def kite_depth(bids, asks):
    pad = [{"price": 0, "quantity": 0, "orders": 0}] * 5   # Kite pads an empty side with zero levels
    return {"buy": ([{"price": p, "quantity": q, "orders": o} for p, q, o in bids] + pad)[:5],
            "sell": ([{"price": p, "quantity": q, "orders": o} for p, q, o in asks] + pad)[:5]}


def body(at: datetime, bid=9.0, ask=10.0, depth=None, in_leg=False):
    leg = {"tradingsymbol": SYMBOL, "bidprice": bid, "askPrice": ask, "lastPrice": 9.5, "totalTradedVolume": 9_000,
           "openInterest": 60_000, "lastTradeTime": (at - timedelta(minutes=4)).isoformat()}
    out = {"tradingsymbol": SYMBOL, "source": "KITE_LIVE", "timestamp": at.isoformat(), "lot_size": 600,
           "strike": 100.0, "option_type": "PE", "leg": leg}
    if depth is not None:
        (leg if in_leg else out)["depth"] = depth
    return out


def lines(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


def test_a_quote_with_depth_is_taped_with_its_top_five_levels_and_last_trade_time(tmp_path):
    depth = kite_depth([(9.0, 1200, 3), (8.95, 600, 1), (8.9, 1800, 4), (8.85, 600, 2), (8.8, 600, 1), (8.75, 9, 9)],
                       [(10.0, 600, 1)])
    depth["buy"].append({"price": 8.7, "quantity": 600, "orders": 1})   # a sixth level is never taped
    tape = QuoteTape(tmp_path, DESK_TAPE_FILE)
    quote = body(NOW, depth=depth)
    assert tape.record(quote, received=NOW)
    row = lines(tape.path_for("2026-10-23"))[0]["q"]
    assert row["depth"] == {"buy": [[9.0, 1200, 3], [8.95, 600, 1], [8.9, 1800, 4], [8.85, 600, 2], [8.8, 600, 1]],
                            "sell": [[10.0, 600, 1]]}                  # padded zero levels dropped
    assert row["leg"]["lastTradeTime"] == (NOW - timedelta(minutes=4)).isoformat()
    assert quote["depth"] is depth                                     # the caller's quote is never edited
    replayed = TapeReplay(tape.path_for("2026-10-23")).quote_at(SYMBOL, NOW)
    assert replayed["depth"]["buy"][0] == [9.0, 1200, 3] and replayed["source"] == "KITE_REPLAY"


def test_depth_in_the_leg_is_taped_once_compact_and_a_changed_book_is_a_new_line(tmp_path):
    tape = QuoteTape(tmp_path, DESK_TAPE_FILE)
    assert tape.record(body(NOW, depth=kite_depth([(9.0, 1200, 3)], [(10.0, 600, 1)]), in_leg=True), received=NOW)
    # same prices and time, only the size at the bid changed: research needs it, so it is a new line
    assert tape.record(body(NOW, depth=kite_depth([(9.0, 600, 1)], [(10.0, 600, 1)]), in_leg=True), received=NOW)
    assert not tape.record(body(NOW, depth=kite_depth([(9.0, 600, 1)], [(10.0, 600, 1)]), in_leg=True), received=NOW)
    rows = [r["q"] for r in lines(tape.path_for("2026-10-23"))]
    assert len(rows) == 2 and all("depth" not in r["leg"] for r in rows)
    assert [r["depth"]["buy"][0][1] for r in rows] == [1200, 600]


def test_no_depth_is_never_invented_and_the_cap_is_unchanged(tmp_path):
    assert MAX_LINES_PER_DAY == 400_000
    assert book_depth(None) is None and book_depth({"buy": [], "sell": []}) is None
    assert book_depth(kite_depth([], [])) is None                      # all zero levels: no book, not a zero book
    assert book_depth({"buy": [{"price": 9.0, "quantity": 50}], "sell": "x"}) == {"buy": [[9.0, 50, None]], "sell": []}
    tape = QuoteTape(tmp_path, DESK_TAPE_FILE)
    assert tape.record(body(NOW), received=NOW)
    assert "depth" not in lines(tape.path_for("2026-10-23"))[0]["q"]   # a quote without depth is taped as before


def test_an_entered_thin_idea_is_quoted_and_taped_until_its_exit_then_stops(tmp_path, monkeypatch):
    """The stop watch (T-939 / T-1340) reads every ACTIVE option idea's contract through liquidity's waiting read each
    fast pass, which tapes what it read: a THIN contract (spread 10.5 %, OI 100 lots) is taped with its depth while the
    idea is ACTIVE and no longer asked for once the idea has exited."""
    monkeypatch.setenv("INSIGHT_DATA_BASE_URL", "http://127.0.0.1:8004")
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", REAL_PREFETCH)   # conftest stubs it for other tests
    monkeypatch.setattr(liquidity, "_TAPE", QuoteTape(tmp_path, DESK_TAPE_FILE))
    monkeypatch.setattr(ws_quotes, "fetch", lambda contracts, factory=None, **kw: _no_stream())
    asked, clock = [], {"at": NOW}
    monkeypatch.setattr(quote_tape, "datetime", _FrozenDatetime(clock))

    class Insight:
        def __init__(self, _timeout=None):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def get(self, url):
            asked.append(url)
            quote = body(clock["at"], depth=kite_depth([(9.0, 600, 1)], [(10.0, 600, 2)]))
            return type("R", (), {"status_code": 200,
                                  "json": lambda s: {"quotes": {SYMBOL: quote}, "invalid": [], "pending": []}})()
    monkeypatch.setattr(liquidity, "_client", Insight)
    liquidity.CACHE.clear()
    liquidity.reset_quote_state()
    service = IdeasService.__new__(IdeasService)
    service.tuning, service.state, service._stop_crossed = PassTuning(), {}, {}
    service._stop_watch_incidents = stop_watch_incidents()   # T-1834: made in __init__, which __new__ skips
    service._stop_watch_clean_since = None   # T-1990: made in __init__ too
    idea = {"idea_id": "I1", "symbol": "AAA", "status": "ACTIVE", "family": "STAGED_BREAKDOWN", "stop": 12.0,
            "contract": {"tradingsymbol": SYMBOL, "lot_size": 600, "strike": 100.0, "option_type": "PE"}}
    try:
        for minute in range(3):                                      # three fast passes while ACTIVE
            clock["at"] = NOW + timedelta(minutes=minute)
            liquidity.CACHE.clear()                                    # each pass after the TTL: a fresh read
            asyncio.run(service._stop_watch([idea], clock["at"].astimezone(timezone.utc)))
        judged = liquidity.build_quote(liquidity.chain_from_contract_quote(body(NOW), "AAA"), idea["contract"],
                                       {"max_bid_ask_spread_percent": 2.0, "min_option_volume": 100,
                                        "min_option_oi": 500}, NOW)
        assert judged["verdict"] == "THIN"                             # the contract is a hard-to-exit one
        taped = lines(liquidity._TAPE.path_for("2026-10-23"))
        assert len(asked) == 3 and len(taped) == 3 and all(r["q"]["depth"]["sell"] == [[10.0, 600, 2]] for r in taped)
        clock["at"] = NOW + timedelta(minutes=3)
        liquidity.CACHE.clear()
        asyncio.run(service._stop_watch([{**idea, "status": "CLOSED"}], clock["at"].astimezone(timezone.utc)))
        assert len(asked) == 3 and len(lines(liquidity._TAPE.path_for("2026-10-23"))) == 3   # exited: not quoted
    finally:
        liquidity.CACHE.clear()
        liquidity.reset_quote_state()


async def _no_stream():
    return {}


class _FrozenDatetime:
    """quote_tape's ``datetime`` with now() at the test clock (the receive time decides the session folder)."""

    def __init__(self, clock):
        self._clock = clock

    def now(self, tz=None):
        return self._clock["at"].astimezone(tz) if tz else self._clock["at"]

    def __getattr__(self, name):
        return getattr(datetime, name)
