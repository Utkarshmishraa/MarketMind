"""T-225 Batch 2: backtest gate verdict in SHADOW, frozen at accept, and the one-time holdout certification.

Synthetic bars, cells and trades only (SIMULATED test data); the gate cache lives under a temporary data root
(MIA_BACKTEST_DATA_DIR). Nothing reaches Kite or any network, and nothing places orders.
"""
import copy
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ideas.api import create_app
from ideas.ideas import backtest_gate, risk_gate
from ideas.ideas.lifecycle import open_idea
from ideas.ideas.risk_gate import load_config as risk_config
from ideas.ideas.series import IST, Bar
from ideas.ideas.store import IdeaStore
from ideas.tests.test_runtime import make_settings
from backtest.core import gate_store
from backtest.core import load_config as backtest_config
from backtest.core.certify import benjamini_hochberg, certify, track_record
from backtest.splits import load_validation

RISK, _ = risk_config()
# T-497: a MODELLED deciding layer may only HOLD (backtest_gate.screen_only) and the committed OPTION layer is
# MODELLED|5minute, so with the committed config no option idea can be ELIGIBLE. The ELIGIBLE paths below are
# exercised with REAL evidence instead: the OPTION deciding layer is the real-option layer (tests only; the committed
# config is checked in test_t497_modelled_screen.py). PROMOTING_RISK is what the live-path tests patch in.
REAL_LAYER = RISK["backtest_gate"]["real_option_layer"]
PROMOTING_RISK = copy.deepcopy(RISK)
PROMOTING_RISK["backtest_gate"]["layers"] = {**RISK["backtest_gate"]["layers"], "OPTION": REAL_LAYER}
# Pure verdict tests retain explicit annotate-mode coverage; live-path tests use the committed enforce mode.
ANNOTATE_GATE = {**PROMOTING_RISK["backtest_gate"], "mode": "advisory"}
# T-878: the drawdown threshold is risk.yaml max_drawdown_r (in R, the trade's own risk), read as is; the T-400
# computed-daily-budget fixture is gone with the personal daily budget (T-882).
GATE = ANNOTATE_GATE
# T-943: the committed library marks every option family UNPROVEN (never certified, HOLD UNPROVEN_FAMILY), so with it no
# option idea can be ELIGIBLE. The ELIGIBLE / certification paths below run on a TEST library (test data only): the
# committed one with the two intraday option families PUBLISHED_PRIOR. test_committed_option_families_are_unproven
# checks the committed file.
TEST_PUBLISHED = ("INTRADAY_BREAKOUT", "INTRADAY_BREAKDOWN")
_COMMITTED_LOAD = gate_store.load_strategies


def published_library(path=None) -> dict:
    library = copy.deepcopy(_COMMITTED_LOAD(path))
    for name in TEST_PUBLISHED:
        library["families"][name]["status"] = "PUBLISHED_PRIOR"
    return library


@pytest.fixture(autouse=True)
def published_families(monkeypatch):
    """Every gate test (and every module importing this fixture) reads the TEST library on the live path too."""
    monkeypatch.setattr(gate_store, "load_strategies", published_library)


LIBRARY = published_library()
BT = backtest_config()
CONFIG = {"gate": GATE, "library": LIBRARY, "peer": BT["gate_cache"]["peer"],
          "ci_level": BT["gate_cache"]["bootstrap"]["ci_level"]}
DECISION = date(2026, 10, 1)            # Thursday; previous session Wednesday 30 Sep 2026
KEY = "TREND_DOWN|NORMAL_VOL|ALIGNED"
LAYER = GATE["layers"]["OPTION"]


# ── fixtures ────────────────────────────────────────────────────────────────────────────────────────────────

def weekdays_before(end: date, count: int) -> list[date]:
    days, day = [], end
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day -= timedelta(days=1)
    return sorted(days)


def daily(start: float, step: float, count: int = 300, end: date = date(2026, 9, 30)) -> list[Bar]:
    out = []
    for n, day in enumerate(weekdays_before(end, count)):
        close = start + step * n + (1.5 if n % 2 else -1.5)
        out.append(Bar(datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST), close, close + 4, close - 4, close, 1e6))
    return out


