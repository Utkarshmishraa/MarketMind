"""Owner 16 Nov 2026 ("make it work now"): the Ideas sections that said "MarketMind does not produce these yet" fill
with real, honestly labelled ideas: hedges for the owner's holdings (ideas/hedge_ideas.py) and single-leg option SELL
ideas (ideas/option_sells.py), both NEW families: EXPERIMENTAL, Not certified, paper-tracked, never takeable.

Fails on the old code: none of these modules existed and the kinds had no producer. Fixed clock, mocked holdings, quotes
and day bars (SIMULATED); no Kite, no network, no orders."""
from __future__ import annotations

import ast
import asyncio
import math
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from ideas import desk_view, desk_view_kinds, experimental_ideas as ex, hedge_ideas, option_sells
from ideas import desk_view_words
from shared.contracts import fo_settlement as fo
from shared.contracts import strategy_math as sm
from shared.contracts.bar import Bar
from shared.contracts.option_contract import Contract
from shared.session import IST

NOW = datetime(2026, 11, 12, 11, 0, tzinfo=IST)     # a Thursday in session
CFG = ex.load_config()
STOCK_MONTHLY = fo.scheduled_monthly_expiry("NSE", "stock_monthly", 2026, 11)


def chain(root, expiry, spot, step, lot, width):
    out = []
    k = spot - width
    while k <= spot + width:
        for ot in ("CE", "PE"):
            out.append(Contract(f"{root}{expiry:%y%b}{int(k)}{ot}".upper(), int(k) * 10 + (ot == "PE"), root, expiry,
                                float(k), ot, lot, 0.05, "NFO"))
        k += step
    return out


def bars(n, drift, swing, start=1000.0):
    out, c = [], start
    day = date(2025, 1, 1)
    for i in range(n):
        c *= 1 + drift + (swing if i % 2 else -swing)
        out.append(Bar(datetime.combine(day + timedelta(days=i), datetime.min.time(), IST), c, c, c, c, 1.0))
    return out


class FakeReads:
    def __init__(self, *, holdings=None, contracts=None, spots=None, daily=None, pricer=None, ban=None, roots=("NIFTY",)):
        self._holdings = holdings or {"state": "OK", "holdings": []}
        self._contracts = contracts or {}
        self._spots = spots or {}
        self._daily = daily or {}
        self.pricer = pricer
        self._ban = ban if ban is not None else {"loaded": True, "symbols": frozenset()}
        self.roots = list(roots)
        self.margins = []

    async def holdings(self):
        return self._holdings

    async def contracts(self):
        return self._contracts

    async def books(self, payloads):
        out = {}
        for p in payloads:
            got = self.pricer(p)
            if got:
                out[p["tradingsymbol"].upper()] = ex.Book(got[0], got[1], NOW)
        return out

    def liquidity(self, payload, limits):
        return {"verdict": "OK", "reasons": []}

    def daily(self, underlying):
        return self._daily.get(underlying, [])

    async def spot(self, underlying):
        return self._spots.get(underlying), "fixture price"

    async def margin(self, legs):
        self.margins.append(legs)
        return {"state": "ok", "final": 100000.0}

    async def events(self, underlying, expiry):
        return {"state": "OK", "events": []}

    def ban(self, day):
        return self._ban

    def params(self):
        return {"option_lane": {"index_roots": self.roots}}

    def model(self):
        return {"risk_free_rate": 0.065, "quote_stale_seconds": 60.0}

    def limits(self):
        return {}

    def watchlist(self, day):
        return []


def flat_price(p):
    return (11.5, 12.0) if p["option_type"] == "PE" else (10.0, 10.5)


def run(coro):
    return asyncio.run(coro)


# ── hedges ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def hedge_reads(holdings, contracts):
    return FakeReads(holdings={"state": "OK", "holdings": holdings}, contracts=contracts, pricer=flat_price,
                     spots={"NIFTY": 25000.0}, daily={})


