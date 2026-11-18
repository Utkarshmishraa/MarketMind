"""T-1343 phase 1: the nightly alert review (flaw tags per LIVE entered idea, the flaw board GET).

SIMULATED fixtures modelled on the 22 Oct 2026 live cases (numbers from T-1342, T-1339, T-1340, T-1337):
HDFCBANK 750ba83d (wick activation, stop 4.6 x the 5-minute ATR, reward:risk failed but shown, regime UNMAPPED),
TMPV 098a1bf6 (premium-only trigger: bar low 268.90 above the day low 268.20), the PRESTIGE successor chain (7 ids,
repeat alert, one outcome per chain), MAXHEALTH 8c073686 (stop seen 57 min after its bar) and RADICO 81141d5b (bought
134.00 against core's 121.15). Before T-1343 ideas.alert_review did not exist, so every test here failed."""
from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import alert_review as ar
from ideas import alert_review_tags as ar_alert_review_tags
from ideas import paper_ledger as pl
from ideas.ideas.lifecycle import stable_id
from ideas.ideas.store import IdeaStore
from ideas.ideas.store_rows import successor_id

DAY = date(2026, 10, 22)
ISO = DAY.isoformat()
IST = timezone(timedelta(hours=5, minutes=30))
CORE = Path(__file__).resolve().parents[2]
CUTS = ar.load_cuts()
CFG = {"min_n": 30, "ci_level": 0.95, "bootstrap_samples": 200, "bootstrap_seed": 293}


# -- fixtures --------------------------------------------------------------------------------------------------------
def t(hhmm: str) -> datetime:
    h, m = map(int, hhmm.split(":"))
    return datetime(2026, 10, 22, h, m, tzinfo=IST)


def kite_rows(bars5: dict[str, tuple]) -> list[list]:
    """1-minute Kite-format rows that resample to exactly the given 5-minute (o, h, l, c) bars."""
    rows = []
    for hhmm, (o, h, l, c) in sorted(bars5.items()):
        start = t(hhmm)
        minutes = [(o, o, o, o), (o, h, o, o), (o, o, l, o), (o, o, o, o), (o, max(o, c), min(o, c), c)]
        for i, (mo, mh, ml, mc) in enumerate(minutes):
            rows.append([(start + timedelta(minutes=i)).strftime("%Y-%m-%dT%H:%M:%S%z"), mo, mh, ml, mc, 100])
    return rows


def session_bars(base: tuple, overrides: dict[str, tuple], start="09:15", end="14:30") -> dict[str, tuple]:
    out, cur, stop = {}, t(start), t(end)
    while cur <= stop:
        key = cur.strftime("%H:%M")
        out[key] = overrides.get(key, base)
        cur += timedelta(minutes=5)
    return out


HDFC_BARS = session_bars((691.7, 692.45, 691.0, 691.7), {
    "13:25": (691.5, 691.6, 689.10, 690.35),      # the wick out of the 691.0 range low
    "13:30": (690.4, 691.4, 690.2, 691.20)})      # closed back inside: failed breakdown
TMPV_BARS = session_bars((269.5, 270.0, 268.6, 269.5), {
    "12:10": (269.0, 269.6, 268.20, 268.9),       # the day low
    "13:25": (269.3, 269.4, 268.90, 269.1)})      # activation bar: NOT a new low
PLAIN_BARS = session_bars((100.0, 100.5, 99.5, 100.0), {})


def write_minutes(root: Path, symbol: str, bars5: dict) -> None:
    (root / "minute").mkdir(parents=True, exist_ok=True)
    (root / "minute" / f"{symbol}.json").write_text(json.dumps({"symbol": symbol, "candles": kite_rows(bars5)}),
                                                    encoding="utf-8")


def ledger_row(idea_id, symbol, ts, family, entry, stop, t1, entry_at, outcome="STOP_FIRST", status="CLOSED",
               net=-1000.0, provenance="LIVE", session=ISO) -> dict:
    row = {c: None for c in pl.COLUMNS}
    risk = abs(entry - stop)
    row.update(idea_id=idea_id, session=session, provenance=provenance, basis="PAPER", family=family,
               rule_version="v@1", gate_verdict="HOLD", kind="OPTION", side="BUY", symbol=symbol, tradingsymbol=ts,
               horizon="OPTION", lot_size=100.0, entry_at=entry_at, card_entry=entry, stop=stop, target_1=t1,
               targets_json=json.dumps([t1]), risk_points=risk, levels_valid=1, entry_fill=entry,
               entry_fill_basis="FALLBACK", outcome=outcome, status=status, exit_fill_basis="CANDLE",
               gross_r=-1.0 if outcome == "STOP_FIRST" else 0.5, net_r=-1.1 if outcome == "STOP_FIRST" else 0.4,
               net_rupees_1_lot=net, cost_basis="costs.yaml fallback slippage")
    return row


