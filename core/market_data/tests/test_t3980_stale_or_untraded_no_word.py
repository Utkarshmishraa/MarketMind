"""T-3980 + T-3981 reopened (live check 19 Nov 2026, BANKEX 09:23 IST) and the service part of T-3999.

Seen: the 'Where readings agree' card said 'Live' while the same index's chain said 'Not live'; its per-strike rows said
STRONG BEARISH on 330-930 open puts; the positions tiles stated walls, puts vs calls and the straddle with no stale or
no-trade mark, while the chain was KITE_STALE with no open interest near the price.

Root causes:
1. The signal model judged 'live' only by how recently its snapshot was RECORDED. The recorder stores a stale chain
   every minute too, so a fresh snapshot of a KITE_STALE chain read as live (the stored label was never read).
2. The positions read (/api/oi/analytics) and the confluence read carried no freshness block and nothing about
   whether the chain traded near the price, so the page could not mark them.
3. No read withheld its directional words for such a chain.

Now: one freshness block (the chain's own) on both reads; 'live' needs the chain itself to be live; a chain that is
not live in session, or untraded near the price, says no direction (fail closed), and a strike whose own call or put
did not trade says none either. SIMULATED snapshots and Kite; fixed clock; no network."""
from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest

from market_data import atm_api
from market_data import signals as sg
from market_data import signals_api as api
from market_data.chain import InsightData
from market_data.domain.chain_view import (ATM_BAND_STEPS, NO_TRADES, NOT_LIVE, TRADED, near_price_trades,
                                           oi_analytics_from_chain)
from market_data.tests.test_signals import CFG, DAY, build_store
from market_data.tests.test_t1175_chain_freshness import FRESH, OLD, StrikeKite, clock  # noqa: F401 - the fixed clock

N = 150                                           # recorded minutes: enough bars for every part of the read
LAST = DAY + timedelta(minutes=N - 1)             # the last recorded minute
IN_SESSION = LAST + timedelta(seconds=30)         # Mon 5 Oct 2026 11:44:30 IST, snapshot 30 s old
DIRECTIONS = ("BULLISH", "BEARISH")


def _model(store, **kw):
    return sg.compute(store, "NIFTY", CFG, now=IN_SESSION, lot_size=65, lot_source="test", **kw)


def _words(payload: dict) -> list[str]:
    """Every directional word a confluence answer says: the summary's and each row's."""
    said = [payload["summary"]["overall_bias"]] + [r["confluence"]["final_bias"] for r in payload["strikes"]]
    said += [r[side]["bias"] for r in payload["strikes"] for side in ("ce", "pe")]
    return [w for w in said if any(d in str(w) for d in DIRECTIONS)]


# ── the rule: traded near the price ──────────────────────────────────────────────────────────────────────────────────
def test_every_strike_near_the_price_must_have_traded_on_both_legs():
    legs = [(k, 5000, 10, 4000, 12) for k in range(22300, 22850, 50)]            # ATM 22550, step 50
    assert near_price_trades(legs, 22550.0, 50.0) == {"state": TRADED, "band_steps": ATM_BAND_STEPS, "band_rows": 5,
                                                      "idle_strikes": [], "reason": None}
    no_oi = [(k, 0 if k == 22600 else 5000, 10, 4000, 12) for k, *_ in legs]     # a call with no open positions
    no_volume = [(k, 5000, 10, 4000, None if k == 22500 else 12) for k, *_ in legs]   # a put that did not trade today
    for chain, idle in ((no_oi, 22600), (no_volume, 22500)):
        got = near_price_trades(chain, 22550.0, 50.0)
        assert got["state"] == NO_TRADES and got["idle_strikes"] == [idle] and f"{idle:g}" in got["reason"]
    far = [(k, 0 if k == 22800 else 5000, 10, 4000, 12) for k, *_ in legs]       # an idle strike far from the price
    assert near_price_trades(far, 22550.0, 50.0)["state"] == TRADED
    assert near_price_trades([], 22550.0, 50.0)["state"] == NO_TRADES            # no chain near the price: fail closed


# ── the signal model: live needs a live chain ────────────────────────────────────────────────────────────────────────
def test_a_fresh_snapshot_of_a_live_traded_chain_is_live_and_says_its_words(tmp_path):
    model = _model(build_store(tmp_path, N))
    assert model["source"] == "KITE_LIVE" and model["no_direction"] is None and model["near_price"]["state"] == TRADED
    payload = api.confluence_payload(model, CFG, 2)
    assert payload["no_direction"] is None and payload["summary"]["confluence_score"] is not None
    assert all(r["confluence"]["score"] is not None for r in payload["strikes"]) and payload["strikes"]


