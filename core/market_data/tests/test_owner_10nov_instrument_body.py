"""Owner 10 Nov 2026 (Slow pages: Market data Instruments p95 724 ms): the held instrument dump was walked through
jsonable_encoder and encoded again on every GET. The encoded body is now kept per exchange until the held list changes.
Counted encodes, fixed rows; no network. Fails on the old code (no kept body: one encode per read)."""
from __future__ import annotations

import asyncio
import json
from datetime import date

from market_data.encoded import KeptEncoding, encode

ROWS = [{"tradingsymbol": "NIFTY26NOV25000PE", "instrument_token": 1, "expiry": date(2026, 11, 25), "lot_size": 75}]


def test_one_encode_per_held_list_not_per_read():
    async def scenario():
        kept = KeptEncoding()
        wrap = lambda rows: {"exchange": "NFO", "instruments": rows}   # noqa: E731
        a = await kept.body("NFO", ROWS, wrap)
        b = await kept.body("NFO", ROWS, wrap)
        assert a is b and kept.encodes == 1
        new_day = [dict(ROWS[0])]                           # a new day's list is another object
        await kept.body("NFO", new_day, wrap)
        assert kept.encodes == 2
        return a
    body = json.loads(asyncio.run(scenario()))
    assert body["instruments"][0]["expiry"] == "2026-11-25"   # as jsonable_encoder wrote a date


def test_the_body_is_plain_json():
    assert json.loads(encode({"x": [1, "a"]})) == {"x": [1, "a"]}