def evidence(entry, stop, targets, rr, canonical="TREND_DOWN", native="TRENDING_BEARISH", failed=(), as_of=None):
    return {"entry": entry, "stop": stop, "targets": targets, "reward_risk_t1": rr,
            "regime": {"canonical": canonical, "native": native, "as_of": as_of},
            "risk_gate_at_entry": {"failed": list(failed), "verdict": "UNAVAILABLE"}}


class Fixture:
    """A LIVE trading database + paper ledger + minute archive in tmp_path (SIMULATED rows)."""

    def __init__(self, tmp: Path):
        self.db = tmp / "orchestrator.sqlite3"
        self.store = IdeaStore(self.db, "LIVE")
        self.store.initialize()
        self.ledger = pl.PaperLedger(pl.ledger_path(self.db))
        self.minutes = tmp / "minute_history"
        self.rows: list[dict] = []
        self.trades: list[dict] = []

    def idea(self, idea_id, symbol, family, ts, events, shown=1, ledger=None):
        with self.store.connect() as conn:
            conn.execute("INSERT INTO ideas (idea_id, mode, kind, symbol, side, family, horizon, status, "
                         "opened_session, entry_at, updated_at, payload_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                         (idea_id, "LIVE", "OPTION", symbol, "BUY", family, "OPTION", "ACTIVE", ISO, None, ISO,
                          json.dumps({"idea_id": idea_id, "contract": {"tradingsymbol": ts}})))
            for i, (kind, at, price, detail, detected) in enumerate(events):
                event_id = stable_id(idea_id, kind, i)
                conn.execute("INSERT INTO idea_events (event_id, idea_id, mode, type, at, price, detail_json, message, "
                             "bar_time, detected_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                             (event_id, idea_id, "LIVE", kind, at, price, json.dumps(detail), kind, at, detected))
                if kind in ("IDEA", "ACTIVATED", "NEW_IDEA"):
                    conn.execute("INSERT INTO idea_notify_log (event_id, idea_id, mode, session, type, segment, family, "
                                 "at, shown, reason) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                 (event_id, idea_id, "LIVE", ISO, kind, "FNO", family, at, shown,
                                  None if shown else "duplicate_option"))
        if ledger is not None:
            self.rows.append(ledger)

    def build_ledger(self):
        pl.write_session(self.ledger, ISO, self.rows, None, None)

    def run(self, cuts=None, trades="default", minutes=None, **kw):
        return ar.run(self.store, self.ledger, DAY, cuts or CUTS, minutes or self.minutes,
                      trades=self.trades if trades == "default" else trades,
                      trades_reason=None if trades is not None else "Trade Tracker URL not configured", **kw)


LI_HDFC = {"atr": 15.24245631063226, "stop_atr": 0.44, "entry_rule": "last_5m_high",
           "entry_basis": "last completed 5-minute premium high", "spot": 692.9}
LI_TMPV = {"atr": 7.63, "stop_atr": 0.44, "entry_rule": "last_5m_high", "spot": 270.05}


def add_hdfc(fx: Fixture):
    ev = evidence(16.15, 13.4, [18.1, 19.85, 21.75], 0.709, "UNMAPPED", "BREAKDOWN_FORMING", ["risk_reward"],
                  "2026-10-22T07:56:43.665001+00:00")
    fx.idea("750ba83d1f268ef9", "HDFCBANK", "STAGED_BREAKDOWN", "HDFCBANK26NOV690PE", [
        ("IDEA", "2026-10-22T12:53:00+05:30", 16.15, {"level_inputs": LI_HDFC, "evidence": ev,
                                                       "reasons": ["entry above the last completed 5-minute premium high"]},
         "2026-10-22T07:23:32.543228+00:00"),
        ("ACTIVATED", "2026-10-22T13:26:00+05:30", 16.15, {"evidence": ev, "level_inputs": LI_HDFC},
         "2026-10-22T07:57:00.043829+00:00")],
        ledger=ledger_row("750ba83d1f268ef9", "HDFCBANK", "HDFCBANK26NOV690PE", "STAGED_BREAKDOWN", 16.15, 13.4, 18.1,
                          "2026-10-22T13:26:00+05:30"))
    write_minutes(fx.minutes, "HDFCBANK", HDFC_BARS)