def idea(family="INTRADAY_BREAKDOWN", option_type="PE", idea_id="g1", symbol="X"):
    return open_idea(idea_id=idea_id, kind="OPTION", symbol=symbol, side="BUY", family=family, horizon="OPTION",
                     entry=51.0, entry_at=datetime(2026, 10, 1, 10, 50, tzinfo=IST), stop=42.0,
                     targets=[60.0, 65.0, 72.0], reasons=["SIMULATED"], opened_session=DECISION,
                     contract={"label": f"{symbol} 27 OCT 2140 {option_type}", "tradingsymbol": f"{symbol}26OCT2140{option_type}",
                               "underlying": symbol, "expiry_display": "27 Oct 2026", "strike_display": "2140",
                               "option_type": option_type, "lot_size": 350, "instrument_token": 1},
                     underlying_invalidation=2181.6)


def good_cell(**over):
    row = {"scope": "SYMBOL", "symbol": "X", "family": "INTRADAY_BREAKDOWN", "side": "PE", "regime_key": KEY,
           "layer": LAYER, "n": 40, "t1_rate": 0.6, "break_even_t1_rate": 0.5, "expectancy": 300.0, "ci_low": 50.0,
           "ci_high": 500.0, "p_value": 0.01, "stressed_expectancy": 120.0, "max_dd": 2000.0, "max_dd_r": 2.0,
           "wf_positive_share": 0.7, "wf_folds": 10, "from_session": "2017-01-02", "to_session": "2026-09-30",
           "sessions": 50, "t_stat": 3.5, "t_stat_sessions": 50, "symbols": 1, "n": 220}
    row.update(over)
    return row


def regime(**over):
    out = {"session": DECISION.isoformat(), "previous_session": "2026-09-30", "market_trend": "TREND_DOWN",
           "market_vol": "NORMAL_VOL", "alignment": "ALIGNED", "s1_direction": -1, "vol_bucket": "VOL2", "codes": []}
    out.update(over)
    return out


def bundle(**over):
    out = {"status": "OK", "run": {"run_id": "r1", "config_version": "v1"}, "live_config_version": "v1",
           "covered_through": "2026-09-30", "age_sessions": 1, "own": good_cell(), "peer": None,
           "real_option": None, "certification": {"verdict": "CERTIFIED", "approval_ref": "SIMULATED-OWNER-OK"}}
    out.update(over)
    return out


def subject(family="INTRADAY_BREAKDOWN", option_type="PE"):
    return backtest_gate._idea_dict(idea(family, option_type))


EVENT = {"event_id": "e1", "type": "NEW_IDEA"}


def verdict(idea_d=None, reg=None, bun=None, config=None):
    return backtest_gate.evaluate(idea_d or subject(), EVENT, reg or regime(), bun or bundle(), config or CONFIG)


def codes(result):
    return {r["code"] for r in result["reasons"]}


# ── config ──────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def enforce_policy(monkeypatch):
    """The enforce routing policy, explicit: the committed mode is advisory by owner decision (D-011), and the
    enforce path must stay tested for when it is switched back on."""
    configured, version = risk_gate.load_config()
    policy = copy.deepcopy(configured)
    policy["backtest_gate"]["mode"] = "enforce"
    policy["backtest_gate"]["allow_override"] = False   # the enforce path as built (T-1357 set true for its holds)
    policy["idea_gate"]["non_blocking_checks"] = [
        c for c in policy["idea_gate"]["non_blocking_checks"] if c != "historical_expectancy"]
    monkeypatch.setattr(risk_gate, "load_config", lambda *a, **k: (policy, version))
    return policy


def test_config_is_advisory_by_owner_decision_and_every_threshold_comes_from_risk_yaml():
    # T-2261 (owner, 29 Oct 2026, D-011: "flip the switch today", all families); enforce_negative (T-1357) before
    assert RISK["backtest_gate"]["mode"] == "advisory"
    assert RISK["backtest_gate"]["on_missing"] == "HOLD" and RISK["backtest_gate"]["allow_override"] is True
    assert all(GATE.get(k) is not None for k in backtest_gate.REQUIRED)
    assert load_validation()["backtest_gate"]["certification_ledger"].endswith(".jsonl")
    assert verdict()["verdict"] == "ELIGIBLE" and verdict()["thresholds"] == "UNCALIBRATED"
    missing = copy.deepcopy(CONFIG)
    del missing["gate"]["min_expectancy_ci_low_rupees"]
    held = verdict(config=missing)
    assert held["verdict"] == "HOLD" and "THRESHOLD_MISSING" in codes(held)


