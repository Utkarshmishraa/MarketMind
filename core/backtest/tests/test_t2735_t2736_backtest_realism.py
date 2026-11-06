"""T-2735 / T-2736 (owner 2 Nov 2026: "fix all the backtest points and make it market standard as per the review";
local-data/reviews/2026-11-03-backtest-diagnosis.txt sections 3-6). Fixed data, fixed clock; each test fails on the
behaviour before the change:

1. slippage: the backtest labelled with costs.yaml's 0.5 % per side while the paper ledger charged 0.9 %;
2. IV: one constant IV per session (REALISED_PROXY x 1.15) for the whole holding;
3. fills: a staged buy-stop filled exactly at the trigger;
4. horizon: every option family labelled over 2 sessions while its cards are flat by the plan exit;
5. universe: the MODELLED layer used today's F&O list for every year;
6. targets: staged T1 at 0.28 ATR (~0.71 R) instead of the owner's 1.5 R.
"""
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

import pytest

import option_charges
import shared.session
from backtest.core import engine, load_config
from backtest.outcomes import MARKET, STOP, STOP_NEXT_OPEN, entry_fill, label_option_trade
from backtest.splits import load_validation
from ideas.ideas.options import Contract
from ideas.ideas.params import load_params, plan_exit_spec
from ideas.ideas.series import IST, Bar
from ideas.ideas.staged import levels_from_inputs, staged_level_inputs
from shared.contracts.option_facts import bs_price, implied_vol

DAY = date(2026, 10, 6)
COSTS = option_charges.load_costs()


def at(hh, mm, day=DAY):
    return datetime.combine(day, time(hh, mm), IST)


def bar(hh, mm, o, h, low, c, day=DAY):
    return Bar(at(hh, mm, day), o, h, low, c, 100)


# ── 1. one slippage value: the paper ledger's ────────────────────────────────────────────────────────────────────

def test_backtest_labels_with_the_paper_ledger_slippage(tmp_path):
    newest = option_charges.paper_cost_bases()[-1]
    got = option_charges.backtest_costs(COSTS)
    assert newest["fallback_pct_of_premium_per_side"] == 0.9
    assert got["slippage"]["fallback_pct_of_premium_per_side"] == 0.9          # was costs.yaml's 0.5
    assert COSTS["slippage"]["fallback_pct_of_premium_per_side"] == 0.5        # the live planning value is untouched
    assert "paper_costs/2" in got["slippage_source"]
    # a later base in the paper ledger moves the backtest with it (one value)
    other = tmp_path / "paper_ledger.yaml"
    other.write_text("cost_bases:\n  - {version: paper_costs/2, from_session: '2026-10-26', fallback_pct_of_premium_per_side: 0.9}\n"
                     "  - {version: paper_costs/3, from_session: '2026-12-01', fallback_pct_of_premium_per_side: 1.2}\n",
                     encoding="utf-8")
    assert option_charges.backtest_costs(COSTS, other)["slippage"]["fallback_pct_of_premium_per_side"] == 1.2
    # 100 -> 110, 65 units: slippage 0.9 % per side = (0.9 + 0.99) x 65
    cost = option_charges.costs_for(100.0, 110.0, 65, 1, got)
    assert cost["slippage"] == round((0.9 + 0.99) * 65, 2)


def test_paper_ledger_still_picks_the_base_of_the_session():
    from ideas.paper_ledger import cost_base
    assert cost_base("2026-10-23") is None
    assert cost_base("2026-10-26")["version"] == "paper_costs/2"


def test_the_engine_context_labels_with_the_paper_value_and_filters_with_the_live_one():
    ctx = engine.Context(load_config(), cache=None)
    assert ctx.costs["slippage"]["fallback_pct_of_premium_per_side"] == 0.9
    assert ctx.engine_costs["slippage"]["fallback_pct_of_premium_per_side"] == 0.5   # live loss filter (replay == live)


# ── 2. IV path ───────────────────────────────────────────────────────────────────────────────────────────────────

def _daily(closes, start=date(2026, 9, 1)):
    out, day = [], start
    for c in closes:
        out.append(Bar(datetime.combine(day, time(9, 15), IST), c, c, c, c, 1))
        day += timedelta(days=1)
    return out


