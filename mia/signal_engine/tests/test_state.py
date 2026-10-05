from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest

from signal_engine.state import StateStore, compute_signal_id, step
from signal_engine.types import SymbolState

from .b_fixtures import at, bar_spec, build_ctx, make_cfg, quiet_bar, setup_specs, trigger_bar, trigger_ctx

CFG = make_cfg()
BOTH = pytest.mark.parametrize("mirror", [False, True], ids=["CE", "PE"])


def side_of(mirror):
    return "PE" if mirror else "CE"


# ----------------------------------------------------------------------------------------------- synthetic NIFTY day
def textbook_day(n_after: int = 20):
    """09:20 .. : ten quiet bars, a pullback to the EMA44 (arms), a small in-zone bar, then the big green candle
    with RSI 45 -> 51 on 1.7x volume (triggers), then quiet bars again."""
    specs = [quiet_bar() for _ in range(10)]
    specs.append(bar_spec(o=104.0, h=104.5, l=101.5, c=102.5, rsi=47.0))
    specs.append(bar_spec(o=102.5, h=103.5, l=102.0, c=103.0, rsi=45.0))
    specs.append(trigger_bar(o=102.0, h=113.0, l=101.5, c=112.0))
    specs += [quiet_bar() for _ in range(n_after)]
    return specs


def run_day(specs, mirror=False, cfg=CFG, st=None, emit=True, first_close=None, **ctx_kw):
    st = st or SymbolState("NIFTY")
    first_close = first_close or at(9, 20)
    sigs, trans, states = [], [], []
    for i in range(len(specs)):
        ctx = build_ctx(specs[: i + 1], first_close + timedelta(minutes=5 * i), mirror=mirror, **ctx_kw)
        st, tr, sig = step(st, ctx, cfg, emit=emit, token=256265)
        trans += tr
        states.append(st)
        if sig:
            sigs.append(sig)
    return st, trans, sigs, states


@BOTH
def test_textbook_day_triggers_exactly_once_and_walks_all_states(mirror):
    st, trans, sigs, states = run_day(textbook_day(), mirror)
    assert len(sigs) == 1
    sig = sigs[0]
    assert sig.side == side_of(mirror) and sig.symbol == "NIFTY" and sig.token == 256265 and sig.session == "2026-10-06"
    assert [(t.frm, t.to) for t in trans] == [("WATCH", "ARMED"), ("ARMED", "TRIGGERED"), ("TRIGGERED", "COOLDOWN"),
                                              ("COOLDOWN", "WATCH")]
    # arming bar 10:10 (index 10), trigger bar 10:20, cooldown over at 10:50
    assert [t.at for t in trans] == [at(10, 10), at(10, 20), at(10, 20), at(10, 50)]
    assert states[10].state == "ARMED" and states[11].state == "ARMED" and states[11].armed_bars == 1
    assert states[12].state == "COOLDOWN" and states[12].cooldown_until == at(10, 50)
    assert states[17].state == "COOLDOWN" and states[18].state == "WATCH"
    assert st.signals_today == 1
    # the signal carries the evidence
    assert len(sig.conditions) == 11 and all(c.ok is True for c in sig.conditions)
    assert sig.trigger_close == (88.0 if mirror else 112.0)
    assert sig.invalidation == (200.0 - 101.5 if mirror else 101.5)         # pullback extreme incl. the touch bar
    assert sig.config_hash == CFG.hash and sig.data_quality["warm"] is True and sig.data_quality["gap_open"] is False
    assert sig.signal_id == compute_signal_id("NIFTY", side_of(mirror), "2026-10-06", sig.trigger_bar.ts_open)


def test_every_transition_carries_deciding_values():
    _, trans, sigs, _ = run_day(textbook_day())
    for t in trans:
        assert t.reason
    for t in trans[:3]:
        assert t.conditions and all(c.label for c in t.conditions)
    assert f"signal_id={sigs[0].signal_id}" in trans[1].reason
    arm = {c.id: c for c in trans[0].conditions}
    assert arm["touch_ema44"].ok is True and arm["big_candle"].ok is False   # armed on the pullback, not yet triggered


def test_emit_false_advances_state_identically_but_returns_no_signal():
    a = run_day(textbook_day(), emit=True)
    b = run_day(textbook_day(), emit=False)
    assert b[2] == []
    assert a[0] == b[0] and [(t.frm, t.to, t.at) for t in a[1]] == [(t.frm, t.to, t.at) for t in b[1]]


