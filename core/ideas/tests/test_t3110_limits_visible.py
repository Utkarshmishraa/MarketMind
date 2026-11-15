"""T-3110 (owner 6 Nov 2026 evening: "check what all can be removed which is user request or hardcoded"; nothing is blocked by
count; verification informs, it does not silence). Each limit below used to keep an idea from the owner; now the idea reaches
him with its reason as a plain line, and only a verified idea reads Ready. Every idea, contract and price is SIMULATED; a fixed
clock; no Kite, no network, no orders. Each test fails on the code before T-3110."""
from __future__ import annotations

from datetime import datetime

import pytest

from ideas import aiad_validation
from ideas.alerts import facts
from ideas.alerts import service as alert_service
from ideas.ideas import card_readiness, desk_action, idea_rank, journal, market_now, paper_trials
from ideas.ideas.entries import label_late_entries, late_words
from ideas.ideas.lifecycle import Idea
from ideas.ideas.messages import MISSED_DETAIL_KEY
from shared.contracts.ideas_params import load_params
from ideas.ideas.policy import apply_notification_budget
from shared.session import IST
from ideas.ideas.store import IdeaStore
from ideas.tests.test_monitor_links import DAY, at, contract, make_idea
from ideas.tests.test_t1315_contract_owner import _eligible, _pass, _staged_and_intraday

STATUSES = ["PENDING_APPROVAL", "ALERT_ONLY", "HELD_BACKTEST"]
AGAINST = {"alignment": market_now.AGAINST, "held": True, "label": "Against the market now: NIFTY -0.40% over 45 min; this card is bullish."}
UNKNOWN = {"alignment": market_now.UNKNOWN, "held": True, "label": "Market direction now unknown (no bar); a bullish card is not ready."}


PLAN = "Plan: exit at target ₹11 or stop ₹8; holding longer is your own call."   # owner 7 Nov: every option alert states its plain exit; these tests compare the whole alert with it


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(aiad_validation, "submit_idea", lambda *a, **k: None)
    tiers = alert_service.inbox_tiers()   # T-3200's label is an idea line and its own test's; here the other lines are compared whole
    monkeypatch.setattr(alert_service, "inbox_tiers", lambda: {**tiers, "alert_confidence": False})
    s = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    s.initialize()
    return s


def _rows(store, idea_id: str) -> list[dict]:
    return [r for r in store.inbox.select(statuses=STATUSES, limit=500) if r["payload"].get("idea_id") == idea_id]


def _one(store, idea_id: str) -> dict:
    rows = _rows(store, idea_id)
    assert len(rows) == 1, rows
    return rows[0]


def _acfg() -> dict:
    from ideas import alert_budget
    return alert_budget.load_config()


def _verdict(item: dict) -> dict:
    return desk_action.verdict(item, "items")


# ── 1. Market now: a normal card with the line ──────────────────────────────────────

@pytest.mark.parametrize("fact", [AGAINST, UNKNOWN])
def test_against_the_market_now_is_a_normal_card_with_the_line_and_never_ready(store, fact):
    idea = make_idea("m-1", "XSIM26NOV100CE", 9100, "10:00")
    idea.events[0].detail[market_now.KEY] = fact
    _pass(store, idea)
    row = _one(store, "m-1")
    assert row["status"] == "PENDING_APPROVAL"                       # old: ALERT_ONLY, no card
    assert row["message"].splitlines()[0] == fact["label"]
    verdict = _verdict(row)
    assert verdict["desk_action"] == desk_action.WATCH and verdict["watch_reason"] == fact["label"]
    alert = facts.from_inbox(row, _acfg())
    # the status stays last; T-3549: the intake alert says plainly it is setting up, not ready
    assert alert.detail["verification"] == {"ready": False, "lines": [PLAN], "lifecycle": "SETTING_UP",
                                            "text": f"{PLAN} Not verified: {fact['label'].rstrip('.')}. Setting up, not ready yet"}
    assert ("MARKET UNKNOWN" if fact is UNKNOWN else "AGAINST MARKET NOW") in row["title"]


