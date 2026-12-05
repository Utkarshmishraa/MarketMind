"""MVP 028 (owner 11 Nov 2026): System > Strategies, one prepared part (system_view.strategies). Fails on the old code:
there was no strategies part (no view showed the scenarios, their switches and maturity, the lane's decisions by
scenario, the regime's last change, the collector's coverage gaps or the research registry together).

* "no opportunity" (data flowing, nothing qualified) is told apart from "data failure" (capture failing, prices not
  read, the regime not classified), and a lane log that could not be read is "could not tell", never "quiet";
* every scenario of the registry with its enabled flag, maturity, version and config hash; alerts and refusals by
  scenario with the top reasons in words; experimental against approved; open lane alerts against the lane's own
  open-alert cap, its slots and its refusals (T-3894);
* the research registry's results carry "post-initial-tuning comparison — not independent validation";
* a source that fails is that block's "could not be read" with the reason; the others still show.
Every row is SIMULATED; a fixed clock, a temporary store, no collector.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from ideas.ideas.option_lane.scenarios import registry as scenario_registry
from shared.contracts.ideas_params import load_params
from ideas.ideas.store import IdeaStore
from ideas.system_view import parts as parts_mod
from ideas.system_view import strategies as st

IST = timezone(timedelta(hours=5, minutes=30))   # fixture clock only (the code reads shared.session)
NOW = datetime(2026, 11, 6, 11, 0, tzinfo=IST)
TODAY = "2026-11-06"


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _log(store, trigger, state, check=None, *, source="watchlist", family="WATCH", scenario=None, regime=None,
         current=None, minute=0, words="", idea_id=None, session=TODAY, scenario_hash=None, symbol="NIFTY", side="CE"):
    at = (NOW.replace(hour=9, minute=30) + timedelta(minutes=minute)).isoformat()
    audit = {"scenario": {"id": scenario, "config_hash": scenario_hash} if scenario else None,
             "regime": {"state": regime, "current": current, "previous": None, "change_reason": "fixture"}}
    with store.connect() as conn:
        conn.execute("INSERT INTO option_lane_log (mode, session, trigger_id, state, failed_check, words, source, family,"
                     " symbol, side, level, bar_close_at, fired_at, delay_s, work_s, tradingsymbol, quote_json,"
                     " levels_json, idea_id, event_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     ("LIVE", session, trigger, state, check, words, source, family, symbol, side, None, at, at, 1.0,
                      0.1, None, json.dumps({"audit": audit}), "{}", idea_id, None))


def _engine(*, level="ok", word="Capturing", state="MARKET_DATA_LIVE", missing=0, gaps=()):
    return {"status": "READY", "market_data_state": state, "ws": {"state": "connected", "reconnects_today": 1},
            "last_tick_age_s": 0.4, "symbols": {"gap_open": 0},
            "raw_capture": {"level": level, "word": word, "text": "updates arriving", "checks": [],
                            "updates": {"last_update_age_s": 0.5},
                            "missing_minutes": {"count": missing, "sample": ["10:01"] * missing},
                            "coverage": {"intended": 5000, "subscribed": 4500, "received": 4300, "not_subscribed": 500,
                                         "subscribed_pct": 90.0, "gap_groups": len(gaps),
                                         "gaps": [{"underlying": u, "expiry": "2026-11-26", "kind": "OPT",
                                                   "not_subscribed": n} for u, n in gaps]}}}


def _book(on=()):
    params = load_params()
    for sid in on:
        params["option_lane"]["scenarios"]["entries"][sid]["enabled"] = True
    return scenario_registry.load(params)


def _registry():
    tuned = ["2026-10-23", "2026-10-26"]
    return {"strategies": [{"id": "lane-regime-router", "maturity": "APPROVED_LIVE", "regime": "any",
                            "scenario": "options lane", "config_hash": "225165d800cb", "version": 1,
                            "periods": {"tuned_on": tuned, "judged_on": tuned}}],
            "experiments": [{"name": "execution-portfolio", "recorded_at": "2026-11-11T16:42:27+00:00", "status": "OK",
                             "decision": "measure only", "validation": st.POST_TUNING_WORDS,
                             "results": {"router_base_plan": {"trades": 746, "total": 324993.47, "win": 0.55,
                                                              "pf": 1.42, "max_dd": 130405.29}, "report": "x.md"}}]}


def _build(store, *, phase="session", engine=None, engine_error=None, resting=None, book=None, entries=None, **over):
    rows = over.pop("rows", None)
    return st.build(NOW, phase=phase, engine=_engine() if engine is None else engine, engine_error=engine_error,
                    resting=resting, session=over.pop("session", TODAY),
                    rows=st.lane_rows(store, TODAY) if rows is None else rows,
                    open_rows=over.pop("open_rows", None) or st.open_lane_ideas(store),
                    book=_book() if book is None else book, registry_entries=_registry() if entries is None else entries,
                    lane=over.pop("lane", {"cap": 3, "index_roots": ("NIFTY", "BANKNIFTY")}))


def test_no_opportunity_is_data_flowing_and_nothing_qualified(store):
    _log(store, "t1", "REFUSED", "qualification", scenario="B1", regime="uptrend", minute=0)
    _log(store, "t2", "REFUSED", "spread", scenario="B1", regime="uptrend", minute=5)
    body = _build(store)
    assert body["verdict"]["word"] == "No opportunity" and body["verdict"]["kind"] == "quiet"
    assert "2 setup(s) judged, none qualified" in body["verdict"]["text"]
    b1 = next(r for r in body["scenarios"]["rows"] if r["id"] == "B1")
    assert (b1["alerts"], b1["refusals"], b1["data_refusals"]) == (0, 2, 0)
    assert {r["text"] for r in b1["top_reasons"]} == {"setup did not qualify", "spread too wide"}


def test_a_capture_failure_in_session_is_a_data_failure_never_a_quiet_market(store):
    body = _build(store, engine=_engine(level="act", word="Data failure"))
    assert body["verdict"]["word"] == "Data failure" and body["verdict"]["tone"] == "act"
    assert "collector" in body["verdict"]["text"]
    stale = _build(store, engine=_engine(state="DATA_STALE"))
    assert stale["verdict"]["word"] == "Data failure" and "stale" in stale["verdict"]["text"]
    silent = _build(store, engine={}, engine_error=None)   # answered, with nothing in it
    assert silent["verdict"]["word"] == "Data failure"


def test_a_collector_that_does_not_answer_in_session_is_a_data_failure_and_its_blocks_say_why(store):
    body = st.build(NOW, phase="session", engine=None, engine_error="ConnectError", resting=None, session=TODAY,
                    rows=[], open_rows=[], book=_book(), registry_entries=_registry())
    assert body["collector"] == {"status": "unavailable",
                                 "reason": "The collector could not be read: it did not answer (ConnectError)"}
    assert body["freshness"]["status"] == "unavailable" and "ConnectError" in body["freshness"]["reason"]
    assert body["verdict"]["word"] == "Data failure"
    assert body["scenarios"]["status"] == "ok"                      # the other blocks still show


def test_prices_not_read_and_an_unknown_regime_are_data_refusals(store):
    _log(store, "t1", "REFUSED", "price", scenario="B1", regime="uptrend", minute=0, words="Not alerted: price ...")
    _log(store, "t2", "REFUSED", "regime", regime="unknown", current=None, minute=5,
         words="Not alerted: NIFTY's regime is unknown")
    _log(store, "t3", "REFUSED", "qualification", scenario="B1", regime="uptrend", minute=6)
    body = _build(store, phase="closed")
    assert body["verdict"]["word"] == "Data failure" and body["verdict"]["data_refusals"] == 2
    other = body["scenarios"]["other"]
    assert other["data_refusals"] == 1 and other["top_reasons"] == [{"text": "NIFTY's regime could not be read",
                                                                    "count": 1}]


def test_alerts_and_refusals_by_scenario_one_decision_a_trigger(store):
    _log(store, "s1", "RETRY", "price", source="scenario", family="SCENARIO_B2", minute=1)
    _log(store, "s1", "ALERTED", None, source="scenario", family="SCENARIO_B2", regime="uptrend", current="uptrend",
         minute=2, idea_id="idea-1")
    _log(store, "s2", "REFUSED", "scenario_budget", source="scenario", family="SCENARIO_B2", minute=3)
    _log(store, "s3", "RETRY", "price", source="scenario", family="SCENARIO_R2", minute=4)
    body = _build(store, book=_book(on=("B2",)))
    b2 = next(r for r in body["scenarios"]["rows"] if r["id"] == "B2")
    assert (b2["alerts"], b2["refusals"], b2["retrying"]) == (1, 1, 0)   # the retry before its alert is not counted
    assert b2["top_reasons"] == [{"text": "the scenario's alerts for today were used", "count": 1}]
    assert next(r for r in body["scenarios"]["rows"] if r["id"] == "R2")["retrying"] == 1
    assert body["verdict"]["word"] == "Alerting"
    budgets = {b["id"]: b for b in body["capacity"]["budgets"]}
    assert budgets["B2"]["limit"] == 2 and not budgets["B2"]["full"]
    assert budgets["B2"]["most"] == {"root": "NIFTY", "side": "CE", "words": "NIFTY calls", "used": 1, "full": False}


def test_t3699_capacity_counts_each_index_and_side_with_the_scenario_name_never_a_sum(store):
    """T-3699: after T-3693 a scenario's budget is per underlying and side. Old behaviour: the card summed every root
    ("S3 today 2 of 2" read full while other indices had room) and showed the code, not the scenario's name."""
    for i, (root, side) in enumerate((("MIDCPNIFTY", "PE"), ("MIDCPNIFTY", "PE"), ("NIFTY", "PE"))):
        _log(store, f"s3-{i}", "ALERTED", None, source="scenario", family="SCENARIO_S3", minute=i, symbol=root, side=side)
    s3 = next(b for b in _build(store)["capacity"]["budgets"] if b["id"] == "S3")
    assert s3["name"] == "Bearish breakdown after consolidation"            # config/ideas.yaml option_lane entry name
    assert [(r["words"], r["used"], r["full"]) for r in s3["by"]] == [("MIDCPNIFTY puts", 2, True), ("NIFTY puts", 1, False)]
    assert s3["most"]["words"] == "MIDCPNIFTY puts" and s3["limit"] == 2 and s3["full"]
    assert "used" not in s3                                                  # no sum across indices
    s1 = next(b for b in _build(store)["capacity"]["budgets"] if b["id"] == "S1")
    assert s1["by"] == [] and s1["most"] is None and not s1["full"]


