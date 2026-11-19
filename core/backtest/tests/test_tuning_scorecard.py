"""Owner 12 Nov 2026: the session scorecard (alerts, T1 / stopped / time + / time - / open, base and stress, split by
scenario, regime and family) and the tuning loop (quality filters, alerts-a-day cap, walk-forward picks on past days
only, the holdout proposal bar). Mocked rows and trades, fixed dates; no store, no Kite, SIMULATED. Fails on the code
before: neither module existed."""
from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path

from backtest.research import scorecard as sc
from backtest.research import tuning as tu


# ---- scorecard ------------------------------------------------------------------------------------------------------
class FakeStore:
    mode = "LIVE"

    def __init__(self, rows):
        self.rows = rows

    @contextmanager
    def connect(self):
        rows = self.rows

        class Conn:
            def execute(self, sql, args):
                assert "state='ALERTED'" in sql and args == ("LIVE", "2026-11-11")
                return type("Cur", (), {"fetchall": lambda _self: rows})()
        yield Conn()


def lane_row(tid, idea, family="LANE", source="watchlist", regime="uptrend", scenario="B1", state_twice=False):
    quote = {"lot_size": 125, "audit": {"regime": {"state": regime}, "scenario": {"id": scenario}}}
    levels = {"entry": 12.5, "stop": 10.0, "targets": [15.0, 17.5]}
    return (tid, idea, "ABB", "CE", family, source, "ABB26NOV6800CE", "2026-11-11T10:15:00+05:30",
            "2026-11-11T10:15:08+05:30", json.dumps(quote), json.dumps(levels))


def test_lane_alerts_read_levels_regime_and_scenario_once_per_trigger():
    rows = [lane_row("t1", "i1"), lane_row("t1", "i1"), lane_row("t2", "i2", regime="sideways", scenario="R")]
    got = sc.lane_alerts(FakeStore(rows), "2026-11-11")
    assert [a["trigger_id"] for a in got] == ["t1", "t2"]
    assert got[0]["entry"] == 12.5 and got[0]["t1"] == 15.0 and got[0]["lot"] == 125
    assert (got[1]["regime"], got[1]["scenario"]) == ("sideways", "R")


def test_paper_outcomes_t1_first_then_stop_then_time_by_sign_and_open():
    assert sc.outcome_of_ledger({"status": "OPEN"}) == sc.OPEN
    assert sc.outcome_of_ledger({"status": "CLOSED", "outcome": "T1_BEFORE_STOP", "exit_type": "TRAILING_STOP_HIT"}) == sc.T1
    assert sc.outcome_of_ledger({"status": "CLOSED", "outcome": "STOP_FIRST", "exit_type": "STOP_HIT"}) == sc.STOPPED
    assert sc.outcome_of_ledger({"status": "CLOSED", "exit_type": "TIME_EXIT", "net_rupees_1_lot": 50}) == sc.TIME_POS
    assert sc.outcome_of_ledger({"status": "CLOSED", "exit_type": "TIME_EXIT", "net_rupees_1_lot": -5}) == sc.TIME_NEG
    assert sc.outcome_of_ledger(None) == sc.UNKNOWN
    today = {"rows": [{"idea_id": "a", "state": "closed", "targets_hit": 1, "exit": {"type": "TRAILING_STOP_HIT"},
                       "result": {"net_rupees": 900.0}},
                      {"idea_id": "b", "state": "closed", "targets_hit": 0, "exit": {"type": "TRAILING_STOP_HIT"},
                       "result": {"net_rupees": -300.0}},
                      {"idea_id": "c", "state": "in_trade", "open": {"net_rupees": 40.0}}]}
    assert sc.paper_from_today(today) == {"a": (sc.T1, 900.0), "b": (sc.STOPPED, -300.0), "c": (sc.OPEN, 40.0)}