def no_index(cfg):
    out = {**cfg, "hedges": {**cfg["hedges"], "index": {**cfg["hedges"]["index"], "enabled": False}}}
    return out


def test_a_holding_with_options_gets_its_three_hedges_with_the_lot_arithmetic():
    abc = chain("ABC", STOCK_MONTHLY, 1000, 10, 125, 200)
    ideas, skipped = run(hedge_ideas.run(hedge_reads([{"symbol": "ABC", "quantity": 300, "ltp": 1000.0}], {"ABC": abc}),
                                         no_index(CFG), NOW))
    by = {i["key"]: i for i in ideas}
    assert set(by) == {"ABC:protective_put", "ABC:covered_call", "ABC:collar"} and not skipped
    put = by["ABC:protective_put"]
    assert put["lines"][0] == "You hold 300; 2 lots cover 250, 50 shares stay unhedged"
    facts = {f["name"]: f["value"] for f in put["facts"]}
    assert facts["Lots"] == "2 x 125 = 250"
    assert facts["You pay"] == "₹3,000"                        # the put's ask 12.0 x 250
    assert "950.00" in facts["Protection"] and facts["Expiry"].startswith(f"{STOCK_MONTHLY:%d %b %Y}")
    call = {f["name"]: f["value"] for f in by["ABC:covered_call"]["facts"]}
    assert call["You receive"] == "₹2,500" and call["Upside cap"].startswith("1,060.00")   # the call's bid 10.0 x 250
    assert by["ABC:collar"]["paper"]["legs"][0]["quantity"] == 250


def test_a_holding_smaller_than_one_lot_over_hedges_and_sells_no_call():
    abc = chain("ABC", STOCK_MONTHLY, 1000, 10, 125, 200)
    ideas, _ = run(hedge_ideas.run(hedge_reads([{"symbol": "ABC", "quantity": 40, "ltp": 1000.0}], {"ABC": abc}),
                                   no_index(CFG), NOW))
    by = {i["key"]: i for i in ideas}
    assert by["ABC:protective_put"]["lines"][0] == "You hold 40, one lot covers 125: this over-hedges"
    assert by["ABC:covered_call"]["status"] == "Not possible" and "naked short" in by["ABC:covered_call"]["lines"][0]
    assert by["ABC:collar"]["status"] == "Not possible"


def test_an_already_hedged_holding_gets_none_and_one_without_options_says_so():
    abc = chain("ABC", STOCK_MONTHLY, 1000, 10, 125, 200)
    holdings = [{"symbol": "ABC", "quantity": 250, "ltp": 1000.0, "hedged": True, "hedge": "ABC26NOV950PE"},
                {"symbol": "NOOPT", "quantity": 10, "ltp": 50.0}]
    ideas, skipped = run(hedge_ideas.run(hedge_reads(holdings, {"ABC": abc}), no_index(CFG), NOW))
    assert not [i for i in ideas if i["underlying"] == "ABC"]
    assert skipped == [{"symbol": "ABC", "reason": "already protected by ABC26NOV950PE: nothing suggested again"}]
    note = next(i for i in ideas if i["underlying"] == "NOOPT")
    assert note["status"] == "No options" and "no listed options" in note["lines"][0]


def test_a_stock_in_the_ban_period_or_an_unloaded_ban_list_gets_no_hedge():
    abc = chain("ABC", STOCK_MONTHLY, 1000, 10, 125, 200)
    reads = hedge_reads([{"symbol": "ABC", "quantity": 250, "ltp": 1000.0}], {"ABC": abc})
    reads._ban = {"loaded": False, "symbols": frozenset()}
    ideas, _ = run(hedge_ideas.run(reads, no_index(CFG), NOW))
    assert [i["status"] for i in ideas] == ["Not possible"] and "fails closed" in ideas[0]["lines"][0]


