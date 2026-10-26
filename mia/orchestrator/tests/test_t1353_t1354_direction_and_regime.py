"""T-1353 (one direction arbiter per underlying) and T-1354 (the current intraday regime, with its age), from the live
engine review of 22 Oct 2026. Every idea, contract, regime and price here is SIMULATED; no Kite, no network, no orders.

T-1353: DRREDDY 1250 CE and 1220 PE (and INFY, LTM, MANKIND, COFORGE) were both live; the Desk only said "Conflict:
engines disagree". Now the idea store records the pair and both ideas carry a plain fact (always on); the rule itself
(withdraw the older pending side, or hold the newer one) is config ``direction_arbiter.rule``, default off.
T-1354: every gate verdict said RANGE|NORMAL_VOL as of the 21 Oct close while the live snapshot said BREAKDOWN_FORMING
(UNMAPPED). Now BREAKDOWN_FORMING maps to TREND_DOWN (qualifier FORMING); entry events and verdicts carry the current
regime with its age (stale -> the previous close, labelled); an idea AGAINST the current regime is labelled (always on)
and held as information only behind ``intraday_regime.hold_against`` (default off).
Each test fails on the code before the change."""
from __future__ import annotations

import json
import shutil
from datetime import timedelta
from pathlib import Path

import pytest
import yaml

from orchestrator import aiad_validation, regime_vocab
from orchestrator.ideas import backtest_gate, direction_arbiter, intraday_regime, params as ideas_params
from orchestrator.ideas.backtest_gate import Screen
from orchestrator.ideas.store import WITHDRAWN, IdeaStore
from orchestrator.tests.test_monitor_links import at, make_idea

STATUSES = ["PENDING_APPROVAL", "ALERT_ONLY", "HELD_BACKTEST", "LAPSED"]


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(aiad_validation, "submit_idea", lambda *a, **k: None)
    s = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    s.initialize()
    return s


def _config(monkeypatch, rule: str = "off", hold_against: bool = False, max_age: float = 15) -> None:
    real = ideas_params.load_params()
    monkeypatch.setattr(ideas_params, "load_params", lambda path=None: {
        **real, "direction_arbiter": {"rule": rule},
        "intraday_regime": {"max_age_minutes": max_age, "hold_against": hold_against}})


def _screen(*ideas, trend: str | None = None) -> Screen:
    verdict = {"verdict": "ELIGIBLE", "source": "SIMULATED_TEST_FIXTURE", "code": "SIMULATED_ELIGIBLE_INPUT"}
    if trend:
        verdict["regime"] = {"market_trend": trend, "as_of_previous_close": "2026-10-21"}
    return Screen(True, {e.event_id: dict(verdict) for i in ideas for e in i.events}, {}, set())


def _save(store, *ideas, when: str = "12:41", trend: str | None = None):
    return store.save_ideas(list(ideas), screen=_screen(*ideas, trend=trend), detected_at=at(when))


def _ce(idea_id="dr-ce", when="10:05", status="PENDING"):
    idea = make_idea(idea_id, "DRSIM26NOV1250CE", 9801, when, status=status)
    idea.contract = {**idea.contract, "label": "DRSIM 1250 CE"}
    return idea


def _pe(idea_id="dr-pe", when="12:40", status="PENDING"):
    idea = make_idea(idea_id, "DRSIM26NOV1220PE", 9802, when, status=status)
    idea.family = "STAGED_BREAKDOWN"
    idea.contract = {**idea.contract, "option_type": "PE", "label": "DRSIM 1220 PE"}
    return idea


def _inbox(store, idea_id: str) -> list[tuple[str, str, str]]:
    rows = store.inbox.select(statuses=STATUSES, limit=500)
    return sorted((r["payload"]["event_type"], r["status"], r["title"]) for r in rows
                  if r["payload"].get("idea_id") == idea_id)


def _evidence(store, idea_id: str, event_type: str = "IDEA") -> dict:
    with store.connect() as conn:
        row = conn.execute("SELECT detail_json, message FROM idea_events WHERE idea_id=? AND type=?",
                           (idea_id, event_type)).fetchone()
    detail = json.loads(row["detail_json"])
    return {**detail.get("evidence", {}), "_message": row["message"]}


