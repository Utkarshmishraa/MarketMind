"""Paper capital scenarios (owner, 19 Nov 2026): the stored paper ledger replayed on 1-5 lakh. SIMULATED fixtures, fixed
times, no clock. Before this, no figure said what the paper result meant in rupees on a real capital."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import paper_capital as pc
from ideas import paper_ledger as pl
from ideas.paper_ledger_router import build_router

CFG = {"scenarios_rupees": [100000.0, 200000.0], "default_rupees": 100000.0, "risk_per_trade_pct": 0.5,
       "heat_cap_pct": 2.0, "daily_loss_limit_pct": 2.0, "sessions": 25, "month_sessions": 21}
DAY = "2026-11-17"


def row(idea, entry="09:30", exit_="10:30", lot=10, premium=100.0, risk_points=10.0, net=500.0, family="F", symbol="NIFTY",
        session=DAY, status="CLOSED", side="BUY", kind="OPTION", net_value="set", cost_basis="costs.yaml"):
    """A ledger row: one lot = ``lot`` units at ``premium`` (cost = premium x lot), stop distance ``risk_points`` per unit."""
    return {"idea_id": idea, "session": session, "provenance": "LIVE", "family": family, "kind": kind, "side": side,
            "symbol": symbol, "tradingsymbol": symbol + "26NOVCE", "lot_size": float(lot), "entry_fill": premium,
            "risk_points": risk_points, "status": status, "entry_at": f"{session}T{entry}:00+05:30",
            "exit_at": f"{session}T{exit_}:00+05:30", "net_rupees_1_lot": net if net_value == "set" else None,
            "cost_basis": cost_basis, "levels_valid": 1}


def total(rows, capital=100000.0, rule=pc.STRICT):
    return pc.replay(rows, capital, CFG, rule)["total"]


def test_lots_are_the_risk_budget_over_one_lots_stop_risk_rounded_down():
    # 1 lakh x 0.5 % = Rs 500; one lot risks 10 x 10 = 100 -> 5 lots; the rupee result scales by the lots taken
    got = total([row("A", lot=10, risk_points=10.0, net=300.0)])
    assert got["taken"] == 1 and got["lots"] == 5 and got["net_rupees"] == 1500.0 and got["return_pct"] == 1.5
    # one lot risks 170 -> floor(500 / 170) = 2
    assert total([row("A", risk_points=17.0, net=300.0)])["lots"] == 2


def test_an_idea_whose_one_lot_risks_more_than_the_budget_is_not_affordable_with_the_reason():
    got = total([row("A", lot=65, risk_points=15.0, premium=210.0, net=900.0)])   # 65 x 15 = Rs 975 against Rs 500
    assert got["taken"] == 0 and got["skipped"] == {pc.NOT_AFFORDABLE_RISK: 1} and got["net_rupees"] == 0
    # the same idea on 2 lakh (budget Rs 1,000) is one lot
    assert total([row("A", lot=65, risk_points=15.0, premium=210.0, net=900.0)], 200000.0)["lots"] == 1


def test_cash_limits_what_is_taken_and_a_lot_too_dear_is_not_affordable():
    assert total([row("A", lot=1000, premium=150.0, risk_points=0.4)], 100000.0)["skipped"] == {pc.NOT_AFFORDABLE_CASH: 1}
    # budget allows 12 lots (Rs 40 each); cash (Rs 100,000 / Rs 6,000 per lot) fits 16: the budget is the limit
    got = total([row("A", lot=100, premium=60.0, risk_points=0.4, net=50.0)])
    assert got["lots"] == 12


def test_overlapping_ideas_compete_for_open_risk_and_a_position_frees_it_at_its_exit():
    # budget Rs 500, heat cap Rs 2,000: four overlapping one-lot positions of Rs 500 risk fit, the fifth waits
    overlap = [row(f"A{i}", entry=f"09:{30 + i}", exit_="11:00", lot=10, risk_points=50.0, premium=100.0, net=10.0)
               for i in range(5)]
    got = total(overlap)
    assert got["taken"] == 4 and got["skipped"] == {pc.HEAT_CAP: 1}
    # a fifth idea that starts after the first exits is taken
    later = overlap[:4] + [row("A9", entry="11:30", exit_="12:00", lot=10, risk_points=50.0, premium=100.0, net=10.0)]
    assert total(later)["taken"] == 5


def test_a_booked_daily_loss_stops_new_entries_that_day_only():
    rows = [row("LOSS", entry="09:30", exit_="09:50", risk_points=100.0, lot=5, net=-2500.0),     # 1 lot, books -2,500
            row("NEXT", entry="10:30", exit_="11:00", risk_points=100.0, lot=5, net=100.0),
            row("TOMORROW", session="2026-11-18", risk_points=100.0, lot=5, net=100.0)]
    got = total(rows)
    assert got["taken"] == 2 and got["skipped"] == {pc.DAILY_LOSS_LIMIT: 1} and got["net_rupees"] == -2400.0
    assert got["worst_day"] == {"session": DAY, "rupees": -2500.0, "pct": -2.5}


def test_drawdown_is_the_largest_fall_from_a_peak_of_the_booked_capital():
    rows = [row("W", entry="09:30", exit_="09:40", risk_points=100.0, lot=5, net=200.0),
            row("L1", entry="10:00", exit_="10:10", risk_points=100.0, lot=5, net=-300.0, session="2026-11-18"),
            row("L2", entry="10:30", exit_="10:40", risk_points=100.0, lot=5, net=-300.0, session="2026-11-19")]
    got = total(rows)                    # 100,000 -> 100,200 -> 99,900 -> 99,600
    assert got["max_drawdown_pct"] == pytest.approx((100200 - 99600) / 100200 * 100, abs=0.01)
    assert got["profit_factor"] == pytest.approx(1 / 3, abs=0.0001)
    assert total(rows[:1])["profit_factor"] is None


def test_rows_with_no_figure_are_counted_and_named_never_guessed():
    rows = [row("OPEN", status="OPEN", net_value=None), row("SELL", side="SELL"), row("NOFIG", net_value=None),
            row("OK", risk_points=100.0, lot=5)]
    got = total(rows)
    assert got["ideas"] == 4 and got["taken"] == 1
    assert got["skipped"] == {pc.STILL_OPEN: 1, pc.WRITTEN_NOT_MODELLED: 1, pc.NOT_PRICED: 1}


def test_one_lot_each_ignores_the_risk_budget_but_not_the_cash():
    rows = [row("BIG", lot=65, risk_points=15.0, premium=210.0, net=-900.0)]       # one lot costs Rs 13,650, risks Rs 975
    assert total(rows, rule=pc.STRICT)["taken"] == 0
    got = total(rows, rule=pc.ONE_LOT)
    assert got["taken"] == 1 and got["lots"] == 1 and got["net_rupees"] == -900.0


def test_cash_is_shared_by_overlapping_one_lot_positions():
    two = [row("A", lot=100, premium=600.0, risk_points=1.0, entry="09:30", exit_="11:00"),
           row("B", lot=100, premium=600.0, risk_points=1.0, entry="09:40", exit_="11:00")]   # Rs 60,000 each on 1 lakh
    got = total(two, rule=pc.ONE_LOT)
    assert got["taken"] == 1 and got["skipped"] == {pc.NOT_AFFORDABLE_CASH: 1}


def test_a_stock_is_sized_in_whole_shares_from_its_ledger_quantity():
    # ledger: 50 shares at Rs 2,000 (net Rs 500 for the 50) -> Rs 10 per share; stop Rs 10 a share; budget Rs 500 = 50 shares
    stock = row("S", kind="EQUITY", premium=2000.0, risk_points=10.0, net=500.0, lot=0,
                cost_basis="costs.yaml CNC cash tariff; 50 shares (UNCALIBRATED)")
    got = total([stock])
    assert got["taken"] == 1 and got["shares"] == 50 and got["lots"] == 0 and got["net_rupees"] == 500.0


def test_the_replay_is_fully_labelled_and_the_settings_refuse_a_risk_above_one_percent(tmp_path):
    cfg = pc.settings()
    assert cfg["scenarios_rupees"] == [100000, 200000, 300000, 400000, 500000] and cfg["default_rupees"] == 100000
    assert cfg["risk_per_trade_pct"] == 0.5
    bad = tmp_path / "p.yaml"
    bad.write_text("paper_capital:\n  scenarios_rupees: [100000]\n  risk_per_trade_pct: 2\n  heat_cap_pct: 2\n"
                   "  daily_loss_limit_pct: 2\n  sessions: 25\n  month_sessions: 21\n", encoding="utf-8")
    with pytest.raises(ValueError, match="above 1 %"):
        pc.settings(bad)


def ledger_with(tmp_path, rows):
    ledger = pl.PaperLedger(tmp_path / "ledger.sqlite3")
    with ledger.connect() as conn:
        for r in rows:
            full = {c: None for c in pl.COLUMNS}
            full.update({k: v for k, v in r.items() if k in full})
            full.update({"basis": "PAPER", "rule_version": "v", "gate_verdict": "NONE", "targets_json": "[]",
                         "outcome": "T1_BEFORE_STOP" if r["status"] == "CLOSED" else "OPEN"})
            conn.execute(f"INSERT INTO paper_ledger ({','.join(pl.COLUMNS)}) VALUES ({','.join('?' for _ in pl.COLUMNS)})",
                         [full[c] for c in pl.COLUMNS])
    return ledger


def test_shortlist_compares_the_first_three_candidates_before_scoring(tmp_path):
    def candidate(idea, **kwargs):
        return {**row(idea, kind="EQUITY", family="PULLBACK", risk_points=100.0, **kwargs),
                "regime_label": "TREND_UP"}

    rows = [
        candidate("LATE_WIN", entry="10:00", net=10000.0),
        candidate("OPEN", entry="09:31", status="OPEN", net_value=None),
        candidate("LOSS", entry="09:32", net=-500.0),
        candidate("EARLY_WIN", entry="09:33", net=200.0),
        {**candidate("RANGE", entry="09:30"), "regime_label": "RANGE"},
        candidate("NEXT_SESSION", session="2026-11-18", net=100.0),
    ]
    body = pc.view(ledger_with(tmp_path, rows), 100000)
    comparison = body["pullback_comparison"]
    assert comparison["status"] == "EXPLORATORY"
    assert "Simulated entries can precede alerts" in comparison["limitations"]
    assert comparison["max_candidates_per_session"] == 3
    assert comparison["baseline"] == body["total"]
    assert comparison["shortlist"] == total([rows[1], rows[2], rows[3], rows[5]])
    assert comparison["shortlist"]["taken"] == 3
    assert comparison["shortlist"]["skipped"] == {pc.STILL_OPEN: 1}


def test_the_endpoint_returns_the_chosen_capital_and_every_scenario(tmp_path):
    rows = [row("A", lot=10, risk_points=10.0, net=300.0, family="X"), row("B", lot=65, risk_points=15.0, premium=210.0, family="Y", symbol="BANKNIFTY")]
    ledger = ledger_with(tmp_path, rows)
    app = FastAPI()
    app.include_router(build_router(tmp_path / "t.sqlite3", ledger))
    client = TestClient(app)
    body = client.get("/api/ideas/paper-capital?capital=100000").json()
    assert body["status"] == "OK" and body["label"] == "PAPER / SIMULATED" and body["capital_rupees"] == 100000
    assert body["total"]["taken"] == 1 and body["total"]["net_rupees"] == 1500.0
    fam = {f["family"]: f for f in body["families"]}
    assert fam["X"]["lots"] == 5 and fam["Y"]["skipped"] == {pc.NOT_AFFORDABLE_RISK: 1}
    assert [s["capital_rupees"] for s in body["scenarios"]] == [100000, 200000, 300000, 400000, 500000]
    assert body["scenarios"][0]["risk_budget"]["net_rupees"] == 1500.0 and body["scenarios"][1]["risk_budget"]["lots"] == 11
    assert body["rules"]["heat_and_daily_limit_status"].startswith("UNCALIBRATED")
    assert set(body["family_names"]) == {"X", "Y"} and all(body["family_names"].values())   # a plain name for every family
    assert body["sessions"] == {"from": DAY, "to": DAY, "count": 1}
    nifty = [i for i in body["instruments"] if i["symbol"] == "NIFTY"][0]
    assert nifty["one_lot_risk_rupees"] == 100 and "100000" in nifty["pass_by_capital"]
    assert nifty["lot_size"] == 10 and nifty["lot_check"] == "differs"   # the recorded lot is cross-checked with the instrument table
    assert client.get("/api/ideas/paper-capital?capital=5").status_code == 422
    default = client.get("/api/ideas/paper-capital").json()
    assert default["capital_rupees"] == 100000


def test_no_ledger_is_unavailable_never_an_empty_success(tmp_path):
    app = FastAPI()
    app.include_router(build_router(tmp_path / "t.sqlite3", pl.PaperLedger(tmp_path / "none.sqlite3")))
    body = TestClient(app).get("/api/ideas/paper-capital").json()
    assert body["status"] == "UNAVAILABLE" and "not been built" in body["reason"]


# T-3742: the pre-trade fact on one option card, from the replay's own sizing functions
def test_a_card_says_the_lots_the_paper_capital_allows_with_the_replays_own_numbers():
    # 1 lakh x 0.5 % = 500; one lot risks 100 at the stop and costs 1,000 -> 5 lots, the same as the replay takes for that row
    card = pc.card_sizing(100.0, 1000.0, cfg=CFG)
    assert card["lots"] == 5 and card["status"] == "FITS" and card["risk_budget_rupees"] == 500.0
    assert card["text"] == "One lot risks ₹100 at the stop; at 1 lakh and 0.5 % risk that is 5 lots."
    assert card["simulated"] is True and card["calibration"] == "UNCALIBRATED" and "SIMULATED" in card["label"]
    assert total([row("A", lot=10, risk_points=10.0, premium=100.0)])["lots"] == card["lots"]   # one formula, two readers


def test_a_card_whose_one_lot_risks_more_than_the_budget_says_not_affordable_and_what_it_needs():
    card = pc.card_sizing(1700.0, 5000.0, cfg=CFG)   # 500 budget < 1,700 -> the capital that pays 1,700 at 0.5 % is 3.4 lakh
    assert card["lots"] == 0 and card["status"] == pc.NOT_AFFORDABLE_RISK
    assert card["needs_about_rupees"] == 340000.0
    assert card["text"] == "One lot risks ₹1,700 at the stop; not affordable at 1 lakh: needs about ₹3,40,000."
    assert total([row("A", risk_points=170.0)])["skipped"].get(pc.NOT_AFFORDABLE_RISK) == 1   # the replay skips the same one


def test_a_card_the_capital_cannot_pay_for_is_not_affordable_by_cash_and_a_cheaper_cash_cap_says_so():
    assert pc.card_sizing(10.0, 150000.0, cfg=CFG)["status"] == pc.NOT_AFFORDABLE_CASH
    capped = pc.card_sizing(100.0, 40000.0, cfg=CFG)   # risk allows 5, the capital pays for 2
    assert capped["lots"] == 2 and capped["text"].endswith("that is 2 lots (the capital pays for fewer than the risk allows).")


def test_a_card_without_a_stop_distance_has_no_figure_and_the_scenario_capital_scales_it():
    assert pc.card_sizing(None, 1000.0, cfg=CFG) is None and pc.card_sizing(0, 1000.0, cfg=CFG) is None
    assert pc.card_sizing(100.0, 1000.0, cfg=CFG, capital=200000.0)["lots"] == 10


def test_idea_sizing_carries_the_card_only_for_an_option_buy():
    from ideas import risk_budget as rb
    from ideas.tests.test_risk_budget import CFG as RB_CFG, cap
    kw = dict(entry=100.0, stop=90.0, lot_size=75)
    buy = rb.idea_sizing(cap(1_000_000.0), RB_CFG, **kw)
    assert buy["paper_capital"]["lots"] == pc.lots_by_risk(500.0, 750.0) == 0 and buy["paper_capital"]["risk_per_lot"] == 750.0
    assert buy["paper_capital"]["cost_per_lot"] == 7500.0
    assert rb.idea_sizing(cap(1_000_000.0), RB_CFG, side="SELL", **kw)["paper_capital"] is None
    assert rb.idea_sizing(cap(1_000_000.0), RB_CFG, kind="FUTURE", **kw)["paper_capital"] is None
