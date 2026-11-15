"""Owner 13 Nov 2026 (~10:35 IST): "lets include sensex, finnifty and others indices to the list so their alerts also
reaches here" (the Desk). Every index with listed options (NSE: NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY, NIFTYNXT50 on
NFO; BSE: SENSEX, BANKEX on BFO) can now give an index-option alert that reaches the Desk's index_option group and its
index levels on the Watch band.

Old behaviour: the options lane and the followed index list held NIFTY and BANKNIFTY only; ``index_targets`` resolved
only NSE rows with an ``option_root``, so SENSEX (BSE spot, BFO options) was dropped even when listed and BANKEX /
NIFTYNXT50 had no row at all; the Desk's Watch band and the idea case's plan were fixed to NIFTY and BANKNIFTY. Every
price below is SIMULATED (fixed instants, mocked bars and chains); no Kite call."""
from __future__ import annotations

from datetime import date, timedelta

import shared.session
from ideas import desk_view, desk_view_router, idea_detail
from ideas.ideas import my_strategies
from ideas.ideas.index_targets import index_targets
from ideas.ideas.option_lane import check, contract, fire, watch
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from shared.contracts.bar import Bar
from ideas.tests.test_t3266_desk_view import idea, monitor_result

ALL = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SENSEX", "BANKEX")
FRIDAY = date(2026, 11, 6)
# spot tokens of Kite's instrument masters cached 12 Nov 2026 (instruments-NSE / -BSE, segment INDICES)
SPOT = {"NIFTY": 256265, "BANKNIFTY": 260105, "FINNIFTY": 257801, "MIDCPNIFTY": 288009, "NIFTYNXT50": 270857,
        "SENSEX": 265, "BANKEX": 274441}


def test_every_index_with_options_is_on_the_lane_the_followed_list_and_my_strategies():
    params = load_params()
    assert check.settings(params)["index_roots"] == ALL
    assert tuple(params["option_levels"]["index_targets"]) == ALL
    mine = my_strategies.load()
    assert set(ALL) <= set(mine.index_roots)
    by = {s.id: s for s in mine.strategies}
    # the other indexes' setup was switched off by an empty list; it now watches them, its alert note says where it is
    # unmeasured (T-3588: the live note; the setups file carries no grade line)
    unmeasured = "not measured on niftynxt50, sensex or bankex"
    assert {"FINNIFTY", "SENSEX", "BANKEX", "NIFTYNXT50"} <= by["other-index-breakdown-dema-45"].watchlist
    assert unmeasured in by["other-index-breakdown-dema-45"].live_note.lower()
    for key in ("index-ema-9-20-45-breakout", "index-ema-9-20-45-breakdown"):   # whole index group: the new roots too
        assert by[key].watchlist is None and unmeasured in by[key].live_note.lower()


def test_index_targets_resolve_the_bse_spots_and_the_new_rows():
    targets, skipped = index_targets({"index_targets": list(ALL)})
    assert skipped == []
    got = {t.root: (t.token, t.quote, t.daily_key) for t in targets}
    assert {root: tok for root, (tok, _, _) in got.items()} == SPOT
    assert got["SENSEX"][1:] == ("BSE:SENSEX", "SENSEX") and got["BANKEX"][1] == "BSE:BANKEX"
    assert got["NIFTYNXT50"][1] == "NSE:NIFTY NEXT 50"


def _lane_rows():
    targets, _ = index_targets({"index_targets": list(ALL)})
    prev = {"SENSEX": (82000.0, 81500.0), "FINNIFTY": (27100.0, 26900.0), "NIFTY": (25200.0, 25000.0)}
    roots = check.settings(load_params())["index_roots"]
    return watch.build(None, FRIDAY.isoformat(), {}, {t.root: t.token for t in targets}, prev, roots)


def test_the_lane_watches_sensex_and_finnifty_on_both_sides():
    got = {(r.root, r.side, r.level, r.token) for r in _lane_rows()}
    assert ("SENSEX", "CE", 82000.0, 265) in got and ("SENSEX", "PE", 81500.0, 265) in got
    assert ("FINNIFTY", "CE", 27100.0, 257801) in got and ("FINNIFTY", "PE", 26900.0, 257801) in got


def _bfo_chain() -> list[Contract]:
    out = []
    for expiry in (date(2026, 11, 12), date(2026, 11, 19)):
        for strike in range(81800, 82400, 100):
            for side in ("CE", "PE"):
                out.append(Contract(f"SENSEX26N{expiry.day:02d}{strike}{side}", strike * 10 + expiry.day, "SENSEX",
                                    expiry, float(strike), side, 20, 0.05, "BFO"))
    return out


def test_a_sensex_close_above_its_high_fires_and_picks_a_bfo_contract_with_a_listed_expiry():
    row = next(r for r in _lane_rows() if (r.root, r.side) == ("SENSEX", "CE"))
    win = fire.window(FRIDAY, {"pick_candle_minutes": 5, "min_minutes_left": 15})
    opened = shared.session.session_open_at(FRIDAY)
    bars = [Bar(opened + timedelta(minutes=i), c, c + 5, c - 5, c, 0) for i, c in enumerate([81950.0] * 5 + [82050.0] * 5)]
    trigger = fire.row_trigger(row, bars, opened + timedelta(minutes=10, seconds=2), win, 5, FRIDAY)
    assert trigger is not None and trigger.root == "SENSEX" and trigger.side == "CE"
    chosen, record = contract.choose_detailed(trigger, _bfo_chain(), FRIDAY, load_params())
    assert chosen is not None, record
    assert chosen.underlying == "SENSEX" and chosen.kite_exchange == "BFO" and chosen.option_type == "CE"
    assert chosen.expiry in (date(2026, 11, 12), date(2026, 11, 19)) and chosen.strike == 82100.0   # first OTM


def test_sensex_and_finnifty_alerts_reach_the_desk_index_option_group_and_their_levels_the_watch_band():
    result = monitor_result()
    result["queue"]["items"] = [idea("X1", "SENSEX", "10:05"), idea("X2", "FINNIFTY", "10:06"),
                                idea("S1", "RELIANCE", "10:20", kind="EQUITY")]
    levels = {root: pair for root, pair in (("SENSEX", (82000.0, 81500.0)), ("FINNIFTY", (27100.0, 26900.0)))}
    body = desk_view.build(result, {"version": "m1"}, None, {"levels": levels, "live": {}})
    group = {r["key"]: r["group"] for r in body["rows"]}
    assert group["idea:X1"] == "index_option" and group["idea:X2"] == "index_option"
    assert group["level:SENSEX"] == "index_level" and group["level:FINNIFTY"] == "index_level"


def test_the_watch_band_and_the_plan_follow_the_lane_list():
    assert desk_view_router.watch_roots() == ALL
    put = idea("P", "SENSEX", "10:00")
    put["payload"]["contract"]["option_type"] = "PE"
    card = idea_detail.plan_card(put, {"SENSEX": (82000.0, 81500.0)}, {"SENSEX": 81400.0})
    assert card["state"] == "agrees" and card["text"].startswith("Plan: puts below 81,500.00")
    stock = idea("S", "RELIANCE", "10:00", kind="EQUITY")
    assert idea_detail.plan_card(stock, {}, {})["state"] == "other"