def test_t3710_a_coverage_gap_names_its_contract_group_in_plain_words(store):
    """T-3710: old behaviour: a bare 'Gap' row with 'SENSEX 2026-12-31 OPT: 466 not subscribed'."""
    engine = _engine(gaps=(("SENSEX", 466),))
    engine["raw_capture"]["coverage"]["gaps"][0]["expiry"] = "2026-12-31"
    gap = _build(store, engine=engine)["collector"]["gaps"][0]
    assert gap == {"label": "SENSEX 31 Dec options", "text": "SENSEX 31 Dec options: 466 not watched", "count": 466}
    engine["raw_capture"]["coverage"]["rotation"] = {"today": 435, "pool": 40653}
    assert _build(store, engine=engine)["collector"]["gaps"][0]["text"] == "SENSEX 31 Dec options: 466 not watched (rotating)"


def test_every_scenario_shows_its_switch_maturity_version_and_config_hash(store):
    body = _build(store, book=_book(on=("R1",)))
    rows = {r["id"]: r for r in body["scenarios"]["rows"]}
    assert set(rows) == {"B1", "R", "D", "B2", "B3", "S1", "S2A", "S2B", "S3", "R1", "R2", "R3", "T1"}
    assert set([r["id"] for r in body["scenarios"]["rows"]][:3]) == {"B1", "R", "D"}   # the live rules first
    for r in rows.values():
        assert r["version"] >= 1 and len(r["config_hash"]) == 12 and r["problem"] is None
    assert rows["B1"]["enabled"] and rows["B1"]["maturity"] == "Approved" and rows["B1"]["engine"] == "Live rule"
    assert rows["R1"]["enabled"] and rows["R1"]["maturity"] == "Experimental" and not rows["B2"]["enabled"]
    assert rows["T1"]["engine"] == "Transition policy"
    assert body["scenarios"]["baseline"]["matches"]
    groups = {g["maturity"]: g for g in body["maturity"]["groups"]}
    assert {x["id"] for x in groups["Approved"]["scenarios"]} == {"B1", "R"} and groups["Approved"]["on"] == 2
    # owner 16 Nov 2026: D, S1, S2A and S3 are on as well as the test's R1
    assert groups["Experimental"]["on"] == 5 and groups["Shadow-validated"]["scenarios"] == []


