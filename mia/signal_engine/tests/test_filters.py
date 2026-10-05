"""T-303: optional candidate filters (VWAP side, PDH/PDL proximity, relative volume). All OFF by default; each one is one more
fail-closed trigger condition with its evidence recorded; the replay harness compares each filter off/on on identical data."""
from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest

from signal_engine import filters as F
from signal_engine import replay_report as rr
from signal_engine import scanner as S
from signal_engine.config import ConfigError, config_hash, load_config, parse_config
from signal_engine.rules import evaluate
from signal_engine.state import step
from signal_engine.types import Bar, SymbolState
from signal_engine.warmup import load_minute_history

from .b_fixtures import IST, at, build_ctx, make_cfg, setup_specs
from .test_replay_report import _synthetic_candles

CFG = make_cfg()
BOTH = pytest.mark.parametrize("mirror", [False, True], ids=["CE", "PE"])
TS = at(10, 20)


def ev(mirror, filters, cfg=CFG):
    ctx = replace(build_ctx(setup_specs(), TS, mirror=mirror), filters=filters)
    return evaluate("PE" if mirror else "CE", ctx, SymbolState("NIFTY"), cfg.rules)


def c(e, cid):
    return next(x for x in e.conditions if x.id == cid)


# ---- defaults: nothing changes ---------------------------------------------------------------------------------------
def test_every_filter_is_off_by_default_and_the_hash_is_unchanged():
    cf = CFG.candidate_filters
    assert (cf.vwap_side.enabled, cf.pdh_pdl.enabled, cf.rvol.enabled) == (False, False, False)
    assert not F.any_enabled(cf)
    raw = CFG.as_dict()
    assert CFG.hash == config_hash({"rules": raw["rules"], "gateway": raw["gateway"]})      # the pre-T-303 value


def test_enabling_a_filter_changes_the_stamped_hash():
    assert make_cfg(**{"candidate_filters.vwap_side.enabled": True}).hash != CFG.hash


def test_no_filters_means_no_extra_condition_and_same_decision():
    for mirror in (False, True):
        e = ev(mirror, None)
        assert not [x for x in e.conditions if x.id in F.FILTER_IDS] and e.trigger_ok is True


def test_filter_keys_are_validated():
    with pytest.raises(ConfigError, match="candidate_filters.rvol.min_ratio"):
        make_cfg(**{"candidate_filters.rvol.min_ratio": 0})
    with pytest.raises(ConfigError, match="candidate_filters.vwap_side.enabled"):
        make_cfg(**{"candidate_filters.vwap_side.enabled": "yes"})


# ---- VWAP side -------------------------------------------------------------------------------------------------------
# textbook bar: CE close 111 / PE close 89 (mirror), ATR 10
@BOTH
@pytest.mark.parametrize("delta,ok", [(-0.01, True), (0.0, False), (0.01, False)])
def test_vwap_side_boundary(mirror, delta, ok):
    close = 89.0 if mirror else 111.0
    vwap = close + (-delta if mirror else delta)           # CE: vwap just below close is fine; PE: vwap just above close
    e = ev(mirror, {"vwap_side": {"vwap": vwap}})
    assert c(e, "filter_vwap").ok is ok and e.trigger_ok is ok
    assert c(e, "filter_vwap").label and c(e, "filter_vwap").threshold == vwap


@BOTH
def test_vwap_unknown_fails_closed(mirror):
    e = ev(mirror, {"vwap_side": {"vwap": None}})
    assert c(e, "filter_vwap").ok is None and e.trigger_ok is False and "filter_vwap" in e.unknown
    assert e.arm_ok is True                                # arming is not affected by the optional filters


# ---- PDH / PDL proximity ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("pdh,ok", [(115.0, False),        # 0.4 ATR below PDH: blocked
                                    (115.99, False), (116.0, True),   # exactly 0.5 ATR: allowed
                                    (111.0, False),        # at PDH: distance 0 -> blocked
                                    (110.99, True), (90.0, True)])    # already beyond PDH
def test_pdh_proximity_ce(pdh, ok):
    e = ev(False, {"pdh_pdl": {"pdh": pdh, "pdl": 80.0, "proximity_atr": 0.5}})
    assert c(e, "filter_pdh_pdl").ok is ok and e.trigger_ok is ok


