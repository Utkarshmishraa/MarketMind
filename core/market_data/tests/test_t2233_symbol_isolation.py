"""T-2233 (live 29 Oct 10:50): the Options page showed NIFTY = BANKNIFTY 79.8 / 59.6 and FINNIFTY = MIDCPNIFTY 52.9 / 5.8.

Finding: a coincidence of the score's arithmetic, not a shared input. Every directional component votes -1 / 0 / +1, a
group score is 50 + 50 x the mean of its independent sources' mean votes, and the decision score is the weighted mean of
the two directional groups (positioning 35, price action 30). Positioning can only take 0, 12.5, ..., 100 and price action
0, 16.7, ..., 100, so the score has a few dozen possible values; on a trending morning price action is unanimous for all
four indices (they move together) and the score then depends on the positioning lattice alone (9 values). 79.8 =
(35 x 62.5 + 30 x 100) / 65 and 52.9 = (35 x 12.5 + 30 x 100) / 65. The live components behind each pair differed
(PCR, writer pressure); the cache is keyed on the symbol.

These tests pin both halves: one index's model never answers another's (route + cache), and two different chains give
different scores, while different votes CAN give the same score (the documented lattice). SIMULATED snapshots; no Kite,
no network, fixed clock (closed market)."""
from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from market_data import signals as sg
from market_data import signals_api as api
from market_data.options import RISK_FREE_RATE
from shared.contracts.option_facts import bs_price
from market_data.tests.test_signals import CFG, DAY, LATE, STRIKES, build_store


def _add_mirrored_chain(store, symbol: str, n: int) -> None:
    """Same strikes and spot path as build_store's NIFTY, but the other way round: calls are written (OI up, price down)
    and puts covered, with a call-heavy book, so PCR and writer pressure vote the other way."""
    with store.connect() as conn:
        for i in range(n):
            at = (DAY + timedelta(minutes=i)).isoformat()
            spot = 22540.0 + 0.1 * i + (2.0 if i % 2 else 0.0)
            years = (1.0 - i / 1500.0) / 365.0
            cur = conn.execute(
                "INSERT INTO chain_snapshots (captured_at, quote_time, symbol, expiry, source, spot, atm, pcr, pcr_atm_5, max_pain,"
                " total_ce_oi, total_pe_oi) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (at, at, symbol, "2026-10-06", "KITE_LIVE", spot, 22550.0, 1.0, 1.0, 22550.0, 1, 1))
            for k in STRIKES:
                for side in ("CE", "PE"):
                    ltp = bs_price(spot, k, years, 0.18, RISK_FREE_RATE, side)
                    drift = (1 - 0.0008 * i) if side == "CE" else (1 + 0.0008 * i)
                    base = 400000 - 4000 * abs(k - 22550) / 50 * 10
                    heavy = 2.0 if side == "CE" else 1.0
                    oi = int(max(base, 50000) * heavy * (1 + (0.004 * i if side == "CE" else -0.002 * i)))
                    vol = (3000.0 if side == "CE" else 1000.0) + 10 * i
                    conn.execute("INSERT INTO chain_rows (snapshot_id,strike,side,ltp,bid,ask,oi,oi_change,volume,iv) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                 (cur.lastrowid, k, side, round(ltp * drift, 2), round(ltp * drift - 0.2, 2), round(ltp * drift + 0.2, 2),
                                  oi, 0, vol, 18.0))


@pytest.fixture
def two_index_store(tmp_path):
    store = build_store(tmp_path, 150)              # NIFTY: puts written, calls covered
    _add_mirrored_chain(store, "BANKNIFTY", 150)    # BANKNIFTY: calls written, puts covered
    return store


def _direct(store, symbol):
    return sg.compute(store, symbol, CFG, now=LATE, lot_size=65, lot_source="test", show_steps=2)


def test_two_indices_with_different_chains_get_different_scores(two_index_store):
    nifty, bank = _direct(two_index_store, "NIFTY"), _direct(two_index_store, "BANKNIFTY")
    vote = lambda m, cid: next(c["vote"] for c in m["components"] if c["id"] == cid)   # noqa: E731
    assert vote(nifty, "writer_pressure") == 1 and vote(bank, "writer_pressure") == -1
    assert nifty["groups"]["positioning"] != bank["groups"]["positioning"]
    assert nifty["score"] != bank["score"], (nifty["score"], bank["score"])