def test_the_card_counts_each_outcome_and_splits_by_scenario_regime_and_family():
    alerts = sc.lane_alerts(FakeStore([lane_row("t1", "i1"), lane_row("t2", "i2", regime="sideways", scenario="R"),
                                       lane_row("t3", "i3", family="MY_X", source="my_strategy")]), "2026-11-11")
    paper = {"i1": (sc.T1, 300.0), "i2": (sc.STOPPED, -310.0), "i3": (sc.OPEN, 20.0)}
    sims = {"t1": {"base": {"net": 250.0}, "stress": {"net": 100.0}},
            "t2": {"base": {"net": -330.0}, "stress": {"net": -400.0}},
            "t3": {"base": {"net": None, "result": "DATA_UNAVAILABLE"}, "stress": {"net": None}}}
    card = sc.build(alerts, paper, sims, "2026-11-11")
    t = card["totals"]
    assert (t["alerts"], t[sc.T1], t[sc.STOPPED], t[sc.OPEN]) == (3, 1, 1, 1)
    assert t["paper_net"] == -10.0                       # open trades are never booked
    assert t["base"] == {"net": -80.0, "judged": 2, "win": 0.5, "hold_pending": 0} and t["stress"]["net"] == -300.0
    assert set(card["splits"]["scenario"]) == {"B1", "R", "My strategy"}
    assert card["splits"]["regime"]["sideways"]["stress"]["net"] == -400.0
    assert set(card["splits"]["family"]) == {"LANE", "MY_X"}


def test_t3746_the_card_splits_index_options_from_stock_options_and_reads_an_old_card_the_same_way():
    """T-3746 (2): the track record by kind of option. ABB is a stock; NIFTY and BANKNIFTY are indices. A card written
    before the split has no kind on its rows: the split reads it from each row's underlying. Fails on the old code: no
    such split."""
    def row(tid, idea, symbol):
        base = lane_row(tid, idea)
        return base[:2] + (symbol,) + base[3:]
    alerts = sc.lane_alerts(FakeStore([row("t1", "i1", "ABB"), row("t2", "i2", "NIFTY"), row("t3", "i3", "BANKNIFTY")]), "2026-11-11")
    paper = {"i1": (sc.T1, 300.0), "i2": (sc.STOPPED, -310.0), "i3": (sc.STOPPED, -120.0)}
    card = sc.build(alerts, paper, {}, "2026-11-11")
    kinds = card["splits"]["kind"]
    assert set(kinds) == {sc.INDEX_OPTIONS, sc.STOCK_OPTIONS}
    assert (kinds[sc.INDEX_OPTIONS]["alerts"], kinds[sc.INDEX_OPTIONS][sc.STOPPED], kinds[sc.INDEX_OPTIONS]["paper_net"]) == (2, 2, -430.0)
    assert (kinds[sc.STOCK_OPTIONS]["alerts"], kinds[sc.STOCK_OPTIONS][sc.T1], kinds[sc.STOCK_OPTIONS]["paper_net"]) == (1, 1, 300.0)
    old_rows = [{k: v for k, v in r.items() if k != "kind"} for r in card["rows"]]   # a stored card of before this split
    assert sc.summarise(old_rows)["splits"]["kind"].keys() == kinds.keys()
    assert sc.kind_of("") is None and sc.summarise([{"outcome": sc.OPEN}])["splits"]["kind"].keys() == {"unknown"}