def test_the_index_hedge_is_sized_by_the_beta_weighted_value_or_says_why_not():
    nifty_expiry = fo.scheduled_monthly_expiry("NSE", "index_monthly", 2026, 11)
    nifty = chain("NIFTY", nifty_expiry, 25000, 50, 75, 3000)
    ref = bars(300, 0.0005, 0.01, 25000.0)
    stock = [Bar(b.ts, 2 * b.close / 25, 0, 0, 2 * b.close / 25, 1) for b in ref]   # moves 1:1 with the index
    reads = FakeReads(holdings={"state": "OK", "holdings": [{"symbol": "ABC", "quantity": 1000, "ltp": 2000.0}]},
                      contracts={"NIFTY": nifty}, pricer=flat_price, spots={"NIFTY": 25000.0},
                      daily={"NIFTY": ref, "ABC": stock})
    ideas, _ = run(hedge_ideas.run(reads, CFG, NOW))
    idx = {i["key"]: i for i in ideas if i["key"].startswith("PORTFOLIO")}
    put = idx["PORTFOLIO:index_put"]
    assert put["status"] == ex.STATUS and "1.07 lots of 75" in put["lines"][0]   # 20,00,000 x beta 1 / (25,000 x 75)
    assert "beta = slope of each holding's daily log returns" in put["lines"][1]
    reads._daily = {"NIFTY": ref, "ABC": stock[-30:]}                          # too little history
    ideas, _ = run(hedge_ideas.run(reads, CFG, NOW))
    row = next(i for i in ideas if i["key"].startswith("PORTFOLIO"))
    assert row["status"] == "Not possible" and "not enough stored history" in row["lines"][0]


# ── option sells ─────────────────────────────────────────────────────────────────────────────────────────────────────
WEEKLY = date(2026, 11, 17)


def iv_pricer(iv, spot=25000.0):
    def price(p):
        years = (datetime.combine(date.fromisoformat(p["expiry"]), datetime.min.time(), IST).replace(hour=15, minute=30)
                 - NOW).total_seconds() / (365 * 86400)
        mid = sm.bsm_price(spot, float(p["strike"]), years, iv, 0.065, 0.0, p["option_type"])
        if mid < 0.5:
            return None
        return (round(mid * 0.99, 2), round(mid * 1.01, 2))
    return price


def sell_reads(daily, iv):
    nifty = chain("NIFTY", WEEKLY, 25000, 50, 75, 2500)
    last = daily[-1].close
    scaled = [Bar(b.ts, b.open, b.high, b.low, b.close * 25000.0 / last, 1) for b in daily]
    return FakeReads(contracts={"NIFTY": nifty}, spots={"NIFTY": 25000.0}, daily={"NIFTY": scaled},
                     pricer=iv_pricer(iv))


def sells_cfg():
    return {**CFG, "sells": {**CFG["sells"], "stocks": False}}


def test_an_index_sell_appears_when_implied_is_rich_and_only_away_from_the_trend():
    calm_uptrend = bars(400, 0.002, 0.003)
    ideas, skipped = run(option_sells.run(sell_reads(calm_uptrend, 0.20), sells_cfg(), NOW))
    assert ideas, skipped
    assert {i["key"].split(":")[1][-2:] for i in ideas} == {"PE"}            # an uptrend never sells the call
    idea = ideas[0]
    assert idea["idea_kind"] == "index_options" and idea["side"] == "sell" and idea["underlying"] == "NIFTY"
    facts = {f["name"]: f["value"] for f in idea["facts"]}
    assert facts["Risk"] == "Loss is not limited: a naked short option"
    assert facts["Defined risk"].startswith("Defined risk instead: also buy NIFTY")
    assert "implied" in facts["Premium"] and "forecast" in facts["Premium"]
    delta = float(facts["Delta"].split()[0])
    assert CFG["sells"]["delta_band"][0] <= delta <= CFG["sells"]["delta_band"][1]
    exits = idea["paper"]["exits"]
    bid = idea["paper"]["legs"][0]["entry_price"]
    assert exits["target_price"] == round(bid * (1 - CFG["sells"]["exits"]["profit_target_share"]), 2)
    assert exits["stop_price"] == round(bid * CFG["sells"]["exits"]["stop_multiple"], 2)
    assert datetime.fromisoformat(exits["time_exit_at"]).date() == date(2026, 11, 16)   # a session before expiry