# ── fail-closed matrix (pure) ───────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("bun, reg, code", [
    (bundle(status="NO_CACHE", run=None), regime(), "NO_CACHE"),
    (bundle(status="LOOKUP_ERROR", run=None), regime(), "LOOKUP_ERROR"),
    (bundle(run=None), regime(), "NO_COMPLETE_RUN"),
    (bundle(run={"run_id": "r1", "config_version": "OLD"}), regime(), "CONFIG_VERSION_MISMATCH"),
    (bundle(age_sessions=2), regime(), "STALE"),
    (bundle(covered_through="2026-10-01"), regime(), "CACHE_AFTER_DECISION"),
    (bundle(), regime(market_vol="UNAVAILABLE", codes=["VIX_UNAVAILABLE"]), "VIX_UNAVAILABLE"),
    (bundle(), regime(market_vol="UNAVAILABLE"), "VIX_UNAVAILABLE"),
    (bundle(), regime(codes=["VIX_STALE"]), "VIX_STALE"),
    (bundle(), regime(market_trend="UNAVAILABLE"), "REGIME_UNAVAILABLE"),
    (bundle(), regime(alignment="UNAVAILABLE"), "ALIGNMENT_UNAVAILABLE"),
    (bundle(), regime(s1_direction=None), "DIRECTION_FILTER_UNAVAILABLE"),
    (bundle(), regime(s1_direction=1), "DIRECTION_FILTER_DISAGREES"),
    (bundle(certification=None), regime(), "NOT_CERTIFIED"),
    (bundle(certification={"verdict": "FAILED"}), regime(), "CERTIFICATION_FAILED"),
    (bundle(certification={"verdict": "CERTIFIED"}), regime(), "NOT_APPROVED"),                  # T-1152
    (bundle(certification={"verdict": "CERTIFIED", "approval_ref": "  "}), regime(), "NOT_APPROVED"),
    (bundle(own=None), regime(), "NO_CELL"),
    (bundle(own=good_cell(ci_low=None)), regime(), "MISSING_STAT"),
    (bundle(own=good_cell(expectancy=-10.0)), regime(), "NEGATIVE_EXPECTANCY"),
    (bundle(own=good_cell(ci_low=-5.0)), regime(), "CI_BELOW_MIN"),
    (bundle(own=good_cell(stressed_expectancy=-1.0)), regime(), "COST_STRESS_FAIL"),
    (bundle(own=good_cell(max_dd_r=12.0)), regime(), "DRAWDOWN_EXCEEDED"),   # T-878: > max_drawdown_r 9 R
    (bundle(own=good_cell(max_dd_r=None)), regime(), "MISSING_STAT"),         # old cache row: fails closed
    (bundle(own=good_cell(wf_positive_share=0.3)), regime(), "WALK_FORWARD_FAIL"),
    (bundle(own=good_cell(t1_rate=0.45)), regime(), "T1_RATE_BELOW_MIN"),
])
def test_every_missing_or_failed_input_holds_with_a_named_code(bun, reg, code):
    result = verdict(reg=reg, bun=bun)
    assert result["verdict"] == "HOLD" and code in codes(result), result["reasons"]
    assert result["routing"] == "UNCHANGED" and result["code"] in backtest_gate.TEXT


def test_unproven_and_unmapped_families_hold():
    staged = verdict(subject("STAGED_BREAKOUT", "CE"), reg=regime(s1_direction=1),
                     bun=bundle(own=good_cell(family="STAGED_BREAKOUT", side="CE")))
    assert staged["verdict"] == "HOLD" and "UNPROVEN_FAMILY" in codes(staged)
    unknown = verdict(subject("NO_SUCH_FAMILY"))
    assert unknown["verdict"] == "HOLD" and "UNMAPPED_FAMILY" in codes(unknown)


