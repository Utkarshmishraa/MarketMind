"""T-4244 (owner 19 Nov 2026, System page: "I don't see any useful information in here and don't understand what those
numbers mean"): the served facts behind the rebuilt 'Collector and coverage' and 'Lane now' cards. Fails on the old code:
the lane's reasons were the top five with no total of candidates, no share, no limit and no usual count; the collector
block carried neither the plan (how many contracts are planned, how many are left out and why), the indexes' own
state, nor the stocks' stored minute bars. Every row is SIMULATED; a fixed clock, a temporary store, no collector.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from ideas.ideas.store import IdeaStore
from ideas.system_view import strategies as st
from shared.contracts.ideas_params import load_params

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 11, 19, 19, 0, tzinfo=IST)
TODAY = "2026-11-19"


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _log(store, trigger, state, check=None, *, session=TODAY, minute=0):
    at = (datetime(2026, 11, 19, 9, 30, tzinfo=IST) + timedelta(minutes=minute)).isoformat()
    with store.connect() as conn:
        conn.execute("INSERT INTO option_lane_log (mode, session, trigger_id, state, failed_check, words, source, family,"
                     " symbol, side, level, bar_close_at, fired_at, delay_s, work_s, tradingsymbol, quote_json,"
                     " levels_json, idea_id, event_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     ("LIVE", session, trigger, state, check, "", "watchlist", "WATCH", "NIFTY", "CE", None, at, at, 1.0,
                      0.1, None, json.dumps({"audit": {"scenario": None, "regime": {"state": "uptrend"}}}), "{}", None,
                      None))


def _day(store, session, alerts, refused):
    for i in range(alerts):
        _log(store, f"{session}-a{i}", "ALERTED", session=session, minute=i)
    for i, check in enumerate(refused):
        _log(store, f"{session}-r{i}", "REFUSED", check, session=session, minute=100 + i)


def test_the_lane_block_counts_every_reason_with_its_share_of_all_candidates(store):
    _day(store, TODAY, 2, ["qualification"] * 4 + ["spread"] * 2 + ["oi", "price", "open_cap", "time"])
    _log(store, "retry", "RETRY", "price", minute=300)   # still being tried: a candidate, not a refusal
    block = st.lane_block(st.lane_rows(store, TODAY), TODAY, None, {"limits": {"max_half_spread_pct": 1.5}})
    assert (block["candidates"], block["alerts"], block["refused"], block["retrying"]) == (13, 2, 10, 1)
    # all six reasons, not the top five
    assert [(r["key"], r["count"], r["pct"]) for r in block["reasons"]] == [
        ("qualification", 4, 31), ("spread", 2, 15), ("oi", 1, 8), ("open_cap", 1, 8), ("price", 1, 8), ("time", 1, 8)]
    assert block["reasons"][0]["text"] == "setup did not qualify"
    assert block["limits"] == {"max_half_spread_pct": 1.5}


def test_the_usual_count_is_the_middle_of_the_earlier_sessions(store):
    for day, alerts in (("2026-11-12", 4), ("2026-11-13", 8), ("2026-11-16", 6)):
        _day(store, day, alerts, ["qualification"] * 2)
    _day(store, TODAY, 1, ["spread"])
    history = st.lane_history(store, TODAY)
    assert [(h["session"], h["alerts"], h["candidates"]) for h in history] == [
        ("2026-11-16", 6, 8), ("2026-11-13", 8, 10), ("2026-11-12", 4, 6)]   # today is not part of its own usual
    block = st.lane_block(st.lane_rows(store, TODAY), TODAY, history, None)
    assert block["usual"] == {"sessions": 3, "alerts": 6.0, "low": 4, "high": 8, "candidates": 8.0}
    assert st.lane_block(st.lane_rows(store, TODAY), TODAY, [], None)["usual"] is None   # no earlier session: none claimed


def test_a_lane_log_that_could_not_be_read_says_so_in_the_lane_block():
    block = st.lane_block(st.Failed("OperationalError: locked"), TODAY, None, None)
    assert block["status"] == "unavailable" and "locked" in block["reason"]


def test_the_limits_a_refusal_quotes_are_the_lanes_own_settings():
    from ideas.ideas.option_lane import check
    cfg = check.settings(load_params())
    limits = st.lane_cap()["limits"]
    assert limits["max_half_spread_pct"] <= cfg["max_half_spread_pct"]
    assert limits["min_oi_lots"] >= cfg["min_oi_lots"]
    assert (limits["min_volume_lots"], limits["quote_max_age_s"], limits["min_minutes_left"], limits["max_open_alerts"]) \
        == (cfg["min_volume_lots"], cfg["quote_max_age_s"], cfg["min_minutes_left"], cfg["max_open_alerts"])


def _engine(**over):
    cov = {"intended": 49762, "planned": 8700, "subscribed": 0, "received": 0, "not_subscribed": 49762,
           "subscribed_pct": 0.0, "gap_groups": 1386,
           "by_kind": {"FUT": {"intended": 676}, "OPT": {"intended": 49086}},
           "tiers": {"wings": {"not_planned": 2196}, "futures": {"not_planned": 222}, "other_options": {"not_planned": 38641},
                     "index_near_atm": {"not_planned": 0}},
           "rotation": {"today": 435, "pool": 41494, "subscribed": 0, "seen": 0, "never_rotated": 39886,
                        "cycle_sessions": 96, "oldest_day": "2026-11-14", "slots": 435}}
    engine = {"ws": {"state": "idle", "reconnects_today": 0}, "market_data_state": "SESSION_CLOSED",
              "symbols": {"subscribed": 230, "ticking": 0, "seen": 0, "gap_open": 0, "gap_sample": ["X"]},
              "index_feed": {"indices": [{"symbol": "NIFTY 50", "state": "not_judged", "last_tick": "15:29:58"},
                                         {"symbol": "SENSEX", "state": "silent", "last_tick": "11:14:02", "since": "11:14"}]},
              "raw_capture": {"level": "ok", "word": "Market closed", "text": "nothing is expected", "coverage": cov}}
    engine.update(over)
    return engine


def test_the_collector_block_serves_the_plan_the_left_out_contracts_and_the_indexes():
    held = {"NIFTY": {"2026-11-18": 1, "2026-11-19": 1}, "SENSEX": {"2026-11-19": 1}}
    block = st.collector_block(_engine(), None, "closed", None, held)
    cov = block["coverage"]
    assert (cov["planned"], cov["by_kind"]) == (8700, {"options": 49086, "futures": 676})
    assert cov["not_planned"] == {"wings": 2196, "futures": 222, "other_options": 38641}
    assert cov["rotation"]["oldest_day"] == "2026-11-14"
    idx = block["indexes"]
    assert (idx["total"], idx["judged"], idx["stored_read"]) == (9, True, True)
    nifty = next(r for r in idx["rows"] if r["label"] == "NIFTY 50")
    assert (nifty["last_tick"], nifty["newest_day"]) == ("15:29:58", "2026-11-19")
    sensex = next(r for r in idx["rows"] if r["label"] == "SENSEX")
    assert (sensex["state"], sensex["since"]) == ("silent", "11:14")
    assert next(r for r in idx["rows"] if r["label"] == "Bank NIFTY")["state"] is None   # not in the feed: said as unknown
    assert block["symbols"] == {"subscribed": 230, "ticking": 0, "seen": 0, "gap_open": 0}   # the sample list is not served


def test_a_resting_collector_still_names_the_indexes_stored_on_disk():
    block = st.collector_block(None, "collector resting", "closed", "Collector resting until the morning start",
                               {"NIFTY": {"2026-11-19": 1}})
    assert block["word"] == "Resting" and block["indexes"]["judged"] is False
    assert next(r for r in block["indexes"]["rows"] if r["label"] == "NIFTY 50")["newest_day"] == "2026-11-19"


def test_stock_bars_count_the_stocks_that_have_the_day_against_the_day_before(tmp_path):
    base = tmp_path / "market_minds" / "bars_1m"
    for name, days in {"RELIANCE": ("2026-11-18", "2026-11-19"), "TCS": ("2026-11-18", "2026-11-19"), "INFY": ("2026-11-18",),
                       "NIFTY_50": ("2026-11-18", "2026-11-19")}.items():   # an index spot is not a stock
        for day in days:
            (base / f"symbol={name}" / f"date={day}").mkdir(parents=True)
    assert st.stock_bars(tmp_path, "2026-11-19", "2026-11-18") == {"day": "2026-11-19", "have": 2, "usual": 3,
                                                                  "previous": "2026-11-18"}
    assert st.stock_bars(tmp_path / "missing", "2026-11-19", "2026-11-18") is None
    assert st.stock_bars(None, "2026-11-19", None) is None


def test_the_body_carries_the_lane_block_and_the_stock_bars(store):
    _day(store, TODAY, 1, ["spread"])
    body = st.build(NOW, phase="closed", engine=_engine(), engine_error=None, resting=None, session=TODAY,
                    rows=st.lane_rows(store, TODAY), open_rows=[], book=None, registry_entries={"strategies": [], "experiments": []},
                    lane={"cap": 3, "index_roots": (), "limits": {"max_half_spread_pct": 1.5}},
                    indices={"NIFTY": {"2026-11-19": 1}}, bars={"day": TODAY, "have": 221, "usual": 221, "previous": "x"},
                    history=[])
    assert body["lane"]["candidates"] == 2 and body["lane"]["limits"]["max_half_spread_pct"] == 1.5
    assert body["collector"]["stock_bars"]["have"] == 221
    assert body["collector"]["indexes"]["rows"][0]["newest_day"] == "2026-11-19"
