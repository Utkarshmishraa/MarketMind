"""R-088 / T-312: the price-action pre-filter inside the rules and the state machine, and the config block that drives it."""
from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
import yaml

from signal_engine import config as C
from signal_engine.rules import evaluate
from signal_engine.state import step
from signal_engine.types import SymbolState

from .b_fixtures import at, build_ctx, make_cfg
from .test_state import textbook_day

CFG = make_cfg()
BOTH = pytest.mark.parametrize("mirror", [False, True], ids=["CE", "PE"])


def pf(ce=True, pe=False, *, enabled=True, change=1.0, tag="BREAKOUT_PDH", min_move=0.5, require_tag=False):
    return {"enabled": enabled, "ce": ce, "pe": pe, "change_pct": change, "tag": tag, "min_move_pct": min_move,
            "require_tag": require_tag}


def run_day(prefilter, mirror=False, cfg=CFG):
    specs = textbook_day()
    st = SymbolState("NIFTY")
    sigs, states = [], []
    for i in range(len(specs)):
        ctx = build_ctx(specs[: i + 1], at(9, 20) + timedelta(minutes=5 * i), mirror=mirror)
        ctx = replace(ctx, prefilter=prefilter)
        st, _tr, sig = step(st, ctx, cfg, emit=True, token=256265)
        states.append(st)
        if sig:
            sigs.append(sig)
    return st, sigs, states


def test_without_a_prefilter_the_rules_are_unchanged():
    st, sigs, _ = run_day(None)
    assert len(sigs) == 1 and len(sigs[0].conditions) == 11 and "prefilter" not in sigs[0].data_quality
    ctx = build_ctx(textbook_day(), at(9, 20) + timedelta(minutes=5 * 12))
    assert [c.id for c in evaluate("CE", ctx, SymbolState("NIFTY"), CFG.rules).conditions][-1] == "cooldown"


@BOTH
def test_passing_prefilter_keeps_the_signal_and_records_the_evidence(mirror):
    side = "PE" if mirror else "CE"
    st, sigs, _ = run_day(pf(ce=not mirror, pe=mirror, change=-1.2 if mirror else 1.2), mirror)
    assert len(sigs) == 1 and sigs[0].side == side
    sig = sigs[0]
    assert len(sig.conditions) == 12 and sig.conditions[-1].id == "prefilter" and sig.conditions[-1].ok is True
    assert sig.data_quality["prefilter"] == {"enabled": True, "passed": True, "change_pct": -1.2 if mirror else 1.2,
                                             "tag": "BREAKOUT_PDH", "min_move_pct": 0.5, "require_tag": False}
    assert sig.data_quality["warm"] is True and sig.data_quality["gap_open"] is False


@BOTH
def test_failing_prefilter_blocks_arming_and_signal(mirror):
    st, sigs, states = run_day(pf(ce=False, pe=False, change=0.2, tag=None), mirror)
    assert sigs == [] and all(s.state == "WATCH" for s in states)
    assert "prefilter" in states[10].reason


@BOTH
def test_unknown_prefilter_input_fails_closed(mirror):
    st, sigs, states = run_day(pf(ce=None, pe=None, change=None, tag=None), mirror)
    assert sigs == [] and all(s.state == "WATCH" for s in states)
    ctx = replace(build_ctx(textbook_day(), at(9, 20) + timedelta(minutes=5 * 12), mirror=mirror),
                  prefilter=pf(None, None, change=None))
    ev = evaluate("PE" if mirror else "CE", ctx, SymbolState("NIFTY"), CFG.rules)
    cond = next(c for c in ev.conditions if c.id == "prefilter")
    assert cond.ok is None and "unavailable" in cond.label and "prefilter" in ev.unknown and ev.arm_ok is False


def test_wrong_direction_prefilter_blocks_the_other_side():
    # a Falling stock (pe passes) cannot produce the CE signal of the textbook (CE) day
    _, sigs, _ = run_day(pf(ce=False, pe=True, change=-1.0))
    assert sigs == []


def test_disabled_prefilter_adds_no_condition():
    st, sigs, _ = run_day(pf(ce=False, pe=False, enabled=False, change=0.0))
    assert len(sigs) == 1 and len(sigs[0].conditions) == 11
    assert sigs[0].data_quality["prefilter"]["enabled"] is False


def test_require_tag_label_and_threshold_on_the_condition():
    ctx = replace(build_ctx(textbook_day(), at(9, 20) + timedelta(minutes=5 * 12)),
                  prefilter=pf(require_tag=True, tag="ORB_UP", min_move=0.7))
    c = next(x for x in evaluate("CE", ctx, SymbolState("NIFTY"), CFG.rules).conditions if x.id == "prefilter")
    assert c.ok is True and c.threshold == 0.7 and c.value == 1.0 and "BREAKOUT_PDH/ORB_UP" in c.label and "tag ORB_UP" in c.label
    p = next(x for x in evaluate("PE", ctx, SymbolState("NIFTY"), CFG.rules).conditions if x.id == "prefilter")
    assert p.threshold == -0.7 and "BREAKDOWN_PDL/ORB_DOWN" in p.label