def add_tmpv(fx: Fixture):
    ev = evidence(10.6, 9.1, [11.6, 12.55, 13.5], 0.667, "UNMAPPED", "BREAKDOWN_FORMING", ["risk_reward"],
                  "2026-10-22T07:55:47.450266+00:00")
    fx.idea("098a1bf63fb0b96d", "TMPV", "STAGED_BREAKDOWN", "TMPV26NOV270PE", [
        ("IDEA", "2026-10-22T12:28:00+05:30", 10.6, {"level_inputs": LI_TMPV, "evidence": ev},
         "2026-10-22T06:58:43.392427+00:00"),
        ("ACTIVATED", "2026-10-22T13:25:00+05:30", 10.6, {"evidence": ev}, "2026-10-22T07:55:49.261285+00:00")],
        ledger=ledger_row("098a1bf63fb0b96d", "TMPV", "TMPV26NOV270PE", "STAGED_BREAKDOWN", 10.6, 9.1, 11.6,
                          "2026-10-22T13:25:00+05:30"))
    write_minutes(fx.minutes, "TMPV", TMPV_BARS)


def prestige_chain(n=7) -> list[str]:
    ids = [stable_id("STAGED", "PRESTIGE", "PE", ISO, 1)]
    while len(ids) < n:
        ids.append(successor_id(ids[-1]))
    return ids


def add_prestige(fx: Fixture, n=7):
    for i, idea_id in enumerate(prestige_chain(n)):
        ev = evidence(51.7, 43.7, [57.3], 0.7, failed=["risk_reward"], as_of="2026-10-22T08:15:06+00:00")
        late = {"seconds": 13816.9, "target_seconds": 90.0, "reason": "seen 230 min after its bar closed"} if i else None
        detail = {"evidence": ev, **({"late_detection": late} if late else {})}
        fx.idea(idea_id, "PRESTIGE", "STAGED_BREAKDOWN", "PRESTIGE26NOV1400PE", [
            ("ACTIVATED", "2026-10-22T09:55:00+05:30", 51.7, detail,
             "2026-10-22T04:26:00+00:00" if not i else "2026-10-22T08:15:16.943510+00:00")],
            ledger=ledger_row(idea_id, "PRESTIGE", "PRESTIGE26NOV1400PE", "STAGED_BREAKDOWN", 51.7, 43.7, 57.3,
                              f"2026-10-22T09:55:{i:02d}+05:30"))
    write_minutes(fx.minutes, "PRESTIGE", PLAIN_BARS)


def add_maxhealth(fx: Fixture):
    ev = evidence(29.0, 23.9, [34.1], 1.0, "UNMAPPED", "LOW_VOLATILITY", as_of="2026-10-22T05:12:17+00:00")
    fx.idea("8c073686888f950c", "MAXHEALTH", "INTRADAY_BREAKDOWN", "MAXHEALTH26NOV800PE", [
        ("NEW_IDEA", "2026-10-22T10:40:00+05:30", 29.0, {"evidence": ev}, "2026-10-22T05:12:37.527793+00:00"),
        ("STOP_HIT", "2026-10-22T12:50:00+05:30", 23.9, {"return_pct": -17.59}, "2026-10-22T08:17:17.881465+00:00")],
        shown=0, ledger=ledger_row("8c073686888f950c", "MAXHEALTH", "MAXHEALTH26NOV800PE", "INTRADAY_BREAKDOWN", 29.0,
                                   23.9, 34.1, "2026-10-22T10:40:00+05:30"))
    write_minutes(fx.minutes, "MAXHEALTH", PLAIN_BARS)


