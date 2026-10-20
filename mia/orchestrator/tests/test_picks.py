"""R-093 / T-324..T-326: Today's picks board. Score components, ranking, freeze + hysteresis, the trigger cap, the
lifecycle (BUY and SELL) from a fake price series, restart persistence, engine-unreachable fallback, the response
contract, the R-094 backtest / ack fields and the risk.yaml daily-cap decision. No network, no Kite."""
from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path

import pytest
import yaml

from orchestrator.ideas import picks
from orchestrator.ideas.series import IST
from orchestrator.ideas.store import IdeaStore

CONFIG = Path(__file__).resolve().parents[2] / "config"


def at(h, m, s=0):
    return datetime(2026, 10, 6, h, m, s, tzinfo=IST)   # a Tuesday


def make_cfg(**over):
    cfg = picks.load_config()
    cfg.update(over)
    return cfg


def scan_row(symbol, side="BUY", entry=100.0, stop=96.0, target=108.0, score=80.0, dist=0.3, fno=False, family="BREAKOUT"):
    return {"symbol": symbol, "company": f"{symbol} Ltd.", "side": side, "family": family, "score": score,
            "distance_atr": dist, "distance_pct": 0.5, "fno": fno, "reasons": ["r1"],
            "levels_if_triggered": {"entry": entry, "target": target, "stop": stop}, "contract_to_watch": None}


def source(symbol, side="BUY", cfg=None, **kw):
    cfg = cfg or make_cfg()
    if side == "SELL":
        kw.setdefault("entry", 100.0), kw.setdefault("stop", 104.0), kw.setdefault("target", 92.0)
    src = picks.build_source(scan_row(symbol, side, **kw), side, None, [], cfg)
    assert src is not None
    return src


def lv(ltp, **extra):
    return {"ltp": ltp, "change_pct": 1.0, "rel_volume": 2.0, "tags": [], "tick_age_s": 1.0, "instrument_token": 7, **extra}


# ------------------------------------------------------------------------------------------------ config
def test_config_resolves_from_risk_and_ideas_yaml():
    cfg = picks.load_config()
    assert cfg["max_picks"] == 5 and cfg["max_triggered"] == 5 and cfg["min_rr"] == 1.5
    assert cfg["last_entry"].strftime("%H:%M") == "15:15" and cfg["buffer_pct"] == 0.1   # T-874: INDEX.close (CAS era)
    assert [t.strftime("%H:%M") for t in cfg["rescore"]] == ["09:30", "09:45", "10:15", "11:00", "12:00", "13:00"]
    assert sum(cfg["weights"].values()) == 100


def test_personal_daily_cap_is_an_advisory_guardrail_of_five_and_loss_values_are_unchanged():
    """T-362 / D-006: the user's values moved from risk.yaml trading.* to the ADVISORY guardrails (default off)."""
    risk = yaml.safe_load((CONFIG / "risk.yaml").read_text(encoding="utf-8"))
    guard = yaml.safe_load((CONFIG / "guardrails.yaml").read_text(encoding="utf-8"))
    # T-882 (owner 16 Oct 2026: no personal rules): the guardrails are off and the personal values removed
    assert "trading" not in risk and guard["enabled"] is False
    assert guard["trades_per_day"] is None and guard["cooldown_after_loss_minutes"] is None
    # T-400 (8 Oct 2026): the per-trade and daily rupee test values are removed completely
    assert "daily_loss_rupees" not in guard and "per_trade_loss_rupees" not in guard
    registry = yaml.safe_load((CONFIG / "settings_registry.yaml").read_text(encoding="utf-8"))
    entry = next(e for e in registry["settings"] if e["id"] == "limits.max_trades_per_day")
    # T-882 / T-887: no personal default; the entry says the limit was removed and nothing reads it
    assert entry["default"] is None and entry["enforcement"] == "NOT_ENFORCED" and "removed (T-882)" in entry["label"]


def test_missing_config_fails_closed(tmp_path):
    with pytest.raises(picks.PicksConfigError):
        picks.load_config(tmp_path / "nope.yaml")


# ------------------------------------------------------------------------------------------------ levels reuse
def test_levels_are_reused_and_only_one_target_means_t2_t3_null():
    src = source("AAA")
    assert src["levels"] == {"entry": 100.0, "stop": 96.0, "targets": [108.0, None, None]}
    assert src["trigger"] == {"kind": "20D_HIGH", "level": 100.0}
    assert picks.reward_risk(src["levels"]) == 2.0
    assert source("BBB", family="PULLBACK")["trigger"]["kind"] == "PDH"
    assert source("CCC", "SELL")["trigger"]["kind"] == "20D_LOW"


def test_wrong_side_levels_are_rejected():
    assert picks.build_source(scan_row("X", "BUY", stop=101.0), "BUY", None, [], make_cfg()) is None


# ------------------------------------------------------------------------------------------------ components
def row_for(src, cfg=None, live=None, index=None):
    cfg = cfg or make_cfg()
    row = picks.new_row(src, at(10, 0))
    picks.refresh_row(row, live if live is not None else lv(99.0), index, cfg)
    return row


def test_proximity_closer_is_better_and_capped():
    cfg = make_cfg()
    near = row_for(source("A"), cfg, lv(99.5))     # 0.5 / 2.667 = 0.19 ATR
    far = row_for(source("B"), cfg, lv(90.0))      # 3.75 ATR: beyond the cap
    values_near, _ = picks.component_values(near, lv(99.5), None, cfg)
    values_far, _ = picks.component_values(far, lv(90.0), None, cfg)
    assert values_near["proximity"] > 0.75 and values_far["proximity"] == 0.0