def test_one_index_cache_never_answers_another(two_index_store, monkeypatch):
    from market_data.api import create_app
    from market_data.chain import InsightData
    from market_data.tests.test_insight_data import FakeKite
    monkeypatch.setattr(api, "market_session", lambda now=None: {"is_market_open": False})
    monkeypatch.setattr(sg.shared.session, "quiet_since", lambda now, schedule=None: LATE - timedelta(hours=7))
    # both symbols carry the same recorded-snapshot version stamp: only the symbol in the cache key can tell them apart
    monkeypatch.setattr(type(two_index_store), "chain_versions", lambda self, syms: {s: ("same", 1) for s in syms})
    client = TestClient(create_app(data=InsightData(FakeKite(), ttl=0), store=two_index_store, record=False))
    reads = {}
    for symbol in ("NIFTY", "BANKNIFTY", "NIFTY", "BANKNIFTY"):      # the second round is answered from the cache
        for path in (f"/api/signals/decision/{symbol}", f"/api/signals/smart-money/{symbol}"):
            body = client.get(path).json()
            assert body["symbol"] == symbol, path
            reads.setdefault(path, []).append(body)
    for path, (first, again) in reads.items():
        assert first == again, path
    n, b = reads["/api/signals/decision/NIFTY"][0], reads["/api/signals/decision/BANKNIFTY"][0]
    assert n["confluence_score"] == _direct(two_index_store, "NIFTY")["score"]
    assert b["confluence_score"] == _direct(two_index_store, "BANKNIFTY")["score"]
    assert (n["confluence_score"], n["components"]) != (b["confluence_score"], b["components"])
    sm_n, sm_b = reads["/api/signals/smart-money/NIFTY"][0], reads["/api/signals/smart-money/BANKNIFTY"][0]
    assert sm_n["bias"] != sm_b["bias"]
    atm = client.get("/api/signals/atm-signals").json()["data"]
    by_sym = {row["symbol"]: row for row in atm}
    assert by_sym["NIFTY"]["atm_corridor_summary"] != by_sym["BANKNIFTY"]["atm_corridor_summary"]


def _comp(cid, group, vote):
    return {"id": cid, "group": group, "vote": vote, "source": sg.SOURCE_OF[cid], "directional": True,
            "weight_pct": None, "contribution_pct": None}


def test_different_votes_can_share_one_score_on_the_vote_lattice():
    """The live 29 Oct 12:55 pair, NIFTY and BANKNIFTY both 40.4: PCR(OI) +1 / PCR(volume) -1 cancel inside one source
    for NIFTY, both are 0 for BANKNIFTY, writer pressure +1 for both, price action unanimous bearish. Same score by
    arithmetic, from different readings."""
    price = [_comp("underlying_alphatrend", "price_action", -1), _comp("underlying_trenddir", "price_action", -1),
             _comp("option_trend", "price_action", -1)]
    nifty = [_comp("pcr_oi", "positioning", 1), _comp("pcr_volume", "positioning", -1),
             _comp("writer_pressure", "positioning", 1)] + price
    bank = [_comp("pcr_oi", "positioning", 0), _comp("pcr_volume", "positioning", 0),
            _comp("writer_pressure", "positioning", 1)] + [dict(c) for c in price]
    a, b = sg.combine(nifty, CFG), sg.combine(bank, CFG)
    assert a["groups"]["positioning"] == b["groups"]["positioning"] == 75.0
    assert a["score"] == b["score"] == 40.4
    # and the 10:50 pair: positioning 62.5 with unanimous bullish price action is the reported 79.8 (agreement 59.6)
    up = [dict(c, vote=1) for c in price]
    s = sg.combine([_comp("pcr_oi", "positioning", 1), _comp("pcr_volume", "positioning", 0),
                    _comp("writer_pressure", "positioning", 0)] + up, CFG)
    assert s["groups"]["positioning"] == 62.5 and s["score"] == 79.8 and round(abs(s["score"] - 50) * 2, 1) == 59.6