def add_radico(fx: Fixture):
    ev = evidence(121.15, 99.9, [142.4], 1.0, as_of="2026-10-22T08:01:43+00:00")
    fx.idea("81141d5be4efc713", "RADICO", "INTRADAY_BREAKDOWN", "RADICO26NOV4200PE", [
        ("NEW_IDEA", "2026-10-22T13:30:00+05:30", 121.15, {"evidence": ev}, "2026-10-22T08:01:51.029424+00:00")],
        ledger=ledger_row("81141d5be4efc713", "RADICO", "RADICO26NOV4200PE", "INTRADAY_BREAKDOWN", 121.15, 99.9, 142.4,
                          "2026-10-22T13:30:00+05:30", outcome="OPEN", status="OPEN", net=None))
    fx.trades.append({"id": "753f6780c89dfcf2", "tradingsymbol": "RADICO26NOV4200PE", "side": "BUY",
                      "entry_at": "2026-10-22T08:13:17+00:00", "entry_price": 134.0})
    write_minutes(fx.minutes, "RADICO", PLAIN_BARS)


@pytest.fixture
def fx(tmp_path):
    fixture = Fixture(tmp_path)
    for add in (add_hdfc, add_tmpv, add_prestige, add_maxhealth, add_radico):
        add(fixture)
    fixture.build_ledger()
    return fixture


def tags(result, idea_id: str) -> dict[str, dict]:
    return {r["tag"]: {**r, "value": json.loads(r["value_json"]) if r["value_json"] else None}
            for r in result["rows"] if r["idea_id"] == idea_id}


# -- one test per tag ------------------------------------------------------------------------------------------------
def test_wick_activation_hdfcbank_breakdown_closed_back_inside_the_range(fx):
    tag = tags(fx.run(), "750ba83d1f268ef9")["WICK_ACTIVATION"]
    assert tag["status"] == ar_alert_review_tags.TAGGED
    assert tag["value"]["range_level"] == 691.0 and tag["value"]["bar_extreme"] == 689.10
    assert tag["value"]["underlying_reclaim"] is True and tag["value"]["reclaim_close"] == 691.20
    assert tag["value"]["reclaim_at"] == "13:30"


def test_premium_only_trigger_tmpv_activation_bar_made_no_new_low(fx):
    out = fx.run()
    tmpv = tags(out, "098a1bf63fb0b96d")["PREMIUM_ONLY_TRIGGER"]
    assert tmpv["status"] == ar_alert_review_tags.TAGGED
    assert tmpv["value"]["bar_extreme"] == 268.90 and tmpv["value"]["session_extreme_before"] == 268.20
    hdfc = tags(out, "750ba83d1f268ef9")["PREMIUM_ONLY_TRIGGER"]
    assert hdfc["status"] == ar_alert_review_tags.CLEAR                    # HDFCBANK's bar did make a new session low
    assert tags(out, "81141d5be4efc713")["PREMIUM_ONLY_TRIGGER"]["status"] == ar_alert_review_tags.CLEAR   # underlying trigger


def test_levels_out_of_scale_stores_the_ratio(fx):
    out = fx.run()
    tag = tags(out, "750ba83d1f268ef9")["LEVELS_OUT_OF_SCALE"]
    assert tag["status"] == ar_alert_review_tags.TAGGED
    assert tag["value"]["atr_5m"] == 1.45 and tag["value"]["ratio"] == pytest.approx(4.63, abs=0.01)
    assert tag["value"]["stop_distance_points"] == round(0.44 * 15.24245631063226, 2)
    radico = tags(out, "81141d5be4efc713")["LEVELS_OUT_OF_SCALE"]
    assert radico["status"] == ar_alert_review_tags.UNAVAILABLE and "not ATR-scaled" in radico["reason"]


def test_rr_fail_shown_needs_the_stored_verdict_and_shown(fx):
    out = fx.run()
    assert tags(out, "750ba83d1f268ef9")["RR_FAIL_SHOWN"]["status"] == ar_alert_review_tags.TAGGED
    assert tags(out, "750ba83d1f268ef9")["RR_FAIL_SHOWN"]["value"]["reward_risk_t1"] == 0.709
    assert tags(out, "098a1bf63fb0b96d")["RR_FAIL_SHOWN"]["status"] == ar_alert_review_tags.TAGGED
    assert tags(out, "81141d5be4efc713")["RR_FAIL_SHOWN"]["status"] == ar_alert_review_tags.CLEAR    # passed reward:risk


def test_regime_unmapped(fx):
    out = fx.run()
    assert tags(out, "750ba83d1f268ef9")["REGIME_UNMAPPED"]["value"]["native"] == "BREAKDOWN_FORMING"
    assert tags(out, "750ba83d1f268ef9")["REGIME_UNMAPPED"]["status"] == ar_alert_review_tags.TAGGED
    assert tags(out, "81141d5be4efc713")["REGIME_UNMAPPED"]["status"] == ar_alert_review_tags.CLEAR