def _status(store, idea_id: str) -> str | None:
    with store.connect() as conn:
        row = conn.execute("SELECT status FROM ideas WHERE idea_id=?", (idea_id,)).fetchone()
    return row["status"] if row else None


# ── T-1353: the direction arbiter ────────────────────────────────────────────────────────────────────────────────────

def test_direction_arbiter_direction_of_each_kind():
    assert direction_arbiter.direction("OPTION", "BUY", {"option_type": "CE"}) == 1
    assert direction_arbiter.direction("OPTION", "BUY", {"option_type": "PE"}) == -1
    assert direction_arbiter.direction("OPTION", "SELL", {"option_type": "PE"}) == 1
    assert direction_arbiter.direction("EQUITY", "SELL", None) == -1
    assert direction_arbiter.direction("OPTION", "BUY", {}) is None


def test_direction_arbiter_labels_both_sides_and_changes_nothing_by_default(store, monkeypatch):
    _config(monkeypatch)                                              # rule off (the shipped default)
    ce, pe = _ce(), _pe()
    _save(store, ce, when="10:06")
    _save(store, ce, pe, when="12:41")
    fact = _evidence(store, "dr-pe")[direction_arbiter.CONFLICT_KEY]   # old: no such key, nothing said
    assert fact["other_idea_id"] == "dr-ce" and fact["action"] == direction_arbiter.LABEL_ONLY
    assert fact["label"].startswith("CONFLICT: a CE idea (bullish) on the same stock (DRSIM 1250 CE) is live since 10:05")
    assert "PE idea (bearish) posted at 12:40" in fact["label"]
    assert _evidence(store, "dr-pe")["_message"].startswith("CONFLICT:")
    assert _inbox(store, "dr-pe")[0][1] == "PENDING_APPROVAL" and "CONFLICT with CE idea" in _inbox(store, "dr-pe")[0][2]
    assert _status(store, "dr-ce") == "PENDING" and _inbox(store, "dr-ce")[0][1] == "PENDING_APPROVAL"
    older = store.idea("dr-ce")["direction_conflicts"]
    assert older[0]["role"] == "OLDER" and older[0]["other_idea_id"] == "dr-pe"
    assert older[0]["note"].startswith("CONFLICT: a PE idea (bearish) on the same stock (DRSIM 1220 PE) posted at 12:40")
    assert store.idea("dr-pe")["direction_conflicts"][0]["role"] == "NEWER"
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM idea_direction_conflicts").fetchone()[0] == 1
    _save(store, ce, pe, when="12:46")                               # recorded once
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM idea_direction_conflicts").fetchone()[0] == 1


def test_direction_arbiter_an_approaching_older_side_counts_from_its_notice(store, monkeypatch):
    """Live 22 Oct DRREDDY: 1250 CE APPROACHING 11:25 (never an IDEA) when 1220 PE posted its IDEA at 12:53."""
    _config(monkeypatch, rule="withdraw_older")
    ce = _ce(when="11:25", status="APPROACHING")
    ce.events.clear()
    ce.emit("APPROACHING", at("11:25"), 1240.0, level=1245.0, spot=1240.0, distance_atr=0.2, volume_ratio=2.0)
    pe = _pe(when="12:53")
    _save(store, ce, when="11:26")
    _save(store, ce, pe, when="12:54")
    fact = _evidence(store, "dr-pe")[direction_arbiter.CONFLICT_KEY]
    assert "is live since 11:25" in fact["label"] and fact["other_status"] == WITHDRAWN
    assert _status(store, "dr-ce") == WITHDRAWN


def test_direction_arbiter_same_direction_is_no_conflict(store, monkeypatch):
    _config(monkeypatch)
    first, second = _ce(), _ce("dr-ce2", "12:40")
    second.contract = {**second.contract, "tradingsymbol": "DRSIM26NOV1260CE", "label": "DRSIM 1260 CE",
                       "instrument_token": 9803}
    _save(store, first, when="10:06")
    _save(store, first, second)
    assert _evidence(store, "dr-ce2")[direction_arbiter.CONFLICT_KEY] is None


