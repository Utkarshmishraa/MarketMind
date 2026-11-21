"""T-4260 (live 21 Nov 2026: GET /api/ideas/paper-capital first read 14 s on a copy of the live ledger; the replays cost 7 ms
each, but ``instruments`` asked ``paper_scores.catalogue_lot`` for each of 223 underlyings and every ask parsed the 9 KB
instrument table AND the 1 MB dated NSE lots file again). Each file is now parsed once per file state. The tests count the
parses; they fail on the old code, which parsed once per underlying. SIMULATED rows."""
from __future__ import annotations

import json

import yaml

from ideas import paper_capital as pc
from ideas import paper_scores as ps

CFG = {"scenarios_rupees": [100000.0], "default_rupees": 100000.0, "risk_per_trade_pct": 0.5, "heat_cap_pct": 2.0,
       "daily_loss_limit_pct": 2.0, "sessions": 25, "month_sessions": 21}


def _row(idea, symbol):
    return {"idea_id": idea, "session": "2026-11-17", "provenance": "LIVE", "family": "F", "kind": "OPTION", "side": "BUY",
            "symbol": symbol, "lot_size": 10.0, "entry_fill": 100.0, "risk_points": 10.0, "status": "CLOSED",
            "entry_at": "2026-11-17T09:30:00+05:30", "exit_at": "2026-11-17T10:30:00+05:30", "net_rupees_1_lot": 500.0}


def test_the_lots_and_instrument_files_are_parsed_once_for_every_underlying(monkeypatch):
    parsed = {"yaml": 0, "json": 0}
    real_yaml, real_json = yaml.safe_load, json.loads
    monkeypatch.setattr(yaml, "safe_load", lambda *a, **k: parsed.__setitem__("yaml", parsed["yaml"] + 1) or real_yaml(*a, **k))
    monkeypatch.setattr(ps.json, "loads", lambda *a, **k: parsed.__setitem__("json", parsed["json"] + 1) or real_json(*a, **k))
    import config_cache
    config_cache.clear()
    rows = [_row(f"I{i}", f"STOCK{i}") for i in range(40)]
    first = pc.instruments(rows, CFG["scenarios_rupees"], CFG)
    assert len(first) == 30                                         # the limit of the table
    assert parsed["yaml"] <= 1 and parsed["json"] <= 1              # old code: 40 of each
    again = pc.instruments(rows, CFG["scenarios_rupees"], CFG)
    assert again == first and parsed["yaml"] <= 1 and parsed["json"] <= 1   # a second read parses nothing


def test_a_known_index_and_an_unknown_stock_still_give_their_labelled_lot_or_none():
    lot, source = ps.catalogue_lot("NIFTY", "2026-11-17")
    assert isinstance(lot, int) and "instrument table" in source
    assert ps.catalogue_lot("NO_SUCH_STOCK", "2026-11-17") == (None, None)
    assert ps.catalogue_lot("NIFTY", "not-a-date")[0] is not None   # an index needs no session