def test_late_and_very_old_entry_cut_15_minutes(fx):
    out = fx.run()
    chain = prestige_chain()
    old = tags(out, chain[3])
    assert old["LATE"]["status"] == ar_alert_review_tags.TAGGED and old["VERY_OLD_ENTRY"]["status"] == ar_alert_review_tags.TAGGED
    assert old["VERY_OLD_ENTRY"]["value"]["minutes_after_bar"] == pytest.approx(230.3, abs=0.1)
    hdfc = tags(out, "750ba83d1f268ef9")
    assert hdfc["LATE"]["status"] == ar_alert_review_tags.CLEAR and hdfc["VERY_OLD_ENTRY"]["status"] == ar_alert_review_tags.CLEAR
    assert CUTS["very_old_entry_minutes"] == 15


def test_repeat_alert_prestige_chain_one_outcome_per_chain(fx):
    out = fx.run()
    chain = prestige_chain()
    states = [tags(out, i)["REPEAT_ALERT"]["status"] for i in chain]
    assert states == [ar_alert_review_tags.CLEAR] + [ar_alert_review_tags.TAGGED] * 6
    assert {tags(out, i)["REPEAT_ALERT"]["chain_id"] for i in chain} == {chain[0]}
    view = ar.board_view(fx.ledger, 1, CUTS, CFG)
    repeat = next(b for b in view["tags"] if b["tag"] == "REPEAT_ALERT")
    assert repeat["chains"][ar_alert_review_tags.TAGGED] == 1 and repeat["alerts"][ar_alert_review_tags.TAGGED] == 6
    assert repeat["tagged"]["entered"] == 1               # 7 ledger rows, ONE outcome for the chain
    rr = next(b for b in view["tags"] if b["tag"] == "RR_FAIL_SHOWN")
    assert rr["tagged"]["entered"] == 3                   # HDFCBANK, TMPV and the PRESTIGE chain once


def test_stale_input_unavailable_without_the_first_shown_snapshot_and_tagged_when_stale(fx):
    out = fx.run()
    tag = tags(out, "750ba83d1f268ef9")["STALE_INPUT"]
    assert tag["status"] == ar_alert_review_tags.UNAVAILABLE and "T-1345" in tag["reason"]
    old = dict(CUTS, stale_input_seconds=5)               # the regime snapshot was 16 s old at the activation
    stale = tags(fx.run(cuts=old), "750ba83d1f268ef9")["STALE_INPUT"]
    assert stale["status"] == ar_alert_review_tags.TAGGED and "REGIME_SNAPSHOT_OLD" in stale["value"]["stale"]


def test_chased_fill_radico_134_against_121_15(fx):
    out = fx.run()
    tag = tags(out, "81141d5be4efc713")["CHASED_FILL"]
    assert tag["status"] == ar_alert_review_tags.TAGGED
    assert tag["value"]["pct_past_entry"] == 10.61 and tag["value"]["reward_risk_from_fill"] == 0.25
    assert "SESSION_MATCH" in tag["value"]["basis"]
    assert tags(out, "8c073686888f950c")["CHASED_FILL"]["status"] == ar_alert_review_tags.CLEAR   # entry not shown: not credited


def test_exit_detected_late_maxhealth_57_minutes(fx):
    out = fx.run()
    tag = tags(out, "8c073686888f950c")["EXIT_DETECTED_LATE"]
    assert tag["status"] == ar_alert_review_tags.TAGGED and tag["value"]["minutes_after_bar"] == pytest.approx(57.3, abs=0.1)
    assert tag["value"]["exit"] == "STOP_HIT" and tag["value"]["bar_at"] == "12:50"
    open_one = tags(out, "81141d5be4efc713")["EXIT_DETECTED_LATE"]
    assert open_one["status"] == ar_alert_review_tags.UNAVAILABLE and "open" in open_one["reason"]