def test_direction_arbiter_withdraw_older_rule_withdraws_the_pending_side_for_good(store, monkeypatch):
    _config(monkeypatch, rule="withdraw_older")
    ce, pe = _ce(), _pe()
    _save(store, ce, when="10:06")
    _save(store, ce, pe, when="12:41")
    assert _status(store, "dr-ce") == WITHDRAWN                       # old: both stayed live
    types = [t for t, _, _ in _inbox(store, "dr-ce")]
    assert "IDEA_WITHDRAWN" in types and ("IDEA", "LAPSED") in [(t, s) for t, s, _ in _inbox(store, "dr-ce")]
    assert _evidence(store, "dr-pe")[direction_arbiter.CONFLICT_KEY]["action"] == direction_arbiter.WITHDRAWN_OLDER
    assert "older idea was withdrawn" in _evidence(store, "dr-pe")[direction_arbiter.CONFLICT_KEY]["label"]
    _save(store, ce, pe, when="12:46")                               # the lane re-derives the CE idea: no successor
    with store.connect() as conn:
        ids = {r["idea_id"] for r in conn.execute("SELECT idea_id FROM ideas")}
    assert ids == {"dr-ce", "dr-pe"} and _status(store, "dr-ce") == WITHDRAWN


def test_direction_arbiter_withdraw_older_never_withdraws_an_active_side(store, monkeypatch):
    _config(monkeypatch, rule="withdraw_older")
    ce, pe = _ce(status="ACTIVE"), _pe()
    _save(store, ce, when="10:06")
    _save(store, ce, pe)
    assert _status(store, "dr-ce") == "ACTIVE"
    assert _evidence(store, "dr-pe")[direction_arbiter.CONFLICT_KEY]["action"] == direction_arbiter.LABEL_ONLY


def test_direction_arbiter_hold_newer_rule_shows_the_newer_side_as_information(store, monkeypatch):
    _config(monkeypatch, rule="hold_newer")
    ce, pe = _ce(), _pe()
    _save(store, ce, when="10:06")
    _save(store, ce, pe)
    assert _inbox(store, "dr-pe")[0][1] == "ALERT_ONLY"               # old: PENDING_APPROVAL
    assert _status(store, "dr-ce") == "PENDING"


def test_direction_arbiter_unknown_rule_reads_as_off():
    assert direction_arbiter.settings({"direction_arbiter": {"rule": False}}) == {"rule": "off"}   # bare YAML off
    assert direction_arbiter.settings({"direction_arbiter": {"rule": "withdraw_older"}}) == {"rule": "withdraw_older"}
    shipped = yaml.safe_load((Path(ideas_params.DEFAULT_PATH)).read_text(encoding="utf-8"))
    assert shipped["direction_arbiter"]["rule"] == "off"
    assert shipped["intraday_regime"]["hold_against"] is True   # T-2014: the direction filter ships on


# ── T-1354: the current intraday regime ─────────────────────────────────────────────────────────────────────────────

def _snapshot(regime="BREAKDOWN_FORMING", when="12:38"):
    return regime_vocab.evidence_regime({"regime": regime, "confidence": "MODERATE"}, at(when).isoformat())


def test_intraday_regime_breakdown_forming_maps_to_trend_down():
    block = regime_vocab.to_canonical("BREAKDOWN_FORMING")
    assert (block["canonical"], block["qualifier"]) == ("TREND_DOWN", "FORMING")      # old: UNMAPPED
    assert regime_vocab.to_canonical("BREAKOUT_FORMING")["canonical"] == "TREND_UP"
    assert regime_vocab.to_canonical("HIGH_VOLATILITY")["canonical"] == "UNMAPPED"
    assert "qualifier" not in regime_vocab.to_canonical("TRENDING_BEARISH")


def test_intraday_regime_entry_carries_the_current_regime_and_is_labelled_against(store, monkeypatch):
    _config(monkeypatch)
    store.regime_source = lambda: _snapshot()
    _save(store, _ce(when="12:40"), when="12:41", trend="RANGE")
    fact = _evidence(store, "dr-ce")[intraday_regime.INTRADAY_KEY]   # old: no key; only the daily RANGE verdict
    assert fact["regime"]["basis"] == intraday_regime.CURRENT and fact["regime"]["trend"] == "TREND_DOWN"
    assert fact["regime"]["age_minutes"] == 3.0 and fact["regime"]["stale"] is False
    assert fact["alignment"] == intraday_regime.AGAINST and fact["held"] is False
    assert fact["label"] == ("AGAINST the market now: NIFTY BREAKDOWN_FORMING (TREND_DOWN) at 12:38, 3 min old; "
                             "this idea is bullish.")
    (etype, status, title), = _inbox(store, "dr-ce")
    assert status == "PENDING_APPROVAL" and "AGAINST MARKET" in title   # flag off: routing unchanged