# ------------------------------------------------------------------------------------------------ window edges
@BOTH
@pytest.mark.parametrize("hh,mm,ss,fires", [(9, 29, 59, False), (9, 30, 0, False), (9, 35, 0, True), (14, 30, 0, True), (14, 30, 1, False),
                                             (14, 31, 0, False), (9, 29, 0, False)])
def test_window_edges_on_the_state_machine(mirror, hh, mm, ss, fires):
    st, tr, sig = step(SymbolState("NIFTY"), trigger_ctx(at(hh, mm, ss), mirror=mirror), CFG)
    assert (sig is not None) is fires
    assert (st.state == "COOLDOWN") is fires
    if not fires:
        assert st.state == "WATCH" and tr == []


# ------------------------------------------------------------------------------------------------ cooldown
@BOTH
def test_cooldown_29_and_31_minutes(mirror):
    st, _, sig = step(SymbolState("NIFTY"), trigger_ctx(at(10, 20), mirror=mirror), CFG)
    assert sig is not None and st.cooldown_until == at(10, 50)
    # 29 minutes later: locked out even though a textbook trigger bar is present
    st29, tr29, sig29 = step(st, trigger_ctx(at(10, 49), mirror=mirror), CFG)
    assert sig29 is None and st29.state == "COOLDOWN" and tr29 == []
    # 31 minutes later: the lockout is over, but bars that closed inside it cannot arm the next setup
    st31, tr31, sig31 = step(st, trigger_ctx(at(10, 51), mirror=mirror), CFG)
    assert [(t.frm, t.to) for t in tr31] == [("COOLDOWN", "WATCH")] and sig31 is None and st31.state == "WATCH"
    # a fresh setup whose bars all opened after the cooldown triggers (second signal of the day)
    st2, _, sig2 = step(st31, trigger_ctx(at(11, 5), mirror=mirror), CFG)
    assert sig2 is not None and st2.signals_today == 2 and sig2.signal_id != sig.signal_id


def test_cooldown_exactly_30_minutes_expires():
    st, _, _ = step(SymbolState("NIFTY"), trigger_ctx(at(10, 20)), CFG)
    st30, tr, sig = step(st, trigger_ctx(at(10, 50)), CFG)
    assert st30.state == "WATCH" and tr[0].to == "WATCH" and sig is None


def test_max_signals_per_symbol_per_day():
    cap = CFG.rules.cooldown.max_signals_per_symbol_day
    st = SymbolState("NIFTY", signals_today=cap, session="2026-10-06")
    st2, tr, sig = step(st, trigger_ctx(at(10, 20)), CFG)
    assert sig is None and tr == [] and "MAX_SIGNALS" in st2.reason
    st3, _, sig3 = step(replace(st, signals_today=cap - 1), trigger_ctx(at(10, 20)), CFG)
    assert sig3 is not None and st3.signals_today == cap


# ------------------------------------------------------------------------------------------------ arming / disarming
def arm_ctx(ts, mirror=False, **kw):
    pull = bar_spec(o=104.0, h=104.5, l=101.5, c=102.5, rsi=47.0)
    return build_ctx(setup_specs(trigger=pull), ts, mirror=mirror, **kw)


def follow_ctx(ts, mirror=False, **over):
    spec = dict(o=102.5, h=103.5, l=102.0, c=103.0, rsi=45.0)
    spec.update(over)
    kw = {k: over.pop(k) for k in ("snap15_ema200",) if k in over}
    spec = {k: v for k, v in spec.items() if k not in kw}
    return build_ctx([quiet_bar() for _ in range(6)] + [bar_spec(**spec)], ts, mirror=mirror, **kw)


@BOTH
def test_arms_on_pullback_then_waits(mirror):
    st, tr, sig = step(SymbolState("NIFTY"), arm_ctx(at(10, 10), mirror), CFG)
    assert st.state == "ARMED" and st.side == side_of(mirror) and sig is None
    assert [(t.frm, t.to) for t in tr] == [("WATCH", "ARMED")]
    assert st.touch_extreme == (98.5 if mirror else 101.5) and st.zone_visited
    st2, tr2, sig2 = step(st, follow_ctx(at(10, 15), mirror), CFG)
    assert st2.state == "ARMED" and st2.armed_bars == 1 and tr2 == [] and sig2 is None


def armed_state(mirror=False, ts=at(10, 10)):
    return step(SymbolState("NIFTY"), arm_ctx(ts, mirror), CFG)[0]


