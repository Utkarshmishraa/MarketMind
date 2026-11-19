"""T-3103 Backtest > Test a setup. Fixed clock, fixture stores and bars, behaviour only. Fails on the old code: the lab ran
three fixed readings and ignored an edited setting's grid; there was no job, no refusal in session, no owner-only route, no
trial row per setup and no result page."""
from __future__ import annotations

import copy
import gzip
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.contracts import setup_evaluator as af
from backtest import setup_chart, setup_runs, setup_view
from backtest.tools import alert_filter_lab as lab
from ideas import ask_contract, setup_test_router
from ideas.ideas.card_readiness import settings as proof_settings
from shared.contracts.ideas_params import load_params
from shared.observability.service_token import LOOPBACK_WRITE_HEADER

IST = timezone(timedelta(hours=5, minutes=30))
OWNER_READ = {ask_contract.OWNER_READ_HEADER: "1"}
OWNER_WRITE = {LOOPBACK_WRITE_HEADER: "1"}
DAY = "2026-11-06"     # a Friday, a trading day


def ist(day, hhmm):
    y, m, d = map(int, day.split("-"))
    h, n = map(int, hhmm.split(":"))
    return datetime(y, m, d, h, n, tzinfo=IST)


AFTER_CLOSE, IN_SESSION = ist(DAY, "18:00"), ist(DAY, "10:00")
BODY = {"config": {}, "date_from": "2026-10-15", "date_to": DAY, "nearby": False}


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    monkeypatch.setenv(setup_runs.HOME_ENV, str(tmp_path / "home"))
    monkeypatch.setenv(setup_runs.RUNS_ENV, str(tmp_path / "runs"))
    monkeypatch.setenv("MIA_FREEZE_START", "08:15")
    monkeypatch.setenv("MIA_FREEZE_END", "15:45")
    (tmp_path / "runs").mkdir()
    return tmp_path


# ---------- the form

def test_every_parameter_has_plain_words():
    """A new setting without a label fails here, so the form can never show an internal name."""
    paths = {f["path"]: f for g in setup_view.form_fields() for f in g["fields"]}
    assert set(af.RANGES) | set(af.SWITCHES) <= set(paths)
    for field in paths.values():
        assert field["label"] and field["help"] and field["path"] not in field["label"]
    assert paths["ema.fast"]["kind"] == "number" and paths["ema.fast"]["whole"] is True and paths["ema.fast"]["max"] == 100
    assert paths["volume.enabled"]["kind"] == "switch" and paths["supertrend.settings"]["kind"] == "pairs"
    assert paths["extras.adx.min"]["needs"] == "extras.adx.enabled"


def test_problems_come_all_at_once_in_plain_words(dirs):
    bad = {"config": {"ema": {"fast": 500, "slow": -1}, "volume": {"enabled": "yes"}}, "date_from": "soon", "date_to": DAY}
    with pytest.raises(setup_runs.SetupTestError) as caught:
        setup_runs.submit(bad, AFTER_CLOSE)
    assert caught.value.status == 422
    by_path = {p["path"]: p for p in caught.value.problems}
    assert {"ema.fast", "ema.slow", "volume.enabled", "date_from"} <= set(by_path)
    assert by_path["ema.fast"]["label"] == "Fast average (candles)"
    assert "ema." not in json.dumps([p["text"] for p in caught.value.problems])


def test_cross_field_problem_names_labels_not_settings():
    out = setup_view.problems_in_words(["ema.fast: must be below ema.slow"])
    assert out == [{"path": "ema.fast", "label": "Fast average (candles)", "text": "must be below slow average (candles)"}]


def test_dates_are_checked():
    assert setup_runs.date_problems("2026-11-07", DAY, AFTER_CLOSE)[0].startswith("date_from")
    assert setup_runs.date_problems(DAY, "2026-11-07", AFTER_CLOSE)[0].startswith("date_to")
    assert setup_runs.date_problems("2026-01-01", DAY, AFTER_CLOSE)[0].startswith("date_from")
    assert setup_runs.date_problems("2026-10-15", DAY, AFTER_CLOSE) == []


# ---------- the job

def test_a_run_is_refused_in_session_and_says_why(dirs):
    with pytest.raises(setup_runs.SetupTestError) as caught:
        setup_runs.submit(BODY, IN_SESSION)
    assert caught.value.status == 423 and "heavy work" in str(caught.value) and "readable" in str(caught.value)
    assert setup_runs.all_runs(IN_SESSION) == []


