"""T-2689 / T-2690 / T-2692 (owner 2 Nov 2026: "I take 'ready to take' cards and the stock moves the opposite way";
review local-data/reviews/2026-11-02-alerts-vs-trades.txt). The replayed 2 Nov cases, each failing on the old code:

* T-2689: from 12:31 NIFTY broke its 5-minute swing low (23,329.30, the 12:20 bar) and fell to 23,212 by 13:35, yet every
  bullish card read "with the trend" because the check compared NIFTY with its open (+0.4%). A bullish activation then is
  now "Against the market now": stored as information only and Watch only in Ideas, with the reason.
* T-2690: KEI 3900 CE (ACTIVATED for the 14:46 bar, levels from 12:24) was re-offered as decidable at 15:00, 15 min
  before the 15:15 plan exit; now it is not, and a card whose premium ran +6% is greyed "Premium already ran".
* T-2692: CGPOWER's entry reached the inbox 34 min after its bar through a history-conflict successor, which the late
  labelling never saw; now every live-pass entry is aged when saved and a 34-min-late one is "Missed - arrived 34 min late".

NIFTY bars: the recorded 2 Nov NIFTY 50 1-minute bars (fixtures/nifty50_1m_2026-11-02.json, Kite history via the live
chart read). Cards, ideas and quotes are SIMULATED on those times (fixed clock); no Kite, no network, no orders."""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pytest

from ideas.ideas import card_readiness, desk_action, market_now, risk_gate
from shared.contracts import risk_rules
from ideas.ideas.entries import label_late_entries, max_entry_age_s
from ideas.ideas.messages import MISSED_DETAIL_KEY
from shared.contracts.ideas_params import load_params
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.tests.test_t2014_side_cap_and_direction import _config, _inbox, _option, _save, store  # noqa: F401
from ideas.tests.test_t2111_desk_action import take_card

DAY = date(2026, 11, 2)
FIXTURE = Path(__file__).parent / "fixtures" / "nifty50_1m_2026-11-02.json"


def at2(hm: str) -> datetime:
    return datetime.combine(DAY, time.fromisoformat(hm), IST)


@pytest.fixture(scope="module")
def nifty() -> list[Bar]:
    rows = json.loads(FIXTURE.read_text())["bars"]
    return [Bar(at2(r[0]), r[1], r[2], r[3], r[4], 0.0) for r in rows]


def since_open(bars: list[Bar], at: datetime) -> float | None:
    """The old rule's reading: NIFTY's move from the session's first open to the last 1-minute bar closed by ``at``."""
    closed = [b for b in bars if b.session == at.date() and b.ts + timedelta(minutes=1) <= at]
    return closed[-1].close / closed[0].open - 1 if closed and closed[0].open > 0 else None


@pytest.fixture(scope="module")
def cfg() -> dict:
    out = market_now.settings(load_params())
    assert out is not None, "config/ideas.yaml market_now must be enabled"
    return out


# ── T-2689 ────────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("hhmm", ["12:31", "12:35", "12:40"])
def test_the_1231_1240_nifty_fall_labels_bullish_activations_against_the_market_now(nifty, cfg, hhmm):
    # old rule: NIFTY since the open still "agrees with a bullish trade" (the card said "with the trend, up")
    moved = since_open(nifty, at2(hhmm))
    assert moved is not None and moved > 0
    verdict = market_now.judge(market_now.snapshot(nifty, at2(hhmm), cfg), 1)
    assert verdict["alignment"] == market_now.AGAINST and verdict["held"] is True
    assert verdict["label"].startswith("Against the market now: NIFTY broke its 5-min swing low 23,329.30 at 12:31")
    assert verdict["label"].endswith("this card is bullish.")
    # T-4185: the index price in the line is the one it was read at, with its time: never "(now <price>)" for a stamped fact
    snap = market_now.snapshot(nifty, at2(hhmm), cfg)
    assert f"(NIFTY {snap['last']:,.2f} at {hhmm}" in verdict["label"] and "(now " not in verdict["label"]
    if hhmm == "12:40":   # by 12:40 the slope and the side of the average turned too: a bearish card is WITH it
        assert market_now.judge(market_now.snapshot(nifty, at2(hhmm), cfg), -1)["alignment"] == market_now.WITH


def test_at_the_1220_high_a_bullish_card_is_with_the_market(nifty, cfg):
    verdict = market_now.judge(market_now.snapshot(nifty, at2("12:20"), cfg), 1)
    assert verdict["alignment"] == market_now.WITH and verdict["held"] is False
    assert "over the last 45 min" in verdict["label"] and "session average" in verdict["label"]


def test_no_recent_nifty_bar_is_unknown_and_held(nifty, cfg):
    early = [b for b in nifty if b.ts < at2("12:00")]
    verdict = market_now.judge(market_now.snapshot(early, at2("12:31"), cfg), 1)
    assert verdict["alignment"] == market_now.UNKNOWN and verdict["held"] is True   # fails closed
    assert market_now.judge(market_now.snapshot([], at2("12:31"), cfg), 1)["held"] is True


