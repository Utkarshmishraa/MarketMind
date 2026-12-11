"""T-4086 (3): the silence card names the index levels. When nothing can be taken now, the indices the options lane watches
each give the two levels a candle must close past before an option alert can fire (the Watch rows' own numbers), after the
scanner's price lines. Old behaviour: the card named the scanner's names, the checks and the time, never the index levels
that decide whether an index option alert can fire at all. Fixed SIMULATED rows; no clock, no network."""
from __future__ import annotations

import re

from ideas import desk_view, desk_view_silence as ds
import pytest

@pytest.fixture(autouse=True)
def _holding_config(monkeypatch):
    """The wording of a held level, on the file as it was while the holds were on (the shipped one lifts them, owner 11 Dec 2026)."""
    from pathlib import Path
    monkeypatch.setenv("MIA_FAMILY_STANDING_CONFIG", str(Path(__file__).parent / "fixtures" / "family_standing_holds.yaml"))

PARTS = {"ideas": {"state": "ok"}}
AS_OF = "2026-11-19T05:00:00+00:00"
TRADE_VERBS = re.compile(r"\b(buy|sell|take|enter|short)\b", re.I)


def test_each_watched_index_is_named_with_its_two_levels_nearest_names_first_and_capped():
    rows = [desk_view.index_level_row("NIFTY", 25514.3, 25104.8), desk_view.index_level_row("NIFTYNXT50", 72895.7, 71537.8),
            desk_view.index_level_row("BANKNIFTY", 63063.0, 61951.1)]
    card = ds.silence(rows, PARTS, AS_OF)
    levels = [c for c in card["changes"] if c["kind"] == "level"]
    assert [c["text"] for c in levels] == [
        "NIFTY 50: a candle closing above 25,514.30 can start a call alert unless NIFTY trends down; below 25,104.80 is recorded on paper only",
        "NIFTY Next 50: a candle closing above 72,895.70 or below 71,537.80 is recorded on paper only, no alert"]   # two shown, the index's plain name
    assert not any(TRADE_VERBS.search(c["text"]) for c in card["changes"]) and card["none_named"] is None
    assert "index levels" in card["basis"] and "Not a recommendation" in card["basis"]


def test_an_index_with_no_stored_levels_or_not_watched_is_not_named_and_nothing_is_invented():
    rows = [desk_view.levels_missing_row("SENSEX"), desk_view.not_recorded_row("NIFTYFPI")]
    card = ds.silence(rows, PARTS, AS_OF)
    assert card["changes"] == [] and card["none_named"]


def test_levels_come_after_the_scanner_price_lines():
    scanner = {"shortlist": [{"symbol": "INFY", "side": "CE", "level": 1512.5, "distance_pct": 0.6}]}
    card = ds.silence([desk_view.index_level_row("NIFTY", 25514.3, 25104.8)], PARTS, AS_OF, scanner)
    assert [c["kind"] for c in card["changes"]] == ["price", "level"]
