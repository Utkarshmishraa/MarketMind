"""T-2952 / T-2953 (owner decisions 5 Nov 2026 16:10, multiple choice: "Live verification check", "Verified only alert").

* T-2952 (no shadow mode): "With the NIFTY day: yes / no" is a live verification check on every option card, defined
  exactly as the T-2737 study's H4 filter (backtest/studies/t2737_owner_pattern_preregistration.json) through ONE
  function, market_now.with_day, from NIFTY bars closed by the card's bar only. An option idea against the day is never
  Ready - verified, even when its type is proven; it stays Being tested on paper with the reason in plain words. Old
  code: no such check (a proven type with every other check passing was TAKE whatever NIFTY did).
* T-2953: only a Ready - verified idea raises an alert (READY_TO_TAKE: sound + action tier, unchanged). A new idea's
  entry row is an information-only record (old code: an ACTION alert for every PENDING_APPROVAL entry). The owner's
  own trade alerts (stop, target, exit on a held position) still alert.

NIFTY bars: the recorded 2 Nov NIFTY 50 1-minute bars (fixtures/nifty50_1m_2026-11-02.json). Cards and records are
SIMULATED on those times (fixed clock); no Kite, no network, no orders."""
from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest

from ideas.alerts import facts
from ideas.ideas import card_readiness, desk_action, market_now
from ideas.ideas.params import load_params
from ideas.tests.test_t2014_side_cap_and_direction import _config, _option, _save, store  # noqa: F401
from ideas.tests.proof_fixtures import with_days
from ideas.tests.test_t2111_desk_action import take_card
from ideas.tests.test_t2689_card_readiness import at2, cfg, nifty  # noqa: F401  (fixtures)

PREREG = Path(__file__).resolve().parents[2] / "backtest" / "studies" / "t2737_owner_pattern_preregistration.json"
STAGED = ("STAGED_BREAKOUT", "BUY", "OPTION")
PROVEN = {STAGED: with_days({"n": 40, "mean_net_rupees": 120.0, "mean_net_r": 0.15})}
SUPPORTED = [{"family": "STAGED_BREAKOUT", "side": "CE", "trades": 900, "expectancy_rs": 60.0}]
IDEA = {"family": "STAGED_BREAKOUT", "side": "BUY", "kind": "OPTION", "events": []}


@pytest.fixture(scope="module")
def rcfg() -> dict:
    return card_readiness.settings(load_params())


def _card(day: dict | None) -> dict:
    card = take_card()
    detail = card["payload"]["detail"]
    detail.pop(market_now.KEY, None)
    if day is not None:
        detail[market_now.KEY] = {"alignment": market_now.WITH, "held": False, market_now.WITH_DAY_KEY: day}
    return card


def _desk(card: dict, rcfg: dict) -> tuple[dict, dict]:
    fact = card_readiness.annotate(card, IDEA, at2("12:00"), rcfg, None, PROVEN, SUPPORTED)
    return fact, desk_action.verdict({**card, card_readiness.NOW_KEY: fact}, "items", advisory=True)


def _close(bars, hhmm: str) -> float:
    """The close of the 1-minute bar that closed at ``hhmm`` (its open is one minute earlier)."""
    end = at2(hhmm)
    return next(b.close for b in bars if b.ts + timedelta(minutes=1) == end)


# ── the one definition ────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_live_thresholds_are_the_pre_registered_h4_values(cfg):  # noqa: F811
    params = json.loads(PREREG.read_text(encoding="utf-8"))["params"]
    assert cfg["with_day_since_open_pct"] == params["with_day_since_open_pct"] == 0.2
    assert cfg["with_day_m60_against_max_pct"] == params["with_day_m60_against_max_pct"] == 0.1
    assert market_now.WITH_DAY_LOOKBACK_MINUTES == 60


def test_the_study_filter_is_the_live_function():
    from backtest.tools import owner_pattern_study as op
    assert op.LOOKBACK_BARS == 12 and op.nifty_day.with_day is market_now.with_day


