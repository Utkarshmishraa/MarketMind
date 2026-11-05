"""T-2689 / T-2690 / T-2692 (owner 2 Nov 2026: "I take 'ready to take' cards and the stock moves the opposite way";
review local-data/reviews/2026-11-02-alerts-vs-trades.txt). The replayed 2 Nov cases, each failing on the old code:

* T-2689: from 12:31 NIFTY broke its 5-minute swing low (23,329.30, the 12:20 bar) and fell to 23,212 by 13:35, yet every
  bullish card read "with the trend" because the check compared NIFTY with its open (+0.4%). A bullish activation then is
  now "Against the market now": stored as information only and Watch only on the Desk, with the reason.
* T-2690: KEI 3900 CE (ACTIVATED for the 14:46 bar, levels from 12:24) was re-offered as decidable at 15:00, 15 min
  before the 15:15 plan exit; now it is not, and a card whose premium ran +6% is greyed "Premium already ran".
* T-2692: CGPOWER's entry reached the inbox 34 min after its bar through a history-conflict successor, which the late
  labelling never saw; now every live-pass entry is aged when saved and a 34-min-late one is "Missed - arrived 34 min late".

NIFTY bars: the recorded 2 Nov NIFTY 50 1-minute bars (fixtures/nifty50_1m_2026-11-02.json, Kite history via the live
chart read). Cards, ideas and quotes are SIMULATED on those times (fixed clock); no Kite, no network, no orders."""
from __future__ import annotations

import json
from datetime import date, datetime, time
from pathlib import Path

import pytest

from ideas.ideas import card_readiness, desk_action, loss_filters, market_now, risk_gate
from ideas.ideas.entries import label_late_entries, max_entry_age_s
from ideas.ideas.messages import MISSED_DETAIL_KEY
from ideas.ideas.params import load_params
from ideas.ideas.series import IST, Bar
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


@pytest.fixture(scope="module")
def cfg() -> dict:
    out = market_now.settings(load_params())
    assert out is not None, "config/ideas.yaml market_now must be enabled"
    return out


# ── T-2689 ────────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("hhmm", ["12:31", "12:35", "12:40"])
def test_the_1231_1240_nifty_fall_labels_bullish_activations_against_the_market_now(nifty, cfg, hhmm):
    # old rule: NIFTY since the open still "agrees with a bullish trade" (the card said "with the trend, up")
    since_open = loss_filters.market_return(nifty, at2(hhmm), 5)
    assert since_open is not None and since_open > 0
    verdict = market_now.judge(market_now.snapshot(nifty, at2(hhmm), cfg), 1)
    assert verdict["alignment"] == market_now.AGAINST and verdict["held"] is True
    assert verdict["label"].startswith("Against the market now: NIFTY broke its 5-min swing low 23,329.30 at 12:31")
    assert verdict["label"].endswith("this card is bullish.")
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


def test_an_against_the_market_activation_is_stored_as_information_and_is_watch_only(store, monkeypatch, nifty, cfg):  # noqa: F811
    _config(monkeypatch)
    idea = _option(1, side="CE", status="ACTIVE", when="12:30")
    idea.emit("ACTIVATED", at2("12:33"), 10.0, stop=8.0, targets=[11.0, 12.0, 13.0])
    market_now.stamp([idea], set(), nifty, cfg)
    _save(store, idea, when="12:33")
    rows = {etype: (status, title) for etype, status, title, _ in _inbox(store, idea.idea_id)}
    status, title = rows["ACTIVATED"]
    assert status == "ALERT_ONLY" and "AGAINST MARKET NOW" in title        # old: PENDING_APPROVAL ("with the trend")
    card = next(r for r in store.inbox.select(statuses=["ALERT_ONLY"], limit=50)
                if r["payload"]["event_type"] == "ACTIVATED")
    out = desk_action.verdict({**take_card(), "payload": {**take_card()["payload"], **{
        "detail": {**take_card()["payload"]["detail"], **card["payload"]["detail"]}}}}, "items", advisory=True)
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
    """KEI 3900 CE as shown at 15:00 on 2 Nov: ACTIVATED for the 14:46 bar, levels computed 12:24, re-offered by the
    side cap at 15:00 (09:30 UTC). SIMULATED card on the recorded times."""
    card = take_card(event_at=at2("14:46").isoformat(), received_at="2026-11-02T09:16:06+00:00")
    card["payload"].update(price=110.55, symbol="KEI", side_cap={"capped": False, "reopened_at": "2026-11-02T09:30:06+00:00"})
    card["payload"]["detail"] = {"stop": 81.1, "targets": [132.35, 152.95], "level_inputs": {"at": at2("12:24").isoformat()}}
    card["liquidity"].update(bid=110.6, ask=110.8, ltp=110.7)
    card.update(over)
    return card