@pytest.mark.parametrize("pdl,ok", [(85.0, False), (84.0, True), (89.0, False), (89.01, True)])
def test_pdl_proximity_pe(pdl, ok):
    e = ev(True, {"pdh_pdl": {"pdh": 120.0, "pdl": pdl, "proximity_atr": 0.5}})     # PE close is 89
    assert c(e, "filter_pdh_pdl").ok is ok and e.trigger_ok is ok


@BOTH
def test_pdh_pdl_unknown_level_fails_closed(mirror):
    e = ev(mirror, {"pdh_pdl": {"pdh": None, "pdl": None, "proximity_atr": 0.5}})
    assert c(e, "filter_pdh_pdl").ok is None and e.trigger_ok is False


# ---- relative volume -------------------------------------------------------------------------------------------------
@BOTH
@pytest.mark.parametrize("rv,ok", [(1.0, True), (0.99, False), (3.0, True)])
def test_rvol_minimum(mirror, rv, ok):
    e = ev(mirror, {"rvol": {"rvol": rv, "min_ratio": 1.0}})
    assert c(e, "filter_rvol").ok is ok and e.trigger_ok is ok


@BOTH
def test_rvol_unknown_fails_closed(mirror):
    e = ev(mirror, {"rvol": {"rvol": None, "min_ratio": 1.0}})
    assert c(e, "filter_rvol").ok is None and e.trigger_ok is False


def test_all_pass_keeps_the_trigger_and_failing_one_blocks_it():
    ok = {"vwap_side": {"vwap": 100.0}, "pdh_pdl": {"pdh": 150.0, "pdl": 80.0, "proximity_atr": 0.5},
          "rvol": {"rvol": 2.0, "min_ratio": 1.0}}
    assert ev(False, ok).trigger_ok is True
    bad = {**ok, "rvol": {"rvol": 0.5, "min_ratio": 1.0}}
    assert ev(False, bad).trigger_ok is False


# ---- pure input builders ---------------------------------------------------------------------------------------------
def _bars(hh, mm, n, price, vol):
    start = datetime(2026, 10, 6, hh, mm, tzinfo=IST)
    return [Bar("X", "1m", start + timedelta(minutes=i), price, price, price, price, vol, "TICKS") for i in range(n)]


def test_build_inputs_none_when_every_filter_off():
    assert F.build_inputs(CFG.candidate_filters, today_1m=[], close=TS, profile=None, pdh=1.0, pdl=1.0) is None


def test_vwap_uses_only_bars_closed_at_the_5m_close():
    cfg = make_cfg(**{"candidate_filters.vwap_side.enabled": True})
    bars = _bars(9, 15, 5, 100.0, 10) + _bars(9, 20, 1, 200.0, 10)       # the 09:20 minute closes AFTER the 09:20 5m close
    out = F.build_inputs(cfg.candidate_filters, today_1m=bars, close=datetime(2026, 10, 6, 9, 20, tzinfo=IST), profile=None,
                         pdh=None, pdl=None)
    assert out == {"vwap_side": {"vwap": pytest.approx(100.0)}}
    none_vol = _bars(9, 15, 5, 100.0, 0)
    assert F.build_inputs(cfg.candidate_filters, today_1m=none_vol, close=datetime(2026, 10, 6, 9, 20, tzinfo=IST), profile=None,
                          pdh=None, pdl=None)["vwap_side"]["vwap"] is None


def test_rvol_at_matches_the_profile_offset_and_is_unknown_without_one():
    avg = tuple([None] * 375)
    avg = tuple(100.0 * (i + 1) if i == 4 else None for i in range(375))        # only minute offset 4 (09:19) is known
    prof = S.RvolProfile(avg, 5)
    closed = _bars(9, 15, 5, 100.0, 50)                                          # cumulative 250 by 09:20
    assert F.rvol_at(prof, closed, datetime(2026, 10, 6, 9, 20, tzinfo=IST)) == pytest.approx(250.0 / 500.0)
    assert F.rvol_at(None, closed, datetime(2026, 10, 6, 9, 20, tzinfo=IST)) is None
    assert F.rvol_at(prof, closed, datetime(2026, 10, 6, 9, 25, tzinfo=IST)) is None     # profile has no value there
    assert F.rvol_at(prof, [], datetime(2026, 10, 6, 9, 20, tzinfo=IST)) is None