# ── 2. The stock score: shown, never a cut ─────────────────────────────────────────

def _stock(idea_id: str, score: float | None) -> Idea:
    idea = Idea(idea_id=idea_id, kind="EQUITY", symbol="QSIM", side="BUY", family="PULLBACK", horizon="FLASH", entry=100.0,
                entry_at=at("10:00"), stop=95.0, targets=[110.0], reasons=["SIMULATED"], opened_session=DAY, score=score,
                status="ACTIVE")
    idea.emit("NEW_IDEA", at("10:00"), 100.0, horizon="FLASH", stop=95.0, targets=[110.0], reasons=["SIMULATED"],
              underlying_invalidation=None, score=score)
    return idea


def test_a_low_score_stock_idea_alerts_and_states_its_score(store):
    idea = _stock("q-1", 54.9)
    apply_notification_budget([idea], load_params())
    assert idea.notify is True and not idea.silent_reasons           # old: notify False, reason min_score
    _pass(store, idea)
    row = _one(store, "q-1")
    assert row["status"] == "PENDING_APPROVAL"
    assert desk_action.idea_lines(row) == ["Setup score 54.9 (weights UNCALIBRATED)"]
    assert "Setup score 54.9" in facts.from_inbox(row, _acfg()).detail["verification"]["text"]
    assert "min_equity_score" not in load_params()["notifications"]


# ── 3. Duplicates: another family or strike is another idea ───────────────────────────────────────────────────────

def test_a_second_family_on_the_same_contract_gets_its_own_row_saying_who_agrees(store):
    staged, intraday = _staged_and_intraday(9200)
    _pass(store, staged)
    _pass(store, intraday, staged)
    assert _one(store, "s-bharti")["payload"].get("idea_lines") == [PLAN]
    row = _one(store, "i-bharti")                                    # old: attached, never created, no row
    line = row["message"].splitlines()[0]
    assert line.startswith("Another idea type agrees: Staged breakout (option buy) on ")
    assert line.endswith("since 11:15")
    assert row["payload"]["idea_lines"] == [line, PLAN] and "ANOTHER IDEA TYPE AGREES" in row["title"]


def test_a_different_strike_of_the_same_family_gets_its_own_row_too(store):
    first = make_idea("f-1", "ICICISIM26NOV1530CE", 9201, "10:00")
    second = make_idea("f-2", "ICICISIM26NOV1520CE", 9202, "10:08")
    for idea in (first, second):
        idea.symbol = "ICICISIM"
    _pass(store, first)
    _pass(store, second, first)
    assert _one(store, "f-2")["payload"]["idea_lines"][0].startswith("Another idea type agrees:")   # old: attached


def test_the_other_side_never_agrees(store):
    staged, intraday = _staged_and_intraday(9204)
    intraday.contract = {**intraday.contract, "option_type": "PE"}
    _pass(store, staged)
    _pass(store, intraday, staged)
    assert _one(store, "i-bharti")["payload"]["idea_lines"] == [PLAN]   # the plan alone: no line says another idea type agrees


# ── 4. Late entry: says how late, shown last, never Ready ──────────────────────────

def test_late_words_state_the_entry_and_the_price_now():
    assert late_words(14.2, 9.25, 9.30) == "Late by 14 min. Entry was ₹9.25, price now ₹9.30."
    assert late_words(14.2, 9.25, None) == "Late by 14 min. Entry was ₹9.25; no live price now, so it cannot be acted on."


def _late_idea(now_price=9.30) -> Idea:
    idea = make_idea("l-1", "INDSIM26NOV100CE", 9300, "10:00")
    rows = label_late_entries([idea], set(), at("10:14"), 90, 300, lambda _: now_price)
    assert rows and rows[0]["missed"] is True
    return idea