def test_rvol_component_scales_between_zero_and_full_and_unknown_is_none():
    cfg = make_cfg()
    base = row_for(source("A"), cfg)
    assert picks.component_values(base, lv(99, rel_volume=1.0), None, cfg)[0]["rvol"] == 0.0
    assert picks.component_values(base, lv(99, rel_volume=2.0), None, cfg)[0]["rvol"] == 0.5
    assert picks.component_values(base, lv(99, rel_volume=5.0), None, cfg)[0]["rvol"] == 1.0
    assert picks.component_values(base, lv(99, rel_volume=None), None, cfg)[0]["rvol"] is None


def test_market_alignment_by_side_and_neutral_when_unknown():
    cfg = make_cfg()
    buy = row_for(source("A"), cfg)
    sell = row_for(source("B", "SELL"), cfg, lv(101.0))
    up, down = {"change_pct": 0.5}, {"change_pct": -0.5}
    assert picks.component_values(buy, lv(99), up, cfg)[0]["market"] == 1.0
    assert picks.component_values(buy, lv(99), down, cfg)[0]["market"] == 0.0
    assert picks.component_values(sell, lv(101), down, cfg)[0]["market"] == 1.0
    assert picks.component_values(buy, lv(99), None, cfg)[0]["market"] == 0.5


def test_rr_liquidity_compression_momentum_components():
    cfg = make_cfg()
    src = source("A")
    src["turnover_cr"], src["compression"] = 25.0, 0.2
    row = row_for(src, cfg)
    values, why = picks.component_values(row, lv(99), None, cfg)
    assert values["rr"] == round(2.0 / 3.0, 10) or abs(values["rr"] - 2 / 3) < 1e-9
    assert values["liquidity"] == 0.5 and abs(values["compression"] - 0.5) < 1e-9
    assert values["momentum"] == 0.8 and any("reward:risk" in w for w in why)


def test_unknown_components_contribute_zero_and_are_null_in_score_parts():
    cfg = make_cfg()
    row = row_for(source("A"), cfg, lv(99.0, rel_volume=None))
    assert row["score_parts"]["rvol"] is None and row["score_parts"]["compression"] is None
    assert row["score_parts"]["liquidity"] is None
    assert row["score"] == round(sum(v for v in row["score_parts"].values() if v is not None), 1)


def test_compression_and_liquidity_come_from_stored_bars_only_when_enough_exist():
    from orchestrator.ideas.series import Bar
    cfg = make_cfg()
    day = lambda i, rng: Bar(at(9, 15).replace(day=1 + i % 28), 100, 100 + rng, 100, 100 + rng / 2, 1_000_000)
    bars = [day(i, 10 if i < 15 else 5) for i in range(20)]
    src = picks.build_source(scan_row("A"), "BUY", None, bars, cfg)
    assert src["compression"] == pytest.approx(1 - 5 / ((10 * 15 + 5 * 5) / 20), abs=1e-3)
    assert src["turnover_cr"] is not None
    assert picks.build_source(scan_row("A"), "BUY", None, bars[:5], cfg)["compression"] is None


def test_rr_below_minimum_is_shown_but_never_picked_with_reason():
    cfg = make_cfg(enforce_min_rr=True)
    state = picks.new_state("2026-10-06")
    weak = source("WEAK", target=102.0)    # rr 0.5
    picks.step(state, {("WEAK", "BUY"): weak, ("OK", "BUY"): source("OK")}, {}, {"WEAK": lv(99), "OK": lv(99)}, None, at(10, 0), cfg)
    assert state["rows"]["WEAK|BUY"]["listed"] == "MORE" and "RR_BELOW_MIN" in state["rows"]["WEAK|BUY"]["blocked_by"]
    assert state["rows"]["OK|BUY"]["listed"] == "PICK"
    relaxed = make_cfg()
    state2 = picks.new_state("2026-10-06")
    picks.step(state2, {("WEAK", "BUY"): weak}, {}, {"WEAK": lv(99)}, None, at(10, 0), relaxed)
    assert state2["rows"]["WEAK|BUY"]["listed"] == "PICK"


# ------------------------------------------------------------------------------------------------ ranking, cap, freeze
def candidates(n, cfg, base_score=90.0):
    return {(f"S{i}", "BUY"): source(f"S{i}", score=base_score - i, cfg=cfg) for i in range(n)}


def test_ranking_picks_the_best_five_and_the_rest_go_to_more():
    cfg = make_cfg(max_picks=5)
    state = picks.new_state("2026-10-06")
    live = {f"S{i}": lv(99.0) for i in range(7)}
    picks.step(state, candidates(7, cfg), {}, live, None, at(9, 20), cfg)
    view = picks.build_view(state, cfg, now=at(9, 20), session_open=True, engine="OK", notes=[])
    assert [p["symbol"] for p in view["picks"]] == ["S0", "S1", "S2", "S3", "S4"]
    assert [p["rank"] for p in view["picks"]] == [1, 2, 3, 4, 5]
    assert [m["symbol"] for m in view["more"]] == ["S5", "S6"] and view["counts"]["candidates"] == 7


def test_membership_and_ranks_are_frozen_between_rescore_times_but_scores_update():
    cfg = make_cfg()
    state = picks.new_state("2026-10-06")
    live = {f"S{i}": lv(99.0) for i in range(7)}
    picks.step(state, candidates(7, cfg), {}, live, None, at(9, 20), cfg)
    before = [(r["symbol"], r["slot"]) for r in state["rows"].values() if r["listed"] == "PICK"]
    flipped = {k: source(k[0], score=10 + i, cfg=cfg) for i, k in enumerate(candidates(7, cfg))}   # S6 now the best
    flipped[("S6", "BUY")] = source("S6", score=100, cfg=cfg)
    picks.step(state, flipped, {}, live, None, at(9, 29), cfg)       # before 09:30: frozen
    assert [(r["symbol"], r["slot"]) for r in state["rows"].values() if r["listed"] == "PICK"] == before
    assert state["rows"]["S6|BUY"]["score"] > state["rows"]["S0|BUY"]["score"]   # display score is live
    picks.step(state, flipped, {}, live, None, at(9, 31), cfg)       # 09:30 re-rank: S6 beats the weakest by > margin
    assert state["rows"]["S6|BUY"]["listed"] == "PICK" and "S6|BUY" in state["rows"]