def test_the_pass_stamps_new_entries_only(nifty, cfg):
    idea = _option(1, side="CE", status="ACTIVE", when="10:05")
    idea.emit("ACTIVATED", at2("12:33"), 10.0, stop=8.0, targets=[11.0])
    stored = idea.events[0].event_id   # the IDEA card already saved
    assert market_now.stamp([idea], {stored}, nifty, cfg) == 1
    assert market_now.KEY not in idea.events[0].detail
    assert idea.events[1].detail[market_now.KEY]["alignment"] == market_now.AGAINST
    off = _option(2, side="CE")
    assert market_now.stamp([off], set(), nifty, None) == 0 and market_now.KEY not in off.events[0].detail
    market_now.stamp([off], set(), nifty, None, unreadable="config unreadable")
    assert off.events[0].detail[market_now.KEY]["held"] is True   # unreadable rule: fails closed


def test_an_against_the_market_activation_is_a_normal_card_and_watch_only(store, monkeypatch, nifty, cfg):  # noqa: F811
    _config(monkeypatch)
    idea = _option(1, side="CE", status="ACTIVE", when="12:30")
    idea.emit("ACTIVATED", at2("12:33"), 10.0, stop=8.0, targets=[11.0, 12.0, 13.0])
    market_now.stamp([idea], set(), nifty, cfg)
    _save(store, idea, when="12:33")
    rows = {etype: (status, title) for etype, status, title, _ in _inbox(store, idea.idea_id)}
    status, title = rows["ACTIVATED"]
    assert status == "PENDING_APPROVAL" and "AGAINST MARKET NOW" in title   # T-3110: the line, not a hold
    card = next(r for r in store.inbox.select(statuses=["PENDING_APPROVAL"], limit=50)
                if r["payload"]["event_type"] == "ACTIVATED")
    out = desk_action.verdict({**take_card(), "payload": {**take_card()["payload"], **{
        "detail": {**take_card()["payload"]["detail"], **card["payload"]["detail"]}}}}, "items")
    assert out["desk_action"] == desk_action.WATCH
    assert out["watch_reason"].startswith("Against the market now: NIFTY broke its 5-min swing low")
    assert out["not_actionable"] == "Against the market now"


def test_book_direction_count():
    rows = [("OPTION", "BUY", {"option_type": "CE"})] * 99 + [("OPTION", "BUY", {"option_type": "PE"})] * 5
    assert market_now.book_count(rows)["text"] == ("today: 99 bullish / 5 bearish · options with the NIFTY day: 0 of "
                                                   "104")   # T-2952: none of these rows was checked with the day