MODEL = {"realised_vol_lookback_sessions": 20, "realised_vol_multiplier": 1.15, "iv_floor": 0.1, "iv_cap": 1.2,
         "sessions_per_year": 252, "iv_model": {"kind": "VIX_PATH", "spot_elasticity": 2.47, "ratio_floor": 0.8,
                                                "ratio_cap": 2.5}}


def _zigzag(base, amp, n=25):
    return [base * (1 + (amp if i % 2 else -amp)) for i in range(n)]


def test_iv_level_comes_from_the_vix_and_moves_with_the_underlying():
    own, market = _daily(_zigzag(1000, 0.01)), _daily(_zigzag(20000, 0.005))
    vix = _daily([18.0] * 25)
    vol, basis = engine.modelled_iv(own, market, vix, MODEL)
    assert basis == "VIX_PATH" and isinstance(vol, engine.IvPath)
    rv_own = engine._annual_vol([b.close for b in own[-21:]], 252)
    rv_mkt = engine._annual_vol([b.close for b in market[-21:]], 252)
    assert vol.sigma0 == pytest.approx(rv_own * min(max(0.18 / rv_mkt, 0.8), 2.5))
    ref = own[-1].close
    assert vol(ref) == pytest.approx(vol.sigma0)
    assert vol(ref * 1.02) < vol.sigma0 < vol(ref * 0.98)        # IV falls on a rise, rises in a sell-off
    # no VIX history: the old constant proxy, labelled
    flat, basis = engine.modelled_iv(own, market, [], MODEL)
    assert basis == "REALISED_PROXY" and flat == engine.realised_vol(own, MODEL)


def test_a_call_after_a_rally_is_priced_below_the_constant_iv_price():
    contract = Contract("X26OCT1000CE~MODEL", 1, "X", date(2026, 10, 27), 1000.0, "CE", 100)
    path = engine.IvPath(0.30, 1000.0, 2.47, 0.1, 1.2)
    up = [bar(10, 0, 1030, 1031, 1029, 1030)]
    moved = engine.premium_bars(up, contract, path, 0.06, 5)[0].close
    flat = engine.premium_bars(up, contract, 0.30, 0.06, 5)[0].close
    assert moved < flat                                             # the IV crush on the up-move is priced


# ── 3. fills ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_staged_stop_fills_at_the_next_bar_open_not_the_trigger():
    # buy-stop 100 activated in the 09:30 bar (close 09:35); the next bar opens 103
    bars = [bar(9, 30, 97, 103, 96, 102), bar(9, 35, 103, 106, 101, 105), bar(9, 40, 105, 107, 104, 106)]
    old = label_option_trade(100.0, 80.0, [140.0], 65, bars, at(9, 35), COSTS,
                             {"bar_interval_minutes": 5, "entry_order": STOP})
    new = label_option_trade(100.0, 80.0, [140.0], 65, bars, at(9, 35), COSTS,
                             {"bar_interval_minutes": 5, "entry_order": STOP_NEXT_OPEN})
    assert (old["entry"], old["fill_basis"]) == (100.0, "TRIGGER")
    assert (new["entry"], new["fill_basis"], new["planned_entry"]) == (103, "NEXT_BAR_OPEN", 100.0)
    # the next bar opened back below the trigger: never credited the lower price
    calm = [bar(9, 30, 97, 103, 96, 99), bar(9, 35, 98, 101, 97, 100)]
    assert entry_fill(100.0, calm, at(9, 35), timedelta(minutes=5), STOP_NEXT_OPEN)[::2] == (100.0, "TRIGGER_FLOOR")
    # no bar left that day: no fill
    assert entry_fill(100.0, calm[:1], at(9, 35), timedelta(minutes=5), STOP_NEXT_OPEN) is None


def test_the_fill_rule_comes_from_config():
    assert (load_config()["engine"]["fills"] or {})["stop_entry"] == "next_bar_open"
    ctx = engine.Context(load_config(), cache=None)
    assert engine.fill_order(STOP, ctx.labelling) == STOP_NEXT_OPEN
    assert engine.fill_order(MARKET, ctx.labelling) == MARKET
    assert engine.fill_order(STOP, {"stop_entry": "at_trigger"}) == STOP


def test_the_stop_wins_a_bar_touching_both_levels():
    bars = [bar(9, 30, 97, 103, 96, 102), bar(9, 35, 101, 141, 79, 100)]
    out = label_option_trade(100.0, 80.0, [140.0], 65, bars, at(9, 35), COSTS,
                             {"bar_interval_minutes": 5, "entry_order": STOP_NEXT_OPEN})
    assert out["outcome"] == "STOP_FIRST" and out["ambiguous"] is True