def test_the_ledger_is_read_live_rows_of_the_session_only(tmp_path):
    from shared.observability.sqlite_pool import pooled_connection
    path = tmp_path / "ledger.sqlite3"
    assert sc.paper_from_ledger(path, "2026-11-11") == {}                      # no file yet: nothing, never a failure
    with pooled_connection(path) as conn:
        conn.execute("CREATE TABLE paper_ledger (idea_id TEXT, session TEXT, provenance TEXT, status TEXT, outcome TEXT,"
                      " exit_type TEXT, net_rupees_1_lot REAL, gross_rupees_1_lot REAL)")
        conn.executemany("INSERT INTO paper_ledger VALUES (?,?,?,?,?,?,?,?)", [
            ("a", "2026-11-11", "LIVE", "CLOSED", "STOP_FIRST", "STOP_HIT", -500.0, -450.0),
            ("b", "2026-11-11", "REPLAY", "CLOSED", "T1_BEFORE_STOP", "TARGET_HIT", 900.0, 950.0),
            ("c", "2026-11-10", "LIVE", "OPEN", None, None, None, None)])
    assert sc.paper_from_ledger(path, "2026-11-11") == {"a": (sc.STOPPED, -500.0)}


def test_the_card_is_written_one_file_per_session(tmp_path):
    card = sc.build([], {}, {}, "2026-11-11")
    path = sc.write(card, tmp_path)
    assert path.name == "2026-11-11.json" and json.loads(path.read_text())["totals"]["alerts"] == 0
    sc.write(card, tmp_path)                             # a rerun replaces the same session's file
    assert [p.name for p in tmp_path.iterdir()] == ["2026-11-11.json"]


def test_the_scorecard_adds_one_registry_row(tmp_path):
    card = sc.build([], {}, {}, "2026-11-11")
    p = sc.register(card, tmp_path / "2026-11-11.json", base=tmp_path / "reg")
    entry = json.loads(Path(p).read_text())
    assert entry["name"] == "session-scorecard-2026-11-11" and entry["status"] == "OK"


def test_tick_from_the_master_else_the_nse_rule_on_the_strike():
    assert sc.tick_of("IDEA26NOV10CE", "IDEA", 0.01)[0] == 0.01
    assert sc.tick_of("IDEA26NOV10CE", "IDEA")[0] == 0.01               # strike under Rs 250 (NSE/FAOP/70382)
    assert sc.tick_of("ABB26NOV6800CE", "ABB")[0] == 0.05
    assert sc.tick_of("NIFTY2611725600CE", "NIFTY")[0] == 0.05


# ---- tuning ---------------------------------------------------------------------------------------------------------
def test_quality_filters_judge_only_what_was_recorded():
    row = {"entry": 3.0, "tick": 0.05, "half_spread_pct": None, "oi_lots": 150.0}
    assert not tu.quality_ok(row, tu.Quality(min_premium=10))
    assert not tu.quality_ok(row, tu.Quality(max_tick_pct=0.5))            # 0.05 / 3 = 1.7 %
    assert tu.quality_ok({**row, "tick": 0.01}, tu.Quality(max_tick_pct=0.5))
    assert tu.quality_ok(row, tu.Quality(max_half_spread_pct=0.5))         # spread not recorded: not judged
    assert not tu.quality_ok(row, tu.Quality(min_oi_lots=500))
    mine = {**row, "entry": 50.0, "source": "my_strategy"}
    assert tu.quality_ok(mine, tu.Quality()) and not tu.quality_ok(mine, tu.Quality(my_strategies=False))


class Always:
    name = "every trigger"

    def passes(self, row):
        return True


def trade(day, minute, net_base, net_stress):
    return {"session": day, "bar_close_at": f"{day}T10:{minute:02d}:00+05:30", "symbol": f"S{minute}", "side": "CE",
            "entry": 50.0, "tick": 0.05, "half_spread_pct": 0.5, "oi_lots": 1000.0,
            "sim": {(m, e): {"net": n} for m, n in (("base", net_base), ("stress", net_stress)) for e in tu.EXITS}}


def test_the_day_cap_keeps_the_first_alerts_of_each_day():
    days = ["2026-11-02", "2026-11-03"]
    rows = [trade(days[0], m, 10, 5) for m in range(4)] + [trade(days[1], m, -10, -20) for m in range(3)]
    book = tu.Book(rows, days)
    pd = book.per_day(tu.Candidate(Always(), tu.Quality(), "plan", 2, "k"))
    assert list(pd["alerts"]) == [2, 2] and list(pd["stress"]) == [10, -40]
    assert list(book.per_day(tu.Candidate(Always(), tu.Quality(), "plan", None, "k2"))["alerts"]) == [4, 3]