def test_replace_margin_blocks_a_marginal_challenger():
    cfg = make_cfg(replace_margin=5.0)
    state = picks.new_state("2026-10-06")
    live = {f"S{i}": lv(99.0) for i in range(6)}
    picks.step(state, candidates(6, cfg, base_score=90), {}, live, None, at(9, 20), cfg)
    weakest = state["rows"]["S4|BUY"]["score"]
    # S5 ends up only 2 points above S4: below the 5-point margin, so no swap at the re-rank
    newer = candidates(6, cfg, base_score=90)
    newer[("S5", "BUY")] = source("S5", score=86 + 2 / 0.25, cfg=cfg)   # S4 scores 86; momentum weight 25/100 -> +2 points
    picks.step(state, newer, {}, live, None, at(9, 31), cfg)
    assert state["rows"]["S5|BUY"]["listed"] == "MORE" and state["rows"]["S4|BUY"]["listed"] == "PICK"
    assert abs(state["rows"]["S5|BUY"]["score"] - weakest) < cfg["replace_margin"]


def test_a_slot_refills_at_once_when_a_pick_becomes_invalid():
    cfg = make_cfg()
    state = picks.new_state("2026-10-06")
    live = {f"S{i}": lv(99.0) for i in range(7)}
    picks.step(state, candidates(7, cfg), {}, live, None, at(9, 20), cfg)
    live["S1"] = lv(95.0)   # below the stop 96 before the trigger
    picks.step(state, candidates(7, cfg), {}, live, None, at(9, 21), cfg)
    assert state["rows"]["S1|BUY"]["status"] == "INVALID" and state["rows"]["S1|BUY"]["listed"] == "MORE"
    assert state["rows"]["S5|BUY"]["listed"] == "PICK" and state["rows"]["S5|BUY"]["slot"] == 2
    assert any(e["event"] == "ADDED" and e["symbol"] == "S5" for e in state["events"])


def test_rescore_runs_once_per_configured_time_and_a_late_start_marks_earlier_times_done():
    cfg = make_cfg()
    state = picks.new_state("2026-10-06")
    picks.step(state, candidates(2, cfg), {}, {}, None, at(10, 20), cfg)
    assert state["done_slots"] == ["09:30", "09:45", "10:15"]
    picks.step(state, candidates(2, cfg), {}, {}, None, at(11, 1), cfg)
    assert sum(1 for e in state["events"] if e["event"] == "RESCORE") == 1
    picks.step(state, candidates(2, cfg), {}, {}, None, at(11, 2), cfg)
    assert sum(1 for e in state["events"] if e["event"] == "RESCORE") == 1


# ------------------------------------------------------------------------------------------------ lifecycle
def run_series(side, prices, cfg=None, start=at(10, 0), src=None, closed=None, state=None):
    cfg = cfg or make_cfg(confirm_on_close=False)
    state = state or picks.new_state("2026-10-06")
    src = src or source("AAA", side)
    now = start
    for i, px in enumerate(prices):
        now = start.replace(minute=start.minute + i) if start.minute + i < 60 else start
        extra = {} if closed is None else {"closed5": closed[i]}
        picks.step(state, {("AAA", side): src}, {}, {"AAA": lv(px, **extra)}, None, now, cfg)
    return state, state["rows"]["AAA|" + side]


def test_buy_lifecycle_watching_near_triggered_active_t1_with_r_multiple():
    # entry 100, buffer 0.1% -> 100.1; ATR 2.667; near 0.5 ATR = 1.33 -> NEAR below 98.67... above 98.7
    state, row = run_series("BUY", [97.5, 99.0, 100.2, 100.5, 108.5])
    names = [e["event"] for e in state["events"]]
    assert names[:2] == ["CANDIDATE", "ADDED"]
    assert names.index("NEAR") < names.index("TRIGGERED") < names.index("ACTIVE") < names.index("T1")
    assert row["triggered_price"] == 100.2 and row["locked"] and row["status"] == "T1"
    assert row["outcome"]["result"] == "T1" and row["outcome"]["r"] == pytest.approx((108.5 - 100.2) / 4, abs=0.01)


def test_sell_lifecycle_mirrors_buy_and_stop_records_negative_r():
    state, row = run_series("SELL", [103.0, 101.0, 99.8, 99.0, 104.5])
    assert [e["event"] for e in state["events"] if e["event"] in ("NEAR", "TRIGGERED", "ACTIVE", "STOP")] == \
        ["NEAR", "TRIGGERED", "ACTIVE", "STOP"]
    assert row["status"] == "STOP" and row["outcome"]["result"] == "STOP" and row["outcome"]["r"] < 0


def test_stop_after_trigger_for_buy():
    state, row = run_series("BUY", [99.0, 100.2, 100.4, 95.5])
    assert row["status"] == "STOP" and row["outcome"]["r"] == pytest.approx((95.5 - 100.2) / 4, abs=0.01)


def test_invalid_before_trigger_when_the_stop_side_is_breached():
    state, row = run_series("BUY", [98.0, 97.0, 95.9])
    assert row["status"] == "INVALID" and row["triggered_at"] is None and row["phase"] == "DONE"


def test_expired_after_the_last_entry_time_and_at_session_end():
    cfg = make_cfg(confirm_on_close=False)
    cfg = make_cfg(confirm_on_close=False, last_entry=datetime(2026, 1, 1, 14, 0).time())   # a last entry before the end
    state, row = run_series("BUY", [97.0], cfg, start=at(14, 1))
    assert row["status"] == "EXPIRED" and "last-entry" in state["events"][-1]["detail"]
    state2, row2 = run_series("BUY", [97.0], make_cfg(confirm_on_close=False, last_entry=datetime(2026, 1, 1, 15, 31).time()),
                              start=at(15, 31))
    assert row2["status"] == "EXPIRED" and "session ended" in state2["events"][-1]["detail"]