def test_a_saturday_morning_is_not_held(dirs):
    assert setup_runs.submit({**BODY, "date_to": "2026-11-07"}, ist("2026-11-07", "10:00"))["state"] == "QUEUED"


def test_one_run_at_a_time_then_done(dirs):
    first = setup_runs.submit(BODY, AFTER_CLOSE)
    assert first["state"] == "QUEUED" and "config" not in first
    with pytest.raises(setup_runs.SetupTestError) as busy:
        setup_runs.submit(BODY, AFTER_CLOSE + timedelta(seconds=1))
    assert busy.value.status == 409

    def fake(cmd, timeout):
        assert cmd[-3:] == ["compute", "--run", str(dirs / "runs" / first["run_id"])] and timeout == setup_runs.TIMEOUT_S
        (dirs / "runs" / first["run_id"] / setup_runs.VIEW_FILE).write_text('{"top_line": "1 of 2 ideas qualified; 1 has a result"}', encoding="utf-8")
    done = setup_runs.work(AFTER_CLOSE, runner=fake)
    assert done["state"] == "DONE" and setup_runs.waiting() == [] and setup_runs.work(AFTER_CLOSE) is None
    row = setup_runs.all_runs(AFTER_CLOSE)[0]
    assert row["state"] == "DONE" and row["top_line"].startswith("1 of 2")
    assert setup_runs.submit(BODY, AFTER_CLOSE + timedelta(minutes=1))["state"] == "QUEUED"


def test_a_failed_run_gives_the_reason_and_frees_the_queue(dirs):
    first = setup_runs.submit(BODY, AFTER_CLOSE)
    failed = setup_runs.work(AFTER_CLOSE, runner=lambda cmd, timeout: "no paper ledger")
    assert failed["state"] == "FAILED" and failed["error"] == "no paper ledger"
    assert setup_runs.all_runs(AFTER_CLOSE)[0]["error"] == "no paper ledger"
    with pytest.raises(setup_runs.SetupTestError) as gone:
        setup_runs.view(first["run_id"])
    assert gone.value.status == 404


def test_a_run_without_a_result_is_a_failure_not_done(dirs):
    setup_runs.submit(BODY, AFTER_CLOSE)
    assert setup_runs.work(AFTER_CLOSE, runner=lambda cmd, timeout: None)["state"] == "FAILED"


def test_a_request_that_waited_into_the_session_is_refused_by_the_worker(dirs):
    setup_runs.submit({**BODY, "date_to": "2026-11-05"}, ist("2026-11-06", "07:00"))
    refused = setup_runs.work(IN_SESSION, runner=lambda cmd, timeout: pytest.fail("ran in session"))
    assert refused["state"] == "REFUSED" and "heavy work" in refused["error"]


def test_a_stuck_run_stops_refusing_later_runs(dirs):
    first = setup_runs.submit(BODY, AFTER_CLOSE)
    status = dirs / "runs" / first["run_id"] / setup_runs.STATUS_FILE
    status.parent.mkdir()
    status.write_text(json.dumps({"run_id": first["run_id"], "state": "RUNNING", "started_at": AFTER_CLOSE.isoformat()}), encoding="utf-8")
    later = AFTER_CLOSE + timedelta(hours=3)
    assert setup_runs.all_runs(later)[0]["state"] == "FAILED"
    assert setup_runs.submit(BODY, later)["state"] == "QUEUED"


def test_a_run_id_is_never_a_path(dirs):
    for bad in ("../../etc", "S20261106", "x"):
        with pytest.raises(setup_runs.SetupTestError) as caught:
            setup_runs.view(bad)
        assert caught.value.status == 404


def test_due_actions_start_it_off_market_only_and_after_test_a_day():
    from jobs.loop import LoopState, due_actions
    night = ist(DAY, "21:00")
    assert "setup_test" in due_actions(night, LoopState(), setup_test_waiting=True)
    assert "setup_test" not in due_actions(IN_SESSION, LoopState(), setup_test_waiting=True)
    both = due_actions(night, LoopState(), test_day_waiting=True, setup_test_waiting=True)
    assert "test_day" in both and "setup_test" not in both


# ---------- saved setups