def test_regime_ineligible_market_and_alignment_hold():
    high = verdict(reg=regime(market_trend="RANGE", market_vol="HIGH_VOL"))   # S5_ORB is not eligible in RANGE
    assert high["verdict"] == "HOLD" and "REGIME_INELIGIBLE" in codes(high)
    against = verdict(reg=regime(alignment="AGAINST"))
    assert against["verdict"] == "HOLD" and "REGIME_INELIGIBLE" in codes(against)


def test_peer_fallback_shrinks_and_own_trades_can_veto():
    peer = good_cell(scope="SECTOR", symbol="SECTOR:Banks", n=200, expectancy=400.0, symbols=8)
    used = verdict(bun=bundle(own=good_cell(n=5, expectancy=-100.0), peer=peer, peer_kind="sector", peer_name="Banks"))
    assert used["verdict"] == "ELIGIBLE" and used["cell"]["source"] == "PEER"
    k = BT["gate_cache"]["peer"]["shrinkage_k"]
    assert used["expectancy"] == round((5 * -100.0 + k * 400.0) / (5 + k), 2)
    assert used["cell"]["peer_source"].startswith("PEER:sector=Banks")
    vetoed = verdict(bun=bundle(own=good_cell(n=12, expectancy=-50.0), peer=peer, peer_kind="sector", peer_name="Banks"))
    assert vetoed["verdict"] == "HOLD" and "SYMBOL_CONTRADICTS" in codes(vetoed)
    too_few = verdict(bun=bundle(own=good_cell(n=12), peer=None))
    assert too_few["verdict"] == "HOLD" and "INSUFFICIENT_TRADES" in codes(too_few)


def test_real_option_layer_vetoes_a_modelled_pass():
    real = good_cell(layer="REAL_OPTION|minute", n=12, expectancy=-200.0)
    result = verdict(bun=bundle(real_option=real))
    assert result["verdict"] == "HOLD" and "REAL_OPTION_CONTRADICTS" in codes(result)
    assert verdict(bun=bundle(real_option=good_cell(layer="REAL_OPTION|minute", n=3, expectancy=-200.0)))["verdict"] == "ELIGIBLE"


def test_the_deleted_shadow_mode_is_refused_as_invalid():
    """T-2351 (D-011 made advisory the one non-holding mode): a config that still says shadow is INVALID_MODE, never
    ELIGIBLE (old code: shadow was a valid mode)."""
    assert "shadow" not in backtest_gate.MODES
    old = verdict(config={**CONFIG, "gate": {**CONFIG["gate"], "mode": "shadow"}})
    assert old["verdict"] == "HOLD" and "INVALID_MODE" in codes(old)
    assert "INVALID_MODE" not in codes(verdict(config={**CONFIG, "gate": {**CONFIG["gate"], "mode": "advisory"}}))


def test_never_eligible_by_default():
    empty = backtest_gate.evaluate(subject(), EVENT, {}, {}, CONFIG)
    assert empty["verdict"] == "HOLD"
    assert backtest_gate.evaluate(subject(), EVENT, {}, {}, {})["verdict"] in ("HOLD", "N/A")
    assert backtest_gate.error_verdict(subject(), EVENT, RuntimeError("x"))["code"] == "EVALUATION_ERROR"


def test_freshness_counts_sessions_since_the_cache_covered():
    run = {"finished_at": "2026-09-30T13:00:00+00:00", "as_of": None}         # 18:30 IST: covers 30 Sep
    assert backtest_gate.covered_through(run) == "2026-09-30"
    assert backtest_gate.age_sessions("2026-09-30", DECISION) == 1
    assert backtest_gate.age_sessions("2026-09-29", DECISION) == 2         # 30 Sep missing
    assert backtest_gate.age_sessions("2026-09-26", DECISION) == 4         # Saturday: 28, 29, 30 Sep missing
    early = {"finished_at": "2026-09-30T05:00:00+00:00", "as_of": None}      # 10:30 IST: covers 29 Sep only
    assert backtest_gate.covered_through(early) == "2026-09-29"
    assert backtest_gate.covered_through({"as_of": "2026-10-01"}) == "2026-09-30"