def test_the_regime_and_its_last_change_come_from_the_lanes_own_reads(store):
    _log(store, "a", "REFUSED", "qualification", scenario="R", regime="sideways", minute=0)
    _log(store, "b", "REFUSED", "qualification", scenario="B1", regime="uptrend", minute=20)
    _log(store, "c", "REFUSED", "scenario", source="scenario", family="SCENARIO_B2", regime="bullish_transition",
         current="uptrend", minute=25)
    regime = _build(store)["regime"]
    assert regime["word"] == "Bullish transition" and regime["current"] == "uptrend"
    assert regime["last_change"]["from"] == "Sideways" and regime["last_change"]["to"] == "Uptrend"
    assert regime["last_change"]["at"].startswith("2026-11-06T09:50")
    empty = st.regime_block([], TODAY, TODAY)
    assert empty["word"] == "Not read yet" and empty["state"] is None


def _idea(store, idea, symbol, status="ACTIVE", targets_hit=0, session=TODAY):
    with store.connect() as conn:
        conn.execute("INSERT INTO ideas (idea_id, mode, kind, symbol, side, family, horizon, status, opened_session,"
                     " entry_at, updated_at, payload_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (idea, "LIVE", "OPTION", symbol, "BUY", "SCENARIO_B2", "OPTION", status, session, None, None,
                      json.dumps({"targets_hit": targets_hit})))