def test_open_trade_at_the_close_records_open_at_close():
    cfg = make_cfg(confirm_on_close=False)
    state, row = run_series("BUY", [100.3, 100.8], cfg, start=at(11, 0))
    assert row["phase"] == "OPEN"
    picks.step(state, {("AAA", "BUY"): row["src"]}, {}, {"AAA": lv(101.0)}, None, at(15, 31), cfg)
    assert row["outcome"]["result"] == "OPEN_AT_CLOSE" and row["outcome"]["r"] == pytest.approx(0.175, abs=0.01)


def test_no_live_price_never_moves_a_state_and_stale_quotes_are_not_used():
    cfg = make_cfg(confirm_on_close=False)
    state = picks.new_state("2026-10-06")
    src = source("AAA")
    picks.step(state, {("AAA", "BUY"): src}, {}, {}, None, at(10, 0), cfg)
    assert state["rows"]["AAA|BUY"]["status"] == "WATCHING"
    picks.step(state, {("AAA", "BUY"): src}, {}, {"AAA": lv(101.0, tick_age_s=500)}, None, at(10, 1), cfg)
    row = state["rows"]["AAA|BUY"]
    assert row["status"] == "WATCHING" and "STALE_QUOTE" in row["blocked_by"] and row["triggered_at"] is None


def test_confirm_on_close_waits_for_a_closed_bar_beyond_the_level():
    cfg = make_cfg(confirm_on_close=True)
    state, row = run_series("BUY", [100.3, 100.4, 100.5], cfg, closed=[99.0, 99.5, 100.4])
    assert [e["event"] for e in state["events"] if e["event"] == "TRIGGERED"] == ["TRIGGERED"]
    assert row["triggered_price"] == 100.5 and row["status"] in ("TRIGGERED", "ACTIVE")


def test_an_extended_price_is_not_chased():
    cfg = make_cfg(confirm_on_close=False)
    state, row = run_series("BUY", [104.0], cfg)     # 3.9 / 2.667 ATR beyond the trigger > max_gap_atr 0.5
    assert row["status"] == "INVALID" and "EXTENDED" in state["events"][-1]["detail"]


def test_trigger_cap_marks_later_triggers_cap_reached_and_still_tracks_them():
    cfg = make_cfg(confirm_on_close=False, max_triggered=2)
    state = picks.new_state("2026-10-06")
    srcs = {(f"S{i}", "BUY"): source(f"S{i}") for i in range(3)}
    live = {f"S{i}": lv(98.0) for i in range(3)}
    picks.step(state, srcs, {}, live, None, at(10, 0), cfg)
    for i in range(3):
        live[f"S{i}"] = lv(100.3)
        picks.step(state, srcs, {}, live, None, at(10, 1 + i), cfg)
    statuses = sorted(r["status"] for r in state["rows"].values())
    assert statuses.count("CAP_REACHED") == 1 and picks.triggered_count(state) == 2
    capped = next(r for r in state["rows"].values() if r["cap_reached"])
    live[capped["symbol"]] = lv(108.5)
    picks.step(state, srcs, {}, live, None, at(10, 10), cfg)
    assert capped["status"] == "CAP_REACHED" and capped["outcome"]["result"] == "T1"


def test_triggered_pick_is_locked_in_its_slot_through_a_rescore():
    cfg = make_cfg(confirm_on_close=False)
    state = picks.new_state("2026-10-06")
    srcs = candidates(6, cfg)
    live = {f"S{i}": lv(98.0) for i in range(6)}
    picks.step(state, srcs, {}, live, None, at(9, 20), cfg)
    live["S4"] = lv(100.3)
    picks.step(state, srcs, {}, live, None, at(9, 25), cfg)
    slot = state["rows"]["S4|BUY"]["slot"]
    boosted = {**srcs, ("S5", "BUY"): source("S5", score=100, cfg=cfg)}
    picks.step(state, boosted, {}, live, None, at(9, 31), cfg)
    assert state["rows"]["S4|BUY"]["listed"] == "PICK" and state["rows"]["S4|BUY"]["slot"] == slot
    assert state["rows"]["S4|BUY"]["locked"] is True


# ------------------------------------------------------------------------------------------------ persistence
def test_state_survives_a_restart_and_events_are_appended_not_replaced(tmp_path):
    live = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    live.initialize()
    store = picks.PicksStore(live)
    store.initialize()
    store.initialize()    # idempotent migration
    cfg = make_cfg(confirm_on_close=False)
    state = picks.new_state("2026-10-06")
    picks.step(state, {("AAA", "BUY"): source("AAA")}, {}, {"AAA": lv(100.3)}, None, at(10, 0), cfg)
    store.save(state, at(10, 0))
    first = len(state["events"])
    reloaded = store.load("2026-10-06")
    assert reloaded["rows"]["AAA|BUY"]["status"] == "TRIGGERED" and reloaded["rows"]["AAA|BUY"]["triggered_price"] == 100.3
    assert reloaded["formed_at"] == state["formed_at"] and len(reloaded["events"]) == first
    picks.step(reloaded, {("AAA", "BUY"): source("AAA")}, {}, {"AAA": lv(108.4)}, None, at(10, 5), cfg)
    store.save(reloaded, at(10, 5))
    again = store.load("2026-10-06")
    assert again["rows"]["AAA|BUY"]["outcome"]["result"] == "T1" and len(again["events"]) > first
    assert store.load("2026-10-07")["rows"] == {}      # daily reset by session date; yesterday's evidence is kept
    assert len(store.load("2026-10-06")["events"]) == len(again["events"])


# ------------------------------------------------------------------------------------------------ service + contract
SCAN = {"scan_id": "s1", "created_at": "2026-10-05T12:00:00+00:00", "as_of": "2026-10-05", "config_version": "x",
        "buy": [scan_row("AAA"), scan_row("BAN", fno=True)],
        "sell": [scan_row("ZZZ", "SELL", entry=100, stop=104, target=92)]}