@pytest.mark.parametrize("direction, since_open, m60, ok", [
    (1, 0.25, 0.0, True), (1, 0.19, 0.5, False), (1, 0.3, -0.11, False), (1, 0.3, -0.09, True),
    (-1, -0.3, 0.05, True), (-1, 0.3, 0.0, False)])
def test_with_day_is_the_h4_rule(direction, since_open, m60, ok):
    open_ = 100.0
    last = open_ * (1 + since_open / 100)
    back = last / (1 + m60 / 100)                      # the close 60 min before, so the 60-min move is m60 %
    assert market_now.with_day(direction, open_, last, back, 0.2, 0.1)["ok"] is ok


def test_a_session_under_an_hour_old_measures_from_the_open():
    v = market_now.with_day(1, 100.0, 100.3, None, 0.2, 0.1)
    assert v == {"ok": True, "since_open_pct": 0.3, "m60_pct": 0.3}


def test_the_card_check_reads_only_bars_closed_by_its_bar(nifty, cfg):  # noqa: F811
    at = at2("12:40")
    snap = market_now.snapshot(nifty, at, cfg)
    so_far = market_now.snapshot([b for b in nifty if b.ts + timedelta(minutes=1) <= at], at, cfg)
    assert snap == so_far                               # the bars after 12:40 change nothing: no look-ahead
    open_, last, back = nifty[0].open, _close(nifty, "12:40"), _close(nifty, "11:40")
    assert snap["session_open"] == round(open_, 2) and snap["lookback_close"] == round(back, 2)
    expect = market_now.with_day(1, open_, last, back, 0.2, 0.1)
    day = market_now.judge(snap, 1, cfg)[market_now.WITH_DAY_KEY]
    assert day["ok"] is expect["ok"]
    assert day["text"].startswith(f"With the NIFTY day: {'yes' if expect['ok'] else 'no'} (NIFTY ")
    bear = market_now.judge(snap, -1, cfg)[market_now.WITH_DAY_KEY]
    assert not (bear["ok"] and day["ok"])             # never with the day both ways


def test_no_settings_or_no_bar_is_unknown():
    assert market_now.judge({"known": False, "why": "no bar"}, 1, None)[market_now.WITH_DAY_KEY]["ok"] is None
    snap = {"known": False, "index": "NIFTY 50", "why": "no closed NIFTY 50 bar of today by 09:15"}
    day = market_now.day_verdict(snap, 1, {"with_day_since_open_pct": 0.2, "with_day_m60_against_max_pct": 0.1})
    assert day["ok"] is None and day["text"] == ("With the NIFTY day: unknown (no closed NIFTY 50 bar of today by "
                                                 "09:15)")


# ── T-2952: the readiness owner ───────────────────────────────────────────────────────────────────────────────────────
AGAINST = market_now.day_fact(False, "NIFTY -0.35% since the open, -0.20% over the last 60 min; a bullish card needs "
                                     "it up at least 0.2% since the open and not down more than 0.1% over the last "
                                     "60 min")
WITH = market_now.day_fact(True, "NIFTY +0.42% since the open, +0.05% over the last 60 min")


def test_an_against_the_day_option_idea_is_not_ready_even_when_its_type_is_proven(rcfg):
    fact, out = _desk(_card(AGAINST), rcfg)
    assert "proven" in fact and "unproven" not in fact            # the type IS proven
    assert out["desk_action"] == desk_action.WATCH                 # old code: TAKE
    assert out["watch_reason"] == AGAINST["text"]
    assert out["watch_reason"].startswith("With the NIFTY day: no (NIFTY -0.35% since the open")
    assert out["not_actionable"] == "Not with the NIFTY day"
    assert out["nifty_day"] == {"ok": False, "detail": AGAINST["detail"]}   # the Desk words "no" from ok


def test_a_with_the_day_option_idea_can_be_ready_and_says_so(rcfg):
    fact, out = _desk(_card(WITH), rcfg)
    assert out["desk_action"] == desk_action.TAKE, out
    assert "With the NIFTY day: yes (NIFTY +0.42% since the open, +0.05% over the last 60 min)" in out["why_take"]
    assert out["nifty_day"] == {"ok": True, "detail": WITH["detail"]}