def test_kei_at_1500_is_not_decidable(ready):
    card = _kei()
    assert desk_action.verdict(card, "items", advisory=True)["desk_action"] == desk_action.TAKE   # old: Ready to take
    fact = card_readiness.annotate(card, {"events": []}, at2("15:00"), ready)
    assert fact["missed"].startswith("Missed - arrived 14 min late (signal bar 14:46, shown 15:00")
    assert fact["near_plan_exit"].startswith("Too close to the plan exit: 15 min left before the 15:15 plan exit")
    assert fact["levels"] == {"minutes": 142, "stale": True,
                              "text": "Levels are 142 min old (computed 12:24, limit 30 min)"}
    out = desk_action.verdict({**card, card_readiness.NOW_KEY: fact}, "items", advisory=True)
    assert out["desk_action"] == desk_action.WATCH and out["watch_reason"].startswith("Missed - arrived 14 min late")
    assert out["not_actionable"] == "Missed"
    assert out["levels_age"] == "Levels are 142 min old (computed 12:24, limit 30 min)"
    # the same card shown on time is still held by the plan-exit buffer
    on_time = card_readiness.annotate(_kei(payload={**card["payload"], "side_cap": {}}), None, at2("15:00"), ready)
    assert "missed" not in on_time
    out = desk_action.verdict({**card, card_readiness.NOW_KEY: on_time}, "items", advisory=True)
    assert out["watch_reason"].startswith("Too close to the plan exit") and out["not_actionable"] == "Too close to the plan exit"


def test_a_side_capped_card_is_not_reopened_late(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    ces = [_option(n, side="CE") for n in range(1, 5)]   # IDEA cards for the 10:05 bar; the fourth is capped
    _save(store, *ces)
    store.inbox.lapse(next(r for r in store.inbox.select(statuses=["PENDING_APPROVAL"], limit=50)
                           if r["payload"]["idea_id"] == ces[0].idea_id)["event_id"], "simulated lapse")
    _save(store, when="10:20")   # a slot frees 15 min after the bar: old code re-offered it (PENDING_APPROVAL)
    assert {s for e, s, _, _ in _inbox(store, ces[3].idea_id)} == {"ALERT_ONLY"}
    assert not store.last_save.get("side_cap_reopened")


def test_a_six_percent_premium_run_greys_the_card():
    cfg, _ = risk_gate.load_config()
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
    out = desk_action.verdict(card, "items", advisory=True)
    assert out["desk_action"] == desk_action.WATCH
    assert out["watch_reason"] == "Premium already ran: alert price 110.55, now 117.20 (+6.0%); chase limit 5%"
    assert out["not_actionable"] == "Premium already ran"


def test_target_hit_and_watch_cards_are_marked_non_actionable(ready):
    card = take_card()
    card["event_at"] = at2("12:02").isoformat()
    idea = {"events": [{"type": "ACTIVATED", "at": at2("12:02").isoformat()},
                       {"type": "TARGET_1_HIT", "at": at2("13:45").isoformat()}]}
    fact = card_readiness.annotate(card, idea, at2("13:52"), ready)
    out = desk_action.verdict({**card, card_readiness.NOW_KEY: fact}, "items", advisory=True)
    assert out["desk_action"] == desk_action.WATCH                         # old: TAKE (price still above the entry)
    assert out["watch_reason"].startswith("Target 1 already hit at 13:45") and out["not_actionable"] == "Target already hit"
    watch = desk_action.verdict(take_card(payload={**take_card()["payload"], "event_type": "WATCHLIST"}), "watch")
    assert watch["not_actionable"] == "Watch card - no entry yet"


def test_unreadable_readiness_rules_hold_every_entry_card():
    fact = card_readiness.annotate(take_card(), None, at2("10:00"), None)
    out = desk_action.verdict({**take_card(), card_readiness.NOW_KEY: fact}, "items", advisory=True)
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
    store.save_ideas([idea], screen=None, detected_at=datetime.combine(day, time(12, 54), IST), live_session=day)
    rows = _inbox(store, idea.idea_id)
    assert [s for _, s, _, _ in rows] == ["ALERT_ONLY"]                   # old: PENDING_APPROVAL entry cards
    etype, _, title, payload = rows[0]
    assert title.startswith("MISSED") and payload["detail"]["missed"]["message"].startswith("Missed - arrived 34 min late")


def test_a_14_min_late_entry_is_missed_not_just_late():
    """UPL 2 Nov: 14 min after its bar was only LATE under the 15-min limit; the limit is now 5 min."""
    params = load_params()
    assert max_entry_age_s(params) == 300
    idea = _option(1, side="PE", when="13:35")
    rows = label_late_entries([idea], set(), idea.events[0].at.replace(minute=49), 90, max_entry_age_s(params))
    assert rows and rows[0]["missed"] is True
    assert idea.events[0].detail[MISSED_DETAIL_KEY]["message"].startswith("Missed - arrived 14 min late")