def test_a_setup_saves_loads_replaces_and_a_name_is_never_a_path(dirs):
    setup_runs.save_setup("  Tight  volume ", {"volume": {"min_ratio": 2.0}}, AFTER_CLOSE)
    setup_runs.save_setup("../evil", {}, AFTER_CLOSE)
    setup_runs.save_setup("tight volume", {"volume": {"min_ratio": 3.0}}, AFTER_CLOSE)
    saved = setup_runs.saved_setups()
    assert [s["name"] for s in saved] == ["../evil", "tight volume"]
    assert saved[1]["config"]["volume"]["min_ratio"] == 3.0 and saved[1]["config"]["ema"]["fast"] == 9
    assert all(p.parent == dirs / "home" / "setups" for p in (dirs / "home").rglob("*.json"))
    with pytest.raises(setup_runs.SetupTestError):
        setup_runs.save_setup("x", {"ema": {"fast": 0}}, AFTER_CLOSE)
    with pytest.raises(setup_runs.SetupTestError):
        setup_runs.save_setup("   ", {}, AFTER_CLOSE)


# ---------- owner only

@pytest.fixture
def client(dirs):
    app = FastAPI()
    app.include_router(setup_test_router.build_router(clock=lambda: AFTER_CLOSE))
    return TestClient(app)


@pytest.mark.parametrize("path", ["form", "setups", "runs", "runs/S20261106T120000Z", "compare?a=x&b=y", "chart?run=S20261106T120000Z&idea=a", "named"])
def test_a_viewer_is_refused_every_read(client, path):
    client.headers.pop(LOOPBACK_WRITE_HEADER, None)
    assert client.get(f"/api/ideas/setup-test/{path}").status_code == 403


def test_a_viewer_is_refused_every_write_and_nothing_is_written(client, dirs):
    client.headers.pop(LOOPBACK_WRITE_HEADER, None)
    assert client.post("/api/ideas/setup-test/runs", json=BODY).status_code == 403
    assert client.post("/api/ideas/setup-test/setups", json={"name": "a", "config": {}}).status_code == 403
    assert not (dirs / "home").exists()


def test_the_owner_runs_saves_and_sees_problems_through_the_routes(client):
    form = client.get("/api/ideas/setup-test/form", headers=OWNER_READ).json()
    assert form["does_not_change_alerts"] == "This does not change your alerts." and form["freeze"]["held"] is False
    bad = client.post("/api/ideas/setup-test/runs", headers=OWNER_WRITE, json={**BODY, "config": {"ema": {"fast": 0}, "volume": {"min_ratio": -1}}})
    assert bad.status_code == 422 and {p["path"] for p in bad.json()["detail"]["problems"]} == {"ema.fast", "volume.min_ratio"}
    assert client.post("/api/ideas/setup-test/runs", headers=OWNER_WRITE, json=BODY).status_code == 202
    assert client.get("/api/ideas/setup-test/runs", headers=OWNER_READ).json()["runs"][0]["state"] == "QUEUED"
    assert client.post("/api/ideas/setup-test/setups", headers=OWNER_WRITE, json={"name": "mine", "config": {}}).status_code == 200
    assert client.get("/api/ideas/setup-test/setups", headers=OWNER_READ).json()["setups"][0]["name"] == "mine"


def test_in_session_the_run_is_refused_but_a_saved_result_is_readable(dirs):
    run_id = "S20261105T130000Z"
    folder = dirs / "runs" / run_id
    folder.mkdir()
    (folder / setup_runs.VIEW_FILE).write_text('{"top_line": "saved"}', encoding="utf-8")
    app = FastAPI()
    app.include_router(setup_test_router.build_router(clock=lambda: IN_SESSION))
    session = TestClient(app)
    refused = session.post("/api/ideas/setup-test/runs", headers=OWNER_WRITE, json=BODY)
    assert refused.status_code == 423 and "heavy work" in refused.json()["detail"]
    read = session.get(f"/api/ideas/setup-test/runs/{run_id}", headers=OWNER_READ)
    assert read.status_code == 200 and read.json()["top_line"] == "saved"


# ---------- the lab on an edited setup, on fixture stores