@BOTH
@pytest.mark.parametrize("name,over,ctxkw,expect", [
    ("macro lost (price under 15m EMA200)", dict(), dict(snap15_ema200=200.0), "macro trend lost"),
    ("price invalidates the pullback", dict(o=95.0, h=96.0, l=84.0, c=85.0, rsi=45.0), dict(snap15_ema200=50.0), "invalidated"),
    ("RSI below the disarm level", dict(rsi=34.99), dict(), "RSI"),
])
def test_disarm_reasons(mirror, name, over, ctxkw, expect):
    st = armed_state(mirror)
    ctx = follow_ctx(at(10, 15), mirror, **over, **ctxkw)
    st2, tr, sig = step(st, ctx, CFG)
    assert st2.state == "WATCH" and sig is None, name
    assert [(t.frm, t.to) for t in tr] == [("ARMED", "WATCH")]
    assert expect in tr[0].reason and tr[0].conditions


@BOTH
def test_rsi_exactly_at_disarm_level_does_not_disarm(mirror):
    st = armed_state(mirror)
    st2, _, _ = step(st, follow_ctx(at(10, 15), mirror, rsi=35.0), CFG)
    assert st2.state == "ARMED"


@BOTH
def test_armed_expires_after_max_bars(mirror):
    st = armed_state(mirror)
    limit = CFG.rules.pullback.armed_max_bars
    t = at(10, 10)
    for k in range(1, limit + 1):
        t += timedelta(minutes=5)
        st, tr, _ = step(st, follow_ctx(t, mirror), CFG)
        assert st.state == "ARMED" and st.armed_bars == k, k
    t += timedelta(minutes=5)
    st, tr, sig = step(st, follow_ctx(t, mirror), CFG)
    assert st.state == "WATCH" and sig is None and "without a trigger" in tr[0].reason


def test_window_close_drops_armed_to_watch():
    st = armed_state(False, at(14, 30))
    assert st.state == "ARMED"
    st2, tr, sig = step(st, follow_ctx(at(14, 35)), CFG)
    assert st2.state == "WATCH" and sig is None and tr[0].reason.startswith("WINDOW_CLOSED")


def test_window_close_keeps_cooldown_until_expiry():
    st, _, _ = step(SymbolState("NIFTY"), trigger_ctx(at(14, 30)), CFG)
    st2, tr, sig = step(st, follow_ctx(at(14, 35)), CFG)
    assert st2.state == "COOLDOWN" and tr == [] and sig is None
    st3, tr3, _ = step(st2, follow_ctx(at(15, 5)), CFG)
    assert st3.state == "WATCH" and tr3[0].reason.startswith("COOLDOWN_EXPIRED")


def test_new_session_resets_state_counters_and_cooldown():
    st, _, _ = step(SymbolState("NIFTY"), trigger_ctx(at(14, 25)), CFG)
    assert st.state == "COOLDOWN" and st.signals_today == 1
    next_day = at(9, 40, day=at(0, 0).replace(day=7))
    st2, tr, sig = step(st, build_ctx([quiet_bar() for _ in range(7)], next_day), CFG)
    assert st2.state == "WATCH" and st2.signals_today == 0 and st2.cooldown_until is None and st2.session == "2026-10-07"
    assert tr and tr[0].reason.startswith("NEW_SESSION")


# ------------------------------------------------------------------------------------------------ data quality
@BOTH
def test_gap_open_suppresses_emission_and_keeps_state(mirror):
    st, tr, sig = step(SymbolState("NIFTY"), trigger_ctx(at(10, 20), mirror=mirror, gap_open=True), CFG)
    assert sig is None and tr == [] and st.state == "WATCH" and st.reason == "DATA_GAP"
    armed = armed_state(mirror)
    st2, tr2, sig2 = step(armed, trigger_ctx(at(10, 15), mirror=mirror, gap_open=True), CFG)
    assert st2.state == "ARMED" and tr2 == [] and sig2 is None


@pytest.mark.parametrize("kw", [dict(warm=False), dict(snap15_ema200=None), dict(snap60_rsi=None)])
def test_warmup_suppresses_emission(kw):
    st, tr, sig = step(SymbolState("NIFTY"), trigger_ctx(at(10, 20), **kw), CFG)
    assert sig is None and tr == [] and st.state == "WATCH" and st.reason == "WARMUP"


@BOTH
@pytest.mark.parametrize("kw", [dict(volume_known=False), dict(pdc=None)])
def test_unavailable_inputs_fail_closed_in_the_machine(mirror, kw):
    st, tr, sig = step(SymbolState("NIFTY"), trigger_ctx(at(10, 20), mirror=mirror, **kw), CFG)
    assert sig is None and st.state != "COOLDOWN"