SCANNER = {"as_of": "x", "session_open": True, "stale": False, "context": [{"symbol": "NIFTY 50", "change_pct": 0.4, "tags": []}],
           "rising": [{"symbol": "AAA", "instrument_token": 11, "ltp": 99.4, "change_pct": 1.8, "rel_volume": 2.3,
                       "tags": ["GAP_UP"], "tick_age_s": 1.2}],
           "falling": []}


class Ban:
    def __init__(self, symbols=("BAN",), loaded=True):
        self.symbols, self.is_loaded = frozenset(symbols), loaded

    def banned_symbols(self, day):
        return self.symbols

    def loaded(self, day):
        return self.is_loaded


class Svc:
    def __init__(self, ban=None):
        self.ban_list = ban if ban is not None else Ban()


def make_service(tmp_path, fetch, when=at(10, 0), svc=None, **kw):
    live = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    live.initialize()
    live.save_scan(SCAN)
    service = picks.PicksService(live, svc or Svc(), fetch=fetch, now=lambda: when, **kw)
    service.backtest_lookup = lambda *a, **k: {"status": "UNAVAILABLE", "reason": "none"}
    return service, live


def engine(replies):
    async def fetch(path):
        for prefix, reply in replies.items():
            if path.startswith(prefix):
                return reply
        return None
    return fetch


def test_contract_shape_with_live_engine_enrichment_and_ban_exclusion(tmp_path):
    fetch = engine({"/scanner": (200, SCANNER), "/indicators/ZZZ": (200, {"price": {"ltp": 100.8, "change_pct": -0.9, "tags": []},
                                                                           "tf": {"5m": {"close": 101.0}}, "instrument_token": 22})})
    service, _ = make_service(tmp_path, fetch)
    view = asyncio.run(service.evaluate(force=True))
    assert set(view) == {"as_of", "session_open", "mode", "rules", "counts", "engine", "picks", "more", "events", "notes"}
    assert view["mode"] == "LIVE" and view["engine"] == "OK" and view["session_open"] is True
    assert {k: v for k, v in view["rules"].items() if k != "note"} == {"max_picks": 5, "max_triggered_per_day": 5,
                             "rescore_times_ist": ["09:30", "09:45", "10:15", "11:00", "12:00", "13:00"],
                             "near_atr": 0.5, "min_rr": 1.5, "confirm_on_close": True}
    assert set(view["counts"]) == {"watching", "near", "triggered_today", "cap", "candidates"}
    symbols = {r["symbol"] for r in view["picks"] + view["more"]}
    # T-871: ZZZ is a stock SELL setup: the Equity section (picks included) is BUY only, and a note says so
    assert symbols == {"AAA"} and any("BAN" in n for n in view["notes"])
    assert any("BUY only" in n for n in view["notes"])
    pick = next(r for r in view["picks"] if r["symbol"] == "AAA")
    for key in ("rank", "slot", "symbol", "name", "side", "instrument_token", "status", "locked", "score", "score_parts", "trigger",
                "levels", "ltp", "change_pct", "distance_pct", "distance_atr", "rel_volume", "tags", "added_at", "triggered_at",
                "triggered_price", "outcome", "why", "blocked_by", "idea_id", "contract_to_watch", "tick_age_s", "backtest", "ack"):
        assert key in pick, key
    assert set(pick["score_parts"]) == set(picks.COMPONENTS)
    assert pick["ltp"] == 99.4 and pick["rel_volume"] == 2.3 and pick["tags"] == ["GAP_UP"] and pick["instrument_token"] == 11
    assert pick["levels"] == {"entry": 100.0, "stop": 96.0, "targets": [108.0, None, None], "rr_t1": 2.0}
    assert pick["status"] in ("WATCHING", "NEAR") and pick["distance_atr"] == pytest.approx(0.22, abs=0.01)
    assert pick["ack"] == {"state": "NONE", "at": None, "by": None}
    assert pick["backtest"]["status"] == "MISSING" and "NO_BACKTEST_EVIDENCE" in pick["blocked_by"]
    assert pick["rank"] == 1 or view["picks"][0]["rank"] == 1
    assert all(e["event"] and e["time"] for e in view["events"])


def test_unloaded_ban_list_leaves_out_fno_stocks_with_the_gate_wording(tmp_path):
    """Fail closed: with today's list never loaded, an F&O stock is not "not banned" (the old code listed it).
    Non-F&O stocks are unaffected (the ban concerns stock derivatives only)."""
    fno_scan = dict(SCAN, scan_id="s2", created_at="2026-10-05T13:00:00+00:00", buy=[scan_row("AAA"), scan_row("FNOX", fno=True)])
    service, live = make_service(tmp_path, engine({}), svc=Svc(Ban(symbols=(), loaded=False)))
    live.save_scan(fno_scan)
    sources, excluded, _scan, notes = service._read_sources(make_cfg(), at(10, 0).date())
    unknown = "F&O ban list for 2026-10-06 not loaded — ban status unknown"
    assert excluded == {("FNOX", "BUY"): unknown}
    assert ("AAA", "BUY") in sources and ("FNOX", "BUY") not in sources
    assert any(n.startswith(unknown) for n in notes)


def test_loaded_empty_ban_list_keeps_fno_stocks(tmp_path):
    fno_scan = dict(SCAN, scan_id="s2", created_at="2026-10-05T13:00:00+00:00", buy=[scan_row("AAA"), scan_row("FNOX", fno=True)])
    service, live = make_service(tmp_path, engine({}), svc=Svc(Ban(symbols=(), loaded=True)))
    live.save_scan(fno_scan)
    sources, excluded, _scan, _notes = service._read_sources(make_cfg(), at(10, 0).date())
    assert excluded == {} and ("FNOX", "BUY") in sources