def test_walk_forward_picks_on_past_days_only():
    days = [f"2026-11-0{d}" for d in range(2, 9)]

    class OnDays:
        def __init__(self, name, good):
            self.name, self.good = name, set(good)

        def passes(self, row):
            return True if self.good == {"all"} else row["session"] in self.good

    rows = [{**trade(d, 0, 100, 100 if i < 5 else -500), "session": d} for i, d in enumerate(days)]
    good_early = OnDays("early", ["all"])
    cands = [tu.Candidate(good_early, tu.Quality(), "plan", None, "a")]
    book = tu.Book(rows, days)
    cache = {c.key: book.per_day(c) for c in cands}
    folds = tu.walk_forward(book, cands, cache, list(range(len(days))), first_train=5)
    assert [f["test_day"] for f in folds] == days[5:]
    assert all(f["train"]["days"] == 5 + i for i, f in enumerate(folds))   # the test day is never in its train set
    assert folds[0]["test"]["stress"] == -500


def test_the_proposal_bar_needs_base_and_stress_positive_and_few_alerts():
    good = {"base": 10.0, "stress": 1.0, "a_day": 8.0}
    assert tu.passes(good)
    assert not tu.passes({**good, "stress": -1.0}) and not tu.passes({**good, "base": 0.0})
    assert not tu.passes({**good, "a_day": 30.0})


def test_each_session_is_priced_with_the_exit_plan_in_force_that_day(monkeypatch):
    """Owner 12 Nov 2026 (option_lane.exit_plan close, today's config): an 11 Nov session is re-priced to its 15:15 plan
    exit (its rows recorded "the F&O close" while the idea closed at the plan exit, or nothing); a later session follows
    what each alert recorded. Fails on the code before: every session took today's config (hold to the close)."""
    from datetime import datetime
    import option_charges
    from backtest.research import costs as research_costs, execution
    from backtest.sandbox import lane_outcome, ports
    from ideas.ideas.option_lane.audit import HOLD_TO_CLOSE_RULE
    assert lane_outcome.lane_exit_variant() == "close"
    seen = {}

    class Nothing:
        def __init__(self, *_a):
            pass

        def nfo(self):
            return []
    monkeypatch.setattr(ports, "RecordedBars", Nothing)
    monkeypatch.setattr(ports, "ReplayCatalogue", Nothing)
    monkeypatch.setattr(research_costs, "dated", lambda day, costs=None: ({}, {}))
    monkeypatch.setattr(option_charges, "friction_for", lambda *a: None)
    monkeypatch.setattr(lane_outcome, "session_bars", lambda *a: [])

    def exits(day):
        return (datetime(day.year, day.month, day.day, 15, 15).astimezone(),
                datetime(day.year, day.month, day.day, 15, 40).astimezone())
    monkeypatch.setattr(lane_outcome, "session_exits", exits)

    def simulate(**kw):
        seen[kw["symbol"]] = kw["exit_at"].strftime("%H:%M")
        return {"result": "TIME"}
    monkeypatch.setattr(execution, "simulate", simulate)

    def alert(name, day, time_exit):
        return {"trigger_id": name, "symbol": "ABB", "contract": name, "entry": 12.5, "stop": 10.0, "t1": 15.0,
                "lot": 125, "fired_at": f"{day}T10:15:08+05:30", "time_exit": time_exit}
    sc.simulate([alert("OLD_TEXT", "2026-11-11", {"rule": "the F&O close", "at": "2026-11-11T15:40:00+05:30"}),
                 alert("NOTHING", "2026-11-11", None)], "2026-11-11", Path("."), models=("base",))
    sc.simulate([alert("HELD", "2026-11-13", {"rule": HOLD_TO_CLOSE_RULE}),
                 alert("PLAN", "2026-11-13", {"rule": "the plan exit"}),
                 alert("LATER_NOTHING", "2026-11-13", None)], "2026-11-13", Path("."), models=("base",))
    assert seen == {"OLD_TEXT": "15:15", "NOTHING": "15:15", "HELD": "15:40", "PLAN": "15:15",
                    "LATER_NOTHING": "15:40"}
    rows = [(*lane_row("t1", "i1")[:10], json.dumps({"entry": 12.5, "stop": 10.0, "targets": [15.0],
                                                     "time_exit": {"rule": HOLD_TO_CLOSE_RULE}}))]
    assert sc.lane_alerts(FakeStore(rows), "2026-11-11")[0]["time_exit"] == {"rule": HOLD_TO_CLOSE_RULE}