def test_evaluate_does_not_mutate_the_state_or_context():
    st = SymbolState("NIFTY")
    ctx = replace(build_ctx(textbook_day(), at(9, 20) + timedelta(minutes=5 * 12)), prefilter=pf())
    snapshot = (st.state, st.side, st.cooldown_until, st.touch_extreme, dict(ctx.prefilter))
    evaluate("CE", ctx, st, CFG.rules)
    evaluate("PE", ctx, st, CFG.rules)
    assert snapshot == (st.state, st.side, st.cooldown_until, st.touch_extreme, ctx.prefilter)


# --- config ------------------------------------------------------------------------------------------------------------------------------
def raw():
    return yaml.safe_load(C.DEFAULT_CONFIG.read_text(encoding="utf-8"))


def test_defaults_are_the_documented_ones_and_prefilter_is_on_without_tags():
    sc = C.load_config().scanner
    assert (sc.enabled, sc.min_move_pct, sc.strong_move_pct, sc.gap_min_pct, sc.orb_minutes, sc.confirm_on_close, sc.top_n) == \
           (True, 0.5, 2.0, 0.5, 15, True, 15)
    assert (sc.rvol_sessions, sc.rvol_min_sessions, sc.refresh_min_interval_s, sc.max_tick_age_s) == (10, 5, 3.0, 120)
    assert sc.prefilter.enabled is True and sc.prefilter.min_move_pct is None and sc.prefilter.require_tag is False


def test_every_scanner_default_is_marked_uncalibrated_in_the_yaml():
    text = C.DEFAULT_CONFIG.read_text(encoding="utf-8")
    block = text[text.index("\nscanner:"): text.index("\nrules:")]
    assert "UNCALIBRATED" in block and "OBSERVE ONLY" in block and "10-prefilter-replay" in block
    for key in ("min_move_pct", "strong_move_pct", "gap_min_pct", "orb_minutes", "rvol_sessions"):
        line = next(ln for ln in block.splitlines() if ln.strip().startswith(key))
        assert "UNCALIBRATED" in line, key
    assert "UNCALIBRATED, observe-mode only" in block


@pytest.mark.parametrize("path,value,fragment", [
    (("scanner", "min_move_pct"), -0.1, "scanner.min_move_pct"),
    (("scanner", "orb_minutes"), 0, "scanner.orb_minutes"),
    (("scanner", "orb_minutes"), 5.5, "scanner.orb_minutes"),
    (("scanner", "top_n"), 0, "scanner.top_n"),
    (("scanner", "top_n"), 500, "scanner.top_n"),
    (("scanner", "confirm_on_close"), "yes", "scanner.confirm_on_close"),
    (("scanner", "max_tick_age_s"), 0, "scanner.max_tick_age_s"),
    (("scanner", "refresh_min_interval_s"), -1, "scanner.refresh_min_interval_s"),
    (("scanner", "rvol_sessions"), 0, "scanner.rvol_sessions"),
    (("scanner", "prefilter", "min_move_pct"), -1, "scanner.prefilter.min_move_pct"),
    (("scanner", "prefilter", "enabled"), None, "scanner.prefilter.enabled"),
    (("scanner", "prefilter", "require_tag"), 1, "scanner.prefilter.require_tag"),
])
def test_scanner_config_rejects_bad_values(path, value, fragment):
    r = raw()
    node = r
    for p in path[:-1]:
        node = node[p]
    node[path[-1]] = value
    with pytest.raises(C.ConfigError, match=fragment.replace(".", r"\.")):
        C.parse_config(r)


def test_scanner_config_is_strict_unknown_and_missing_keys_fail():
    r = raw()
    r["scanner"]["min_movee_pct"] = 1
    with pytest.raises(C.ConfigError, match=r"scanner\.min_movee_pct: unknown key"):
        C.parse_config(r)
    r = raw()
    r["scanner"]["prefilter"]["extra"] = True
    with pytest.raises(C.ConfigError, match=r"scanner\.prefilter\.extra: unknown key"):
        C.parse_config(r)
    r = raw()
    del r["scanner"]["gap_min_pct"]
    with pytest.raises(C.ConfigError, match=r"scanner\.gap_min_pct: required key is missing"):
        C.parse_config(r)
    r = raw()
    del r["scanner"]
    with pytest.raises(C.ConfigError, match=r"scanner: required key is missing"):
        C.parse_config(r)


def test_scanner_cross_checks_and_nullable_override():
    r = raw()
    r["scanner"]["strong_move_pct"] = 0.1
    with pytest.raises(C.ConfigError, match="strong_move_pct must be >= min_move_pct"):
        C.parse_config(r)
    r = raw()
    r["scanner"]["rvol_min_sessions"] = 11
    with pytest.raises(C.ConfigError, match="rvol_min_sessions must be <= rvol_sessions"):
        C.parse_config(r)
    r = raw()
    r["scanner"]["prefilter"]["min_move_pct"] = 0.8
    assert C.parse_config(r).scanner.prefilter.min_move_pct == 0.8
    assert C.parse_config(raw()).as_dict()["scanner"]["prefilter"]["min_move_pct"] is None


def test_the_engine_hash_still_covers_only_rules_and_gateway():
    a, b = raw(), raw()
    b["scanner"]["top_n"] = 20
    assert C.parse_config(a).hash == C.parse_config(b).hash