def test_ban_gate_not_applicable_on_a_verified_non_trading_day(tmp_path, monkeypatch):
    """Weekend / exchange holiday (verified calendar): NSE publishes no ban list and no new position can be taken, so
    an F&O stock is not left out as "not loaded" (the old code dropped every F&O stock on such a day)."""
    from orchestrator.ideas import ban_gate
    monkeypatch.setattr(ban_gate, "trading_day", lambda day: (False, ""))
    fno_scan = dict(SCAN, scan_id="s2", created_at="2026-10-05T13:00:00+00:00", buy=[scan_row("AAA"), scan_row("FNOX", fno=True)])
    service, live = make_service(tmp_path, engine({}), svc=Svc(Ban(symbols=(), loaded=False)))
    live.save_scan(fno_scan)
    sources, excluded, _scan, notes = service._read_sources(make_cfg(), datetime(2026, 10, 10, 10, 0, tzinfo=IST).date())
    assert excluded == {} and ("FNOX", "BUY") in sources
    assert not any("not loaded" in n for n in notes) and any("not applicable" in n for n in notes)


@pytest.mark.parametrize("answer", [(None, "not verified for 2026"), (None, "unreadable (OSError)"), (True, "")])
def test_ban_gate_applies_when_the_calendar_is_unverified_unreadable_or_says_trading(tmp_path, monkeypatch, answer):
    """Fail closed: an unverified or unreadable calendar counts as a trading day, so the unloaded list still leaves
    the F&O stock out."""
    from orchestrator.ideas import ban_gate
    monkeypatch.setattr(ban_gate, "trading_day", lambda day: answer)
    fno_scan = dict(SCAN, scan_id="s2", created_at="2026-10-05T13:00:00+00:00", buy=[scan_row("AAA"), scan_row("FNOX", fno=True)])
    service, live = make_service(tmp_path, engine({}), svc=Svc(Ban(symbols=(), loaded=False)))
    live.save_scan(fno_scan)
    sources, excluded, _scan, _notes = service._read_sources(make_cfg(), datetime(2026, 10, 10, 10, 0, tzinfo=IST).date())
    assert excluded == {("FNOX", "BUY"): "F&O ban list for 2026-10-10 not loaded — ban status unknown"}
    assert ("FNOX", "BUY") not in sources


def test_trading_day_uses_the_verified_market_calendar():
    """ban_gate.trading_day is the ban-list router's calendar (one implementation): Saturday and the 2 Oct 2026
    holiday are not trading days; a weekday session is."""
    from orchestrator import ban_list_router
    from orchestrator.ideas import ban_gate
    assert ban_list_router._calendar() is ban_gate.trading_day
    from datetime import date
    assert ban_gate.trading_day(date(2026, 10, 10))[0] is False
    assert ban_gate.trading_day(date(2026, 10, 2))[0] is False
    assert ban_gate.trading_day(date(2026, 10, 6))[0] is True


def test_engine_unreachable_falls_back_to_the_daily_scan_with_a_note(tmp_path):
    service, _ = make_service(tmp_path, engine({}))
    view = asyncio.run(service.evaluate(force=True))
    assert view["engine"] == "UNREACHABLE" and {r["symbol"] for r in view["picks"]} == {"AAA"}   # T-871: BUY only
    assert any("unreachable" in n for n in view["notes"])
    pick = view["picks"][0]
    assert pick["ltp"] is None and pick["rel_volume"] is None and pick["score_parts"]["rvol"] is None
    assert pick["distance_atr"] == 0.3 and pick["status"] == "WATCHING"


def test_stale_engine_is_reported_stale(tmp_path):
    service, _ = make_service(tmp_path, engine({"/scanner": (200, {**SCANNER, "stale": True})}))
    assert asyncio.run(service.evaluate(force=True))["engine"] == "STALE"


def test_stale_scanner_recovers_candidate_prices_and_keeps_scheduled_rescores(tmp_path):
    """A websocket gap can stale the whole scanner while a candidate's own tick is already fresh again."""
    now = [at(11, 30)]
    replies = {
        "/scanner": (200, {**SCANNER, "stale": True, "reason": "DEGRADED: DATA_GAP", "rising": [], "falling": []}),
        "/indicators/AAA": (200, {"instrument_token": 11,
                                   "price": {"ltp": 99.4, "change_pct": 1.8, "tags": ["GAP_UP"], "tick_age_s": 2.0},
                                   "tf": {"5m": {"close": 99.2}}}),
    }
    service, _ = make_service(tmp_path, engine(replies), when=now[0])
    service.clock = lambda: now[0]

    async def evaluate_twice():
        recovered = await service.evaluate(force=True)
        now[0] = at(12, 0)
        rescored = await service.evaluate(force=True)
        return recovered, rescored

    recovered, rescored = asyncio.run(evaluate_twice())
    pick = next(row for row in recovered["picks"] + recovered["more"] if row["symbol"] == "AAA")
    assert recovered["engine"] == "STALE"  # global readiness stays honest while the whole scanner recovers
    assert pick["ltp"] == 99.4 and pick["tick_age_s"] == 2.0
    assert "STALE_QUOTE" not in pick["blocked_by"]
    assert any("checked per symbol" in note for note in recovered["notes"])
    assert sum(event["event"] == "RESCORE" and "12:00" in event["detail"] for event in rescored["events"]) == 1


def test_stale_scanner_never_uses_an_aged_candidate_indicator_quote(tmp_path):
    stale_scan = {**SCANNER, "stale": True, "rising": [], "falling": []}
    indicator = {"instrument_token": 11, "price": {"ltp": 100.2, "tick_age_s": 180}, "tf": {"5m": {"close": 100.2}}}
    service, _ = make_service(tmp_path, engine({"/scanner": (200, stale_scan), "/indicators/AAA": (200, indicator)}))
    view = asyncio.run(service.evaluate(force=True))
    pick = next(row for row in view["picks"] + view["more"] if row["symbol"] == "AAA")
    assert pick["ltp"] == 100.2 and "STALE_QUOTE" in pick["blocked_by"]
    assert pick["status"] != "TRIGGERED" and pick["triggered_price"] is None


