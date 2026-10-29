"""T-2050 (live 29 Oct 03:20, 776ac4f2): RELIANCE NOV 1200 CE (anonymised: bought 1,000 at 32.15, MIA's rule stop trailed
to 38.15, no GTT, no own plan). Trades said "If the price falls to MIA rule stop 38.15, the loss is not known" while its
own ladder showed +6,000 at that stop: the entry charges were unknown (no fills after a night read), so leg_at_stop gave
no figure at all, and a non-option leg never had one ("exit charges modelled for options only").

``gross_at_stop`` = side x (stop - average entry) x open quantity, before charges: directional (a trailed stop past the
entry is a gain), for any segment and either side, known whenever the stop, entry, quantity and side are. The net figure
(charges and slippage included) stays unknown while a charge is unknown. Fails on the old leg_at_stop (no such key)."""
from market_contracts import daily_budget

LIVE = {"name": "STKB NOV 1200 CE", "kind": "OPTION", "side": "BUY", "exchange": "NFO", "tradingsymbol": "STKB26NOV1200CE",
        "avg_entry": 32.15, "open_quantity": 1000, "current_stop": 38.15, "entry_charges": None}


def test_live_shape_a_trailed_stop_above_the_entry_keeps_6000_before_charges_while_the_net_is_unknown():
    at = daily_budget.leg_at_stop(LIVE, None)
    assert at["gross_at_stop"] == 6000.0
    assert at["pnl_at_stop"] is None and "entry charges unknown" in at["reason"]


def test_gross_at_stop_is_directional_and_segment_generic():
    short = daily_budget.leg_at_stop({**LIVE, "side": "SELL", "current_stop": 40.0}, None)
    assert short["gross_at_stop"] == -7850.0                    # a short loses when the price rises to its stop
    future = daily_budget.leg_at_stop({**LIVE, "kind": "FUTURE", "tradingsymbol": "STKB26NOVFUT", "avg_entry": 1200.0,
                                       "open_quantity": 500, "current_stop": 1180.0, "entry_charges": 40.0}, None)
    assert future["gross_at_stop"] == -10000.0 and future["pnl_at_stop"] is None   # net modelled for options only
    equity = daily_budget.leg_at_stop({**LIVE, "kind": "EQUITY", "exchange": "NSE", "tradingsymbol": "STKB",
                                       "avg_entry": 1200.0, "open_quantity": 10, "current_stop": 1250.0}, None)
    assert equity["gross_at_stop"] == 500.0


def test_no_stop_or_unknown_entry_has_no_gross_figure():
    assert daily_budget.leg_at_stop({**LIVE, "current_stop": None}, None)["gross_at_stop"] is None
    assert daily_budget.leg_at_stop({**LIVE, "avg_entry": None}, None)["gross_at_stop"] is None
