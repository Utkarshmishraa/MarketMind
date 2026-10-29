"""T-1618 (from T-1344): a Kite REST option quote carries its market depth (Kite /quote shape,
https://kite.trade/docs/connect/v3/market-quotes/, read 22 Oct 2026) into the served body, so the quote tape records the
book; a WebSocket tick (tick_quote's made-up one-level book) never does. SIMULATED Kite and ticks; fixed clock."""
import asyncio
import json

from insight_data.domain.chain_view import FEED_REST, FEED_WS
from quote_tape import QuoteTape

try:
    from .test_t1314_ws_option_quotes import SYMBOL, setup, tick
except ImportError:                                                     # pragma: no cover
    from test_t1314_ws_option_quotes import SYMBOL, setup, tick


def taped(root):
    return [json.loads(x)["q"] for f in sorted(root.rglob("*")) if f.is_file()
            for x in f.read_text(encoding="utf-8").splitlines()]


def test_a_rest_quote_carries_the_kite_depth_to_the_tape(monkeypatch, tmp_path):
    data, kite, _ = setup(monkeypatch, {"1": tick(age=30.0)})          # stale tick: Kite REST answers
    data.tape = QuoteTape(tmp_path)
    body = asyncio.run(data.option_quotes([SYMBOL]))["quotes"][SYMBOL]
    assert body["feed"] == FEED_REST and kite.quotes == [[f"NFO:{SYMBOL}"]]
    assert body["depth"] == {"buy": [{"price": 21.4, "quantity": 500}], "sell": [{"price": 21.6, "quantity": 1000}]}
    lines = taped(tmp_path)
    assert len(lines) == 1                                              # old code: taped without any depth
    assert lines[0]["depth"] == {"buy": [[21.4, 500, None]], "sell": [[21.6, 1000, None]]}


def test_a_websocket_quote_never_passes_its_one_level_book(monkeypatch, tmp_path):
    data, kite, _ = setup(monkeypatch, {"1": tick()})
    data.tape = QuoteTape(tmp_path)
    body = asyncio.run(data.option_quotes([SYMBOL]))["quotes"][SYMBOL]
    assert body["feed"] == FEED_WS and kite.quotes == []
    lines = taped(tmp_path)
    assert "depth" not in body and len(lines) == 1 and "depth" not in lines[0]