def test_a_fresh_snapshot_of_a_stale_chain_is_not_live_and_says_no_direction(tmp_path):
    store = build_store(tmp_path, N)
    with store.connect() as conn:                 # the recorder stored the last minute from a chain that was not live
        conn.execute("UPDATE chain_snapshots SET source = 'KITE_STALE' WHERE captured_at = ?", (LAST.isoformat(),))
    model = _model(store)
    assert model["source"] == "KITE_STALE", "old: KITE_LIVE, judged by the snapshot's age (30 s) alone"
    assert model["no_direction"]["word"] == NOT_LIVE and "not live" in model["note"]
    payload = api.confluence_payload(model, CFG, 2)
    assert payload["source"] == "KITE_STALE" and payload["freshness"]["reason"] == model["note"]
    assert payload["summary"]["overall_bias"] == NOT_LIVE and payload["summary"]["confluence_score"] is None
    assert payload["summary"]["partial_note"] == model["no_direction"]["reason"]
    assert payload["strikes"], "the rows stay, with their figures"
    assert all(r["confluence"]["final_bias"] == NOT_LIVE and r["confluence"]["score"] is None for r in payload["strikes"])
    assert _words(payload) == []
    decision = api.decision_payload(model, CFG)
    assert decision["direction"] is None and decision["operational_state"] == "STALE"
    assert decision["active_regime"] == "UNDETERMINED" and decision["regime_title"].startswith("No reading: Not live")
    assert api.smart_money_payload(model, CFG)["bias"] == NOT_LIVE
    board = atm_api.symbol_entry(model, CFG)
    assert board["strikes_matrix"] and all(r["signal"]["action"] == "NEUTRAL" for r in board["strikes_matrix"])
    assert board["best_buyer_trade"] is None and board["best_seller_trade"] is None


def test_the_served_chains_own_freshness_block_is_the_models(tmp_path):
    block = {"band_steps": 2, "band_rows": 5, "band_age_seconds": 1353.0, "max_age_seconds": 120,
             "judged_at": IN_SESSION.isoformat(), "reason": "oldest ATM +-2 quote is 1353 s old (limit 120 s)"}
    model = _model(build_store(tmp_path, N), chain_label={"source": "KITE_STALE", "freshness": block})
    assert model["source"] == "KITE_STALE", "old: KITE_LIVE beside a chain that said 'Not live'"
    payload = api.confluence_payload(model, CFG, 2)
    assert payload["freshness"] == block                                        # one block: the chain's own
    assert payload["note"] == "Not live: oldest ATM +-2 quote is 1353 s old (limit 120 s)"
    assert payload["summary"]["overall_bias"] == NOT_LIVE and _words(payload) == []
    live = _model(build_store(tmp_path, N, name="live.db"),
                  chain_label={"source": "KITE_LIVE", "freshness": {**block, "band_age_seconds": 3.0, "reason": None}})
    assert live["source"] == "KITE_LIVE" and live["freshness"]["band_age_seconds"] == 3.0


def test_a_chain_untraded_at_the_price_says_no_direction_and_only_the_idle_strike_loses_its_row_word(tmp_path):
    store = build_store(tmp_path, N)
    with store.connect() as conn:                 # nothing traded at the ATM strike today: no volume, no open calls
        conn.execute("UPDATE chain_rows SET volume = 0 WHERE strike = 22550.0")
        conn.execute("UPDATE chain_rows SET oi = 0 WHERE strike = 22550.0 AND side = 'CE'")
    model = _model(store)
    assert model["source"] == "KITE_LIVE"                                       # fresh quotes, but no trades
    assert model["near_price"]["state"] == NO_TRADES and model["near_price"]["idle_strikes"] == [22550.0]
    payload = api.confluence_payload(model, CFG, 2)
    assert payload["summary"]["overall_bias"] == NO_TRADES and payload["summary"]["confluence_score"] is None
    assert "22550" in payload["summary"]["partial_note"]
    rows = {r["strike"]: r["confluence"] for r in payload["strikes"]}
    assert all(c["score"] is not None for k, c in rows.items() if k != 22550.0) and len(rows) >= 2   # traded strikes keep theirs
    idle = rows.get(22550.0)                      # left out for its zero call OI, or kept with no word: never a direction
    assert idle is None or (idle["final_bias"] == NO_TRADES and idle["score"] is None)
    assert api.decision_payload(model, CFG)["direction"] is None
    assert api.decision_payload(model, CFG)["operational_state"] == "WATCH"


