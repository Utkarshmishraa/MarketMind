"""T-3772 (Roadmap Phase 1, design V-18): the carry check of every open position at the carry time.
Fails on the old code: there was no carry check (no module, no stored read, nothing on the Trades view's rows).
Every position is SIMULATED (shaped like the tracker's stored legs); a fixed clock (Wednesday 18 Nov 2026, IST), the
real session schedule, no Kite, no network, no orders."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, datetime, time, timedelta, timezone

import pytest

import shared.session as session
from shared.contracts import strategy_math as sm
from shared.observability.sqlite_pool import close_thread
from shared.session import IST
from trades import carry_check as cc
from trades import view_file
from trades.migrations import MIGRATIONS
from trades.storage import TradeRepository

SCHED = session.load()
CFG = sm.load_config()
AT = cc.carry_at()
TODAY = date(2026, 11, 18)


def ist(day: date, hh: int, mm: int) -> datetime:
    return datetime.combine(day, time(hh, mm), IST)


NOW = ist(TODAY, 14, 50)
OPENS = cc.next_open(NOW, SCHED)
RULE = cc.hold_rule()


def pos(pid, *, kind="OPTION", symbol="NIFTY26DEC25000CE", root="NIFTY", expiry="2026-12-29", strike=25000.0,
        right="CE", side="BUY", qty=75, ltp=200.0, spot=25000.0, product="NRML", opened="2026-11-17T10:00:00+05:30",
        account="primary", **over):
    sign = 1 if side == "BUY" else -1
    p = {"id": pid, "position_key": f"NFO|{symbol}|{product}", "status": "OPEN", "kind": kind, "underlying": root,
         "tradingsymbol": symbol, "exchange": "NFO", "side": side, "quantity": sign * qty, "lot_size": qty,
         "expiry": expiry, "strike": strike if kind == "OPTION" else None, "option_type": right if kind == "OPTION" else None,
         "avg_price": ltp, "ltp": ltp, "price_at": NOW.isoformat(), "product": product, "account_id": account,
         "opened_at": opened}
    if kind == "OPTION":
        p["underlying_quote"] = {"ltp": spot, "as_of": NOW.isoformat()}
    return {**p, **over}


def day_rows(n: int, gap_pct: float = 0.5, *, skip: set[int] = frozenset()):
    """n recorded consecutive sessions before TODAY: each opens gap_pct away from the previous close (alternating up and
    down; |gap| = gap_pct), so the median |gap| is gap_pct."""
    days, d = [], TODAY
    while len(days) < n:
        d = session.previous_session(d, schedule=SCHED)
        days.append(d)
    days.reverse()
    rows, close = [], 25000.0
    for i, day in enumerate(days):
        if i in skip:
            continue
        opened = close * (1 + (gap_pct if i % 2 else -gap_pct) / 100.0)
        close = opened * 1.001
        rows.append([f"{day.isoformat()}T00:00:00+05:30", opened, opened * 1.01, opened * 0.99, close, 1000])
    return rows


GAP = {"state": "MEASURED", "pct": 0.5, "n": 60, "first": "2026-08-21", "last": "2026-11-17", "reason": None}


def read(p, *, gap=GAP, events=None, now=NOW):
    return cc.position_read(p, now, gap=gap, events=events, rule=RULE, opens_at=cc.next_open(now, SCHED), cfg=CFG,
                            schedule=SCHED)


# ── the time rule ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_carry_time_is_the_configured_session_anchor_resolved_by_the_session_owner():
    assert session.is_anchor(AT)                                              # never a clock literal
    assert cc.carry_moment(TODAY, AT, SCHED) == datetime.combine(TODAY, session.resolve_time(AT, TODAY, SCHED), IST)
    assert cc.carry_moment(TODAY, AT, SCHED).time() == time(14, 45)          # CM_CAS.close-30m on this era (15:15 close)


@pytest.mark.parametrize("when,due", [
    (ist(TODAY, 14, 44), None), (ist(TODAY, 14, 45), TODAY), (ist(TODAY, 15, 39), TODAY), (ist(TODAY, 15, 40), None),
    (ist(TODAY, 9, 30), None), (ist(date(2026, 11, 21), 14, 50), None),      # Saturday: no session
    (ist(date(2026, 11, 24), 14, 50), None),                                  # an exchange holiday
])
def test_a_build_is_due_only_from_the_carry_time_to_the_fo_close_of_a_trading_day(when, due):
    assert cc.due_session(when, AT, SCHED) == due


def test_the_next_open_is_the_next_sessions_fo_open():
    assert OPENS == ist(date(2026, 11, 19), 9, 15)
    friday = ist(date(2026, 11, 20), 14, 50)
    assert cc.next_open(friday, SCHED) == ist(date(2026, 11, 23), 9, 15)     # over the weekend


# ── the measured gap ──────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_typical_gap_is_measured_from_recorded_day_bars():
    got = cc.typical_gap(day_rows(61, 0.5), TODAY, 60, SCHED)
    assert got["state"] == "MEASURED" and got["n"] == 60 and got["pct"] == pytest.approx(0.5, abs=0.001)


def test_too_few_sessions_is_not_measured_never_a_number():
    got = cc.typical_gap(day_rows(30, 0.5), TODAY, 60, SCHED)
    assert got["state"] == "NOT_MEASURED" and got["pct"] is None and "29 of the 60" in got["reason"]


def test_a_missing_session_is_never_bridged_into_one_gap():
    got = cc.typical_gap(day_rows(61, 0.5, skip={30}), TODAY, 60, SCHED)
    assert got["state"] == "NOT_MEASURED" and got["n"] == 58


def test_no_window_is_not_measured():
    assert cc.typical_gap(day_rows(61), TODAY, 0, SCHED)["state"] == "NOT_MEASURED"


# ── the segment cases ─────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_bought_option_loses_on_a_gap_down_and_to_decay():
    r = read(pos("A"))
    assert r["gap"]["state"] == "MEASURED" and r["gap"]["up"] > 0 > r["gap"]["down"]
    assert r["gap"]["value_now"] == pytest.approx(75 * 200.0, rel=1e-6)
    assert r["gap"]["down_share_pct"] == pytest.approx(round(100 * r["gap"]["down"] / r["gap"]["value_now"], 1))
    assert "0.5%" in r["gap"]["text"] and "of the position's" in r["gap"]["text"]
    assert r["theta"]["state"] == "MODELLED" and r["theta"]["trading_clock"] < 0 and r["theta"]["calendar_clock"] < 0
    assert r["theta"]["until"] == OPENS.isoformat()


def test_a_sold_option_is_the_mirror():
    bought, sold = read(pos("A")), read(pos("B", side="SELL"))
    assert sold["gap"]["down"] == pytest.approx(-bought["gap"]["down"], abs=0.02)
    assert sold["theta"]["trading_clock"] == pytest.approx(-bought["theta"]["trading_clock"], abs=0.02)


def test_the_decay_matches_an_independent_black_scholes_model():
    p = pos("A")
    r = read(p)
    expiry, index = date(2026, 12, 29), True
    years = sm.years_left(NOW, expiry, SCHED, index=index)
    rate, q = CFG["risk_free_rate"], CFG["model"]["dividend_yield"]
    iv = sm.solve_iv(200.0, 25000.0, 25000.0, years, rate, q, "CE")["iv"]
    later = sm.of.years_between(OPENS, expiry, SCHED, index=index)
    expected = 75 * (sm.bsm_price(25000.0, 25000.0, later, iv, rate, q, "CE") - sm.bsm_price(25000.0, 25000.0, years, iv, rate, q, "CE"))
    assert r["theta"]["calendar_clock"] == pytest.approx(expected, abs=0.05)


def test_a_future_and_a_share_have_a_gap_line_and_no_time_decay():
    fut = read(pos("F", kind="FUTURE", symbol="NIFTY26DECFUT", ltp=25100.0, strike=None))
    eq = read(pos("E", kind="EQUITY", symbol="RELIANCE", root="RELIANCE", expiry=None, ltp=1400.0, qty=10,
                  product="CNC"))
    for r, value in ((fut, 75 * 25100.0), (eq, 10 * 1400.0)):
        assert r["gap"]["state"] == "MEASURED"
        assert r["gap"]["up"] == pytest.approx(value * 0.005, abs=0.02) and r["gap"]["up_share_pct"] == pytest.approx(0.5)
        assert r["theta"]["state"] == "NOT_APPLICABLE"
        assert r["hold"]["state"] == "NOT_APPLICABLE" and "options only" in r["hold"]["text"]


def test_an_intraday_product_is_said_not_carried():
    r = read(pos("M", product="MIS"))
    assert r["intraday"] is True and "not carried" in r["text"] and "gap" not in r


# ── not measured ──────────────────────────────────────────────────────────────────────────────────────────────────────
def test_no_measured_gap_says_not_measured():
    r = read(pos("A"), gap={"state": "NOT_MEASURED", "reason": "only 12 of the 60 sessions needed are recorded"})
    assert r["gap"]["state"] == "NOT_MEASURED" and r["gap"]["gap_pct"] is None
    assert "not measured (only 12 of the 60" in r["gap"]["text"]


def test_an_option_without_a_price_has_no_gap_and_no_decay_figure():
    r = read(pos("A", ltp=None, avg_price=200.0))
    assert r["gap"]["state"] == "NOT_MEASURED" and r["theta"]["state"] == "NOT_MEASURED"
    assert "not measured" in r["theta"]["text"]


def test_no_underlying_price_is_not_measured():
    r = read(pos("A", underlying_quote={}))
    assert r["gap"]["state"] == "NOT_MEASURED" and r["theta"]["state"] == "NOT_MEASURED"


# ── events before the next open ───────────────────────────────────────────────────────────────────────────────────────
def events_read(scheduled, state="OK"):
    return {"contract": "event_risk_inputs/1", "symbols": {"NIFTY": {"state": state, "scheduled": scheduled}}}


def test_only_the_events_between_now_and_the_next_open_are_listed():
    r = read(pos("A"), events=events_read([
        {"date": "2026-11-18", "time": "19:00", "label": "US CPI release (BLS)"},
        {"date": "2026-11-18", "time": "11:00", "label": "Earlier today"},
        {"date": "2026-11-19", "time": "10:00", "label": "After the open"},
        {"date": "2026-11-19", "time": None, "label": "RBI policy"},
        {"date": "2026-11-20", "time": "08:00", "label": "Later"},
    ]))
    names = [e["name"] for e in r["events"]["events"]]
    assert names == ["US CPI release", "RBI policy"]
    assert "18 Nov 19:00 IST" in r["events"]["text"] and "time not given" in r["events"]["text"]


def test_no_event_is_said_none_listed_and_a_failed_read_is_never_no_event():
    assert "none listed for NIFTY" in read(pos("A"), events=events_read([]))["events"]["text"]
    failed = read(pos("A"), events={"symbols": {}, "reason": "the event read could not be reached (ConnectError)"})
    assert failed["events"]["state"] == "UNAVAILABLE" and "not read (the event read could not be reached" in failed["events"]["text"]
    assert read(pos("A"), events=None)["events"]["state"] == "UNAVAILABLE"


# ── the owner's hold rule ─────────────────────────────────────────────────────────────────────────────────────────────
def test_the_hold_rule_is_read_from_its_one_home():
    assert RULE == {"monthly_sessions": [2, 3], "weekly_max_sessions": 2, "weekly_roots": ["NIFTY"]}


def test_a_monthly_option_shows_the_day_of_the_hold_and_what_is_left():
    h = read(pos("A", opened="2026-11-17T10:00:00+05:30"))["hold"]
    assert h["owner_rule"] and h["advisory"] and h["day"] == 2 and h["days_left"] == 1 and h["span"] == [2, 3]
    assert h["text"] == "Your rule (advisory): a monthly option 2-3 days; today is day 2; up to 1 more day within it"
    last = read(pos("A", opened="2026-11-16T10:00:00+05:30"))["hold"]
    assert last["day"] == 3 and last["days_left"] == 0 and "the last day of it" in last["text"]
    past = read(pos("A", opened="2026-11-12T10:00:00+05:30"))["hold"]
    assert past["day"] == 5 and past["days_left"] == 0 and past["text"].endswith("today is day 5")


def test_a_nifty_weekly_has_at_most_two_days_and_another_weekly_is_not_covered():
    h = read(pos("W", symbol="NIFTY26D0125000CE", expiry="2026-12-01", opened="2026-11-18T10:00:00+05:30"))["hold"]
    assert h["span"] == [1, 2] and h["day"] == 1 and h["days_left"] == 1 and "NIFTY weekly option at most 2 days" in h["text"]
    other = read(pos("S", symbol="SENSEX26D0380000CE", root="SENSEX", expiry="2026-12-03", strike=80000.0,
                     spot=80000.0))["hold"]
    assert other["state"] == "NOT_APPLICABLE" and "does not cover a SENSEX weekly" in other["text"]


def test_an_entry_time_unknown_says_so():
    h = read(pos("A", opened=None, first_seen=None))["hold"]
    assert h["state"] == "NOT_MEASURED" and "not known" in h["text"]


# ── facts only: every line has its time, the account, and no advice ──────────────────────────────────────────────────
ADVICE = re.compile(r"\b(should|close it|close tonight|carry it|exit now|book|recommend|approve|order)\b", re.I)


def test_every_line_has_its_time_the_account_and_no_advice():
    for p in (pos("A"), pos("B", side="SELL", account="second"), pos("F", kind="FUTURE", symbol="NIFTY26DECFUT", strike=None)):
        r = read(p, events=events_read([{"date": "2026-11-18", "time": "19:00", "label": "US CPI release"}]))
        assert r["account"]["id"] == p["account_id"] and "letter" in r["account"]
        for part in ("gap", "events", "theta", "hold"):
            assert r[part]["as_of"] == NOW.isoformat()
            assert not ADVICE.search(r[part]["text"]), r[part]["text"]
        assert "decides nothing" in r["label"]
        assert "carry or close" not in json.dumps(r).lower()


def test_nothing_that_gates_or_orders_imports_the_carry_check():
    """Information only (D-006): the trades app that serves it is its only importer outside tests, and it imports no
    ideas package, no broker package and no order path."""
    import ast
    from pathlib import Path
    core = Path(cc.__file__).resolve().parents[1]
    importers = []
    for path in core.rglob("*.py"):
        if "tests" in path.parts or "node_modules" in path.parts or path.name == "carry_check.py":
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "carry_check" not in text:
            continue
        for node in ast.walk(ast.parse(text)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else                 [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            if any(n.endswith("carry_check") for n in names):
                importers.append(path.relative_to(core).as_posix())
    assert importers == ["trades/api.py"]
    src = Path(cc.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    modules = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not any(m.startswith(("ideas", "broker")) for m in modules if m)
    assert not re.search(r"place_order|modify_order|cancel_order", src)


# ── the store, the engine and the migration ───────────────────────────────────────────────────────────────────────────
class FakeTracker:
    def __init__(self, repo, positions):
        self.repo, self.cfg, self.positions = repo, None, positions

    def _stored_open(self):
        return {p["id"]: p for p in self.positions}


@pytest.fixture
def engine(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    tracker = FakeTracker(repo, [pos("A"), pos("B", side="SELL", account="second")])
    calls = {"events": 0, "rows": 0, "built": 0}

    def events(roots, until, since, now):
        calls["events"] += 1
        assert roots == ["NIFTY"] and until == date(2026, 11, 19)
        return events_read([{"date": "2026-11-18", "time": "19:00", "label": "US CPI release"}])

    def rows(root, today):
        calls["rows"] += 1
        return day_rows(61, 0.5)

    clock = {"t": 0.0}
    eng = cc.CarryCheck(tracker, events=events, day_rows=rows, schedule_of=lambda: SCHED,
                        on_built=lambda: calls.__setitem__("built", calls["built"] + 1), monotonic=lambda: clock["t"])
    yield eng, tracker, calls, clock
    close_thread()


def test_nothing_is_built_before_the_carry_time_or_off_market(engine):
    eng, _, calls, _ = engine
    assert eng.tick(ist(TODAY, 14, 44), background=False) is False
    assert eng.tick(ist(date(2026, 11, 21), 14, 50), background=False) is False
    assert calls["rows"] == 0 and eng.latest(["A", "B"], NOW) == {}


def test_the_session_is_built_once_and_served_with_its_time(engine):
    eng, tracker, calls, _ = engine
    assert eng.tick(NOW, background=False) is True and calls["built"] == 1
    assert eng.tick(NOW + timedelta(minutes=5), background=False) is False       # never rebuilt
    got = eng.latest(["A", "B"], NOW)
    assert set(got) == {"A", "B"} and got["A"]["current"] is True
    assert got["A"]["gap"]["state"] == "MEASURED" and got["B"]["account"]["id"] == "second"
    assert got["A"]["events"]["events"][0]["name"] == "US CPI release"
    # a position opened after the carry time gets its own read; the others keep theirs
    tracker.positions.append(pos("C", symbol="NIFTY26DEC25500CE", strike=25500.0, ltp=90.0))
    later = ist(TODAY, 15, 10)
    assert eng.tick(later, background=False) is True
    again = eng.latest(["A", "C"], later)
    assert again["A"]["as_of"] == NOW.isoformat() and again["C"]["as_of"] == later.isoformat()


def test_off_market_the_last_read_is_served_labelled_with_its_time(engine):
    eng, *_ = engine
    eng.tick(NOW, background=False)
    tomorrow = ist(date(2026, 11, 19), 10, 0)
    assert eng.tick(tomorrow, background=False) is False                        # before the carry time: no build
    got = eng.latest(["A"], tomorrow)["A"]
    assert got["current"] is False and got["as_of"] == NOW.isoformat() and got["session"] == "2026-11-18"


def test_a_failed_build_is_retried_after_the_bound_not_on_every_view_build(engine):
    eng, _, calls, clock = engine
    eng.events = lambda *a: (_ for _ in ()).throw(RuntimeError("down"))
    assert eng.tick(NOW, background=False) is True and eng.latest(["A"], NOW) == {}
    clock["t"] = 10.0
    assert eng.tick(NOW, background=False) is False
    clock["t"] = 61.0
    assert eng.tick(NOW, background=False) is True


def test_the_migration_adds_the_table_to_an_old_database(tmp_path):
    path = tmp_path / "tracker.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA user_version = 17")
    TradeRepository(path).initialize()
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == MIGRATIONS[-1].version >= 18
        cols = [r[1] for r in conn.execute("PRAGMA table_info(carry_reads)")]
    assert cols == ["session", "position_id", "account_id", "built_at", "payload"]
    close_thread()


# ── served with the open position ─────────────────────────────────────────────────────────────────────────────────────
def test_the_position_file_carries_the_read_and_none_once_expired():
    r = read(pos("A"))
    assert view_file.file_facts({"carry_check": r})["carry_check"] == r
    assert view_file.file_facts({"carry_check": r, "expired": {"text": "expired"}})["carry_check"] is None
    assert view_file.file_facts({})["carry_check"] is None


def test_the_trades_view_puts_each_rows_read_in_its_file():
    from trades.trades_view import TradesView

    class Carry:
        ticks = 0

        def tick(self, now):
            Carry.ticks += 1

        def latest(self, ids, now):
            return {"A": {"position_id": "A", "as_of": "x"}} if "A" in ids else {}

    class Tracker:
        kite_read = None

        def positions(self, now, scope):
            return {"items": [pos("A"), pos("Z")], "hedges": []}

    view = TradesView(Tracker(), clock=lambda: NOW, carry=Carry())
    rows = view._carry([pos("A"), pos("Z")], NOW)
    assert Carry.ticks == 1 and rows == {"A": {"position_id": "A", "as_of": "x"}}
    from trades import view_parts
    r = read(pos("A"))
    assert view_parts.open_row({**pos("A"), "carry_check": r})["file"]["carry_check"] == r
