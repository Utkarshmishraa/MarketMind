"""T-3212: the 15:15 fact step and the one-read holdout path of the close-entry pullback study. Synthetic bars on fixed dates, the committed session schedule,
no Kite, no network, no market data; the holdout ledger is a copy (conftest)."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import numpy as np
import pytest

import shared.session
from backtest.core import holdout_once
from backtest.tools import close_entry_pullback_study as s
from backtest.tools import index_study_common as common
from backtest.tools import momentum_continuation_study as mc
from backtest.tools import owner_method_study as o
from shared.contracts.bar import Bar

IST = shared.session.IST
NORMAL = date(2024, 5, 21)          # a Tuesday, no special session
SPECIAL = date(2024, 1, 20)         # a special Saturday session (NSE circular, session_schedule.yaml), CM close 15:30


def day_bars(day: date, *, poison_from: int | None = None, drop: tuple = ()) -> list[Bar]:
    """75 five-minute bars 09:15..15:25: bar k opens at k, high k + 0.5, low k - 0.5, close k + 0.25, volume 10. From ``poison_from`` on: high 999, volume 1000."""
    out = []
    for k in range(75):
        if k in drop:
            continue
        ts = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST) + timedelta(minutes=5 * k)
        bad = poison_from is not None and k >= poison_from
        out.append(Bar(ts, float(k), 999.0 if bad else k + 0.5, k - 0.5, k + 0.25, 1000.0 if bad else 10.0))
    return out


# ------------------------------------------------------------------------------------------------- the contract

def test_the_rule_is_three_development_conditions_never_retuned():
    conds = s.conditions()
    assert [c[0] for c in conds] == list(s.RULE)
    assert ("volume 3x", "volume", ">=", 3.0) in conds and ("day and week trend on side", "both_trend", "==", 1) in conds
    assert ("pullback to the daily EMA 20", "pull_day", "==", 1) in conds and mc.TOUCH_DAY == (0.2, 1.0)
    prereg = s.load_prereg()
    for words in s.RULE:
        assert words in json.dumps(prereg["rule"]["conditions"])
    assert s.PLAN in prereg["rule"]["exit"] and s.HOLD == 3 and mc.SIDES[s.SIDE_INDEX][1] == "CE"
    assert f"Rs {int(s.BENCHMARK_RS)}" in prereg["costs"]


def test_the_sessions_are_the_pre_registered_ones():
    span = s.spans(s.load_prereg())
    assert span["development"] == ("2016-10-18", "2024-04-25")
    assert span["holdout"] == ("2024-04-30", "2026-10-14")
    assert span["holdout"][0] == common.research_holdout_from()


def test_approval_reads_pending_as_not_given():
    assert not s.approved({"owner_approval": "PENDING. The board row says ..."})
    assert not s.approved({"owner_approval": ""}) and not s.approved({})
    assert s.approved({"owner_approval": "owner, 12 Nov 2026: 'Yes, run it'"})


# ------------------------------------------------------------------------------------------------- 15:15 candle

def test_the_read_is_1515_on_a_normal_session_and_an_hour_before_a_special_close():
    schedule = shared.session.load()
    assert s.read_minute(NORMAL, schedule) == 15 * 60 + 15
    close = schedule.close_time(SPECIAL, "CM_CAS", any_day=True)
    assert schedule.special_session(SPECIAL) is not None
    assert s.read_minute(SPECIAL, schedule) == close.hour * 60 + close.minute - 60


def test_the_day_candle_so_far_uses_only_bars_closed_by_1515():
    sf = s.so_far(day_bars(NORMAL, poison_from=72), shared.session.load())     # bar 72 opens at 15:15
    assert sf.minute[0] == 15 * 60 + 15 and not sf.special[0]
    assert sf.open[0] == 0.0                                   # the 09:15 bar's open
    assert sf.close[0] == 71.25                                # the 15:10 bar's close
    assert sf.high[0] == 71.5 and sf.low[0] == -0.5            # the 15:15 bar's high of 999 is not read
    assert sf.volume[0] == 72 * 10.0
    assert sf.entry[0] == 72.0                                 # the open of the 15:15 bar
    assert sf.full_volume[0] == 72 * 10.0 + 3 * 1000.0


def test_a_missing_1510_bar_leaves_no_candle():
    sf = s.so_far(day_bars(NORMAL, drop=(71,)), shared.session.load())
    assert np.isnan(sf.close[0]) and np.isnan(sf.volume[0])


def test_a_special_session_is_read_an_hour_before_its_close():
    sf = s.so_far(day_bars(SPECIAL), shared.session.load())
    k = (sf.minute[0] - (9 * 60 + 15)) // 5                    # the bar starting at the read
    assert sf.special[0] and sf.minute[0] == 14 * 60 + 30
    assert sf.close[0] == (k - 1) + 0.25 and sf.entry[0] == float(k) and sf.volume[0] == k * 10.0


# ------------------------------------------------------------------------------------------------- volume

def test_the_share_by_the_read_is_measured_on_the_20_earlier_normal_sessions():
    n = 23
    full = np.full(n, 1000.0)
    by_read = np.full(n, 800.0)
    special = np.zeros(n, dtype=bool)
    special[5], by_read[5] = True, 100.0          # a short special session: not a normal session's share
    share = s.volume_share(by_read, full, special)
    assert np.isnan(share[:21]).all()             # 20 normal sessions before: from position 21 on
    assert share[21] == pytest.approx(0.8) and share[22] == pytest.approx(0.8)


def test_the_volume_at_the_read_is_scaled_by_that_share():
    usual = s.usual_volume(np.array([1000.0] * 20 + [5000.0]))
    assert np.isnan(usual[:20]).all() and usual[20] == 1000.0
    ratio = s.volume_at_read(np.array([2400.0]), np.array([usual[20]]), np.array([0.8]))
    assert ratio[0] == pytest.approx(3.0)        # 2,400 by 15:15 against 1,000 x 0.8 expected: 3x; unscaled it would read 2.4x and miss the rule
    assert mc.rule_mask({"volume": ratio}, (s.conditions()[0],))[0]


# ------------------------------------------------------------------------------------------------- facts at the read

def rising(n: int = 200) -> tuple:
    days, day = [], date(2023, 1, 2)
    while len(days) < n:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    c = 100 + 0.5 * np.arange(n)
    return days, c - 0.2, c + 1.0, c - 1.0, c


def test_the_pullback_and_trends_are_read_on_the_so_far_candle():
    days, o_, h, l, c = rising()
    p = 150
    from shared.contracts import indicators as ind
    sofar_close = c[p - 1]
    ema20 = ind.ema(list(c[:p]) + [sofar_close], 20)[p]
    candle = (sofar_close, sofar_close + 0.5, ema20 * 0.999, sofar_close)      # dipped just under EMA 20 by 15:15, back above it
    at_read = s.facts_at_read(days, o_, h, l, c, p, candle)
    assert at_read["pull_day"] == 1.0 and at_read["both_trend"] == 1.0
    full = mc.day_facts(days, o_, h, l, c, np.full(len(c), 100.0))
    assert full["pull_day"][1][p] == 0.0          # the stored full-day candle never came near EMA 20


def test_facts_at_the_read_never_read_a_later_day():
    days, o_, h, l, c = rising()
    p = 150
    candle = (c[p], c[p] + 1, c[p] - 1, c[p])
    whole = s.facts_at_read(days, o_, h, l, c, p, candle)
    later = [x.copy() for x in (o_, h, l, c)]
    for x in later:
        x[p:] *= 3
    again = s.facts_at_read(days, *later, p, candle)
    assert again.keys() == whole.keys()
    for name, value in whole.items():
        assert np.isclose(again[name], value, equal_nan=True), name


# ------------------------------------------------------------------------------------------------- entry and exit

def test_entry_is_the_1515_open_and_exit_the_third_close():
    days = [date(2024, 5, d) for d in (20, 21, 22, 23, 24, 27)]
    sf = s.so_far([b for d in days for b in day_bars(d)], shared.session.load())
    day_open = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
    day_close = np.array([11.0, 12.0, 13.0, 14.0, 15.0, 16.0])
    pts = s.trade_points(days, 1, s.ENTRIES[0], sf, day_open, day_close)
    assert pts["spot"] == 72.0 and pts["at_in"] == datetime(2024, 5, 21, 15, 15, tzinfo=IST) and pts["i"] == 1
    assert pts["t"] == 4 and pts["out_spot"] == 15.0
    assert pts["at_out"] == o.at_clock(days[4], o.session_minutes(days[4]))
    nxt = s.trade_points(days, 1, s.ENTRIES[1], sf, day_open, day_close)
    assert nxt["i"] == 2 and nxt["spot"] == 3.0 and nxt["at_in"] == o.at_clock(days[2], 0) and nxt["out_spot"] == 15.0
    assert s.trade_points(days, 3, s.ENTRIES[0], sf, day_open, day_close) is None       # no 3rd session after it held
    sf.entry[1] = np.nan
    assert s.trade_points(days, 1, s.ENTRIES[0], sf, day_open, day_close) is None       # no 15:15 bar: no trade


def test_one_symbol_prices_the_call_at_the_1515_open_on_that_sessions_iv(tmp_path, monkeypatch):
    days, day = [], date(2024, 1, 1)
    while len(days) < 40:
        if day.weekday() < 5 and shared.session.load().special_session(day) is None:
            days.append(day)
        day += timedelta(days=1)
    bars = [b for d in days for b in day_bars(d)]
    daily = [Bar(datetime(d.year, d.month, d.day, tzinfo=IST), 0.0, 74.5, -0.5, 74.25, 750.0) for d in days]
    seen = []
    ivs = [0.1 + k / 1000 for k in range(len(days))]
    monkeypatch.setattr(o, "model_inputs", lambda *a: (ivs, [[date(2024, 6, 27)]] * len(days), [1.0] * len(days), None, lambda d, e: 1))
    monkeypatch.setattr(s, "call_of", lambda pricing, spot, out_spot, at_in, at_out, expiry, step, iv_in, iv_out, lot: seen.append((spot, out_spot, at_in, iv_in, iv_out)) or (1.0, 100.0, 1000.0, 0.5))
    target = tmp_path / "x.npz"
    signal_days = {days[25].isoformat()}
    s.build_symbol("X", "X", None, None, bars, daily, signal_days, days, shared.session.load(), target)
    with np.load(target) as held:
        assert held["rupees"][0][25] == 100.0 and np.isnan(held["rupees"][0][24])
    spot, out_spot, at_in, iv_in, iv_out = seen[0]
    assert spot == 72.0 and out_spot == 74.25 and at_in == datetime(days[25].year, days[25].month, days[25].day, 15, 15, tzinfo=IST)
    assert iv_in == ivs[25] and iv_out == ivs[28]
    assert seen[1][0] == 0.0 and seen[1][3] == ivs[26]      # next open beside it: the next session's first open, as development


def test_one_symbol_writes_its_verdict_trades_in_the_eod_layer_shape(tmp_path, monkeypatch):
    """T-3238 follow-up: a signal's 15:15 trade is written as the REAL_OPTION_EOD layer's input row (contract, lot, horizon end,
    MODELLED net) and the report folder collects every symbol's rows into one trades.jsonl."""
    from backtest.tools import fo_eod_layer as layer
    days, day = [], date(2024, 1, 1)
    while len(days) < 40:
        if day.weekday() < 5 and shared.session.load().special_session(day) is None:
            days.append(day)
        day += timedelta(days=1)
    bars = [b for d in days for b in day_bars(d)]
    daily = [Bar(datetime(d.year, d.month, d.day, tzinfo=IST), 0.0, 74.5, -0.5, 74.25, 750.0) for d in days]
    monkeypatch.setattr(o, "model_inputs", lambda *a: ([0.2] * len(days), [[date(2024, 6, 27)]] * len(days), [5.0] * len(days), None, lambda d, e: 250))
    monkeypatch.setattr(s, "call_of", lambda *a: (1.0, 321.5, 1000.0, 0.5))
    monkeypatch.setattr(mc, "rule_mask", lambda facts, conds: np.ones(len(next(iter(facts.values()))), dtype=bool))
    monkeypatch.setattr(mc, "contract_of", lambda *a: date(2024, 6, 27))
    folder = tmp_path / "development" / "t"
    folder.mkdir(parents=True)
    s.build_symbol("X", "X", None, None, bars, daily, {days[25].isoformat()}, days, shared.session.load(), folder / "X.npz")
    rows = [json.loads(line) for line in s.collect_trades(folder).read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1 and layer.day_horizon(rows[0])
    r = rows[0]
    assert (r["symbol"], r["session"], r["horizon_end"], r["expiry"]) == ("X", days[25].isoformat(), days[28].isoformat(), "2024-06-27")
    assert (r["strike"], r["quantity"], r["net_rupees"], r["side"], r["horizon_sessions"]) == (70.0, 250, 321.5, "CE", s.HOLD)


# ------------------------------------------------------------------------------------------------- the pass lines

def test_the_three_lines_and_one_at_a_time():
    G, S = 30, 4
    net = np.full((G, S), -5.0, dtype=np.float32)
    rupees = np.full((G, S), -100.0, dtype=np.float32)
    money = np.full((G, S), 1000.0, dtype=np.float32)
    signal = np.zeros((G, S), dtype=bool)
    rng = np.random.default_rng(1)
    for g in range(0, G, 2):
        signal[g, 0] = True
        net[g, 0] = 40.0 + rng.normal()
        rupees[g, 0] = 400.0 + rng.normal()
    years = np.full(G, 2020)
    got = s.lines(signal, net, rupees, money, years, s.ENTRIES[0])
    assert got["trades"] == 15 and got["rupees_less_benchmark"] > 0 and got["difference_t"] >= 2
    assert got["one_at_a_time"]["trades"] == 8          # every other day, held 3 sessions: one in each 4
    assert got["verdict"]["passes"]
    rupees[signal] = 150.0                               # above 0 before the benchmark, under it after
    assert not s.lines(signal, net, rupees, money, years, s.ENTRIES[0])["verdict"]["rupees_after_benchmark"]


# ------------------------------------------------------------------------------------------------- the one holdout read

@pytest.fixture
def contract(tmp_path, monkeypatch):
    """An approved copy of the pre-registration (another digest and study id), a passing development record of it, a work
    folder, and an empty holdout ledger of this test only (T-3619): the committed ledger holds the real T-3212 read,
    spent for a machine-wide work folder, and its row must never decide what a test copy may do."""
    monkeypatch.setattr(holdout_once, "LEDGER", tmp_path / "holdout_spent.jsonl")
    text = s.PREREG.read_text(encoding="utf-8")
    prereg = tmp_path / "prereg.json"
    data = json.loads(text)
    data["owner_approval"] = "owner, 12 Nov 2026: 'Yes, run it' (test copy)"
    data["id"] = f"{data['id']} (test copy {tmp_path.name})"
    prereg.write_text(json.dumps(data), encoding="utf-8")
    record = tmp_path / "development.json"
    record.write_text(json.dumps({"mode": "development", "prereg_digest": holdout_once.digest(prereg), "verdict": {"passes": True}, "entries": {}}), encoding="utf-8")
    return prereg, record, tmp_path / "work"


def ledger_digests() -> list[str]:
    return [r.get("digest") for r in holdout_once.ledger_rows(holdout_once.LEDGER)]


def test_a_pending_approval_refuses(contract):
    prereg, record, work = contract
    data = json.loads(prereg.read_text(encoding="utf-8"))
    data["owner_approval"] = "PENDING. No read happens until ..."
    prereg.write_text(json.dumps(data), encoding="utf-8")
    record.write_text(json.dumps({"mode": "development", "prereg_digest": holdout_once.digest(prereg), "verdict": {"passes": True}}), encoding="utf-8")
    before = ledger_digests()
    with pytest.raises(s.Refused, match="owner_approval"):
        s.spend(work, prereg, record)
    assert ledger_digests() == before


def test_no_development_record_refuses(contract):
    prereg, record, work = contract
    record.unlink()
    with pytest.raises(s.Refused, match="no recorded development"):
        s.spend(work, prereg, record)
    assert holdout_once.digest(prereg) not in ledger_digests()


def test_a_development_record_of_another_digest_refuses(contract):
    prereg, record, work = contract
    record.write_text(json.dumps({"mode": "development", "prereg_digest": holdout_once.digest(s.PREREG), "verdict": {"passes": True}}), encoding="utf-8")
    with pytest.raises(s.Refused, match="not this pre-registration"):
        s.spend(work, prereg, record)
    assert holdout_once.digest(prereg) not in ledger_digests()


def test_a_failed_development_refuses(contract):
    prereg, record, work = contract
    record.write_text(json.dumps({"mode": "development", "prereg_digest": holdout_once.digest(prereg), "verdict": {"passes": False}}), encoding="utf-8")
    with pytest.raises(s.Refused, match="did not pass"):
        s.spend(work, prereg, record)
    assert holdout_once.digest(prereg) not in ledger_digests()


def test_a_spent_holdout_refuses_and_is_never_spent_twice(contract):
    prereg, record, work = contract
    key = s.spend(work, prereg, record)
    assert key == holdout_once.digest(prereg) and ledger_digests().count(key) == 1
    with pytest.raises(s.Refused, match="already spent"):
        s.spend(work, prereg, record)
    with pytest.raises(s.Refused, match="already spent"):
        s.spend(work.parent / "other", prereg, record)     # another work folder: the ledger still knows it
    assert ledger_digests().count(key) == 1


def test_an_unwritable_ledger_spends_nothing(contract, monkeypatch, tmp_path):
    prereg, record, work = contract
    monkeypatch.setattr(holdout_once, "LEDGER", tmp_path)       # a folder: cannot be appended to
    with pytest.raises(holdout_once.LedgerNotWritable):
        s.spend(work, prereg, record)
    assert not (work / "holdout").exists()


def test_the_holdout_is_spent_before_any_data_is_opened(contract, monkeypatch):
    prereg, record, work = contract
    monkeypatch.setattr(s, "PREREG", prereg)
    opened = []

    def load_context(data):
        assert holdout_once.marker(prereg, work / "holdout").exists(), "holdout data opened before the spent row"
        opened.append(data)
        raise RuntimeError("stop")
    monkeypatch.setattr(o, "load_context", load_context)
    with pytest.raises(s.Refused, match="not spent"):
        s.run_build("holdout", work, work, None)
    assert not opened
    with pytest.raises(s.Refused, match="not spent"):
        s.report("holdout", work, prereg, record)
    s.spend(work, prereg, record)
    with pytest.raises(RuntimeError, match="stop"):
        s.run_build("holdout", work, work, None)
    assert opened
    with pytest.raises(s.Refused, match="spent for"):
        s.run_build("holdout", work, work.parent / "elsewhere", None)
    (work / "holdout").mkdir(exist_ok=True)
    (work / "holdout" / "report.json").write_text("{}", encoding="utf-8")
    with pytest.raises(s.Refused, match="one read is done"):
        s.run_build("holdout", work, work, None)