def test_the_store_counts_todays_triggered_ideas(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    ce = _option(1, side="CE", status="ACTIVE")
    ce.emit("ACTIVATED", ce.events[0].at, 10.0, stop=8.0, targets=[11.0])
    pe = _option(2, side="PE", status="ACTIVE")
    pe.emit("ACTIVATED", pe.events[0].at, 10.0, stop=8.0, targets=[11.0])
    waiting = _option(3, side="CE")   # posted, never triggered: not in the book
    _save(store, ce, pe, waiting)
    book = market_now.book_count(store.triggered_today(ce.opened_session))
    assert book["bullish"] == 1 and book["bearish"] == 1 and book["options"] == 2
    assert book["text"] == f"today: 1 bullish / 1 bearish · options with the NIFTY day: {book['options_with_day']} of 2"


# ── T-2690 ────────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.fixture(scope="module")
def ready() -> dict:
    return card_readiness.settings(load_params())


def _kei(**over) -> dict:
    """KEI 3900 CE as shown at 15:00 on 2 Nov: ACTIVATED for the 14:46 bar, levels computed 12:24. SIMULATED card on the
    recorded times."""
    card = take_card(event_at=at2("14:46").isoformat(), received_at="2026-11-02T09:16:06+00:00")
    card["payload"].update(price=110.55, symbol="KEI")
    card["payload"]["detail"] = {"stop": 81.1, "targets": [132.35, 152.95], "level_inputs": {"at": at2("12:24").isoformat()}}
    card["liquidity"].update(bid=110.6, ask=110.8, ltp=110.7)
    card.update(over)
    return card


def test_kei_at_1500_states_the_minutes_left_and_its_old_levels(ready):
    card = _kei()
    assert desk_action.verdict(card, "items")["desk_action"] == desk_action.TAKE   # old: Ready to take
    fact = card_readiness.annotate(card, {"events": []}, at2("15:00"), ready)
    assert fact["near_plan_exit"] == "15 min left before the 15:15 plan exit"   # T-3110: a line, no longer a step of the rule
    assert fact["levels"] == {"minutes": 142, "stale": True,
                              "text": "Levels are 142 min old (computed 12:24, limit 30 min)"}
    out = desk_action.verdict({**card, card_readiness.NOW_KEY: fact}, "items")
    assert out["idea_lines"] == ["15 min left before the 15:15 plan exit"]
    assert out["levels_age"] == "Levels are 142 min old (computed 12:24, limit 30 min)"
    # T-3110 (a59c96507, owner 6 Nov 2026): this close to the plan exit never reads Ready; the alert still rings with the minutes
    assert out["desk_action"] != desk_action.TAKE and out["not_actionable"] == "Close to the plan exit"


def test_a_six_percent_premium_run_greys_the_card():
    cfg, _ = risk_rules.load_config()
    subject = {"event_type": "ACTIVATED", "entry": 110.55}
    now = at2("13:00")
    context = {"quote_required": True, "now": now, "approval_quote": {"max_quote_age_seconds": 60},
               "quote": {"ask": 117.2, "bid": 116.9, "ltp": 117.0, "as_of": now.isoformat()}}
    check = risk_gate._premium_chase(subject, context, cfg, {})
    assert check["status"] == "FAIL" and check["limit"] == 5.0   # old limit 10 %: PASS, nothing warned
    card = take_card()
    card["payload"]["price"] = 110.55
    card["liquidity"].update(bid=116.9, ask=117.2, ltp=117.0)
    card["risk_gate"] = {"verdict": "BLOCK", "reasons": [check["reason"]], "checks": [*card["risk_gate"]["checks"], check]}
    out = desk_action.verdict(card, "items")
    assert out["desk_action"] == desk_action.WATCH
    assert out["watch_reason"] == "Premium already ran: alert price 110.55, now 117.20 (+6.0%); chase limit 5%"
    assert out["not_actionable"] == "Premium already ran"


def test_target_hit_and_watch_cards_are_marked_non_actionable(ready):
    card = take_card()
    card["event_at"] = at2("12:02").isoformat()
    idea = {"events": [{"type": "ACTIVATED", "at": at2("12:02").isoformat()},
                       {"type": "TARGET_1_HIT", "at": at2("13:45").isoformat()}]}
    fact = card_readiness.annotate(card, idea, at2("13:52"), ready)
    out = desk_action.verdict({**card, card_readiness.NOW_KEY: fact}, "items")
    assert out["desk_action"] == desk_action.WATCH                         # old: TAKE (price still above the entry)
    assert out["watch_reason"].startswith("Target 1 already hit at 13:45") and out["not_actionable"] == "Target already hit"
    watch = desk_action.verdict(take_card(payload={**take_card()["payload"], "event_type": "WATCHLIST"}), "watch")
    assert watch["not_actionable"] == "Watch card - no entry yet"


def test_unreadable_readiness_rules_hold_every_entry_card():
    fact = card_readiness.annotate(take_card(), None, at2("10:00"), None)
    out = desk_action.verdict({**take_card(), card_readiness.NOW_KEY: fact}, "items")
    assert out["desk_action"] == desk_action.WATCH and out["not_actionable"] == "Not takeable"


# ── T-2692 ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_34_min_late_successor_activation_is_missed(store, monkeypatch):  # noqa: F811
    """CGPOWER 2 Nov: the 830 CE successor's entry for the 12:20 bar was saved at 12:54 without the missed label (the
    pass labels only events it has not stored; a history conflict re-keys them). The live pass now ages it on save."""
    _config(monkeypatch)
    idea = _option(1, side="CE", status="ACTIVE", when="12:20")
    idea.emit("ACTIVATED", idea.events[0].at, 10.0, stop=8.0, targets=[11.0, 12.0, 13.0])
    assert all(MISSED_DETAIL_KEY not in e.detail for e in idea.events)    # as the successor path saved it
    day = idea.opened_session
    store.save_ideas([idea], verdicts=None, detected_at=datetime.combine(day, time(12, 54), IST), live_session=day)
    rows = _inbox(store, idea.idea_id)
    assert [s for _, s, _, _ in rows] == ["ALERT_ONLY"]                   # old: PENDING_APPROVAL entry cards
    etype, _, title, payload = rows[0]
    assert title.startswith(etype.replace("_", " ")) and "LATE" in title   # T-3110: rings as its entry, says how late
    assert payload["detail"][MISSED_DETAIL_KEY]["message"].startswith("Late by 34 min.")


def test_a_14_min_late_entry_is_missed_not_just_late():
    """UPL 2 Nov: 14 min after its bar was only LATE under the 15-min limit; the limit is now 5 min."""
    params = load_params()
    assert max_entry_age_s(params) == 300
    idea = _option(1, side="PE", when="13:35")
    rows = label_late_entries([idea], set(), idea.events[0].at.replace(minute=49), 90, max_entry_age_s(params))
    assert rows and rows[0]["missed"] is True
    assert idea.events[0].detail[MISSED_DETAIL_KEY]["message"].startswith("Late by 14 min.")