# ---- T-3496: a fixed dated holdout window, read once per candidate set; every run counted in the trial ledger -----------
WINDOW = ("2026-11-16", "2026-11-18")


class Router:
    name = "regime router (live)"

    def passes(self, row):
        return row["minute"] % 2 == 0


def _night(days: list[str]) -> list[dict]:
    """A fixed lane matrix: three alerts a day, the even ones pass the live router; SIMULATED nets."""
    rows = []
    for i, d in enumerate(days):
        for m in range(3):
            rows.append({**trade(d, m, 40 - 10 * m + i, 20 - 10 * m + i), "minute": m, "source": "watchlist"})
    return rows


def test_t3496_two_nights_count_every_candidate_and_never_develop_on_the_window(tmp_path):
    """Review 13 Nov 2026: the newest 3 days were the holdout, so night 1's holdout became night 2's development, the
    live filters were picked from thousands of candidates and no run was counted. Fails on the old code: no ``tune``,
    no fixed window, no ledger row."""
    from backtest import trial_ledger as tl
    from backtest.splits import fixed_window_split
    ledger = tmp_path / "trials.jsonl"
    rules = [Router(), Always()]
    night1 = ["2026-11-10", "2026-11-11", "2026-11-12", "2026-11-13", "2026-11-16", "2026-11-17", "2026-11-18",
              "2026-11-19"]
    one = tu.tune(_night(night1), night1, rules, WINDOW, ledger, "2026-11-19", extras=False)["results"]
    per_night = len(tu.grid(rules))
    assert one["holdout"] == ["2026-11-16", "2026-11-17", "2026-11-18"] and one["holdout_state"] == tu.HOLDOUT_READ
    assert one["trials"]["this_run"] == per_night and one["trials"]["running_total"] == per_night
    night2 = night1 + ["2026-11-20", "2026-11-23"]
    two = tu.tune(_night(night2), night2, rules, WINDOW, ledger, "2026-11-23", extras=False)["results"]
    assert two["trials"]["running_total"] == 2 * per_night                 # the count grows by the night's candidates
    assert not set(one["holdout"]) & set(two["dev"])                       # night 1's holdout never in night 2's development
    assert "2026-11-19" in two["dev"] and "2026-11-23" in two["dev"]       # later days still feed the loop
    rows = tl.lane_rows(tl.read_rows(ledger))
    assert [r["lane_tries_total"] for r in rows] == [per_night, 2 * per_night]
    assert tl.one_try_count(runtime=ledger, challengers=None)["parts"]["lane_challenger"] == 2 * per_night
    old_rule = fixed_window_split(night2, *WINDOW)                         # the same split whatever the night
    assert old_rule["holdout"] == one["holdout"]


