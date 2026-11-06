"""T-2000 (owner 26 Oct 2026): an idea the backtest gate holds is a watch-only row with its backtest line in plain words;
its follow-ups raise no alert. T-3092 (owner 6 Nov 2026): its new entry does notify, saying it is held. A held idea the
user took still gets its position's stop / exit alerts."""
from datetime import datetime

import pytest

from ideas import alert_budget
from ideas.alerts import facts
from ideas.alerts.model import IST
from ideas.ideas import plain_facts
from ideas.ideas.backtest_gate import NEGATIVE_EXPECTANCY_HOLD, hold_plain_line

NOW = datetime(2026, 10, 26, 10, 30, tzinfo=IST)
HOLD = {"gate": "BACKTEST", "status": "HELD_BACKTEST", "code": NEGATIVE_EXPECTANCY_HOLD, "mode": "enforce_negative",
        "reason": "backtest expectancy after costs -322 rupees per lot is negative (n 604)",
        "figures": {"family": "STAGED_BREAKDOWN", "n": 604, "expectancy": -322.4}}
LINE = "Backtest: this setup lost money - 604 past trades, −₹322 each on average"


@pytest.fixture(scope="module")
def acfg():
    return alert_budget.load_config()


def _row(event_type, status, category="OPTION_IDEA", **payload):
    return {"event_id": f"ev-{event_type}-{status}", "status": status, "category": category, "source": "IDEAS",
            "symbol": "KOTAKBANK", "title": f"{event_type} KOTAKBANK", "event_at": NOW.isoformat(),
            "payload": {"event_type": event_type, "idea_id": "b077fc2452848603", "price": 12.5, **payload}}


@pytest.mark.parametrize("event_type", ["TARGET_1_HIT", "STOP_HIT", "APPROACHING"])
def test_a_held_ideas_follow_up_raises_no_alert(acfg, event_type):
    assert facts.from_inbox(_row(event_type, "HELD_BACKTEST", backtest_hold=HOLD), acfg, NOW) is None


@pytest.mark.parametrize("event_type", ["IDEA", "NEW_IDEA", "ACTIVATED"])
def test_a_held_new_entry_notifies_and_says_it_is_held(acfg, event_type):
    fact = facts.from_inbox(_row(event_type, "HELD_BACKTEST", backtest_hold=HOLD), acfg, NOW)
    assert fact.severity == "action" and "held by the backtest" in fact.detail["verification"]["text"]


def test_passed_idea_alerts(acfg):
    fact = facts.from_inbox(_row("ACTIVATED", "PENDING_APPROVAL"), acfg, NOW)
    assert fact is not None and fact.entry is True and fact.severity == "action"


def test_held_idea_the_user_took_keeps_position_stop_alerts(acfg):
    row = _row("STOP_HIT", "ALERT_ONLY", category="PERSONAL_TRADE", position_id="22149a0739681983")
    row["source"] = "TRACKER"
    fact = facts.from_inbox(row, acfg, NOW)
    assert fact is not None and fact.severity == "critical" and fact.subject == "pos:22149a0739681983"


def test_hold_line_in_plain_words():
    assert hold_plain_line(HOLD) == LINE
    other = hold_plain_line({"code": "UNPROVEN_FAMILY", "reason": "family not proven"})
    assert other.startswith("Backtest: held back") and "family not proven" in other


def test_info_row_carries_the_backtest_line():
    item = _row("IDEA", "HELD_BACKTEST", backtest_hold=HOLD, side="BUY")
    f = {"event": "IDEA", "status": "HELD_BACKTEST", "pay": item["payload"], "detail": {}, "option": True,
         "side": "BUY", "stop": None, "targets": []}
    text = plain_facts.next_text(item, f, {"price": None})
    assert text.startswith(LINE) and "no alert" in text
    made = plain_facts.q_made_money(item, {"min_bt_trades": 30})
    assert made["colour"] == "RED" and made["answer_text"] == LINE