@pytest.fixture
def stores(tmp_path):
    """Two sessions of 5-minute bars for one stock, two ideas (one entered and priced, one never entered), one paper row."""
    root = tmp_path / "copy"
    orch = root / "orchestrator-state" / "data"
    jobs = root / "jobs-state" / "data"
    bars = root / "replay-data" / "data" / "backtest" / "5minute" / "ABC"
    for folder in (orch, jobs, bars):
        folder.mkdir(parents=True)
    candles = []
    price = 100.0
    for day in ("2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06"):
        for k in range(75):
            minute = 9 * 60 + 15 + 5 * k
            price += 0.2 if day == DAY or k % 2 else -0.2
            candles.append([f"{day}T{minute // 60:02d}:{minute % 60:02d}:00+05:30", price, price + 0.3, price - 0.3, price, 1000])
    with gzip.open(bars / "2026.json.gz", "wt", encoding="utf-8") as handle:
        json.dump({"candles": candles}, handle)
    db = sqlite3.connect(orch / "orchestrator.sqlite3")
    db.executescript("""create table ideas(idea_id,kind,symbol,side,family,status,opened_session,entry_at,payload_json);
        create table idea_events(idea_id,type,at); create table idea_card_verdicts(idea_id,spread_pct,recorded_at);
        create table idea_notify_log(idea_id,reason,session);""")
    payload = json.dumps({"contract": {"option_type": "CE", "label": "ABC NOV 110 CE", "strike": 110, "lot_size": 100, "tradingsymbol": "ABC26NOV110CE"},
                          "entry": 10.0, "stop": 8.0})
    for idea, at in (("entered", "11:00"), ("never", "12:00")):
        db.execute("insert into ideas values(?,?,?,?,?,?,?,?,?)", (idea, "OPTION", "ABC", "BUY", "STAGED_BREAKOUT", "CLOSED", DAY, f"{DAY}T{at}:00+05:30", payload))
        db.execute("insert into idea_events values(?,?,?)", (idea, "NEW_IDEA", f"{DAY}T{at}:00+05:30"))
    db.commit()
    db.close()
    ledger = sqlite3.connect(jobs / "orchestrator-paper-ledger.sqlite3")
    ledger.executescript("""create table paper_ledger(idea_id,status,net_r,net_rupees_1_lot,exit_type,exit_fill,exit_fill_basis,kind,stop,card_entry,lot_size,
        tradingsymbol,entry_at,entry_fill,entry_fill_basis,targets_json);
        create table idea_outcome_records(idea_id,quote_json,confirmations_json);""")
    ledger.execute("insert into paper_ledger values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   ("entered", "CLOSED", 1.2, 240.0, "TARGET_1_HIT", 12.4, "TAPE", "OPTION", 8.0, 10.0, 100, "ABC26NOV110CE", f"{DAY}T11:00:00+05:30", 10.0, "TAPE", "[12.0]"))
    ledger.commit()
    ledger.close()
    return root


LOOSE = {"timeframe_minutes": 15, "ema": {"fast": 2, "slow": 3, "cross_within_bars": 20}, "volume": {"enabled": False},
         "supertrend": {"settings": [[2, 1]], "require_green": False}}


def test_the_edited_config_is_the_one_reading(stores):
    out = lab.run(stores, DAY, DAY, LOOSE, single=True)
    assert list(out["readings"]) == [lab.SINGLE_READING] and out["config"]["ema"]["fast"] == 2
    three = lab.run(stores, DAY, DAY, LOOSE)
    assert list(three["readings"]) == list(lab.READINGS)


def test_an_edited_setting_changes_the_answer(stores):
    loose = lab.run(stores, DAY, DAY, LOOSE, single=True)["readings"][lab.SINGLE_READING]
    tight = lab.run(stores, DAY, DAY, copy.deepcopy(LOOSE) | {"extras": {"time_window": {"enabled": True, "from_minutes_after_open": 0, "to_minutes_after_open": 60}}},
                    single=True)["readings"][lab.SINGLE_READING]
    assert loose["verdicts"] != tight["verdicts"]
    assert "time_window" in tight["conditions"] and "time_window" not in loose["conditions"]


def test_the_nearby_settings_of_the_defaults_are_the_fixed_grid():
    near = lab.nearby_grid(af.validate_config())
    assert near == lab.GRID
    moved = lab.nearby_grid(af.validate_config({"ema": {"slow": 30, "cross_within_bars": 5}, "volume": {"min_ratio": 3.0}, "supertrend": {"settings": [[9, 2]]}}))
    assert moved["ema_slow"] == (30, 31) and moved["cross_within"] == (4, 5, 6) and moved["min_ratio"] == (2.4, 3.0, 4.0)
    assert moved["supertrends"] == (((9, 2),),)


def test_the_nearby_grid_keeps_the_other_settings_and_names_the_real_fast_line(stores):
    cfg = {**LOOSE, "extras": {"time_window": {"enabled": True, "from_minutes_after_open": 0, "to_minutes_after_open": 1}}}
    out = lab.run(stores, DAY, DAY, cfg, grid=True, single=True)
    assert out["grid"] and all(g["variant"].startswith("EMA2/") for g in out["grid"])
    assert all(g["qualify"] == 0 for g in out["grid"])   # the window the owner set still holds: nothing fits it


def test_a_run_writes_only_its_folder_and_the_tries_file(stores, tmp_path):
    before = {p: p.read_bytes() for p in stores.rglob("*") if p.is_file()}
    folder = tmp_path / "run"
    folder.mkdir()
    (folder / setup_runs.REQUEST_FILE).write_text(json.dumps({"from": DAY, "to": DAY, "config": af.validate_config(LOOSE), "nearby": False}), encoding="utf-8")
    ledger = tmp_path / "trials.jsonl"
    view = setup_runs.compute(folder, lab.paths_of(stores), ledger, AFTER_CLOSE)
    assert {p: p.read_bytes() for p in stores.rglob("*") if p.is_file()} == before
    assert {p.name for p in folder.iterdir()} == {setup_runs.REQUEST_FILE, setup_runs.RESULT_FILE, setup_runs.VIEW_FILE, "charts"}
    assert view["charts"] is True
    assert setup_chart.load(folder, "entered")["idea"] == "ABC NOV 110 CE" and setup_chart.load(folder, "never")["outcome"]["outcome"] == "No result: never entered"
    assert view["tries"]["added"] == 1
    assert view["verdict"]["word"] == setup_view.NOT_PROVEN
    assert view["top_line"] == "2 of 2 ideas qualified; 1 has a result"
    never = next(i for i in view["ideas"] if i["id"] == "never")
    assert never["outcome"] == "No result: never entered" and never["net_r"] is None


# ---------- tries (T-3123: per setup, test_t3125_named_setups.py)

def test_a_new_config_adds_a_try_the_same_config_none_and_nearby_counts_each(tmp_path):
    tries = tmp_path / "tries.jsonl"
    cfg = af.validate_config()
    first = setup_runs.record_tries(cfg, None, "mine", DAY, tries)
    assert first == {"added": 1, "total": 1}
    assert setup_runs.record_tries(cfg, None, "mine", "2026-11-07", tries) == {"added": 0, "total": 1}
    other = setup_runs.record_tries(af.validate_config({"volume": {"min_ratio": 2.0}}), [{"variant": "a"}, {"variant": "b"}], "mine", DAY, tries)
    assert other == {"added": 3, "total": 4}
    row = json.loads(tries.read_text(encoding="utf-8").splitlines()[0])
    assert row["setup"] == "mine" and row["exploratory"] is True


# ---------- the result page

def line(priced=2, mean_r=0.5):
    return {"ideas": priced, "priced": priced, "sessions": 2, "t1": 1, "t2": 0, "t3": 0, "stopped": 1, "winners": 1, "mean_r": mean_r, "median_r": 0.1, "sum_r": 1.0,
            "ci95": [-0.4, 0.7], "rs_per_lot": 500, "rs_total": 1000, "stress_r": 0.3, "stress_rs_per_lot": 300}


def qual(i, day, net_r=1.0, net_rs=5000.0, entered=True, fill="TAPE"):
    return {"id": f"q{i}", "session": day, "idea": f"IDEA {i}", "side": "CE", "family": "STAGED_BREAKOUT", "at": f"{day}T10:00:00+05:30", "entered": entered, "verdict": "QUALIFIES",
            "failed": [], "no_data": [], "net_r": net_r, "net_rs": net_rs, "hits": 1, "exit": "TARGET_1_HIT", "source": "LEDGER", "fill_basis": fill, "todays_net_r": None, "todays_hits": None}


def result_of(qualifying):
    groups = {k: line() for k in ("qualifies", "fails", "no_data", "all")}
    tables = {k: groups for k in ("all", "CE", "PE", "index", "stock")}
    reading = {"verdicts": {"QUALIFIES": len(qualifying)}, "options_verdicts": {}, "qualifying": qualifying, "as_recorded": tables, "todays_rules": tables, "stocks_as_recorded": line(0),
               "robustness": {"recorded": {"best_day": DAY, "without_best_day": line(1, -0.2), "without_best_idea": line(1, -0.1), "without_report_day": line(1, 0.0)}},
               "random_as_recorded": {"picked_mean_r": 0.5, "random_mean_r": 0.1, "share_at_least": 0.2, "draws": 2000},
               "conditions": {"volume": {"pass": 5, "fail": 90, "no data": 1, "only_failure": 3}, "ema_cross": {"pass": 2, "fail": 120, "no data": 0, "only_failure": 40},
                              "supertrend_7_3_green": {"pass": 100, "fail": 4, "no data": 0, "only_failure": 0}},
               "fill_basis_qualifying": {"FALLBACK": 2}, "unpriced_qualifying_entered": 1, "qualifying_not_entered": 1}
    return {"from": "2026-10-15", "to": DAY, "sessions": ["2026-10-15", DAY], "config": af.validate_config(), "counts": {"ideas": 143, "attached_not_evaluable": 7},
            "bars_source_by_idea": {"KITE": 100, "RECORDED_LIVE": 43}, "readings": {lab.SINGLE_READING: reading},
            "day": {"winners": [{"idea": "GLENMARK NOV 2560 CE", "verdict": "QUALIFIES", "at": f"{DAY}T10:00:00+05:30", "net_r": 2.4, "net_rs": 32828.0, "conditions": {}},
                                {"idea": "NIFTY 24500 CE", "verdict": "FAILS", "at": f"{DAY}T10:29:00+05:30", "net_r": 2.4, "net_rs": 12545.0,
                                 "conditions": {"ema_cross": {"state": "fail"}, "volume": {"state": "no data"}}}]}}


def page(qualifying, tries=None, cfg="real"):
    proof = proof_settings(load_params()) if cfg == "real" else cfg
    return setup_view.page(result_of(qualifying), tries or {"total": 58, "added": 1}, proof_cfg=proof, reading_name=lab.SINGLE_READING, winners_day=DAY)


def test_the_top_line_is_in_words_and_counts_real_results():
    view = page([qual(1, DAY), qual(2, DAY, net_r=None, net_rs=None, entered=False), qual(3, DAY, net_r=None, net_rs=None), qual(4, DAY), qual(5, DAY)])
    assert view["top_line"] == "5 of 143 ideas qualified; 3 have a result"
    assert page([qual(1, DAY)])["top_line"] == "1 of 143 ideas qualified; 1 has a result"


def test_the_verdict_stays_not_proven_however_good_the_sample():
    """Fifty winners over twenty days pass every figure of the rule; a setup has no backtest, so the rule still says no."""
    days = [f"2026-10-{d:02d}" for d in range(1, 21)]
    view = page([qual(i, days[i % 20], net_r=2.0, net_rs=9000.0 + i) for i in range(50)])
    assert view["verdict"]["word"] == "Not proven" and view["verdict"]["proven"] is False
    assert "backtest" in view["verdict"]["why"]
    assert "good" not in json.dumps(view["verdict"]).lower()


def test_the_verdict_fails_closed_without_the_rule():
    assert "of 30 paper ideas. A setup also has no backtest" in page([qual(1, DAY)])["verdict"]["why"]
    view = page([qual(1, DAY)], cfg=None)
    assert view["verdict"]["word"] == "Not proven" and "could not be read" in view["verdict"]["why"]
    assert view["warnings"][0].startswith("Only 1 idea with a result")


def test_the_warnings_say_exploratory_paper_tries_interval_and_modelled_prices():
    text = " ".join(page([qual(1, DAY)], {"total": 58, "added": 1})["warnings"])
    assert "Exploratory" in text and f"seeing {DAY}" in text
    assert "Paper fills" in text and "Try number 58" in text and "lucky" in text
    assert "could be a loss or a gain" in text
    assert "2 entry prices modelled" in text and "1 qualifying idea(s) entered" in text and "never entered" in text
    assert "7 ideas attached" in text and "43 ideas were judged on our own recording" in text


def test_an_idea_that_never_entered_says_no_result_and_prices_are_labelled():
    rows = setup_view.ranked_ideas([qual(1, DAY, net_r=None, net_rs=None, entered=False), qual(2, DAY, net_r=-1.0, net_rs=-500.0, fill="FALLBACK"),
                                    qual(3, DAY, net_r=None, net_rs=None), qual(4, DAY, net_r=2.0)])
    assert [r["id"] for r in rows[:2]] == ["q4", "q2"]     # best result first, no result last
    by = {r["id"]: r for r in rows}
    assert by["q1"]["outcome"] == "No result: never entered" and by["q1"]["net_r"] is None
    assert by["q3"]["outcome"] == "No result: entered, not priced"
    assert "modelled" in by["q2"]["note"] and by["q2"]["modelled_entry"] is True and by["q4"]["outcome"] == "Target 1 hit"


def test_conditions_are_ranked_in_plain_words():
    rows = page([qual(1, DAY)])["conditions"]
    assert [r["label"] for r in rows] == ["Moving average crossover", "Large volume", "Supertrend (7, 3) on the idea side"]
    assert rows[0]["stopped"] == 120 and rows[0]["alone"] == 40


def test_winners_say_caught_or_what_stopped_them():
    rows = page([qual(1, DAY)])["winners"]["rows"]
    assert rows[0]["caught"] is True and rows[1]["caught"] is False
    assert rows[1]["stopped_by"] == ["Moving average crossover"] and rows[1]["no_data"] == ["Large volume"]


def test_no_internal_codes_on_the_page():
    text = json.dumps({k: v for k, v in page([qual(1, DAY)]).items() if k != "config"}, ensure_ascii=False)
    for code in ("STAGED_BREAKOUT", "ema_cross", "T-3103", "TARGET_1_HIT", "supertrend_7_3", "FALLBACK", "ALERT_FILTER"):
        assert code not in text, code


def test_the_page_says_it_does_not_change_alerts():
    assert page([qual(1, DAY)])["does_not_change_alerts"] == "This does not change your alerts."


def test_compare_shows_the_change_of_a_parameter_and_each_figure():
    first = page([qual(1, DAY)])
    second = {**page([qual(1, DAY), qual(2, DAY)], {"total": 59, "added": 1}), "config": af.validate_config({"volume": {"min_ratio": 2.0}, "supertrend": {"settings": [[7, 3]]}})}
    out = setup_view.compare(first, second)
    assert {"label": "Volume at least (times usual)", "a": "1.5", "b": "2"} in out["changed"]
    assert {"label": "Supertrend settings", "a": "7,3 and 10,3", "b": "7,3"} in out["changed"]
    assert out["same_setup"] is False and "luck" in out["note"]
    figures = {f["label"]: f for f in out["figures"]}
    assert figures["Top line"]["b"].startswith("2 of 143") and figures["Tries so far when it ran"]["b"] == 59
    assert setup_view.compare(first, first)["same_setup"] is True


def test_nearby_settings_rank_and_mark_yours():
    g = {"settings": {"slow": 20, "min_ratio": 1.5, "cross_within": 1, "supertrends": [[7, 3], [10, 3]]}, "qualify": 3, "without_report_day": {"mean_r": 0.1},
         "recorded": {"priced": 2, "mean_r": 0.1, "ci95": None, "stress_r": 0.0, "rs_total": 10}, "random": None, "winners_caught": ["x"]}
    other = {**g, "settings": {**g["settings"], "slow": 21}, "recorded": {**g["recorded"], "mean_r": 0.9}}
    empty = {**g, "settings": {**g["settings"], "slow": 22}, "recorded": {"priced": 0}}
    rows = setup_view.grid_rows([g, empty, other], af.validate_config())
    assert [r["mean_r"] for r in rows] == [0.9, 0.1, None] and rows[1]["yours"] is True and rows[0]["yours"] is False
    assert "slow average 21" in rows[0]["settings"] and "EMA" not in rows[0]["settings"]


def test_t4143_every_choice_label_fits_its_select():
    """Click audit 17 Nov 2026 (Research > Test > Your setup): the option 'the entry (else the first card)' was cut to
    'the entry (else the first can' in its select at 1920 and 1280 px. The longest label that is shown whole has 26
    characters ("near-month future's volume"); no choice is longer than that now."""
    from backtest import setup_view
    labels = [c["label"] for rows in setup_view.CHOICES.values() for c in rows]
    assert max(len(text) for text in labels) <= 26, max(labels, key=len)
    assert {"value": "entry", "label": "the entry (or first card)"} in setup_view.CHOICES["evaluate_at"]