def test_unknown_volume_while_armed_blocks_trigger():
    st = armed_state()
    ctx = trigger_ctx(at(10, 15), volume_known=False)
    st2, _, sig = step(st, ctx, CFG)
    assert sig is None and st2.state == "ARMED"


# ------------------------------------------------------------------------------------------------ persistence
def test_sqlite_uses_wal_and_busy_timeout(tmp_path):
    store = StateStore(tmp_path / "state" / "engine.sqlite3")
    assert store.pragmas() == {"journal_mode": "wal", "busy_timeout": 30000}
    store.close()


def test_replayed_bar_does_not_double_trigger(tmp_path):
    store = StateStore(tmp_path / "e.sqlite3", cooldown_minutes=30)
    st, tr, sig = step(SymbolState("NIFTY"), trigger_ctx(at(10, 20)), CFG)
    store.record(tr)
    assert store.save_signal(sig, "OBSERVED", {"status": "observed"}) is True
    # same bar again into the live state: cooldown blocks; into a cold state: same id, store refuses the duplicate
    st_b, tr_b, sig_b = step(st, trigger_ctx(at(10, 20)), CFG)
    assert sig_b is None and st_b.state == "COOLDOWN"
    _, tr_c, sig_c = step(SymbolState("NIFTY"), trigger_ctx(at(10, 20)), CFG)
    assert sig_c.signal_id == sig.signal_id
    assert store.save_signal(sig_c, "OBSERVED") is False
    store.record(tr_c)                               # idempotent history
    assert len(store.transitions("2026-10-06", "NIFTY")) == len(tr)
    assert len(store.signals("2026-10-06")) == 1
    store.close()


@BOTH
def test_restart_recovery_restores_state_cooldown_and_never_re_emits(tmp_path, mirror):
    path = tmp_path / "engine.sqlite3"
    store = StateStore(path, cooldown_minutes=CFG.rules.cooldown.minutes)
    specs = textbook_day()
    live_state, trans, sigs, _ = run_day(specs[:15], mirror)            # service dies at 10:30, inside the cooldown
    store.record(trans)
    for s in sigs:
        assert store.save_signal(s, "OBSERVED")
    store.close()

    store2 = StateStore(path, cooldown_minutes=CFG.rules.cooldown.minutes)       # restart
    restored = store2.today_state("2026-10-06")["NIFTY"]
    assert restored.state == "COOLDOWN" and restored.cooldown_until == at(10, 50) and restored.signals_today == 1

    # (a) rebuild by replaying today's closed bars from a cold state with emit=False
    replay_state, replay_tr, replay_sigs, _ = run_day(specs[:15], mirror, emit=False)
    assert replay_sigs == [] and replay_state == live_state
    for t in replay_tr:
        if t.to == "TRIGGERED":
            assert store2.has_signal(t.reason.split("signal_id=")[1].split()[0])
    # (b) continue from the restored state: the rest of the day produces nothing new
    cont_state, cont_tr, cont_sigs, _ = run_day(specs[15:], mirror, st=restored, first_close=at(10, 30))
    assert cont_sigs == [] and cont_state.state == "WATCH" and cont_state.signals_today == 1
    store2.record(cont_tr)
    assert [t["to_state"] for t in store2.transitions("2026-10-06")][-1] == "WATCH"
    assert len(store2.signals("2026-10-06")) == 1
    store2.close()


def test_signal_ids_are_deterministic_and_distinct():
    ts = at(10, 20)
    a = compute_signal_id("NIFTY", "CE", "2026-10-06", ts)
    assert a == compute_signal_id("NIFTY", "CE", "2026-10-06", ts.astimezone(__import__("datetime").timezone.utc))
    assert len(a) == 16
    assert a != compute_signal_id("NIFTY", "PE", "2026-10-06", ts)
    assert a != compute_signal_id("BANKNIFTY", "CE", "2026-10-06", ts)
    assert a != compute_signal_id("NIFTY", "CE", "2026-10-07", ts)
    assert a != compute_signal_id("NIFTY", "CE", "2026-10-06", ts + timedelta(minutes=5))


def test_no_order_api_names_in_engine_files():
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[1]
    for name in ("indicators.py", "rules.py", "state.py"):
        text = (root / name).read_text(encoding="utf-8")
        for banned in ("place_order", "modify_order", "cancel_order"):
            assert banned not in text, (name, banned)
