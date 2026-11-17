"""T-2049 (live 26 Oct 15:50, again 29 Oct): ideas that expired without an entry left no 'Entry not triggered' in the
alert history, and the Desk still listed their WATCH ONLY cards after the close.

Root cause: the lapse sweep (service.ended_untracked_ideas) and the staged pass DO emit IDEA_EXPIRED, and the inbox
stores it with the 'Entry not triggered' text. But every later event of an idea the backtest gate held is stored
HELD_BACKTEST (backtest_gate.holds_for), and alerts/facts.from_inbox never made a held row an alert, so nothing reached
the alert service (history reads it). And queue.held (monitor_cards.held_rows) listed every held entry card of the day
whatever had happened to its idea (29 Oct 19:01: 112 held cards, 61 of their ideas ended, all 'WATCH').

Fix: a held idea's IDEA_EXPIRED is an INFO alert (the row keeps HELD_BACKTEST; its entry / stop / target stay out of
the alerts); a held card leaves the held lane once its idea ended or its day's session is over (shared.session
via the lapse rules' session close). SIMULATED ideas on a fixed clock; nothing reaches Kite."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from ideas import alert_history
from ideas.alerts import facts
from ideas.ideas import monitor, monitor_cards
from shared.session import IST
from ideas.ideas.store import IdeaStore
from ideas.inbox import HELD_BACKTEST

DAY = date(2026, 10, 29)   # a Thursday session
CFG = monitor.load_monitoring()
CONTRACT = {"tradingsymbol": "IRFC26NOV76CE", "label": "IRFC NOV 76 CE", "option_type": "CE", "expiry": "2026-11-24"}


def at(hm: str) -> datetime:
    return datetime.combine(DAY, time.fromisoformat(hm), IST)


def held(store: IdeaStore, event_id: str, idea_id: str, event_type: str, hm: str, message: str = "SIMULATED"):
    return store.inbox.accept(event_id=event_id, source="IDEAS", category="OPTION_IDEA",
                              title=f"{event_type.replace('_', ' ')} · IRFC NOV 76 CE", message=message,
                              payload={"idea_id": idea_id, "event_type": event_type, "price": None, "kind": "OPTION",
                                       "symbol": "IRFC", "side": "BUY", "contract": CONTRACT, "detail": {}},
                              symbol="IRFC", event_at=at(hm).isoformat(), status=HELD_BACKTEST)


def store_idea(store: IdeaStore, idea_id: str, status: str) -> None:
    with store.connect() as conn:
        conn.execute("INSERT INTO ideas VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (idea_id, "LIVE", "OPTION", "IRFC", "BUY", "STAGED_BREAKOUT", "OPTION", status, DAY.isoformat(),
                      at("10:00").isoformat(), at("10:00").isoformat(),
                      f'{{"idea_id": "{idea_id}", "status": "{status}", "kind": "OPTION", "symbol": "IRFC"}}'))


def test_a_held_ideas_expiry_note_is_an_info_alert_in_the_day_history(tmp_path):
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    held(store, "e-expired", "i-1", "IDEA_EXPIRED", "15:35",
         "⌛ Entry not triggered — IRFC NOV 76 CE\nThe staged watch ended at 15:35 without a posted entry level.")
    held(store, "e-stop", "i-2", "STOP_HIT", "13:05")   # any other held follow-up stays out of the alerts
    rows = {r["event_id"]: r for r in alert_history.default_source(store)(DAY.isoformat())}
    assert set(rows) == {"e-expired"}
    assert rows["e-expired"]["event_type"] == "IDEA_EXPIRED" and rows["e-expired"]["tier"] == "info"
    assert store.inbox.get("e-expired")["status"] == HELD_BACKTEST   # the hold itself is unchanged


def test_from_inbox_only_lets_the_held_expiry_note_through():
    item = {"event_id": "x", "status": HELD_BACKTEST, "category": "OPTION_IDEA", "event_at": at("15:35").isoformat(),
            "payload": {"idea_id": "i-1", "event_type": "IDEA_EXPIRED"}}
    fact = facts.from_inbox(item, None, at("15:36"))
    assert fact is not None and fact.kind == "IDEA_EXPIRED" and fact.severity == "info" and not fact.entry
    for kind in ("IDEA", "NEW_IDEA", "STOP_HIT", "TARGET_1_HIT"):
        assert facts.from_inbox({**item, "payload": {"idea_id": "i-1", "event_type": kind}}, None, at("15:36")) is None


def test_the_held_lane_drops_ended_ideas_and_keeps_entered_paper_ideas_after_the_close(tmp_path):
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    store_idea(store, "i-open", "PENDING")
    store_idea(store, "i-gone", "EXPIRED")
    store_idea(store, "i-paper", "ACTIVE")
    held(store, "e-open", "i-open", "IDEA", "10:05")
    held(store, "e-gone", "i-gone", "IDEA", "10:06")
    held(store, "e-paper", "i-paper", "NEW_IDEA", "10:04")
    lane = lambda now: {i["event_id"]: i.get("after_close") for i in monitor_cards.held_rows(store, CFG, now)}  # noqa: E731
    assert lane(at("14:00")) == {"e-open": None, "e-paper": None}   # in session: the expired idea's card left
    close = datetime.combine(DAY, monitor.close_on(CFG, DAY), IST)  # the lapse rules' close for that day (shared.session)
    assert lane(close - timedelta(minutes=1)) == {"e-open": None, "e-paper": None}
    # after the close: the waiting card leaves; the entered idea tracked on paper stays, in plain words
    assert lane(close) == {"e-paper": {"state": "PAPER_RUNNING", "text": "Running on paper, tracked to the next session"}}
    item = {"event_at": at("10:05").isoformat()}
    assert monitor_cards.held_card_state(item, "CLOSED", at("11:00"), CFG) == monitor_cards.HELD_ENDED
    assert monitor_cards.held_card_state(item, "ACTIVE", at("11:00"), CFG) is None
    assert monitor_cards.held_card_state(item, "PENDING", close, CFG) == monitor_cards.HELD_SESSION_OVER


def test_desk_action_words_the_after_close_paper_card_and_stays_watch():
    from ideas.ideas import desk_action
    text = monitor_cards.HELD_PAPER_RUNNING_TEXT
    item = {"event_id": "e", "status": HELD_BACKTEST, "category": "OPTION_IDEA",
            "payload": {"idea_id": "i", "event_type": "NEW_IDEA", "price": 10.0, "detail": {"stop": 8.0, "targets": [12.0]}},
            "after_close": {"state": monitor_cards.HELD_PAPER_RUNNING, "text": text}}
    assert desk_action.verdict(item, "held") == {"desk_action": desk_action.WATCH, "watch_reason": text}