def test_a_late_entry_rings_as_its_entry_says_how_late_and_is_shown_last_never_ready(store):
    idea = _late_idea()
    store.save_ideas([idea], verdicts=_eligible(idea), detected_at=at("10:14"), live_session=DAY)
    row = _one(store, "l-1")
    assert row["payload"]["event_type"] == "IDEA"                    # old: ENTRY_MISSED, tier INFO, no sound, no rank
    assert row["status"] == "ALERT_ONLY"                             # never approvable
    head = row["message"].splitlines()[0]
    assert head.startswith("Late by 14 min. Entry was ₹10, price now ₹9.30.") or head.startswith("Late by 14 min. Entry was ₹10.00, price now ₹9.30.")
    alert = facts.from_inbox(row, _acfg())
    assert alert.severity == "action" and alert.entry
    assert alert.detail["verification"]["ready"] is False
    assert alert.detail["verification"]["text"].startswith(f"{PLAN} Not verified: Late by 14 min.")   # the status stays last
    assert alert.detail["verification"]["text"].count("Not verified: ") == 1
    assert alert.detail["fired"]["note"] == idea_rank.MISSED_WORDS
    assert alert.detail["fired"]["inputs"]["shown_last"] is True
    assert _verdict(row)["desk_action"] == desk_action.WATCH


def test_a_late_entry_without_a_live_price_says_it_cannot_be_acted_on(store):
    idea = _late_idea(now_price=None)
    store.save_ideas([idea], verdicts=_eligible(idea), detected_at=at("10:14"), live_session=DAY)
    assert "no live price now, so it cannot be acted on" in _one(store, "l-1")["message"].splitlines()[0]


def test_a_late_entry_of_an_idea_that_already_ended_is_a_quiet_row_saying_so(store):
    idea = _late_idea()
    idea.status = "CANCELLED"
    store.save_ideas([idea], verdicts=_eligible(idea), detected_at=at("10:14"), live_session=DAY)
    row = _one(store, "l-1")                                         # old: no row at all
    assert row["payload"]["event_type"] == "NOT_OFFERED" and row["payload"]["detail"]["reason"] == "missed_ended"
    assert "already ended (cancelled)" in row["message"]
    assert facts.from_inbox(row, _acfg()).severity == "info"


# ── 5. Near plan exit: a line with the minutes left, no suppression ─────────────────

def test_near_the_plan_exit_states_the_minutes_left_and_is_never_ready():
    cfg = card_readiness.settings(load_params())
    now = datetime(2026, 11, 6, 15, 0, tzinfo=IST)
    line = card_readiness.near_plan_exit(now, cfg)
    assert line == "15 min left before the 15:15 plan exit"          # old: 'Too close to the plan exit: ...'
    assert card_readiness.near_plan_exit(datetime(2026, 11, 6, 14, 0, tzinfo=IST), cfg) is None
    item = {"event_id": "e", "status": "PENDING_APPROVAL", "payload": {"event_type": "ACTIVATED"},
            card_readiness.NOW_KEY: {"near_plan_exit": line}}
    assert desk_action.idea_lines(item) == [line]
    out, group = desk_action._judge(item, "items", True)
    assert group == "near_exit" and out["desk_action"] != desk_action.TAKE   # the alert still rings; Ready stays true
    assert out["idea_lines"] == [line]


def test_an_unreadable_plan_exit_still_fails_closed(monkeypatch):
    cfg = card_readiness.settings(load_params())
    monkeypatch.setattr(card_readiness, "plan_exit_at", lambda *a: None)
    now = datetime(2026, 11, 6, 15, 0, tzinfo=IST)
    item = {"payload": {"event_type": "ACTIVATED"}, "event_at": now.isoformat()}
    fact = card_readiness.annotate(item, None, now, cfg)
    assert "near_plan_exit" not in fact and fact["unreadable"] == card_readiness.PLAN_EXIT_UNREADABLE
    verdict = _verdict({**item, "status": "PENDING_APPROVAL", card_readiness.NOW_KEY: fact})
    assert verdict["desk_action"] == desk_action.WATCH


