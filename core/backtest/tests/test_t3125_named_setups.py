"""T-3125 / T-3123: the named setups of Research > My strategies, their engine filters, and their tries in their own file. Fixed
clock and fixture bars. Fails on the old code: the filters were unknown settings, no list or route existed, and a try of a setup
counted in every family's certification total."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.contracts import setup_evaluator as af
from backtest import setup_runs, setup_view, trial_ledger
from ideas import ask_contract, setup_test_router
from shared.contracts.bar import Bar

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 11, 6, 18, 0, tzinfo=IST)
OWNER_READ = {ask_contract.OWNER_READ_HEADER: "1"}
AT = datetime(2026, 11, 6, 11, 0, tzinfo=IST)
BASE = {"timeframe_minutes": 15, "ema": {"fast": 2, "slow": 3, "cross_within_bars": 20}, "volume": {"enabled": False}, "supertrend": {"settings": [[2, 1]], "require_green": False}}


def bars(day6_open=110.0, step=0.2) -> list[Bar]:
    """5-minute bars: 5 Nov closes at 100; 6 Nov opens at ``day6_open`` and moves by ``step`` a bar."""
    out = []
    for k in range(75):
        out.append(Bar(datetime(2026, 11, 5, 9, 15, tzinfo=IST) + timedelta(minutes=5 * k), 100.0, 100.0, 100.0, 100.0, 1000))
    for k in range(75):
        price = day6_open + step * k
        out.append(Bar(datetime(2026, 11, 6, 9, 15, tzinfo=IST) + timedelta(minutes=5 * k), price, price + 0.1, price - 0.1, price, 1000))
    return out


def verdict(extras: dict, *, direction=1, symbol="ABC", is_index=False, expiry=None, the_bars=None, nifty=None, key=None) -> dict:
    cfg = af.validate_config({**BASE, "extras": extras})
    idea = af.IdeaFacts("i", symbol, direction, AT, is_index, None, None, expiry)
    out = af.evaluate_idea(idea, the_bars or bars(), cfg, nifty)
    return next(c for c in out["conditions"] if c["key"] == key)


@pytest.mark.parametrize("low,high,state", [(2, 3, af.PASS), (0, 1, af.FAIL), (3, 9, af.FAIL)])
def test_days_to_expiry_counts_calendar_days_to_the_contract(low, high, state):
    got = verdict({"days_to_expiry": {"enabled": True, "min": low, "max": high}}, expiry="2026-11-08", key="days_to_expiry")
    assert got["state"] == state and got["value"] == 2


def test_a_cash_idea_has_no_expiry_so_no_data_never_a_pass():
    assert verdict({"days_to_expiry": {"enabled": True}}, key="days_to_expiry")["state"] == af.NO_DATA


@pytest.mark.parametrize("day_open,direction,side,state", [
    (110.0, 1, "with", af.PASS), (110.0, 1, "against", af.FAIL), (110.0, -1, "against", af.PASS), (110.0, -1, "with", af.FAIL),
    (100.2, 1, "none", af.PASS), (100.2, 1, "with", af.FAIL)])
def test_the_gap_is_the_first_open_against_the_last_close_signed_with_the_idea(day_open, direction, side, state):
    got = verdict({"gap": {"enabled": True, "side": side}}, direction=direction, the_bars=bars(day_open), key="gap")
    assert got["state"] == state


def test_a_gap_reads_no_future_bar():
    poisoned = [Bar(b.ts, 9e9, 9e9, 9e9, 9e9, 9) if b.ts >= AT else b for b in bars()]
    assert verdict({"gap": {"enabled": True}}, the_bars=poisoned, key="gap") == verdict({"gap": {"enabled": True}}, key="gap")


@pytest.mark.parametrize("nifty_step,side,state", [(0.5, "with", af.PASS), (-0.5, "with", af.FAIL), (-0.5, "against", af.PASS), (0.5, "against", af.FAIL)])
def test_the_nifty_day_reads_with_or_against(nifty_step, side, state):
    nifty = bars(100.0, nifty_step)
    got = verdict({"nifty_day": {"enabled": True, "side": side, "since_open_pct": 0.15, "m60_against_max_pct": 20.0}}, nifty=nifty, key="nifty_day")
    assert got["state"] == state


def test_adx_rising_needs_it_higher_than_a_few_candles_ago():
    strong = verdict({"adx": {"enabled": True, "min": 0.0, "period": 3}}, key="adx")
    assert strong["state"] == af.PASS
    # a trend that ends: up and down in turns after 10:00, so the ADX falls while it is still above the bar
    start = datetime(2026, 11, 6, 10, 0, tzinfo=IST)

    def turning(b):
        up = (b.ts - start).total_seconds() // 900 % 2 == 0
        price = 113.0 if up else 110.0
        return Bar(b.ts, price, price + 0.1, price - 0.1, price, b.volume)
    chop = [turning(b) if b.ts >= start else b for b in bars()]
    assert verdict({"adx": {"enabled": True, "min": 0.0, "period": 3}}, the_bars=chop, key="adx")["state"] == af.PASS
    got = verdict({"adx": {"enabled": True, "min": 0.0, "period": 3, "rising": True}}, the_bars=chop, key="adx")
    assert got["state"] == af.FAIL and got["why"] == "not rising"

def test_stronger_than_nifty_compares_the_moves_since_the_open():
    assert verdict({"strength": {"enabled": True}}, nifty=bars(100.0, 0.001), key="strength")["state"] == af.PASS
    assert verdict({"strength": {"enabled": True}}, nifty=bars(100.0, 2.0), key="strength")["state"] == af.FAIL
    assert verdict({"strength": {"enabled": True}}, key="strength")["state"] == af.NO_DATA


def test_direction_and_who_keep_only_what_a_candidate_was_tested_on():
    assert verdict({"direction": {"enabled": True, "side": "breakdown"}}, direction=-1, key="direction")["state"] == af.PASS
    assert verdict({"direction": {"enabled": True, "side": "breakdown"}}, key="direction")["state"] == af.FAIL
    assert verdict({"who": {"enabled": True, "kind": "BANKNIFTY"}}, symbol="BANKNIFTY", is_index=True, key="who")["state"] == af.PASS
    assert verdict({"who": {"enabled": True, "kind": "other_index"}}, symbol="BANKNIFTY", is_index=True, key="who")["state"] == af.FAIL
    assert verdict({"who": {"enabled": True, "kind": "stock"}}, key="who")["state"] == af.PASS


def test_the_new_settings_are_checked_and_on_the_form():
    with pytest.raises(af.ConfigError) as bad:
        af.validate_config({"extras": {"gap": {"side": "sideways"}, "who": {"kind": "x"}, "days_to_expiry": {"min": 9, "max": 1}, "nifty_day": {"side": "x"}, "direction": {"side": "x"}}})
    text = " ".join(bad.value.problems)
    for path in ("extras.gap.side", "extras.who.kind", "extras.nifty_day.side", "extras.direction.side"):
        assert path in text
    fields = {f["path"]: f for g in setup_view.form_fields() for f in g["fields"]}
    assert fields["extras.adx.rising"]["kind"] == "switch" and fields["extras.gap.side"]["kind"] == "choice" and fields["extras.days_to_expiry.max"]["kind"] == "number"
    assert fields["extras.who.kind"]["needs"] == "extras.who.enabled"


def strategies() -> list[dict]:
    return setup_runs.my_strategies()


def test_the_one_list_has_every_named_setup_and_each_runs_as_tested():
    rows = {s["id"]: s for s in strategies()}
    assert len(rows) == 30 and {"EMA 9/20 + Supertrend", "DEMA 10/20 + Supertrend"} <= {s["name"] for s in rows.values()}
    for row in rows.values():
        assert af.validate_config(row["settings"]) and row["evidence"] and row["status"] in ("research", "live")
    one = af.validate_config(rows["stock-breakout-ema-45"]["settings"])
    assert one["timeframe_minutes"] == 45 and one["extras"]["days_to_expiry"]["enabled"] is False and one["extras"]["adx"]["min"] == 25.0 and one["volume"]["enabled"]
    two = af.validate_config(rows["stock-breakdown-ema-30"]["settings"])
    assert two["extras"]["adx"]["rising"] and two["extras"]["gap"]["side"] == "with" and two["extras"]["direction"]["side"] == "breakdown"
    assert af.validate_config(rows["dema-10-20-supertrend"]["settings"])["ema"]["average"] == "DEMA"


def test_every_named_setup_has_its_report_card_and_tuning():
    cards = json.loads(setup_runs.SETUP_CARDS.read_text(encoding="utf-8"))["cards"]
    assert set(cards) == {s["id"] for s in strategies()}
    for card in cards.values():
        assert "Exploratory" in card["label"]
        tuning = card["tuning"]
        assert tuning["tried"] and tuning["helped"] and tuning["did_not"] and tuning["tries"] > 0
        assert "status" not in card


def write_lists(tmp_path, status="research", file_status=None):
    listed = tmp_path / "my.yaml"
    listed.write_text(yaml.safe_dump({"strategies": [{"id": "one", "name": "One", "status": status, "evidence": "plain words", "settings": {"ema": {"slow": 21}}}]}), encoding="utf-8")
    cards = tmp_path / "cards.json"
    card = {"label": "Exploratory, did not beat the luck test", "result": {"net_r": 0.3, "ci": [0.1, 0.4]}, "sample": {"trades": 200}, "tuning": {"tries": 5, "tried": ["a"]}}
    if file_status:
        card["status"] = file_status
    cards.write_text(json.dumps({"refreshed": "2026-11-06", "cards": {"one": card}}), encoding="utf-8")
    return listed, cards


def test_the_status_is_the_proof_rules_word_whatever_a_file_says(tmp_path):
    listed, cards = write_lists(tmp_path, file_status="Meets the proof rule")
    out = setup_runs.named_setups(NOW, runs=tmp_path / "runs", requests=tmp_path / "req", cards=cards, strategies=listed)
    assert out["cards"][0]["status"] == setup_view.NOT_PROVEN and out["cards"][0]["status_why"]
    assert out["cards"][0]["result"]["net_r"] == 0.3 and out["cards"][0]["config"]["ema"]["slow"] == 21


def test_a_read_recomputes_nothing_it_reads_saved_files_only(tmp_path, monkeypatch):
    listed, cards = write_lists(tmp_path)
    import backtest.tools.alert_filter_lab as lab
    monkeypatch.setattr(lab, "run", lambda *a, **k: pytest.fail("a read must not run the lab"))
    assert setup_runs.named_setups(NOW, runs=tmp_path / "runs", requests=tmp_path / "req", cards=cards, strategies=listed)["cards"]


def test_the_page_says_which_are_live_and_on_what_evidence():
    research = [{"name": "A", "status": "research", "evidence": "e1"}, {"name": "B", "status": "research", "evidence": "e2"}]
    assert "None of these is on live alerts" in setup_runs.live_line(research)
    live = setup_runs.live_line([{**research[0], "status": "live"}, research[1]])
    assert "Live on alerts" in live and "A (e1)" in live and "not proven" in live and "never an order" in live and "B" not in live.split("The rest")[0]
    assert "The rest run only here" in live


def test_a_rerun_under_the_name_shows_on_its_card(tmp_path):
    listed, cards = write_lists(tmp_path)
    requests, runs = tmp_path / "req", tmp_path / "runs"
    requests.mkdir()
    run_id = "S20261106T120000Z"
    (requests / f"{run_id}.json").write_text(json.dumps({"run_id": run_id, "requested_at": NOW.isoformat(), "from": "2026-10-15", "to": "2026-11-06", "name": "one", "config": {}}), encoding="utf-8")
    (runs / run_id).mkdir(parents=True)
    (runs / run_id / setup_runs.STATUS_FILE).write_text(json.dumps({"state": "DONE"}), encoding="utf-8")
    (runs / run_id / setup_runs.VIEW_FILE).write_text(json.dumps({"top_line": "2 of 9 ideas qualified", "verdict": {"word": "Not proven"}}), encoding="utf-8")
    setup_runs.record_tries(af.validate_config(), None, "One", "2026-11-06", runs / setup_runs.TRIES_FILE)
    card = setup_runs.named_setups(NOW, runs=runs, requests=requests, cards=cards, strategies=listed)["cards"][0]
    assert card["last_run"]["top_line"] == "2 of 9 ideas qualified"
    assert card["tries"] == {"report": 5, "here": 1}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv(setup_runs.RUNS_ENV, str(tmp_path / "runs"))
    monkeypatch.setenv(setup_runs.HOME_ENV, str(tmp_path / "home"))
    app = FastAPI()
    app.include_router(setup_test_router.build_router(lambda: NOW))
    return TestClient(app)


def test_a_viewer_is_refused_the_named_setups_and_the_owner_gets_every_card(client):
    assert client.get("/api/ideas/setup-test/named").status_code == 403
    body = client.get("/api/ideas/setup-test/named", headers=OWNER_READ).json()
    assert len(body["cards"]) == 30 and body["line"]
    assert {c["status"] for c in body["cards"]} == {setup_view.NOT_PROVEN}


# ---------- T-3123: the tries of a setup, in their own file

def test_tries_count_per_setup_in_their_own_file(tmp_path):
    path = tmp_path / setup_runs.TRIES_FILE
    cfg = af.validate_config()
    assert setup_runs.record_tries(cfg, None, "One", "2026-11-06", path) == {"total": 1, "added": 1}
    assert setup_runs.record_tries(cfg, None, "One", "2026-11-07", path) == {"total": 1, "added": 0}
    tuned = af.validate_config({"volume": {"min_ratio": 2.0}})
    assert setup_runs.record_tries(tuned, [{"variant": "a"}, {"variant": "b"}], "one", "2026-11-07", path) == {"total": 4, "added": 3}
    assert setup_runs.record_tries(cfg, None, "Other", "2026-11-07", path) == {"total": 1, "added": 1}
    assert setup_runs.tries_count(path) == {"one": 4, "other": 1}


def test_an_unnamed_setup_counts_by_its_settings(tmp_path):
    path = tmp_path / setup_runs.TRIES_FILE
    setup_runs.record_tries(af.validate_config(), None, None, "2026-11-06", path)
    assert setup_runs.record_tries(af.validate_config({"ema": {"slow": 21}}), None, None, "2026-11-06", path) == {"total": 1, "added": 1}


def test_a_setups_tries_leave_the_certification_count_of_every_family(tmp_path):
    ledger, register = tmp_path / "trials.jsonl", tmp_path / "register.jsonl"
    trial_ledger.append_jsonl(ledger, [{"family": "STAGED"}, {"family": trial_ledger.OWN_COUNT_FAMILIES[0]}])
    trial_ledger.append_jsonl(register, [{"family": trial_ledger.OWN_COUNT_FAMILIES[0]}, {"family": "BREAKOUT"}])
    assert [r["family"] for r in trial_ledger.all_trials(ledger, register)] == ["STAGED", "BREAKOUT"]
    # nothing in the setup runner writes the shared register or ledger any more
    source = (setup_runs.Path(setup_runs.__file__)).read_text(encoding="utf-8")
    assert "study_rows_for" not in source and "trial_ledger.register" not in source