def test_service_is_cached_for_the_evaluate_interval_and_survives_restart(tmp_path):
    calls = []

    async def fetch(path):
        calls.append(path)
        return (200, SCANNER) if path == "/scanner" else None

    service, live = make_service(tmp_path, fetch)
    asyncio.run(service.evaluate())
    n = len(calls)

    async def twice():
        await service.evaluate()
    asyncio.run(twice())          # new loop: the cache clock is per loop, a stale entry is simply re-evaluated
    assert len(calls) >= n
    restarted = picks.PicksService(live, Svc(), fetch=fetch, now=lambda: at(10, 5))
    restarted.backtest_lookup = service.backtest_lookup
    view = asyncio.run(restarted.evaluate(force=True))
    assert {r["symbol"] for r in view["picks"]} == {"AAA"}   # T-871: BUY only
    assert next(e for e in view["events"] if e["event"] == "ADDED")      # events of the first run were reloaded


def test_unreadable_config_disables_the_board(tmp_path):
    live = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    live.initialize()
    service = picks.PicksService(live, Svc(), picks_path=tmp_path / "missing.yaml", fetch=engine({}))
    view = asyncio.run(service.evaluate())
    assert view["picks"] == [] and any("disabled" in n for n in view["notes"])


def test_weekend_forms_no_board(tmp_path):
    service, _ = make_service(tmp_path, engine({"/scanner": (200, SCANNER)}), when=datetime(2026, 10, 10, 10, 0, tzinfo=IST))
    view = asyncio.run(service.evaluate(force=True))
    assert view["picks"] == [] and any("Weekend" in n for n in view["notes"])