# ── 6. Paper trials: a labelled alert; what is measured is unchanged ────────────────

def _trial() -> Idea:
    family = paper_trials.TRIALS[0].family
    idea = Idea(idea_id="t-1", kind="OPTION", symbol="NIFTY", side="BUY", family=family, horizon="OPTION", entry=160.25,
                entry_at=at("11:15"), stop=130.0, targets=[220.0], reasons=["SIMULATED"], opened_session=DAY,
                contract=contract("NIFTYSIM26NOV24700CE", 9400), status="ACTIVE")
    idea.emit("NEW_IDEA", at("11:15"), 160.25, horizon="OPTION", stop=130.0, targets=[220.0], reasons=["SIMULATED"],
              underlying_invalidation=24000.0, score=None)
    apply_notification_budget([idea], load_params())
    return idea


def test_a_paper_trial_alerts_labelled_never_ready_and_never_approvable(store):
    idea = _trial()
    _pass(store, idea)
    row = _one(store, "t-1")                                         # old: no inbox row at all
    assert row["status"] == "ALERT_ONLY"
    assert paper_trials.LABEL in row["title"] and row["message"].startswith(paper_trials.LABEL)
    assert row["payload"]["paper_trial"]["ticket"] == "T-2960"
    alert = facts.from_inbox(row, _acfg())
    assert alert.severity == "action"                                # the flow rule decides how loudly, like any idea
    assert alert.detail["verification"]["ready"] is False
    assert alert.detail["verification"]["text"].startswith(f"{paper_trials.LABEL}. Not verified:")
    assert _verdict(row)["desk_action"] == desk_action.WATCH


def test_what_a_paper_trial_stores_and_measures_is_unchanged(store, monkeypatch):
    calls = []
    monkeypatch.setattr(aiad_validation, "submit_idea", lambda *a, **k: calls.append(a))
    idea = _trial()
    _pass(store, idea)
    stored = store.idea("t-1")
    assert stored["notify"] is False and stored["silent_reasons"]["*"]["reason"] == paper_trials.SILENT_REASON
    with store.connect() as conn:
        row = conn.execute("SELECT shown, reason FROM idea_notify_log WHERE idea_id='t-1'").fetchone()
    assert (row["shown"], row["reason"]) == (0, paper_trials.SILENT_REASON)
    assert calls == []                                               # no AI read of a trial
    assert store.links(states=("WAITING_ENTRY", "ENTERED")) == []    # nothing a Take could touch
    # the ledger's entry fill: a card's first shown quote is journalled only for queue rows, so ALERT_ONLY keeps its basis
    row = _one(store, "t-1")
    assert row["status"] not in journal.VERDICT_STATUSES
    # a buy on the contract never links to the trial (T-1338), so the ledger's owner-take columns stay empty for it
    assert store.alerted_entry_cards("2000-01-01", "2100-01-01", {idea.contract["tradingsymbol"]}) == []


def test_the_signal_engine_paper_family_alerts_labelled_d013(store):
    """D-013 (owner 12 Nov 2026: no alert blocked for backtest / proof reasons): the 44 EMA paper idea raises the same
    labelled PAPER TRIAL alert as a forward trial. Old code: no inbox row at all (10 silenced on 12 Nov)."""
    idea = _trial()
    idea.family = "INTRADAY_44EMA_PULLBACK"
    idea.silent_reasons["*"] = paper_trials.silent_reason(idea.family)
    _pass(store, idea)
    row = _one(store, "t-1")
    assert row["status"] == "ALERT_ONLY" and paper_trials.LABEL in row["title"]
    assert row["payload"]["paper_trial"] == {"label": paper_trials.LABEL, "ticket": "T-3021"}
    assert facts.from_inbox(row, _acfg()).severity == "action"
    # its paper ledger stays unlinked from a real buy, as for the forward trials
    assert store.alerted_entry_cards("2000-01-01", "2100-01-01", {idea.contract["tradingsymbol"]}) == []