def test_a_final_staged_target_is_the_exit_and_the_counts_add_up(tmp_path):
    """T-2530: an idea that ended on its FINAL staged target (TARGET_2_HIT, detail.final) has that exit in the review;
    a staged target that is not final leaves the idea open. Old code: exit_event read only the terminal kinds, so the
    closed idea showed "no exit yet (idea open at the review)". SIMULATED ideas."""
    staged = Fixture(tmp_path / "staged")
    ev = evidence(50.0, 44.0, [56.0, 62.0], 1.0, as_of="2026-10-22T05:00:00+00:00")
    staged.idea("5a9ed00000000001", "SBIN", "STAGED_BREAKOUT", "SBIN26NOV800CE", [
        ("NEW_IDEA", "2026-10-22T10:30:00+05:30", 50.0, {"evidence": ev}, "2026-10-22T05:00:20+00:00"),
        ("TARGET_1_HIT", "2026-10-22T11:00:00+05:30", 56.0, {"stage": 1, "final": False}, "2026-10-22T05:30:20+00:00"),
        ("TARGET_2_HIT", "2026-10-22T11:40:00+05:30", 62.0, {"stage": 2, "final": True}, "2026-10-22T06:15:00+00:00")],
        ledger=ledger_row("5a9ed00000000001", "SBIN", "SBIN26NOV800CE", "STAGED_BREAKOUT", 50.0, 44.0, 56.0,
                          "2026-10-22T10:30:00+05:30", outcome="T1_BEFORE_STOP", net=1200.0))
    staged.idea("5a9ed00000000002", "SBIN", "STAGED_BREAKOUT", "SBIN26NOV810CE", [
        ("NEW_IDEA", "2026-10-22T10:35:00+05:30", 40.0, {"evidence": ev}, "2026-10-22T05:05:20+00:00"),
        ("TARGET_1_HIT", "2026-10-22T11:05:00+05:30", 46.0, {"stage": 1, "final": False}, "2026-10-22T05:35:20+00:00")],
        ledger=ledger_row("5a9ed00000000002", "SBIN", "SBIN26NOV810CE", "STAGED_BREAKOUT", 40.0, 34.0, 46.0,
                          "2026-10-22T10:35:00+05:30", outcome="OPEN", status="OPEN", net=None))
    write_minutes(staged.minutes, "SBIN", PLAIN_BARS)
    staged.build_ledger()
    out = staged.run()
    late = tags(out, "5a9ed00000000001")["EXIT_DETECTED_LATE"]
    assert late["status"] != ar_alert_review_tags.UNAVAILABLE, late                       # old code: UNAVAILABLE, "no exit yet"
    assert late["value"]["exit"] == "TARGET_2_HIT" and late["value"]["bar_at"] == "11:40"
    assert late["value"]["minutes_after_bar"] == pytest.approx(5.0, abs=0.1)
    assert tags(out, "5a9ed00000000001")["EXIT_ILLIQUID"]["reason"] != "no exit yet (idea open at the review)"
    still_open = tags(out, "5a9ed00000000002")["EXIT_DETECTED_LATE"]
    assert still_open["status"] == ar_alert_review_tags.UNAVAILABLE and "open" in still_open["reason"]
    summary = out["summary"]                                              # the review counts still add up
    assert summary["ideas"] == 2 and summary["rows"] == 2 * len(ar_alert_review_tags.TAG_ORDER) == len(out["rows"])
    clear = sum(r["status"] == ar_alert_review_tags.CLEAR for r in out["rows"])
    assert summary["tagged"] + summary["unavailable"] + clear == summary["rows"]


def test_alert_review_keeps_no_local_copy_of_the_exit_rule():
    """T-2530: the one rule shared.contracts.event_kinds.closes_idea, no second spelling of it here."""
    source = (CORE / "ideas" / "alert_review.py").read_text(encoding="utf-8")
    assert "closes_idea(" in source and "TERMINAL_EVENT_KINDS" not in source and '"TARGET_' not in source


class FakeTape:
    def __init__(self, bid, ask, at):
        self.bid, self.ask, self.at = bid, ask, at

    def quote_at(self, symbol, at, relabel=False):
        return {"leg": {"bidprice": self.bid, "askPrice": self.ask}, "replay": {"recorded_at": self.at}}