def test_no_sell_when_implied_is_not_rich_by_the_config_margin():
    wild_uptrend = bars(400, 0.002, 0.03)
    ideas, skipped = run(option_sells.run(sell_reads(wild_uptrend, 0.20), sells_cfg(), NOW))
    assert ideas == [] and "premium not rich" in skipped[0]["reason"]


def test_rich_needs_the_configured_premium():
    ivf = {"state": "OK", "implied_vol_hold": 0.0115, "forecast_vol_hold": 0.01}
    assert option_sells.rich(ivf, 0.20)[0] is False and option_sells.rich(ivf, 0.10)[0] is True
    assert option_sells.sides_allowed("UP") == ("PE",) and option_sells.sides_allowed("DOWN") == ("CE",)
    assert option_sells.sides_allowed("UNKNOWN") == ()


# ── labels, takeable, rows, cadence, paper ───────────────────────────────────────────────────────────────────────────
def all_ideas():
    abc = chain("ABC", STOCK_MONTHLY, 1000, 10, 125, 200)
    hedges, _ = run(hedge_ideas.run(hedge_reads([{"symbol": "ABC", "quantity": 300, "ltp": 1000.0},
                                                 {"symbol": "NOOPT", "quantity": 5, "ltp": 9.0}], {"ABC": abc}),
                                    no_index(CFG), NOW))
    sells, _ = run(option_sells.run(sell_reads(bars(400, 0.002, 0.003), 0.20), sells_cfg(), NOW))
    return hedges + sells


def test_every_idea_and_row_is_experimental_not_certified_and_not_takeable():
    ideas = all_ideas()
    assert len(ideas) >= 5
    for idea in ideas:
        assert idea["maturity"] == "EXPERIMENTAL" and idea["certified"] is False and idea["takeable"] is False
        assert {"Experimental", "Not certified", "Not takeable"} <= set(idea["labels"])
        row = desk_view.experimental_row(idea)
        chips = {c["text"] for c in row["chips"]}
        assert {"Experimental", "Not certified", "Not takeable"} <= chips
        assert row["band"] == desk_view_words.WATCH and row["takeable"] is False
        assert row["idea_kind"] in ("strategies", "index_options", "stock_options") and row["side"] in ("hedge", "sell")
    body = desk_view.build(None, error="x", watch={"levels": {}, "live": {}, "experimental": {"ideas": ideas,
                                                                                            "reviews": []}})
    assert sum(1 for r in body["rows"] if r.get("experimental")) == len(ideas)
    assert body["parts"]["experimental"] == {"state": "ok"}


def test_a_long_experimental_line_wraps_at_a_word_and_is_never_cut_with_an_ellipsis():
    long = "not enough stored history: " + " ".join(f"word{i}" for i in range(40))
    row = desk_view.experimental_row({**all_ideas()[0], "lines": [long], "risks": [long]})
    assert " ".join(row["lines"][:-1] if row["lines"][-1].startswith("Paper") else row["lines"]) == long
    assert " ".join(row["case"]["why"]) == long
    assert not any("…" in x for x in [*row["lines"], *row["case"]["why"]])


def test_only_certified_and_owner_approved_is_ever_takeable():
    assert ex.takeable(CFG) is False
    assert ex.takeable({"common": {"certified": True, "maturity": "EXPERIMENTAL"}}) is False
    assert ex.takeable({"common": {"certified": False, "maturity": "APPROVED"}}) is False
    assert ex.takeable({"common": {"certified": True, "maturity": "APPROVED"}}) is True


def test_the_holding_review_is_a_stocks_row_in_plain_words():
    row = desk_view.review_row({"symbol": "ABC", "state": "OK", "action_text": "Hold to target", "account": "a",
                                "short": {"stop": "950.00 (5.0% under)", "target": "1,100.00 (break-even, +10.0%)",
                                          "odds": "40% within 250 sessions", "horizon": "median 30 sessions"},
                                "reasons": ["price above its 200-day average"], "session": "2026-11-09"})
    assert row["idea_kind"] == "stocks" and row["status"] == "Hold to target" and row["underlying"] == "ABC"
    assert row["why"].startswith("Research, not advice")