def test_t3894_the_capacity_card_shows_the_cap_the_lane_enforces_its_slots_and_its_refusals(store):
    """Fails on the old code: capacity_block answered ``cap: None`` and "no open-position cap is set for the lane"
    while the lane refused alerts at ideas.yaml option_lane.max_open_alerts (3)."""
    _idea(store, "idea-1", "NIFTY")                   # an index alert: open, takes no slot
    _idea(store, "idea-2", "NIFTY", status="CLOSED")
    _idea(store, "idea-3", "SIMAAA")                  # 09:35 calls: one slot ...
    _idea(store, "idea-4", "SIMBBB")                  # ... shared with the same minute and side
    _idea(store, "idea-5", "SIMCCC")                  # 09:40 puts: a second slot
    _idea(store, "idea-6", "SIMDDD", targets_hit=1)   # reached its first target: its slot is free
    _idea(store, "idea-7", "SIMEEE", session="2026-11-05")   # held from an earlier session: open, no slot today
    log = lambda trig, idea, **kw: _log(store, trig, "ALERTED", None, source="scenario", family="SCENARIO_B2",  # noqa: E731
                                        idea_id=idea, **kw)
    log("s1", "idea-1"), log("s2", "idea-2", minute=1)
    log("s3", "idea-3", symbol="SIMAAA", minute=5), log("s4", "idea-4", symbol="SIMBBB", minute=5)
    log("s5", "idea-5", symbol="SIMCCC", side="PE", minute=10), log("s6", "idea-6", symbol="SIMDDD", minute=12)
    log("s7", "idea-7", symbol="SIMEEE", session="2026-11-05")
    _log(store, "s8", "REFUSED", "open_cap", symbol="SIMFFF", minute=14, words="Not alerted: 3 lane alerts still open")
    cap = _build(store)["capacity"]
    assert cap["cap"] == 3 and cap["open"] == 6
    assert cap["slots"] == {"taken": 2, "of": 3, "rows": [{"side": "CE", "words": "SIMAAA, SIMBBB calls", "alerts": 2},
                                                          {"side": "PE", "words": "SIMCCC puts", "alerts": 1}]}
    assert cap["cap_refusals"] == 1
    assert cap["cap_text"].startswith("at most 3 stock alerts open at once")
    assert "2 of 3 slots held now, 1 refused by the cap this session" in cap["cap_text"]
    assert "no open" not in cap["cap_text"]
    assert {"text": "NIFTY · scenario b2", "session": TODAY} in cap["open_rows"]
    body = _build(store)
    assert {"text": "the open-alert cap was full", "count": 1} in body["top_reasons"]   # in words, never 'open_cap'