def test_exit_illiquid_from_the_recorded_tape(fx):
    tape = FakeTape(22.0, 24.0, "2026-10-22T08:17:10+00:00")             # 8.7 % of mid at the stop
    tag = tags(fx.run(tape=tape), "8c073686888f950c")["EXIT_ILLIQUID"]
    assert tag["status"] == ar_alert_review_tags.TAGGED and tag["value"]["spread_pct"] == 8.7
    tight = tags(fx.run(tape=FakeTape(24.0, 24.55, "2026-10-22T08:16:51+00:00")), "8c073686888f950c")
    assert tight["EXIT_ILLIQUID"]["status"] == ar_alert_review_tags.CLEAR
    none = tags(fx.run(tape=None, tape_reason="no quote tape for this session"), "8c073686888f950c")
    assert none["EXIT_ILLIQUID"]["status"] == ar_alert_review_tags.UNAVAILABLE


# -- honesty rules ---------------------------------------------------------------------------------------------------
def test_missing_inputs_are_unavailable_never_clear(fx, tmp_path):
    out = fx.run(trades=None, minutes=tmp_path / "empty", allow_missing_bars=True)
    hdfc = tags(out, "750ba83d1f268ef9")
    for name in ("WICK_ACTIVATION", "PREMIUM_ONLY_TRIGGER", "LEVELS_OUT_OF_SCALE"):
        assert hdfc[name]["status"] == ar_alert_review_tags.UNAVAILABLE and "not archived" in hdfc[name]["reason"]
    assert hdfc["CHASED_FILL"]["status"] == ar_alert_review_tags.UNAVAILABLE
    assert all(r["reason"] for r in out["rows"] if r["status"] == ar_alert_review_tags.UNAVAILABLE)
    with sqlite3.connect(fx.ledger.database_path) as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO alert_review_tags (session, idea_id, chain_id, tag, tag_version, status) "
                         "VALUES ('x','y','y','LATE','v','UNAVAILABLE')")     # an UNAVAILABLE row needs a reason


def test_deferred_when_the_bars_or_the_ledger_run_are_missing(fx, tmp_path, monkeypatch):
    out = fx.run(minutes=tmp_path / "empty")
    assert out["deferred"] is True and "minute" in out["reason"] and out["rows"] == []
    other = ar.run(fx.store, fx.ledger, date(2026, 10, 23), CUTS, fx.minutes)
    assert other["deferred"] is True and "paper ledger" in other["reason"]
    result = tmp_path / "result.json"
    monkeypatch.setenv("BATCH_RESULT_FILE", str(result))
    monkeypatch.setenv(ar.MINUTE_DIR_ENV, str(tmp_path / "empty"))
    assert ar.main(["--session", ISO, "--db", str(fx.db), "--no-tracker", "--tapes"]) == 0
    assert json.loads(result.read_text())["deferred"] is True        # jobs result: DEFERRED, not final


def test_cli_reports_the_batch_result_shape(fx, tmp_path, monkeypatch):
    result = tmp_path / "result.json"
    monkeypatch.setenv("BATCH_RESULT_FILE", str(result))
    assert ar.main(["--session", ISO, "--db", str(fx.db), "--no-tracker", "--tapes", "--minute-dir",
                    str(fx.minutes)]) == 0
    body = json.loads(result.read_text())
    ideas = len(fx.rows)
    assert body["deferred"] is False and body["produced"] == ideas * len(ar_alert_review_tags.TAG_ORDER) == body["present"]
    assert body["expected"] == ideas * len(ar_alert_review_tags.TAG_ORDER)
    assert ar.main(["--session", ISO, "--db", str(tmp_path / "missing.sqlite3")]) == ar.EXIT_CONFIG_ERROR


def test_deterministic_and_a_version_bump_never_rewrites_old_rows(fx):
    first, again = fx.run(), fx.run()
    assert first["rows"] == again["rows"] and first["summary"]["fingerprint"] == again["summary"]["fingerprint"]
    old_version = ar.tag_version(CUTS)
    with sqlite3.connect(fx.ledger.database_path) as conn:
        before = conn.execute("SELECT * FROM alert_review_tags WHERE tag_version=? ORDER BY idea_id, tag",
                              (old_version,)).fetchall()
    bumped = dict(CUTS, chase_pct=12.0)
    assert ar.tag_version(bumped) != old_version
    fx.run(cuts=bumped)
    with sqlite3.connect(fx.ledger.database_path) as conn:
        after = conn.execute("SELECT * FROM alert_review_tags WHERE tag_version=? ORDER BY idea_id, tag",
                             (old_version,)).fetchall()
        assert after == before
        assert conn.execute("SELECT COUNT(DISTINCT tag_version) FROM alert_review_tags").fetchone()[0] == 2
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute("UPDATE alert_review_tags SET status='CLEAR'")