def test_s1_direction_filter_uses_the_library_params():
    params = LIBRARY["classes"]["S1_TSMOM"]["params"]
    assert backtest_gate.s1_direction(daily(2000, -2), params) == -1
    assert backtest_gate.s1_direction(daily(1000, 2), params) == 1
    assert backtest_gate.s1_direction(daily(1000, 2, count=50), params) is None


# ── live path: IdeaStore.save_ideas ─────────────────────────────────────────────────────────────────────────

@pytest.fixture
def gate_root(tmp_path, monkeypatch):
    """A temporary data root with a COMPLETE gate run for the live config version, an eligible own cell and a
    CERTIFIED family x regime cell; India VIX comes from a stub (no backtest candle cache needed). risk.yaml is read
    as PROMOTING_RISK (OPTION decides on the real-option layer, T-497); the gate config version is the file's."""
    monkeypatch.setattr(risk_gate, "load_config", lambda *_a, **_k: (PROMOTING_RISK, "test"))
    root = tmp_path / "data"
    root.mkdir()
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(root))
    store = gate_store.GateStore(gate_store.store_path(root, BT))
    store.initialize()
    version = gate_store.gate_config_version()
    run_id = store.begin_run(version)
    store.finish_run(run_id, version, [good_cell()], [], trials=1)
    with store.connect() as conn:   # the run finished after the 30 Sep close (covers the previous session)
        conn.execute("UPDATE runs SET finished_at = ?", ("2026-09-30T13:00:00+00:00",))
    store.record_certification({"family": "INTRADAY_BREAKDOWN", "side": "PE", "market_regime": "ALL",   # T-1584
                                "layer": LAYER, "config_version": version, "verdict": "CERTIFIED",
                                "evaluated_at": "2026-09-30T14:00:00+00:00", "dev": {}, "holdout": {}})
    store.record_approval("INTRADAY_BREAKDOWN", "PE", "ALL", LAYER, version, "SIMULATED-OWNER-OK")
    vix = [Bar(b.ts, 12.0, 12.5, 11.5, 30.0 - n * 0.06, 0) for n, b in enumerate(daily(100, 0))]
    monkeypatch.setattr(backtest_gate, "_vix_bars", lambda *_: vix)
    return {"root": root, "store": store, "version": version}


def live_store(path: Path) -> IdeaStore:
    store = IdeaStore(path, "LIVE")
    store.initialize()
    store.upsert_daily_bars("NIFTY_50", daily(26000, -15))     # steady down-trend: TREND_DOWN
    store.upsert_daily_bars("X", daily(2600, -2))              # X below its EMAs and SMA200: S1 short, PE aligned
    return store


def test_new_entry_event_carries_a_frozen_verdict(tmp_path, gate_root, enforce_policy):
    store = live_store(tmp_path / "live.sqlite3")
    created = store.save_ideas([idea()])
    stored = created[0]["payload"]["backtest_gate"]
    assert stored["verdict"] == "ELIGIBLE", stored["reasons"]
    assert stored["mode"] == "enforce" and stored["routing"] == "RELEASED"
    assert stored["layer"] == LAYER and stored["regime"]["regime_key"] == KEY and stored["n"] == 220
    assert stored["config_version"] == gate_root["version"] and stored["evaluated_at"]
    event_detail = store.ideas()[0]["events"][0]["detail"]["backtest_gate"]
    assert event_detail == stored
    # the nightly cache changes afterwards: the stored verdict does not
    with gate_root["store"].connect() as conn:
        conn.execute("UPDATE cells SET expectancy = -999")
    store.save_ideas([idea()])                                  # same event: not re-evaluated, not re-routed
    assert store.inbox.get(created[0]["event_id"])["payload"]["backtest_gate"] == stored
    settings = make_settings(tmp_path / "live.sqlite3", insight=False)
    with TestClient(create_app(settings)) as client:
        # T-566: lists carry the compact record (verdict kept); view=full returns the stored one unchanged
        assert client.get("/api/ideas/inbox").json()["items"][0]["payload"]["backtest_gate"]["verdict"] == "ELIGIBLE"
        item = client.get("/api/ideas/inbox", params={"view": "full"}).json()["items"][0]
        assert item["payload"]["backtest_gate"] == stored
        config = client.get("/api/ideas/ideas/config").json()
        assert config["backtest_gate"]["mode"] == "enforce" and config["backtest_gate"]["min_trades"] == GATE["min_trades"]