def test_an_unchecked_option_card_is_never_verified(rcfg):
    _, out = _desk(_card(None), rcfg)
    assert out["desk_action"] == desk_action.WATCH
    assert out["watch_reason"] == "With the NIFTY day: unknown (this card was not checked against the NIFTY day)"


def test_the_book_line_counts_the_same_fact():
    rows = [("OPTION", "BUY", {"option_type": "CE"}, True), ("OPTION", "BUY", {"option_type": "PE"}, False),
            ("OPTION", "BUY", {"option_type": "CE"}, None), ("EQUITY", "BUY", {})]
    assert market_now.book_count(rows)["text"] == "today: 3 bullish / 1 bearish · options with the NIFTY day: 1 of 3"


def test_the_store_reads_each_triggered_ideas_stamped_check(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    ce = _option(1, side="CE", status="ACTIVE")
    ce.emit("ACTIVATED", ce.events[0].at, 10.0, stop=8.0, targets=[11.0], market_now={"with_day": WITH})
    pe = _option(2, side="PE", status="ACTIVE")
    pe.emit("ACTIVATED", pe.events[0].at, 10.0, stop=8.0, targets=[11.0], market_now={"with_day": AGAINST})
    _save(store, ce, pe)
    rows = store.triggered_today(ce.opened_session)
    assert sorted(r[3] for r in rows) == [False, True]
    assert market_now.book_count(rows)["text"] == "today: 1 bullish / 1 bearish · options with the NIFTY day: 1 of 2"


def test_why_none_names_the_day(rcfg):
    card = _card(AGAINST)
    card["event_at"] = at2("12:00").isoformat()
    fact, _ = _desk(card, rcfg)
    seen = []
    desk_action.stamp({"items": [{**card, card_readiness.NOW_KEY: fact}]}, advisory=True, seen=seen)
    assert [g for _, g in seen] == ["against_day"]
    assert "not with the NIFTY day" in desk_action.why_none(seen, at2("12:05"))["text"]


# ── T-2953: verified only alert ───────────────────────────────────────────────────────────────────────────────────────
@pytest.fixture(scope="module")
def acfg():
    from ideas import alert_budget
    out = alert_budget.load_config()
    assert out is not None
    return out


def _row(event_type: str, status: str = "PENDING_APPROVAL", **pay) -> dict:
    return {"event_id": f"ev-{event_type}", "status": status, "category": "OPTION_IDEA", "source": "IDEAS",
            "event_at": at2("12:00").isoformat(), "symbol": "SIMCO", "title": "SIMCO 500 CE",
            "payload": {"idea_id": "I-1", "event_type": event_type, "kind": "OPTION", "side": "BUY", **pay}}


@pytest.mark.parametrize("event_type", ["IDEA", "NEW_IDEA", "ACTIVATED"])
def test_an_unverified_new_idea_is_an_information_only_record(acfg, event_type):
    fact = facts.from_inbox(_row(event_type), acfg, at2("12:00"))
    assert fact is not None and fact.entry is True                # listed: kept in the alert history
    assert fact.severity == "info"                                # old code: "action" (an alert)


def test_a_verified_idea_still_raises_its_ready_alert():
    card = {**take_card(), "desk_action": desk_action.TAKE, "why_take": "every check passes"}
    fact = desk_action.fact_of(card, at2("12:00"))
    assert fact.kind == desk_action.READY_KIND and fact.severity == "action"


def test_the_owners_position_stop_still_alerts(acfg):
    row = {"event_id": "t-1", "status": "ALERT_ONLY", "category": "PERSONAL_TRADE", "source": "TRACKER",
           "event_at": at2("12:00").isoformat(), "payload": {"event_type": "STOP_HIT", "position_id": "P-1"}}
    fact = facts.from_inbox(row, acfg, at2("12:00"))
    assert fact is not None and fact.severity == "critical" and fact.subject == "pos:P-1"