def test_t3894_no_cap_is_said_only_when_none_is_set_and_an_unread_cap_says_so(store):
    none = _build(store, lane={"cap": None, "index_roots": ()})["capacity"]
    assert none["cap"] is None and none["slots"] is None and none["cap_text"] == "no open-alert cap is set for the lane"
    unread = _build(store, lane=st.Failed("option_lane settings could not be read"))["capacity"]
    assert unread["cap_known"] is False and "could not be read" in unread["cap_text"]
    assert "no open-alert cap" not in unread["cap_text"]


def test_t3894_the_cap_is_read_from_the_lanes_own_settings():
    from ideas.ideas.option_lane import check
    lane = st.lane_cap()
    assert lane["cap"] == check.settings(load_params())["max_open_alerts"]
    assert set(lane["index_roots"]) == set(check.settings(load_params())["index_roots"])


def test_research_results_carry_the_post_tuning_label_and_a_missing_registry_says_why(store, tmp_path, monkeypatch):
    perf = _build(store)["performance"]
    assert perf["label"] == "post-initial-tuning comparison — not independent validation"
    assert perf["strategies"][0]["validation"] == "tuned on 2 days, judged on 2"
    assert perf["experiments"][0]["validation"] == st.POST_TUNING_WORDS
    assert perf["experiments"][0]["results"] == [{"name": "router base plan", "trades": 746, "net": 324993.47,
                                                  "win": 0.55, "pf": 1.42, "max_drawdown": 130405.29}]
    with pytest.raises(FileNotFoundError):
        st.read_registry(tmp_path / "nowhere")
    monkeypatch.delenv("MM_RESEARCH_REGISTRY", raising=False)
    with pytest.raises(FileNotFoundError, match="not set on this service"):
        st.read_registry()
    # the registry's own write-once files (one JSON an entry), read as files, oldest first
    for kind, name, at in (("strategies", "b.json", "2026-11-10T23:59:00+05:30"), ("experiments", "a.json", "2026-11-11"),
                           ("experiments", "c.json", "2026-11-10")):
        (tmp_path / "reg" / kind).mkdir(parents=True, exist_ok=True)
        (tmp_path / "reg" / kind / name).write_text(json.dumps({"id": name, "name": name, "recorded_at": at}), "utf-8")
    monkeypatch.setenv("MM_RESEARCH_REGISTRY", str(tmp_path / "reg"))
    read = st.read_registry()
    assert [e["name"] for e in read["experiments"]] == ["c.json", "a.json"] and len(read["strategies"]) == 1
    gone = _build(store, entries=st.Failed("FileNotFoundError: no research registry at /x on this service"))["performance"]
    assert gone["status"] == "unavailable" and gone["reason"].startswith("The research registry could not be read:")
    assert gone["label"] == st.POST_TUNING_WORDS