def test_a_strike_whose_put_did_not_trade_keeps_its_figures_and_says_no_word(tmp_path):
    store = build_store(tmp_path, N)
    with store.connect() as conn:
        conn.execute("UPDATE chain_rows SET volume = 0 WHERE strike = 22600.0 AND side = 'PE'")
    payload = api.confluence_payload(_model(store), CFG, 2)
    row = next(r for r in payload["strikes"] if r["strike"] == 22600.0)
    assert row["confluence"]["final_bias"] == NO_TRADES and row["confluence"]["score"] is None
    assert "22600" in row["confluence"]["signal"] and row["pe"]["bias"] == "NEUTRAL" and row["ce"]["bias"] == "NEUTRAL"
    assert row["pe"]["oi"] and row["ce"]["ltp"]                                 # the figures stay


# ── the positions read ───────────────────────────────────────────────────────────────────────────────────────────────
def _chain(kite):
    return asyncio.run(InsightData(kite, ttl=0).option_chain("NIFTY"))


def test_the_positions_read_carries_the_chains_freshness_block_and_keeps_a_live_chains_words(clock):  # noqa: F811
    chain = _chain(StrikeKite(lambda k: FRESH))
    read = oi_analytics_from_chain(chain)
    assert chain["source"] == "KITE_LIVE" and read["freshness"] == chain["freshness"], "old: no freshness block"
    assert read["near_price"]["state"] == TRADED and read["no_direction"] is None
    assert read["pressure"]["dominant_side"] is not None
    assert all(row["net_bias"] is not None for row in read["strike_comparison"])


def test_a_stale_chains_positions_read_says_no_directional_word_and_keeps_the_figures(clock):  # noqa: F811
    chain = _chain(StrikeKite(lambda k: OLD))
    read = oi_analytics_from_chain(chain)
    assert chain["source"] == "KITE_STALE" and read["source"] == "KITE_STALE"
    assert read["freshness"] == chain["freshness"] and read["freshness"]["band_age_seconds"] == 600.0
    assert read["no_direction"]["word"] == NOT_LIVE and "600 s old" in read["no_direction"]["reason"]
    assert read["pressure"]["dominant_side"] is None and read["pressure"]["put_writer_pressure_pct"] is not None
    assert all(row["net_bias"] is None for row in read["strike_comparison"]), "old: BULLISH / BEARISH per strike"
    assert read["straddle"]["status"] is None and read["straddle"]["combined_premium"] is not None
    assert read["walls"]["support_strike"] is not None and read["pcr"] is not None   # shown marked, not hidden


@pytest.mark.parametrize("field", ["oi", "volume"])
def test_a_chain_untraded_near_the_price_marks_the_positions_read(clock, field):  # noqa: F811
    class ThinKite(StrikeKite):
        async def quote(self, names):
            out = await super().quote(names)
            for name, body in out.items():
                if name.startswith("NFO:") and 22300 <= int(name[len("NFO:NIFTY26O06"):-2]) <= 22500:
                    body[field] = 0                                            # ATM 22400 +-2: no positions / no trades
            return out
    read = oi_analytics_from_chain(_chain(ThinKite(lambda k: FRESH)))
    assert read["source"] == "KITE_LIVE" and read["near_price"]["state"] == NO_TRADES
    assert read["near_price"]["idle_strikes"] == [22300.0, 22350.0, 22400.0, 22450.0, 22500.0]
    assert read["no_direction"]["word"] == NO_TRADES and read["pressure"]["dominant_side"] is None
    by_strike = {row["strike"]: row["net_bias"] for row in read["strike_comparison"]}
    assert all(by_strike[k] is None for k in read["near_price"]["idle_strikes"])
    assert by_strike[22700.0] is not None                                       # a traded strike keeps its tag
    assert read["straddle"]["status"] is None


def test_after_kites_day_counters_reset_a_closed_chain_is_judged_on_open_positions():
    """T-4019: before the open every day volume is 0; that is not "no trades" for a chain with open positions."""
    reset = [(k, 500, 0, 600, 0) for k in (90, 95, 100, 105, 110)]
    assert near_price_trades(reset, 100, 5, closed=True)["state"] == TRADED
    assert near_price_trades(reset, 100, 5)["state"] == NO_TRADES   # in session no volume is no trade
    empty = [(k, 0, 0, 600, 0) for k in (90, 95, 100, 105, 110)]
    assert near_price_trades(empty, 100, 5, closed=True)["state"] == NO_TRADES