# ── 4. label horizon per family ──────────────────────────────────────────────────────────────────────────────────

def test_option_families_are_labelled_same_day_by_the_plan_exit():
    horizon = load_validation()["labelling"]["family_horizon"]
    assert horizon == {f: "same_day" for f in ("STAGED_BREAKOUT", "STAGED_BREAKDOWN", "INTRADAY_BREAKOUT",
                                                "INTRADAY_BREAKDOWN", "INTRADAY_44EMA_PULLBACK", "TRIAL_NIFTY_ORB60",
                                                "TRIAL_NIFTY_GAPDOWN_GO", "TRIAL_BANKNIFTY_ST30")}   # T-3021, T-3070
    ctx = engine.Context(load_config(), cache=None)
    sessions = [DAY, date(2026, 10, 7), date(2026, 10, 8)]
    win, count, cut = engine.family_window(ctx, "STAGED_BREAKDOWN", sessions, DAY)
    plan_exit = datetime.combine(DAY, shared.session.resolve_time(plan_exit_spec(), DAY), IST)
    assert (win, count, cut) == ([DAY], 1, plan_exit)              # was 2 sessions, no cut
    assert engine.label_horizon("STAGED_BREAKDOWN", ctx.labelling) == "SAME_DAY_PLAN_EXIT"
    # a family not listed keeps the 2-session horizon (positional)
    assert engine.family_window(ctx, "SOME_POSITIONAL", sessions, DAY) == (sessions[:2], 2, None)
    late = [bar(15, 5, 1, 1, 1, 1), bar(15, 10, 1, 1, 1, 1), bar(15, 15, 1, 1, 1, 1)]
    assert [b.ts for b in engine.cut_bars(late, plan_exit, 5)] == [b.ts for b in late if b.ts + timedelta(minutes=5) <= plan_exit]


def test_a_same_day_trade_row_names_its_horizon():
    contract = Contract("NIFTY26OCT25000CE~MODEL", 1, "NIFTY", date(2026, 10, 13), 25000, "CE", 65)
    row = engine._trade("MODELLED", "5minute", "NIFTY", "STAGED_BREAKOUT", "CE", DAY, at(9, 35), 100.0, 80.0,
                        [140.0], contract, [bar(9, 35, 101, 104, 100, 103)], 5, COSTS,
                        {"family_horizon": {"STAGED_BREAKOUT": "same_day"}}, 1, {})
    assert row["label_horizon"] == "SAME_DAY_PLAN_EXIT"


# ── 5. point-in-time F&O list ────────────────────────────────────────────────────────────────────────────────────

class _Cache:
    def __init__(self, snapshots):
        self.snapshots = snapshots   # list of (from datetime, {underlying: [...]})

    def contracts(self, as_of=None):
        found = {}
        for start, snap in self.snapshots:
            if as_of is None or start <= as_of:
                found = snap
        return found


def _ctx(missing="exclude", snapshots=()):
    spec = {"missing_history": missing, "index_since": {"NIFTY": {"from": "2001-06-04"},
                                                        "FINNIFTY": {"from": "2021-01-11"}}}
    return SimpleNamespace(model={"fo_membership": spec}, cache=_Cache(list(snapshots)))


def test_stock_sessions_without_a_point_in_time_list_are_excluded_not_given_todays_list():
    ctx = _ctx(snapshots=[(datetime(2026, 10, 14, 9, 0, tzinfo=IST), {"360ONE": [1], "INFY": [1]})])
    assert engine.fo_member(ctx, "360ONE", date(2018, 6, 4)) == (None, None)          # was: today's list, a member
    assert engine.fo_member(ctx, "360ONE", date(2026, 10, 20)) == (True, engine.FO_SNAPSHOT)
    assert engine.fo_member(ctx, "OLDNAME", date(2026, 10, 20)) == (False, engine.FO_SNAPSHOT)
    assert engine.fo_member(ctx, "FINNIFTY", date(2020, 6, 1)) == (False, engine.FO_INDEX)
    assert engine.fo_member(ctx, "NIFTY", date(2016, 6, 1)) == (True, engine.FO_INDEX)
    # the labelled sensitivity run
    assert engine.fo_member(_ctx("current_list"), "360ONE", date(2018, 6, 4)) == (True, engine.FO_CURRENT)
    assert engine.NO_POINT_IN_TIME_FO_LIST in engine.NOT_EVALUATED_REASONS