def test_no_cache_file_holds_and_nothing_errors(tmp_path, monkeypatch, enforce_policy):
    root = tmp_path / "empty"
    root.mkdir()
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(root))
    monkeypatch.setattr(backtest_gate, "_vix_bars", lambda *_: [])
    store = live_store(tmp_path / "live.sqlite3")
    created = store.save_ideas([idea()])
    v = created[0]["payload"]["backtest_gate"]
    assert created[0]["status"] == "HELD_BACKTEST"
    assert v["verdict"] == "HOLD" and {"NO_CACHE", "VIX_UNAVAILABLE"} <= codes(v)


def test_an_exception_while_gathering_inputs_holds_and_still_saves(tmp_path, gate_root, monkeypatch, enforce_policy):
    def boom(*_a, **_k):
        raise RuntimeError("SIMULATED failure")
    monkeypatch.setattr(gate_store, "load_strategies", boom)
    store = live_store(tmp_path / "live.sqlite3")
    created = store.save_ideas([idea()])
    assert created[0]["status"] == "HELD_BACKTEST"
    assert created[0]["payload"]["backtest_gate"]["code"] == "EVALUATION_ERROR"


def test_advisory_hold_routes_exactly_as_with_the_gate_off(tmp_path, gate_root, monkeypatch):
    """A HELD idea still reaches PENDING_APPROVAL with the same category, title, message, risk-gate verdict and
    approval behaviour as with the gate off; only the payload gains the stored verdict."""
    # T-229: these fixtures are dated in the past; pin the lapse clock inside their session so the queue rules
    # (which would otherwise lapse them) do not change what this test checks.
    from ideas.ideas import monitor
    monkeypatch.setattr(monitor, "clock", lambda: datetime(2026, 10, 1, 10, 55, tzinfo=IST))
    from ideas.tests.test_t1775_essential_unavailable import essentials_verified
    essentials_verified(monkeypatch)   # T-1775: this test compares backtest modes; the essentials are verified
    configured_risk, risk_version = risk_gate.load_config()
    def run(name: str, mode: str):
        gate = {**GATE, "mode": mode}
        policy = copy.deepcopy(configured_risk)
        policy['backtest_gate']['mode'] = mode
        # Explicit legacy-policy test: every config reader sees that policy,
        # rather than mixing an advisory store with the current enforce router.
        monkeypatch.setattr(risk_gate, 'load_config', lambda *a, **k: (policy, risk_version))
        monkeypatch.setattr(backtest_gate, "load_settings",
                            lambda: {"gate": gate, "entry_events": RISK["idea_gate"]["entry_events"]})
        store = live_store(tmp_path / f"{name}.sqlite3")
        created = store.save_ideas([idea("STAGED_BREAKDOWN", "PE")])   # UNPROVEN family: HOLD
        settings = make_settings(tmp_path / f"{name}.sqlite3", insight=False)
        with TestClient(create_app(settings)) as client:
            listed = client.get("/api/ideas/inbox").json()
            event_id = created[0]["event_id"]
            refused = client.post(f"/api/ideas/inbox/{event_id}/approve", json={"note": ""})
            approved = client.post(f"/api/ideas/inbox/{event_id}/approve",
                                   json={"override_reason": "SIMULATED: same path in both modes"})
        return created, listed, refused, approved
    off, off_list, off_refused, off_ok = run("off", "off")
    on, on_list, on_refused, on_ok = run("advisory", "advisory")
    assert "backtest_gate" not in off[0]["payload"]
    assert on[0]["payload"]["backtest_gate"]["verdict"] == "HOLD"
    assert "UNPROVEN_FAMILY" in codes(on[0]["payload"]["backtest_gate"])
    assert len(off) == len(on)
    for a, b in zip(off, on):
        assert {k: v for k, v in a.items() if k not in ("payload", "received_at")} == \
               {k: v for k, v in b.items() if k not in ("payload", "received_at")}
        assert {k: v for k, v in b["payload"].items() if k != "backtest_gate"} == a["payload"]
        assert b["status"] == "PENDING_APPROVAL"
    assert off_list["counts"] == on_list["counts"] and off_list["pending_by_segment"] == on_list["pending_by_segment"]
    assert off_list["items"][0]["risk_gate"]["verdict"] == on_list["items"][0]["risk_gate"]["verdict"]
    assert off_refused.status_code == on_refused.status_code
    # T-2127: neither card is TAKE (no backtest proof, no live quote), so both refuse the written reason alike
    assert off_ok.status_code == on_ok.status_code == 409
    assert "Watch only - do not trade" in off_ok.json()["detail"] and "Watch only - do not trade" in on_ok.json()["detail"]