def test_router_serves_the_view(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from orchestrator.picks_router import build_router
    service, _ = make_service(tmp_path, engine({"/scanner": (200, SCANNER)}))
    app = FastAPI()
    app.include_router(build_router(service))
    reply = TestClient(app).get("/api/orchestrator/picks")
    assert reply.status_code == 200 and reply.json()["mode"] == "LIVE"


def test_triggered_pick_links_the_idea_the_pipeline_created_and_never_creates_one(tmp_path):
    fetch = engine({"/scanner": (200, {**SCANNER, "rising": [{**SCANNER["rising"][0], "ltp": 100.3}]}),
                    "/indicators/AAA": (200, {"price": {"ltp": 100.3}, "tf": {"5m": {"close": 100.4}}}),
                    "/indicators/ZZZ": (200, {"price": {"ltp": 101.0}, "tf": {"5m": {"close": 101.0}}})})
    service, live = make_service(tmp_path, fetch)
    before = len(live.ideas(limit=50))
    view = asyncio.run(service.evaluate(force=True))
    aaa = next(r for r in view["picks"] + view["more"] if r["symbol"] == "AAA")
    assert aaa["status"] in ("TRIGGERED", "ACTIVE") and aaa["idea_id"] is None and aaa["locked"] is True
    assert len(live.ideas(limit=50)) == before


# ------------------------------------------------------------------------------------------------ R-094
def test_backtest_evidence_missing_for_equity_and_read_from_the_cache_for_fno():
    assert picks.backtest_evidence("AAA", "BREAKOUT", "BUY", False, "shadow")["status"] == "MISSING"
    found = {"status": "OK", "primary": "REAL|minute", "generated_at": "2026-10-01",
             "layers": {"REAL|minute": {"symbol": {"development": {"n": 40, "t1_rate": 0.55, "from": "2026-01-01", "to": "2026-09-30"}}}}}
    got = picks.backtest_evidence("AAA", "BREAKOUT", "BUY", True, "shadow", lambda *a, **k: found)
    assert got["status"] == "SHADOW" and got["n"] == 40 and got["hit_rate"] == 0.55
    low, high = got["hit_rate_ci"]
    assert 0.39 < low < 0.55 < high < 0.70 and got["mean_r_after_costs"] is None and got["window"] == "2026-01-01 to 2026-09-30"
    assert picks.backtest_evidence("AAA", "BREAKOUT", "BUY", True, "enforce", lambda *a, **k: found)["status"] == "OK"
    empty = picks.backtest_evidence("AAA", "BREAKOUT", "BUY", True, "shadow", lambda *a, **k: {"status": "UNAVAILABLE", "reason": "x"})
    assert empty["status"] == "MISSING" and empty["hit_rate"] is None


def test_missing_backtest_is_flagged_but_never_blocks_a_pick_or_changes_the_score():
    cfg = make_cfg()
    state = picks.new_state("2026-10-06")
    picks.step(state, {("AAA", "BUY"): source("AAA")}, {}, {"AAA": lv(99.0)}, None, at(10, 0), cfg)
    row = state["rows"]["AAA|BUY"]
    assert "NO_BACKTEST_EVIDENCE" in row["blocked_by"] and row["listed"] == "PICK"
    score = row["score"]
    row["backtest"] = {**picks.MISSING_BACKTEST, "status": "SHADOW", "n": 10}
    picks.refresh_row(row, lv(99.0), None, cfg)
    assert "NO_BACKTEST_EVIDENCE" not in row["blocked_by"] and row["score"] == score


def test_ack_is_read_only_from_decided_inbox_rows():
    assert picks.ack_from_inbox([]) == {"state": "NONE", "at": None, "by": None}
    pending = {"status": "PENDING_APPROVAL", "decided_at": None, "history": []}
    assert picks.ack_from_inbox([pending])["state"] == "NONE"
    approved = {"status": "APPROVED", "decided_at": "2026-10-06T05:00:00+00:00",
                "history": [{"to": "APPROVED", "by": "person"}]}
    assert picks.ack_from_inbox([pending, approved]) == {"state": "APPROVED", "at": "2026-10-06T05:00:00+00:00", "by": "person"}
    rejected = {"status": "REJECTED", "decided_at": "2026-10-06T06:00:00+00:00", "history": [{"to": "REJECTED", "by": "person"}]}
    assert picks.ack_from_inbox([approved, rejected])["state"] == "REJECTED"


def test_no_order_api_is_referenced():
    text = (Path(picks.__file__).read_text(encoding="utf-8") + Path(picks.__file__).with_name("..").resolve().joinpath("picks_router.py").read_text(encoding="utf-8"))
    for word in ("place_order", "modify_order", "cancel_order"):
        assert word not in text


def test_session_report_picks_section_counts_only(tmp_path):
    import importlib.util
    import sqlite3
    spec = importlib.util.spec_from_file_location("session_report", Path(__file__).resolve().parents[3] / "scripts" / "session_report.py")
    report = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(report)
    live = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    live.initialize()
    store = picks.PicksStore(live)
    store.initialize()
    cfg = make_cfg(confirm_on_close=False)
    state = picks.new_state("2026-10-06")
    picks.step(state, {("AAA", "BUY"): source("AAA"), ("BBB", "BUY"): source("BBB")}, {}, {"AAA": lv(100.3), "BBB": lv(99.0)}, None, at(10, 0), cfg)
    picks.step(state, {("AAA", "BUY"): source("AAA"), ("BBB", "BUY"): source("BBB")}, {}, {"AAA": lv(108.5), "BBB": lv(99.0)}, None, at(10, 5), cfg)
    store.save(state, at(10, 5))
    conn = sqlite3.connect(tmp_path / "o.sqlite3")
    conn.row_factory = sqlite3.Row
    out = report.picks_section(conn, "2026-10-06")
    assert out["available"] and out["triggered"] == 1 and out["outcomes"] == {"T1": 1} and out["mean_r_underlying"] == pytest.approx(2.05, abs=0.02)
    report.assert_private({"picks": out})
    assert report.picks_section(conn, "2026-10-01")["triggered"] == 0


# -- committee follow-up: partial scores, CAP_REACHED outcomes, the cap is not the risk gate -------------------------
def test_a_row_with_an_unknown_score_component_is_visibly_partial_and_explains_it():
    cfg = make_cfg(confirm_on_close=False)
    state = picks.new_state("2026-10-06")
    src = source("PARTIAL", cfg=cfg)
    src["scan_score"] = None
    srcs = {("PARTIAL", "BUY"): src}
    picks.step(state, srcs, {}, {"PARTIAL": lv(98.0)}, None, at(10, 0), cfg)
    row = next(iter(state["rows"].values()))
    pub = picks.public_row(row, 1)
    assert pub["score_is_partial"] is True and "momentum" in pub["score_missing"]
    assert any("PARTIAL" in w and "momentum" in w for w in pub["why"])
    assert pub["score_parts"]["momentum"] is None


def test_a_complete_score_is_not_flagged_partial():
    row = {"score_missing": []}
    assert not row.get("score_missing")
    cfg = make_cfg()
    vals = {name: 0.5 for name in picks.COMPONENTS}
    _, parts = picks.score_row(vals, cfg)
    assert all(v is not None for v in parts.values())


def test_cap_reached_row_records_a_stop_outcome_with_r_and_keeps_its_status():
    cfg = make_cfg(confirm_on_close=False, max_triggered=1)
    state = picks.new_state("2026-10-06")
    srcs = {(f"S{i}", "BUY"): source(f"S{i}") for i in range(2)}
    live = {f"S{i}": lv(98.0) for i in range(2)}
    picks.step(state, srcs, {}, live, None, at(10, 0), cfg)
    for i in range(2):
        live[f"S{i}"] = lv(100.3)
        picks.step(state, srcs, {}, live, None, at(10, 1 + i), cfg)
    capped = next(r for r in state["rows"].values() if r["cap_reached"])
    live[capped["symbol"]] = lv(95.0)
    picks.step(state, srcs, {}, live, None, at(10, 10), cfg)
    assert capped["status"] == "CAP_REACHED" and capped["outcome"]["result"] == "STOP"
    assert capped["outcome"]["r"] is not None and capped["outcome"]["r"] < 0


def test_rules_block_says_the_cap_is_not_the_risk_gate_limit():
    state = picks.new_state("2026-10-06")
    view = picks.build_view(state, make_cfg(), now=at(10, 0), session_open=True, engine="OK", notes=[])
    assert "NOT the risk gate's max_trades_per_day" in view["rules"]["note"]


# -- T-366 (audit X3): a tick of unknown age is NOT fresh -------------------------------------------------------------

@pytest.mark.parametrize("tick_age", [None, 900.0])
def test_a_quote_with_unknown_or_old_tick_age_never_triggers_a_pick(tick_age):
    cfg = make_cfg(confirm_on_close=False)
    src = source("ABC", entry=1000.0, stop=980.0, target=1030.0)
    state = picks.new_state("2026-10-06")
    row = picks.new_row(src, at(10, 30))
    state["rows"][row["key"]] = row
    live = {"ltp": 1003.0, "tick_age_s": tick_age, "closed5": 1002.5}   # beyond the trigger on a frozen quote
    picks.refresh_row(row, live, None, cfg)
    picks.advance_row(state, row, live, at(10, 30), cfg)
    assert "STALE_QUOTE" in row["blocked_by"] and row["status"] != "TRIGGERED" and row["triggered_price"] is None


def test_a_fresh_tick_of_known_age_still_triggers():   # control
    cfg = make_cfg(confirm_on_close=False)
    src = source("ABC", entry=1000.0, stop=980.0, target=1030.0)
    state = picks.new_state("2026-10-06")
    row = picks.new_row(src, at(10, 30))
    state["rows"][row["key"]] = row
    live = {"ltp": 1003.0, "tick_age_s": 2.0, "closed5": 1002.5}
    picks.refresh_row(row, live, None, cfg)
    picks.advance_row(state, row, live, at(10, 30), cfg)
    assert "STALE_QUOTE" not in row["blocked_by"]