def test_the_configured_membership_excludes_missing_history():
    spec = engine.modelled_settings(load_config())["fo_membership"]
    assert spec["missing_history"] == "exclude" and spec["index_since"]["NIFTY"]["from"] == "2001-06-04"


def test_stats_header_and_card_lookup_name_the_family_horizon():
    from backtest.core.cli import horizon_text
    text = horizon_text({"horizon_sessions": 2, "label_horizons": {"STAGED_BREAKOUT": "SAME_DAY_PLAN_EXIT",
                                                                   "BREAKOUT": "2_SESSIONS"}})
    assert text.startswith("same day by the plan exit for STAGED_BREAKOUT")
    import inspect
    from backtest.core import lookup
    assert '"label_horizon"' in inspect.getsource(lookup)


# ── 7. the pre-registered study scores the holdout once ──────────────────────────────────────────────────────────

def test_the_holdout_is_scored_once_and_dropped_otherwise(tmp_path):
    import json
    from backtest.tools.preregistered_study import REFUSED_SPENT_HOLDOUT, score
    prereg = {"families": [["STAGED_BREAKDOWN", "PE"]], "layer": "MODELLED|5minute",
              "development": ["2020-01-01", "2023-12-31"], "holdout_from": "2024-01-02",
              "folds": {"fold_sessions": 2, "embargo_sessions": 0}, "objective": {"exit_policy": "managed_exit"},
              "prior_trials": 10, "prior_sharpe_variance": {"STAGED_BREAKDOWN|PE": 0.01},
              "rule_sets": {"A": {"label": "primary"}}}
    path = tmp_path / "prereg.json"
    path.write_text(json.dumps(prereg), encoding="utf-8")
    days = ["2020-01-0%d" % d for d in range(1, 10)] + ["2024-01-03"]
    rows = [{"layer": "MODELLED", "interval": "5minute", "family": "STAGED_BREAKDOWN", "side": "PE", "session": d,
             "outcome": "T1_BEFORE_STOP" if i % 2 else "STOP_FIRST", "net_rupees": 10.0 * (1 if i % 2 else -1),
             "risk_rupees": 100.0, "managed_exit": {"net_r_multiple": 0.1 if i % 2 else -0.1}}
            for i, d in enumerate(days)]
    trades = tmp_path / "a.jsonl"
    trades.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    out = tmp_path / "out"
    dev = score(path, {"A": trades}, out)
    fam = dev["families"]["STAGED_BREAKDOWN|PE"]["A"]
    assert "holdout" not in fam and dev["holdout_rows_dropped"]["A"] == 1 and fam["development"]["n"] == 9
    first = score(path, {"A": trades}, out, holdout=True)
    assert first["families"]["STAGED_BREAKDOWN|PE"]["A"]["holdout"]["n"] == 1
    assert score(path, {"A": trades}, out, holdout=True)["status"] == REFUSED_SPENT_HOLDOUT


# ── 6. staged targets at R multiples of the risk ─────────────────────────────────────────────────────────────────

def test_staged_targets_are_owner_r_multiples_of_the_premium_risk():
    staged = load_params()["staged"]
    assert staged["targets_r"] == [1.5, 2.0, 2.5]
    contract = Contract("X26OCT1000CE", 1, "X", date(2026, 10, 27), 1000.0, "CE", 100)
    when = at(10, 0)
    entry = round(bs_price(1000.0, 1000.0, 21 / 365, 0.3, 0.06, "CE"), 2)
    inputs = staged_level_inputs(entry, 1000.0, contract, when, 20.0, staged)
    stop, targets, _, _ = levels_from_inputs(inputs)
    risk = entry - stop
    assert targets[0] == pytest.approx(entry + 1.5 * risk, abs=0.05)
    assert targets[1] == pytest.approx(entry + 2.0 * risk, abs=0.05)
    assert targets[2] == pytest.approx(entry + 2.5 * risk, abs=0.05)
    # the old ATR targets put T1 well under 1 R; inputs stored before T-2736 (no targets_r) still reprice that way
    old_inputs = {k: v for k, v in inputs.items() if k != "targets_r"}
    old_stop, old_targets, _, _ = levels_from_inputs(old_inputs)
    assert old_stop == stop and (old_targets[0] - entry) / risk < 1.0
