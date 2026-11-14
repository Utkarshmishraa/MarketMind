"""T-3604: research rows that trade the option itself (``costs: option``, ECON_IV_PCTL_OPTION_BUY) are charged as the option bought,
through option_charges.trade_net (STT on the sale at the sale date, stamp on the buy, measured spread and execution excess), never a
futures round trip; their forward record is that same charge with no theta on top (the real premium change already holds the decay);
the night loads the F&O end-of-day store from the bhavcopy inbox before research_rules and never creates an empty store; the polite
fetch reads market hours from shared.session's trading window, not the deploy's change-freeze anchors. Fails on the old code: the
"option" cost kind did not exist (the row was charged a futures round trip and the forward record added theta), the load job did not
exist, ``load`` on an empty inbox created the store, and with no freeze anchors 19:30 IST paused 6 s.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

import shared.session
from backtest import research_rules as rr
from backtest.tools import economic_hypotheses as eh
from backtest.tools import fo_bhavcopy as fb
from option_charges import backtest_costs, load_costs, schedule_for_trade, trade_net

REPO = Path(__file__).resolve().parents[3]
COSTS = load_costs()
ROW = {"name": "T", "costs": "option", "timeframe": "day", "params": {"fo_eod": True}, "universe": ["NIFTY"]}


def _ev(entry=120.0, exit_price=150.0, lot=75, spot=10000.0, d0="2019-03-01", d1="2019-03-06"):
    return {"symbol": "NIFTY 50", "side": 1, "signal_day": d0, "entry_day": d0, "exit_day": d1, "level": spot, "entry_price": spot,
            "gross_pct": (exit_price - entry) / spot * 100, "premium_entry": entry, "premium_exit": exit_price, "lot": lot,
            "held_sessions": 3, "line": "low|CE", "reading": rr.PRIMARY, "outcome": "CLOSE"}


def test_an_option_row_is_charged_the_option_round_trip_through_trade_net():
    ev = _ev()
    got = rr.cost_pct(ROW, ev, COSTS, {})
    want = trade_net(120.0, 150.0, 75, schedule_for_trade(backtest_costs(COSTS), date(2019, 3, 1), date(2019, 3, 6))[0],
                     symbol="NIFTY 50")["costs_rupees"] / 75 / 10000.0 * 100
    assert got == pytest.approx(want)
    futures = rr.cost_pct({**ROW, "costs": "futures"}, ev, COSTS, {})
    assert got != pytest.approx(futures)                                  # not the futures round trip any more
    assert math.isnan(rr.cost_pct(ROW, {**ev, "premium_exit": None}, COSTS, {}))   # no exit fill: no figure, never free
    assert math.isnan(rr.cost_pct(ROW, {**ev, "lot": None}, COSTS, {}))


def test_the_option_charge_pays_stt_at_the_sale_date():
    ev = _ev(d0="2026-03-27", d1="2026-04-02")                            # STT changed on 1 Apr 2026 (NSE/FATAX/73524)
    base = backtest_costs(COSTS)
    entry_only = trade_net(120.0, 150.0, 75, schedule_for_trade(base, date(2026, 3, 27), None)[0], symbol="NIFTY 50")
    both = trade_net(120.0, 150.0, 75, schedule_for_trade(base, date(2026, 3, 27), date(2026, 4, 2))[0], symbol="NIFTY 50")
    assert rr.cost_pct(ROW, ev, COSTS, {}) == pytest.approx(both["costs_rupees"] / 75 / 10000.0 * 100)
    if entry_only["charges"] != both["charges"]:
        assert rr.cost_pct(ROW, ev, COSTS, {}) != pytest.approx(entry_only["costs_rupees"] / 75 / 10000.0 * 100)


def test_the_forward_record_of_an_option_row_adds_no_theta():
    ev = _ev()
    memo: dict = {}
    assert rr.traded_instrument(ROW, "NIFTY 50") == rr.OPTION
    assert rr.traded_cost_pct(ROW, ev, COSTS, memo) == pytest.approx(rr.cost_pct(ROW, ev, COSTS, {}))
    [fwd] = rr.priced(ROW, [ev], COSTS, charge="traded")
    [dev] = rr.priced(ROW, [ev], COSTS)
    assert fwd["net_pct"] == pytest.approx(dev["net_pct"]) and fwd["traded_cost_pct"] == pytest.approx(fwd["cost_pct"])
    assert "theta is in the premium itself" in rr.traded_basis(ROW)
    # an index row on underlying bars still models the option (premium not real): theta stays there
    under = {**ROW, "costs": "futures", "params": {}}
    from backtest.research.grading import option_cost_pct
    _, parts = option_cost_pct("NIFTY 50", 10000.0, date(2019, 3, 1), 3.0, COSTS)
    assert parts["theta_pts"] > 0 and rr.traded_cost_pct(under, ev, COSTS, {}) != pytest.approx(rr.cost_pct(under, ev, COSTS, {}))


def test_the_iv_row_is_registered_as_an_option_trade_and_its_costs_digest_follows_the_friction_table(monkeypatch):
    row = next(r for r in rr.load_registry()["rules"] if r["name"] == "ECON_IV_PCTL_OPTION_BUY")
    assert row["costs"] == "option"
    data = rr.Data(None, {"development": set(), "holdout_from": "2024-04-30"}, shared.session.load(), Path("."))
    base = rr.costs_digest(row, data, COSTS)
    import option_charges
    real = option_charges.load_friction()
    monkeypatch.setattr(option_charges, "load_friction", lambda path=None: {**(real or {}), "probe": 1})
    assert rr.costs_digest(row, data, COSTS) != base


def test_iv_events_carry_the_option_fills_and_the_dated_lot(monkeypatch):
    from backtest.tests.test_t3603_iv_pctl_fo_eod import P, RATE, SCHEDULE, chain, sessions
    monkeypatch.setattr(eh, "_rate", lambda: RATE)
    ds = sessions(date(2019, 1, 1), date(2019, 1, 31))
    fo = {d: chain(d, date(2019, 3, 28), 0.14 + 0.0005 * i) for i, d in enumerate(ds)}
    got = eh.iv_percentile(rr.RuleInput("NIFTY 50", [], schedule=SCHEDULE, fo_eod=fo), {**P, "min_history": 5}, rr.PRIMARY)
    closed = [e for e in got if e["outcome"] == "CLOSE"]
    assert closed and all(e["lot"] == 75 for e in got)                    # NIFTY 2019 contracts: 75 (backtest.yaml lot_sizes)
    e = closed[0]
    exit_day = date.fromisoformat(e["exit_day"])
    assert e["premium_exit"] == next(r.close for r in fo[exit_day] if r.strike == 10000.0 and r.option_type == "CE")
    assert e["gross_pct"] == pytest.approx((e["premium_exit"] - e["premium_entry"]) / e["level"] * 100)
    assert all(e["premium_exit"] is None for e in got if e["outcome"] == "OPEN")


def test_load_with_no_inbox_file_is_a_config_error_and_creates_no_store(tmp_path, capsys):
    db = tmp_path / "fo_eod" / "fo_eod.sqlite3"
    (tmp_path / "inbox").mkdir()
    assert fb.main(["load", "--dir", str(tmp_path / "inbox"), "--db", str(db)]) == 2
    assert fb.main(["load", "--dir", str(tmp_path / "missing"), "--db", str(db)]) == 2
    assert not db.exists() and "NO_INBOX" in capsys.readouterr().out


def test_an_unchanged_file_is_not_parsed_again(tmp_path, monkeypatch):
    src = tmp_path / "BhavCopy_NSE_FO_0_0_0_20251001_F_0000.csv"
    src.write_text("TradDt,FinInstrmTp,TckrSymb,XpryDt,StrkPric,OptnTp,OpnPric,HghPric,LwPric,ClsPric,UndrlygPric,SttlmPric,OpnIntrst,"
                   "ChngInOpnIntrst,TtlTradgVol,NewBrdLotQty\n"
                   "2025-10-01,IDF,NIFTY,2025-10-28,,,25000,25100,24900,25050,24950,25050,100,0,10,75\n", encoding="utf-8")
    store = fb.Store(tmp_path / "s.sqlite3")
    assert store.load(src)["status"] == "LOADED"
    monkeypatch.setattr(fb, "normalise", lambda rows: (_ for _ in ()).throw(AssertionError("parsed again")))
    assert store.load(src)["status"] == "UNCHANGED"


def test_the_night_loads_the_store_before_research_rules_and_jobs_reads_the_inbox_read_only():
    from config_cache import parse_yaml
    jobs = parse_yaml((REPO / "core" / "config" / "batches.yaml").read_bytes(), "batches.yaml")["jobs"]
    names = [j["name"] for j in jobs]
    load = jobs[names.index("fo_eod_load")]
    assert names.index("fo_eod_load") < names.index("research_rules")
    assert load["module"] == "backtest.tools.fo_bhavcopy" and load["args"] == ["load"] and 2 in load["config_error_exit_codes"]
    compose = parse_yaml((REPO / "deploy" / "docker" / "compose.yaml").read_bytes(), "compose.yaml")["services"]["jobs"]
    target = compose["environment"]["MM_FO_BHAVCOPY_INBOX"]
    mount = next(m for m in compose["volumes"] if m["target"] == target)
    assert mount["type"] == "bind" and mount["read_only"] is True and mount["source"].endswith("/../bhavcopy-inbox/fo")


AFTER_CLOSE = datetime(2026, 11, 13, 14, 0, tzinfo=timezone.utc)      # Fri 13 Nov 2026 19:30 IST: off-market


def test_market_hours_follow_the_session_not_the_freeze_anchors(tmp_path, monkeypatch):
    monkeypatch.setattr(shared.session, "freeze_anchors", lambda env=None: (None, None))   # a core-only copy: no ops.conf, no env
    assert fb.market_hours(AFTER_CLOSE) is False
    assert fb.market_hours(datetime(2026, 11, 13, 5, 0, tzinfo=timezone.utc)) is True       # 10:30 IST on a trading Friday
    assert fb.market_hours(datetime(2026, 11, 14, 5, 0, tzinfo=timezone.utc)) is False      # Saturday
    sleeps: list[float] = []
    fb.fetch(date(2025, 9, 30), date(2025, 10, 2), tmp_path, get=lambda url: (404, b""), pause=3.0, sleep=sleeps.append,
             may_be_session=lambda d: True, now=AFTER_CLOSE)
    assert sleeps == [3.0, 3.0]