def test_intraday_regime_a_stale_snapshot_names_the_previous_close(store, monkeypatch):
    _config(monkeypatch, hold_against=True)
    store.regime_source = lambda: _snapshot(when="11:50")            # 51 min old
    _save(store, _ce(when="12:40"), when="12:41", trend="RANGE")
    fact = _evidence(store, "dr-ce")[intraday_regime.INTRADAY_KEY]
    assert fact["regime"]["stale"] is True and "51 min old" in fact["regime"]["stale_reason"]
    assert fact["alignment"] == intraday_regime.UNKNOWN and fact["held"] is False   # stale never holds
    assert fact["label"] == "Market regime now: unknown (live regime snapshot is 51 min old (limit 15))."
    # the previous close is named where the gate's daily regime lives (the verdict), kept out of the idea (T-225 parity)
    view = intraday_regime.current(_snapshot(when="11:50"), at("12:41"), intraday_regime.DEFAULTS,
                                   {"market_trend": "RANGE", "session": "2026-10-21"})
    assert view["basis"] == intraday_regime.PREVIOUS_CLOSE and view["previous_session"] == "2026-10-21"
    assert "previous close 2026-10-21 RANGE" in intraday_regime.label("OPTION", "BUY", {"option_type": "CE"}, view,
                                                                      intraday_regime.NEUTRAL)


def test_intraday_regime_hold_against_rule_shows_the_entry_as_information(store, monkeypatch):
    _config(monkeypatch, hold_against=True)
    store.regime_source = lambda: _snapshot()
    _save(store, _ce(when="12:40"), when="12:41")
    _save(store, _pe(when="12:40"), when="12:41")
    assert _inbox(store, "dr-ce")[0][1] == "ALERT_ONLY" and "(held)" in _inbox(store, "dr-ce")[0][2]
    assert _inbox(store, "dr-pe")[0][1] == "PENDING_APPROVAL"         # WITH the regime: unchanged


def test_intraday_regime_gate_verdict_names_basis_and_current_regime():
    verdict = {"regime": {"market_trend": "RANGE", "market_vol": "NORMAL_VOL", "as_of_previous_close": "2026-10-21"}}
    backtest_gate.label_intraday(verdict, (_snapshot(when="14:54"), dict(intraday_regime.DEFAULTS)), at("14:56"))
    regime = verdict["regime"]
    assert regime["basis"] == intraday_regime.PREVIOUS_CLOSE                 # old: no basis, no intraday view
    assert regime["intraday"]["native"] == "BREAKDOWN_FORMING" and regime["intraday"]["age_minutes"] == 2.0
    assert regime["intraday_disagrees"] is True
    stale = {"regime": {"market_trend": "RANGE", "as_of_previous_close": "2026-10-21"}}
    backtest_gate.label_intraday(stale, (None, dict(intraday_regime.DEFAULTS)), at("14:56"))
    assert stale["regime"]["intraday"]["stale_reason"] == "no live regime snapshot"
    assert stale["regime"]["intraday_disagrees"] is False


def test_intraday_regime_and_arbiter_blocks_leave_the_gate_cache_version(tmp_path):
    from replay_lab.backtest import gate_store
    folder = tmp_path / "config"
    shutil.copytree(Path(ideas_params.DEFAULT_PATH).parent, folder)
    before = gate_store.gate_config_version(folder)
    path = folder / "ideas.yaml"
    raw = path.read_bytes()
    path.write_bytes(raw.replace(b'rule: "off"', b'rule: "withdraw_older"').replace(b"hold_against: false",
                                                                                    b"hold_against: true"))
    assert path.read_bytes() != raw
    assert gate_store.gate_config_version(folder) == before                 # routing only: cache stays valid
    assert intraday_regime.current(None, at("10:00") + timedelta(0), intraday_regime.DEFAULTS)["basis"] == "NONE"