def test_a_lane_log_that_cannot_be_read_is_could_not_tell_never_quiet(store):
    body = _build(store, rows=st.Failed("OperationalError: database is locked"))
    assert body["verdict"]["word"] == "Could not tell" and "database is locked" in body["verdict"]["text"]
    assert body["regime"]["status"] == "unavailable"
    assert all(r["decisions_read"] is False for r in body["scenarios"]["rows"])
    broken = _build(store, book=st.Failed("ScenarioConfigError: option_lane scenarios: a block"))
    assert broken["scenarios"]["reason"] == ("The scenario settings could not be read: "
                                            "ScenarioConfigError: option_lane scenarios: a block")


def test_off_market_reads_the_last_session_with_a_decision_labelled(store):
    _log(store, "y1", "REFUSED", "qualification", scenario="B1", regime="uptrend", session="2026-11-05")
    assert st.lane_session(store, TODAY) == "2026-11-05"
    rows = st.lane_rows(store, "2026-11-05")
    body = _build(store, phase="closed", session="2026-11-05", rows=rows,
                  resting="Collector resting until the morning start", engine={})
    assert body["session_is_today"] is False
    assert body["verdict"]["word"] == "Market closed" and "on 2026-11-05" in body["verdict"]["text"]


def test_the_strategies_part_is_a_local_part_of_its_own_view(store, monkeypatch):
    assert parts_mod.VIEWS["strategies"] == ("strategies",) and "strategies" in parts_mod.LOCAL
    monkeypatch.setattr(st, "collect", lambda s, now, **_: {"schema": st.SCHEMA, "store": s is store})
    prepared = parts_mod.system_parts(None, idea_store=store)
    answer = asyncio.run(prepared.view("strategies"))
    assert answer["parts"]["strategies"]["status"] == "AVAILABLE"
    assert answer["parts"]["strategies"]["body"] == {"schema": st.SCHEMA, "store": True}


def test_strategies_prefers_the_current_backtest_root_and_keeps_the_legacy_fallback(monkeypatch, tmp_path):
    current, legacy = tmp_path / "current", tmp_path / "legacy"
    monkeypatch.setenv("MM_BACKTEST_DATA_DIR", str(current))
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(legacy))
    assert st._backtest_root() == current
    monkeypatch.delenv("MM_BACKTEST_DATA_DIR")
    assert st._backtest_root() == legacy


def test_t3579_the_collector_block_carries_the_rotation_window_only_when_one_runs():
    cov = {"intended": 5000, "subscribed": 4500, "received": 4300, "not_subscribed": 500, "subscribed_pct": 90.0,
           "rotation": {"today": 435, "pool": 30000, "subscribed": 430, "seen": 400, "never_rotated": 29000,
                        "cycle_sessions": 69, "slots": 435}}
    engine = {"ws": {"state": "connected"}, "raw_capture": {"word": "Capturing", "level": "ok", "coverage": cov}}
    block = st.collector_block(engine, None, "session", None)
    assert block["coverage"]["rotation"] == {"today": 435, "pool": 30000, "subscribed": 430, "seen": 400,
                                             "never_rotated": 29000, "cycle_sessions": 69, "oldest_day": None}
    cov["rotation"] = {"today": 0, "pool": 0}
    assert "rotation" not in st.collector_block(engine, None, "session", None)["coverage"]


def test_t3596_the_collector_block_carries_late_ticks_when_the_collector_reports_them():
    engine = {"ws": {"state": "connected"}, "market_data_state": "MARKET_DATA_LIVE"}
    assert st.collector_block(engine, None, "session", None)["late_ticks"] is None   # an older collector: none
    top = [{"symbol": f"S{i}", "count": 20 - i} for i in range(12)]
    engine["late_ticks"] = {"total": 300, "top": top}
    block = st.collector_block(engine, None, "session", None)
    assert block["late_ticks"]["total"] == 300 and len(block["late_ticks"]["top"]) == 10
    assert block["late_ticks"]["top"][0] == {"symbol": "S0", "count": 20}