def test_exit_events_get_no_verdict(tmp_path, gate_root):
    store = live_store(tmp_path / "live.sqlite3")
    i = idea()
    i.emit("STOP_HIT", datetime(2026, 10, 1, 11, 30, tzinfo=IST), 42.0, return_pct=-17.65)
    created = store.save_ideas([i])
    by_type = {c["payload"]["event_type"]: c["payload"] for c in created}
    assert "backtest_gate" in by_type["NEW_IDEA"] and "backtest_gate" not in by_type["STOP_HIT"]


# ── certification ledger and track record ───────────────────────────────────────────────────────────────────

def trades(sessions: int = 160, per_session: int = 10) -> list[dict]:
    out = []
    for n, day in enumerate(weekdays_before(date(2026, 12, 31), sessions)):
        for k in range(per_session):
            win = (n + k) % 4 != 0
            out.append({"layer": LAYER.split("|")[0], "interval": LAYER.split("|")[1], "symbol": "X",
                        "family": "INTRADAY_BREAKDOWN",
                        "side": "PE", "session": day.isoformat(), "entry_at": f"{day.isoformat()}T10:{10 + k}:00+05:30",
                        "outcome": "T1_BEFORE_STOP" if win else "STOP_FIRST", "net_rupees": 900.0 if win else -600.0,
                        "slippage_rupees": 20.0, "risk_rupees": 1000.0, "reward_rupees": 1200.0, "cost_rupees": 60.0,
                        "horizon_complete": True, "market_trend": "TREND_DOWN", "market_vol": "NORMAL_VOL",
                        "alignment": "ALIGNED", "market_regime": "TREND_DOWN|NORMAL_VOL", "regime_key": KEY,
                        "sector": None, "vol_bucket": None,
                        # T-2421: the gate judges the managed exit (labelling.certify_exit); same figures here
                        "managed_exit": {"outcome": "T1_BEFORE_STOP" if win else "STOP_FIRST",
                                         "net_rupees": 900.0 if win else -600.0, "cost_rupees": 60.0}})
    return out


def test_holdout_is_evaluated_once_and_a_second_evaluation_is_refused(tmp_path):
    validation = load_validation()
    store = gate_store.GateStore(tmp_path / "gate.sqlite3")
    store.initialize()
    rows = trades()
    key = ("INTRADAY_BREAKDOWN", "PE", "ALL", LAYER)    # T-1584: one cell per family x side x layer
    first = certify(rows, GATE, BT["gate_cache"], validation, LIBRARY, "v1", lambda k: store.first_certification(*k))
    assert [r["verdict"] for r in first["records"]] == ["CERTIFIED"], first["cells"]
    assert first["trial_ledger"] and first["trial_ledger"][0]["status"] == "CERTIFIED"
    for record in first["records"]:
        store.record_certification(record)
    second = certify(rows, GATE, BT["gate_cache"], validation, LIBRARY, "v1", lambda k: store.first_certification(*k))
    assert second["records"] == []
    assert [c["status"] for c in second["cells"] if c["family"] == key[0]] == ["REFUSED_REPEAT"]
    repeat = certify(rows, GATE, BT["gate_cache"], validation, LIBRARY, "v1", lambda k: store.first_certification(*k),
                     repeat={key})
    assert [r["repeat"] for r in repeat["records"]] == [True]
    store.record_certification(repeat["records"][0])
    assert store.certification(*key, "v1")["repeat"] == 0          # the gate reads only the first evaluation
    assert len(store.certifications("v1")) == 2
    other_version = certify(rows, GATE, BT["gate_cache"], validation, LIBRARY, "v2",
                            lambda k: store.first_certification(*k),
                            spent=lambda k, sessions: store.spent_holdout(*k, sessions))
    assert other_version["records"] == []                         # tuning cannot spend the holdout again (T-1155)
    assert [c["status"] for c in other_version["cells"] if c["family"] == key[0]] == ["REFUSED_SPENT_HOLDOUT"]