def test_t3496_the_window_is_read_once_per_candidate_set_and_only_when_complete(tmp_path):
    ledger = tmp_path / "trials.jsonl"
    rules = [Router(), Always()]
    open_days = ["2026-11-10", "2026-11-11", "2026-11-12", "2026-11-13", "2026-11-16", "2026-11-17"]
    early = tu.tune(_night(open_days), open_days, rules, WINDOW, ledger, extras=False)
    assert early["results"]["holdout_state"] == tu.HOLDOUT_OPEN                     # the window's last day is not in
    assert early["live"]["holdout"] is None and early["proposals"] == []            # nothing judged, nothing proposed
    assert {f["day"] for rows in early["results"]["daily"].values() for f in rows} <= set(early["results"]["dev"])
    days = open_days + ["2026-11-18", "2026-11-19"]
    first = tu.tune(_night(days), days, rules, WINDOW, ledger, extras=False)
    again = tu.tune(_night(days), days, rules, WINDOW, ledger, extras=False)
    assert first["results"]["holdout_state"] == tu.HOLDOUT_READ
    assert again["results"]["holdout_state"] == tu.HOLDOUT_SPENT                    # the same set is not read again
    assert again["live"]["holdout"] == first["live"]["holdout"]                     # its stored figures are shown
    md = tu.report(days, [{**r, "tick_basis": "x"} for r in _night(days)], again)
    assert "UNCALIBRATED: lane tuning tries so far" in md and "not read again" in md


def test_t3496_a_missing_or_reversed_window_never_falls_back_to_a_rolling_holdout():
    import pytest
    from backtest.splits import lane_holdout_window, load_validation
    assert lane_holdout_window() == tuple(str(load_validation()["lane_tuning"][k]) for k in ("holdout_from", "holdout_to"))
    for bad in ({}, {"lane_tuning": {"holdout_from": "2026-11-27", "holdout_to": "2026-11-16"}}):
        with pytest.raises(ValueError):
            lane_holdout_window(bad)


# ---- review C F-3 / F-9 (17 Nov 2026): the holdout PERIOD is read once, ever; passes need the multiple-testing correction ----
class Odd:
    name = "odd minutes"

    def passes(self, row):
        return row["minute"] % 2 == 1


DAYS = ["2026-11-10", "2026-11-11", "2026-11-12", "2026-11-13", "2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19"]


def test_a_new_leader_set_cannot_read_a_spent_period_again(tmp_path):
    """Fails on the old code: the spent key was the candidate SET, so a night with other leaders read the window again."""
    from backtest.core import holdout_once
    ledger = tmp_path / "trials.jsonl"
    first = tu.tune(_night(DAYS), DAYS, [Router(), Always()], WINDOW, ledger, "2026-11-19", extras=False)
    later = DAYS + ["2026-11-20"]
    second = tu.tune(_night(later), later, [Router(), Odd(), Always()], WINDOW, ledger, "2026-11-20", extras=False)
    assert first["results"]["holdout_state"] == tu.HOLDOUT_READ
    assert second["results"]["holdout_state"] == tu.HOLDOUT_SPENT
    new_keys = {s["key"] for s in second["ranked"][:tu.LEADERS]} - {s["key"] for s in first["ranked"][:tu.LEADERS]}
    assert new_keys and all(s["holdout"] is None and not s["passes"] for s in second["scored"] if s["key"] in new_keys)
    assert not {p["key"] for p in second["proposals"]} & new_keys            # nothing new is chosen on the spent period
    reads = holdout_once.window_reads(tu.period_name(WINDOW), ledger=tu.holdout_ledger(ledger))
    assert len(reads) == 1 and reads[0]["reader"] == tu.READER                # one read, recorded once
    words = tu.holdout_words(second["results"])
    assert "already read on 2026-11-19" in words and "declare a new untouched window" in words