# ---- evidence on the signal --------------------------------------------------------------------------------------------
def test_signal_records_the_filter_inputs_and_conditions():
    cfg = make_cfg(**{"candidate_filters.vwap_side.enabled": True})
    ctx = replace(build_ctx(setup_specs(), TS), filters={"vwap_side": {"vwap": 100.0}})
    st = SymbolState("NIFTY")
    # run the arming bar first (the trigger bar of setup_specs also arms in one step), then check the emitted signal
    _st, _tr, sig = step(st, ctx, cfg, emit=True, token=1)
    assert sig is not None
    assert sig.data_quality["filters"] == {"vwap_side": {"vwap": 100.0}}
    assert any(x.id == "filter_vwap" and x.ok is True for x in sig.conditions)
    assert sig.config_hash == cfg.hash and cfg.hash != CFG.hash


# ---- replay comparison harness -----------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def data_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("minute_filters")
    (d / "SYN.json").write_text(json.dumps({"symbol": "SYN", "candles": _synthetic_candles(7, 34)}), encoding="utf-8")
    return d


@pytest.fixture(scope="module")
def bars(data_dir):
    return load_minute_history(data_dir / "SYN.json", date(2100, 1, 1))


def test_filter_variant_configs_differ_only_in_the_filters():
    base = load_config()
    v = rr.filter_variant_configs(base)
    assert list(v) == ["off", "vwap", "pdh_pdl", "rvol", "all"]
    flags = {n: (c.candidate_filters.vwap_side.enabled, c.candidate_filters.pdh_pdl.enabled, c.candidate_filters.rvol.enabled)
             for n, c in v.items()}
    assert flags == {"off": (False, False, False), "vwap": (True, False, False), "pdh_pdl": (False, True, False),
                     "rvol": (False, False, True), "all": (True, True, True)}
    for c_ in v.values():
        d = c_.as_dict()
        d["candidate_filters"] = base.as_dict()["candidate_filters"]
        assert d == base.as_dict()                          # thresholds are never touched
    assert v["off"].hash == base.hash


def test_off_variant_equals_the_plain_replay_and_filters_leave_evidence(bars):
    base = load_config()
    res = rr.run_symbol_variants("SYN", bars, rr.filter_variant_configs(base))
    assert rr._digest(res["off"]) == rr._digest(rr.run_symbol("SYN", bars, base))
    for s in res["off"].signals:
        assert not set(s["conditions"]) & set(F.FILTER_IDS)
    for name, ids in (("vwap", {"filter_vwap"}), ("pdh_pdl", {"filter_pdh_pdl"}), ("rvol", {"filter_rvol"}),
                      ("all", set(F.FILTER_IDS))):
        for s in res[name].signals:
            assert ids <= set(s["conditions"]) and all(s["conditions"][i]["ok"] is True for i in ids)
    # non-vacuous: the filters were evaluated and failed on some bars
    assert res["all"].marginal_fail["WATCH"]["filter_vwap"] + res["all"].marginal_fail["ARMED"]["filter_vwap"] > 0


def test_variants_differing_in_a_rule_are_still_refused(bars):
    raw = load_config().as_dict()
    raw["rules"]["volume"]["ratio_min"] = 2.0
    with pytest.raises(ValueError, match="only in scanner.prefilter and candidate_filters"):
        rr.run_symbol_variants("SYN", bars, {"a": load_config(), "b": parse_config(raw)})


def test_cli_filter_compare_report_is_deterministic_and_descriptive(data_dir, tmp_path):
    out1, out2 = tmp_path / "a.md", tmp_path / "b.md"
    for out in (out1, out2):
        assert rr.main(["--filter-compare", "--out", str(out), "--data-dir", str(data_dir), "--sessions", "10"]) == 0
    t1 = out1.read_bytes()
    assert t1.replace(str(out1).encode(), b"OUT") == out2.read_bytes().replace(str(out2).encode(), b"OUT")
    assert b"\r\n" not in t1
    text = t1.decode("utf-8")
    for needle in ("REPLAY", "UNPROVEN", "UNCALIBRATED", "all candidate filters OFF", "VWAP side only", "PDH/PDL proximity only",
                   "relative-volume minimum only", "removed (only in off)", "no conclusion about any filter"):
        assert needle in text, needle