def test_live_rows_only(fx):
    replay = ledger_row("feedfacefeedface", "HDFCBANK", "HDFCBANK26NOV690PE", "STAGED_BREAKDOWN", 16.0, 13.0, 18.0,
                        "2026-10-22T13:40:00+05:30", provenance="REPLAY")
    out = fx.run(rows=fx.rows + [replay])
    assert "feedfacefeedface" not in {r["idea_id"] for r in out["rows"]}


def test_board_shows_nothing_below_min_n_and_labels_paper(fx):
    fx.run()
    view = ar.board_view(fx.ledger, 1, CUTS, CFG)
    assert view["status"] == "OK" and view["label"] == "PAPER / SIMULATED" and view["simulated"] is True
    assert len(ar_alert_review_tags.TAG_ORDER) == 13                                   # flaw_tags/2 (T-1351) added REENTRY_AFTER_STOP
    assert "13 tags" in view["multiple_comparisons"] and "not adjusted" in view["multiple_comparisons"]
    assert "not its cause" in view["multiple_comparisons"]
    assert "candidates" not in view   # 8 Nov 2026: the candidate search had no producer; its block is gone
    for block in view["tags"]:
        for side in ("tagged", "untagged"):
            cell = block[side]
            assert cell["status"] == "INSUFFICIENT_SAMPLE"
            assert cell["hit_rate"] is None and cell["hit_rate_ci"] is None and cell["net_rupees_1_lot"] is None
            assert cell["expectancy_r"]["mean"] is None
    stale = next(b for b in view["tags"] if b["tag"] == "STALE_INPUT")
    assert stale["chains"][ar_alert_review_tags.UNAVAILABLE] == 5 and "T-1345" in stale["unavailable_reasons"][0]["reason"]


def test_board_get_route_is_read_only(fx, tmp_path):
    from ideas.alert_review_router import build_router
    empty = tmp_path / "other" / "orchestrator.sqlite3"
    app = FastAPI()
    app.include_router(build_router(empty))
    body = TestClient(app).get("/api/ideas/alert-review/board?weeks=1").json()
    assert body["status"] == "UNAVAILABLE" and not pl.ledger_path(empty).exists()   # a GET never creates the file
    fx.run()
    app = FastAPI()
    app.include_router(build_router(fx.db))
    client = TestClient(app)
    body = client.get("/api/ideas/alert-review/board", params={"weeks": 1}).json()
    assert body["status"] == "OK" and body["sessions"] == [ISO] and len(body["tags"]) == len(ar_alert_review_tags.TAG_ORDER)
    assert client.get("/api/ideas/alert-review/board", params={"weeks": 0}).status_code == 422


# -- boundaries ------------------------------------------------------------------------------------------------------
def test_no_market_data_or_broker_client():
    source = (CORE / "ideas" / "alert_review.py").read_text(encoding="utf-8")
    for banned in ("market_data", "kiteconnect", "KiteConnect", "read_candles", "fetch_zerodha_candles",
                   "gateway_client", "historical_data"):
        assert banned not in source, banned
    code = ("import sys, ideas.alert_review, ideas.alert_review_router; "
            "bad = [m for m in sys.modules if m.split('.')[0] in ('market_data', 'kiteconnect')]; print(bad)")
    out = subprocess.run([sys.executable, "-c", code], cwd=CORE, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0 and out.stdout.strip() == "[]", out.stderr[-500:]


def test_tagger_is_never_imported_by_gates_policy_or_risk():
    allowed = {"ideas/alert_review.py", "ideas/alert_review_router.py", "ideas/api.py",
               # T-1391: the Test-a-day report reads the flaw tags of a SIMULATED run offline (sandbox guard on, never
               # a gate, policy or risk path)
               "backtest/sandbox/report.py"}
    pattern = re.compile(r"\balert_review(_tags)?\b")   # T-4133: the tag rules live in alert_review_tags.py
    users = []
    for path in CORE.rglob("*.py"):
        rel = path.relative_to(CORE).as_posix()
        if "/tests/" in f"/{rel}" or rel.startswith(".") or "node_modules" in rel or rel in allowed:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if pattern.search(text) and re.search(r"(import|from)\s+[\w.]*alert_review", text):
            users.append(rel)
    assert users == [], f"only the router and api.py may import the alert review: {users}"