def test_a_new_untouched_period_is_read_and_an_overlapping_one_is_refused(tmp_path):
    ledger = tmp_path / "trials.jsonl"
    tu.tune(_night(DAYS), DAYS, [Router(), Always()], WINDOW, ledger, "2026-11-19", extras=False)
    later = DAYS + ["2026-11-20", "2026-11-23", "2026-11-24", "2026-11-25"]
    overlap = tu.tune(_night(later), later, [Router(), Always()], ("2026-11-18", "2026-11-23"), ledger, extras=False)
    assert overlap["results"]["holdout_state"] == tu.HOLDOUT_SPENT
    fresh = tu.tune(_night(later), later, [Router(), Always()], ("2026-11-20", "2026-11-24"), ledger, extras=False)
    assert fresh["results"]["holdout_state"] == tu.HOLDOUT_READ


def test_the_live_settings_are_a_dated_candidate_and_judged_only_on_days_they_were_live(tmp_path):
    """Trading committee (17 Nov 2026): settings changed inside the window are a new candidate from their own first
    session; the window's earlier days are never out-of-sample for them. Fails on the code before: no candidate was
    recorded and the live rule was judged on every window day whatever its settings' age."""
    from backtest.core import holdout_once
    ledger = tmp_path / "trials.jsonl"
    holdout_once.record_candidate(tu.period_name(WINDOW), "cfg-a", WINDOW[0], "frozen at the window's start",
                                  ledger=tu.holdout_ledger(ledger))
    assert tu.register_live(WINDOW, "cfg-a", "2026-11-17", ledger)["from"] == "2026-11-16"     # kept, not re-dated
    changed = tu.register_live(WINDOW, "cfg-b", "2026-11-16", ledger)                          # changed after the 16th
    assert changed["from"] == "2026-11-17" and tu.register_live(WINDOW, "cfg-b", "2026-11-18", ledger) == changed
    out = tu.tune(_night(DAYS), DAYS, [Router(), Always()], WINDOW, ledger, "2026-11-19", extras=False,
                  live_config="cfg-b")["results"]
    assert out["live_settings"] == {"config": "cfg-b", "from": "2026-11-17", "holdout_days": ["2026-11-17", "2026-11-18"]}
    assert out["live"]["holdout"]["days"] == 2 and out["leaders"][0]["holdout"]["days"] == 3
    assert [c["config"] for c in out["window_candidates"]] == ["cfg-a", "cfg-b"]
    assert tu.lane_config_hash({"option_lane": {"a": 1}}) == tu.lane_config_hash({"option_lane": {"a": 1}}) \
        != tu.lane_config_hash({"option_lane": {"a": 2}})


def test_the_committed_ledger_freezes_the_settings_of_the_16_to_27_nov_window():
    from backtest.core import holdout_once
    rows = holdout_once.window_candidates("LANE_TUNING:2026-11-16:2026-11-27")
    assert rows and rows[0]["from"] == "2026-11-16" and rows[0]["config"] == "6b1b8a3f66ccaf0c"
    assert holdout_once.summary(rows=rows) == []                    # a candidate is never counted as a holdout read
    assert not holdout_once.window_spent("LANE_TUNING:2026-11-16:2026-11-27")


def test_a_positive_holdout_sum_does_not_pass_without_the_multiple_testing_correction(tmp_path):
    q, need = tu.corrected({"a": 0.01}, 1)
    assert q["a"] <= need                                   # one try: p 0.01 is enough
    q, need = tu.corrected({"a": 0.01}, 5000)
    assert q["a"] > need                                    # 5,000 tries counted: the same p is luck
    assert tu.day_p([10.0, 12.0, 11.0]) < 0.01 and tu.day_p([5.0]) is None
    out = tu.tune(_night(DAYS), DAYS, [Router(), Always()], WINDOW, tmp_path / "trials.jsonl", extras=False)
    judged = [s for s in out["scored"] if s["holdout"]]
    assert judged and all(s["holdout_q"] is not None for s in judged)
    for s in judged:   # a pass is never the positive sum alone
        assert s["passes"] == (s["eligible"] and tu.passes(s["holdout"]) and s["holdout_q"] <= need)
