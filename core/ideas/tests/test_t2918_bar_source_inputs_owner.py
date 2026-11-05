"""T-2918: the list of files backtest.core.recorded.session_sources reads lived in ideas (day_review._bar_source_inputs);
it now lives next to that reader (recorded.session_source_inputs), one owner, the same answer. Fails on the old code:
recorded had no such function. Temporary folders only; no Kite, no network."""
from __future__ import annotations

from datetime import date

from backtest.core import load_config, recorded
from ideas import day_review


def test_the_input_list_lives_with_the_reader(tmp_path):
    assert not hasattr(day_review, "_bar_source_inputs")
    paths = recorded.session_source_inputs(("NIFTY",), date(2026, 10, 6), load_config(), tmp_path)
    live = tmp_path / recorded.LIVE_DIRS["bars_1m_live"]
    assert paths[0] == live
    assert any(str(p).endswith("date=2026-10-06") and p.parent.parent == live for p in paths)