# ── 7. Data-safety drops: an info row saying why, no sound ──────────────────────────

def test_invalid_levels_raise_one_quiet_row_saying_why(store):
    idea = make_idea("v-1", "VSIM26NOV100CE", 9500, "10:00")
    idea.events[0].detail["stop"] = 15.0                             # a stop above the entry
    _pass(store, idea)
    _pass(store, idea)
    row = _one(store, "v-1")                                         # old: no row
    assert row["payload"]["event_type"] == "NOT_OFFERED" and row["status"] == "ALERT_ONLY"
    assert "Levels do not check out" in row["message"] and "cannot be acted on" in row["message"]
    alert = facts.from_inbox(row, _acfg())
    assert alert.severity == "info" and not alert.entry


def test_a_refused_contract_raises_one_quiet_row_saying_why(store):
    idea = make_idea("c-1", "CSIM26JAN100CE", 9501, "10:00")
    idea.contract = {**idea.contract, "expiry": "2026-01-29"}        # expired before the idea's session
    for _ in range(2):
        store.save_ideas([idea], verdicts=_eligible(idea), detected_at=at("10:00"), live_session=DAY)
    row = _one(store, "c-1")                                         # old: only a log line
    assert row["payload"]["detail"]["reason"] == "contract_refused" and "Contract refused" in row["message"]
    assert facts.from_inbox(row, _acfg()).severity == "info"


def test_a_cash_sell_raises_one_quiet_row_saying_why(store):
    idea = _stock("s-1", 70.0)
    idea.side = "SELL"
    idea.events[0].detail.update(stop=105.0, targets=[90.0])
    _pass(store, idea)
    row = _one(store, "s-1")                                         # old: no row
    assert row["payload"]["detail"]["reason"] == "sell_not_offered"
    assert facts.from_inbox(row, _acfg()).severity == "info"


def test_a_replayed_event_says_so_and_can_never_ring(store):
    idea = make_idea("p-1", "PSIM26NOV100CE", 9502, "10:00")
    later = datetime(2026, DAY.month, DAY.day, 16, 0, tzinfo=IST).replace(day=DAY.day + 1)
    store.save_ideas([idea], verdicts=_eligible(idea), detected_at=at("10:00"), live_session=DAY)
    idea.emit("TARGET_1_HIT", at("11:00"), 11.0, return_pct=10.0, new_stop=10.0, final=False)
    store.save_ideas([idea], verdicts=_eligible(idea), detected_at=later, live_session=later.date())
    row = next(r for r in _rows(store, "p-1") if r["payload"]["event_type"] == "NOT_OFFERED")   # old: no row
    assert row["payload"]["detail"]["reason"] == "replayed" and "Replayed:" in row["message"]
    alert = facts.from_inbox(row, _acfg())
    assert alert.severity == "info" and not alert.entry


# ── the rule that stays: only a verified idea reads Ready ───────────────────────────

def test_no_new_line_makes_an_alert_read_ready():
    stored = {"ready": False, "text": "x", "lines": ["PAPER TRIAL"]}
    said = desk_action.alert_verification("NEW_IDEA", {"desk_action": desk_action.WATCH, "watch_reason": "Not proven"}, stored)
    assert said == {"ready": False, "text": "PAPER TRIAL. Not verified: Not proven"}
    said = desk_action.alert_verification("NEW_IDEA", {"desk_action": desk_action.TAKE, "idea_lines": ["9 min left before the 15:15 plan exit"]}, None)
    assert said == {"ready": True, "text": "9 min left before the 15:15 plan exit. Ready, verified"}