def test_development_failure_never_looks_at_the_holdout():
    rows = trades()
    for t in rows:
        t["net_rupees"] = t["managed_exit"]["net_rupees"] = -abs(t["net_rupees"])   # T-2421: the judged exit too
    result = certify(rows, GATE, BT["gate_cache"], load_validation(), LIBRARY, "v1", lambda k: None)
    cell = [c for c in result["cells"] if c["family"] == "INTRADAY_BREAKDOWN"][0]
    assert result["records"] == [] and cell["status"] == "DEVELOPMENT_FAIL" and "holdout" not in cell


def test_unproven_families_are_never_certified():
    rows = [dict(t, family="STAGED_BREAKDOWN") for t in trades()]
    result = certify(rows, GATE, BT["gate_cache"], load_validation(), LIBRARY, "v1", lambda k: None)
    assert result["records"] == [] and {c["status"] for c in result["cells"]} == {"UNPROVEN_FAMILY"}


def test_benjamini_hochberg_controls_the_false_discovery_rate():
    assert benjamini_hochberg({"a": 0.01, "b": 0.04, "c": 0.5}, 0.1) == {"a", "b"}
    assert benjamini_hochberg({"a": 0.2, "b": None}, 0.1) == set()


def test_gate_track_record_is_reproducible():
    rows = trades()
    args = (rows, BT, GATE, LIBRARY, 3, 0.25, [], 10)
    first, second = track_record(*args), track_record(*args)
    assert first == second
    counted = sum(v["n"] for v in first["total"].values())
    months = {m["month"] for m in first["months"]}
    assert counted == sum(1 for t in rows if t["session"][:7] in months) and len(months) == 3
    assert json.dumps(first, sort_keys=True)


def test_committed_option_families_are_unproven():
    """T-943 (T-877): the intraday option and stock pullback mappings are not shown to hold, so the committed library
    marks them UNPROVEN: the gate holds them as UNPROVEN_FAMILY and certification never looks at their holdout. Their
    class / mapping keys stay (rule_version hashes them; a status is not a rule), so the rule versions are unchanged."""
    library = _COMMITTED_LOAD()
    families = library["families"]
    # T-1836: the stock BREAKOUT family's S3 'variant' mapping makes the same over-claim (fitted to 3 external alerts)
    for name in ("INTRADAY_BREAKOUT", "INTRADAY_BREAKDOWN", "PULLBACK", "BREAKOUT"):
        assert families[name]["status"] == "UNPROVEN", name
    assert families["INTRADAY_BREAKOUT"]["class"] == families["INTRADAY_BREAKDOWN"]["class"] == "S5_ORB"
    assert (families["BREAKOUT"]["class"], families["BREAKOUT"]["mapping"]) == ("S3_CHANNEL_BREAKOUT", "variant")
    committed = {**CONFIG, "library": library}
    out = verdict(config=committed)
    assert out["verdict"] == "HOLD" and out["code"] == "UNPROVEN_FAMILY"
    # enforce_negative (T-1357) still holds a negative-expectancy entry of an UNPROVEN family: the figure is computed
    negative = verdict(bun=bundle(own=good_cell(expectancy=-200.0, ci_low=-400.0, stressed_expectancy=-300.0)),
                       config=committed)
    assert negative["code"] == "UNPROVEN_FAMILY" and backtest_gate.negative_expectancy(negative) == -200.0
    rows = [dict(t, family="INTRADAY_BREAKDOWN") for t in trades()]
    result = certify(rows, GATE, BT["gate_cache"], load_validation(), library, "v1", lambda k: None)
    assert result["records"] == [] and {c["status"] for c in result["cells"]} == {"UNPROVEN_FAMILY"}

