"""T-3594: GET /bars' first_bar block carries, once Kite's settled first candle is read, when and which first-bar high /
low it moved (tick-built -> settled): what the ideas service writes into a sent alert's updates. Fails on the old code
(read_view did not exist; the block said only basis / state / note). SIMULATED bars, fixed instants."""
from datetime import datetime, timedelta, timezone

from collector import first_bar
from collector.types import Bar
from shared.contracts.engine_bars import first_bar_block, first_bar_provisional

IST = timezone(timedelta(hours=5, minutes=30))
OPEN = datetime(2026, 11, 16, 9, 15, tzinfo=IST)
TICKS = Bar("AAA", "1m", OPEN, 100.0, 100.4, 99.9, 100.2, 9000, "TICKS", 40)
KITE = Bar("AAA", "1m", OPEN, 100.0, 100.6, 99.2, 100.2, 9100, "HIST", 0)


def test_the_settled_block_names_when_and_the_first_bar_levels_it_moved():
    record = first_bar.settle(TICKS, KITE, OPEN + timedelta(minutes=6), sent=0)
    block = first_bar.read_view(record)
    assert block["moved"] == {"high": [100.4, 100.6], "low": [99.9, 99.2]}
    assert block["at"] == (OPEN + timedelta(minutes=6)).isoformat()
    assert {k: block[k] for k in ("basis", "state", "note")} == first_bar.view(record)   # the scanner row's block unchanged
    parsed = first_bar_block({"first_bar": block})
    assert parsed["moved"] == {"high": (100.4, 100.6), "low": (99.9, 99.2)} and not first_bar_provisional(parsed)


def test_the_provisional_block_says_provisional_and_moves_nothing():
    for record in (None, first_bar.pending(2, "LookupError", OPEN + timedelta(minutes=7))):
        block = first_bar.read_view(record)
        assert "moved" not in block and block["basis"] == first_bar.PROVISIONAL
        assert first_bar_provisional(first_bar_block({"first_bar": block}))