def test_hedges_run_at_their_anchors_and_sells_only_in_session():
    cfg = CFG
    before_open = datetime(2026, 11, 12, 9, 0, tzinfo=IST)
    assert ex.due(ex.HEDGES, cfg, before_open) is None
    assert ex.due(ex.HEDGES, cfg, datetime(2026, 11, 12, 9, 31, tzinfo=IST)) == "2026-11-12|FO.open+15m"
    assert ex.due(ex.HEDGES, cfg, datetime(2026, 11, 12, 16, 0, tzinfo=IST)) == "2026-11-12|FO.close+20m"
    assert ex.due(ex.SELLS, cfg, datetime(2026, 11, 12, 9, 30, tzinfo=IST)) is None
    assert ex.due(ex.SELLS, cfg, datetime(2026, 11, 12, 10, 50, tzinfo=IST)) == "2026-11-12|10:45"
    assert ex.due(ex.SELLS, cfg, datetime(2026, 11, 12, 16, 0, tzinfo=IST)) is None
    assert ex.due(ex.SELLS, cfg, datetime(2026, 11, 14, 11, 0, tzinfo=IST)) is None   # a Saturday


def test_paper_opens_from_the_quote_and_closes_at_the_target(tmp_path):
    import sqlite3
    conn = sqlite3.connect(tmp_path / "x.sqlite3")
    idea = {"producer": "sells", "key": "NIFTY:X", "family": "INDEX_OPTION_SELL", "label": "Sell X", "at": NOW.isoformat(),
            "paper": {"legs": [{"tradingsymbol": "X", "side": "SELL", "quantity": 75, "entry_price": 40.0,
                                "role": "SOLD"}],
                      "exits": {"target_price": 20.0, "stop_price": 80.0,
                                "time_exit_at": (NOW + timedelta(days=5)).isoformat()}}}
    assert ex.open_paper(conn, idea, NOW) is True and ex.open_paper(conn, idea, NOW) is False
    [(pid, body)] = ex.open_positions(conn)
    assert body["entry_value"] == -3000.0
    assert ex.mark_paper(conn, pid, body, {"X": ex.Book(29.0, 30.0, NOW)}, NOW) == "OPEN"
    [(pid, body)] = ex.open_positions(conn)
    assert ex.mark_paper(conn, pid, body, {"X": ex.Book(19.0, 19.5, NOW)}, NOW) == "TARGET"
    assert ex.open_positions(conn) == []


# ── no number a config should hold ──────────────────────────────────────────────────────────────────────────────────
ALLOWED_LITERALS = {0, 1, 2, 100, 200, 0.5}   # zero, one, halves, percent conversions and a percent band's middle


@pytest.mark.parametrize("module", [hedge_ideas, option_sells])
def test_no_trading_number_is_a_code_literal_in_the_producers(module):
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    found = sorted({(n.lineno, n.value) for n in ast.walk(tree) if isinstance(n, ast.Constant)
                    and isinstance(n.value, (int, float)) and not isinstance(n.value, bool)
                    and n.value not in ALLOWED_LITERALS})
    assert not found, f"numbers that belong in config/experimental_ideas.yaml: {found}"


def test_the_config_holds_every_number_the_producers_read():
    for key in ("put_below_pct", "call_above_pct", "min_days_to_expiry", "runs_at"):
        assert key in CFG["hedges"]
    for key in ("delta_band", "min_iv_premium", "min_days_to_expiry", "spread_wing_strikes", "history_sessions"):
        assert key in CFG["sells"]
    for key in ("profit_target_share", "stop_multiple", "exit_sessions_before_expiry", "expiry_last_hour_minutes"):
        assert key in CFG["sells"]["exits"]
