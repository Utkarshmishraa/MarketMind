"""T-3216 (owner 7 Nov 2026: "we already have a list of 12 stocks from the evening (tomorrow watchlist), why not focus on
these in session to get CE and PE calls from STOCKS?"). The lead's decision: the engine is not narrowed to the list.
(1) An idea on a name of its session's evening list carries the plain fact "On tonight's list" (stored on its entry
event, on the idea row, on the alert's payload and as the alert's first line); (2) the ideas on listed names are scored
as their own group against every other idea of the session (n, made / lost money, net per lot after costs) on the fired
record, the watchlist card's "previous" line and the results' over-time line, with a plain label; (3) nothing about
which ideas sound changes. Fri 6 Nov 2026: 7 of 12 picks became ideas, 2 won, 5 lost, +Rs 7,970 per lot.
SIMULATED ideas and prices, fixed clock (``detected_at``); no Kite, no network, no orders. Each test fails on the old
code (no fact, no groups)."""
from __future__ import annotations

from datetime import date, datetime

import shared.session
from ideas import tomorrow_watchlist as tw, tomorrow_watchlist_read as twr, tomorrow_watchlist_result as result
from ideas.ideas.lifecycle import open_idea
from shared.contracts.bar import Bar
from ideas.ideas.store import IdeaStore
from ideas.paper_ledger import PaperLedger, ledger_path
from ideas.tests.fake_kite import at_ist
from ideas.tests.test_t2014_side_cap_and_direction import _config, _screen, store  # noqa: F401

IST = shared.session.IST
DAY = date(2026, 11, 6)   # Fri: the list's session
LABEL = "On tonight's list (#3 of 12)"
CONTRACT = {"tradingsymbol": "HAL26NOV4800CE", "label": "HAL 4800 CE", "option_type": "CE", "lot_size": 150,
            "expiry": "2026-11-24", "expiry_display": "24 Nov", "strike_display": "4800", "instrument_token": 901,
            "underlying": "HAL"}


def _body() -> dict:
    names = ["S1", "S2", "HAL"] + [f"S{i}" for i in range(4, 13)]
    return {"target_session": DAY.isoformat(), "built_from": "2026-11-05", "built_at": "2026-11-05T16:20:00+05:30",
            "picks": [{"symbol": s, "daily_key": s, "rank": i + 1, "reasons": ["r"], "types": []} for i, s in enumerate(names)]}


def _stock(symbol: str = "HAL", idea_id: str = "sim-stock"):
    return open_idea(idea_id=idea_id, kind="EQUITY", symbol=symbol, side="BUY", family="BREAKOUT", horizon="FLASH",
                     entry=100.0, entry_at=at_ist(DAY, "10:30"), stop=95.0, targets=[110.0], reasons=["SIMULATED"],
                     opened_session=DAY, score=70.0)


def _option():
    return open_idea(idea_id="sim-option", kind="OPTION", symbol="HAL", side="BUY", family="INTRADAY_BREAKOUT",
                     horizon="OPTION", entry=50.0, entry_at=at_ist(DAY, "11:00"), stop=40.0, targets=[60.0],
                     reasons=["SIMULATED"], opened_session=DAY, contract=dict(CONTRACT))


def _with_list(s: IdeaStore) -> None:
    tw.write(PaperLedger(ledger_path(s.database_path)), _body())


def _save(s: IdeaStore, idea) -> None:
    s.save_ideas([idea], verdicts=_screen(idea), detected_at=idea.entry_at, live_session=DAY)


def _alert(s: IdeaStore, idea_id: str) -> dict:
    rows = s.inbox.select(statuses=["PENDING_APPROVAL", "ALERT_ONLY", "LAPSED", "HELD_BACKTEST"], limit=50)
    return next(r for r in rows if r["payload"].get("idea_id") == idea_id and r["payload"].get("event_type") == "NEW_IDEA")


def test_a_stock_idea_on_a_listed_name_says_so_on_the_idea_and_the_alert(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    _with_list(store)
    idea = _stock()
    _save(store, idea)

    row = store.ideas(limit=5, idea_ids=[idea.idea_id], events="full")[0]
    assert row["on_list"]["label"] == LABEL and (row["on_list"]["rank"], row["on_list"]["count"]) == (3, 12)
    assert row["events"][0]["detail"][twr.ON_LIST_KEY]["session"] == DAY.isoformat()
    compact = store.ideas(limit=5, idea_ids=[idea.idea_id], events="compact")[0]
    assert compact["on_list"]["label"] == LABEL                      # the Desk's list read keeps it
    alert = _alert(store, idea.idea_id)
    assert alert["message"].splitlines()[0] == LABEL
    assert alert["payload"]["detail"][twr.ON_LIST_KEY]["label"] == LABEL


def test_a_stock_option_on_a_listed_underlying_says_so_and_another_name_does_not(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    _with_list(store)
    option, other = _option(), _stock("OTHER", "sim-other")
    for idea in (option, other):
        _save(store, idea)
    rows = {r["idea_id"]: r for r in store.ideas(limit=5, events="full")}
    assert rows[option.idea_id]["on_list"]["label"] == LABEL
    assert rows[other.idea_id]["on_list"] is None
    assert "On tonight's list" not in _alert(store, other.idea_id)["message"]


def test_the_mark_changes_nothing_about_which_ideas_sound(tmp_path, monkeypatch):
    _config(monkeypatch)
    monkeypatch.setattr("ideas.aiad_validation.submit_idea", lambda *a, **k: None)
    seen = {}
    for name, listed in (("with", True), ("without", False)):
        (tmp_path / name).mkdir()
        s = IdeaStore(tmp_path / name / "o.sqlite3", "LIVE")
        s.initialize()
        if listed:
            _with_list(s)
        idea = _stock()
        _save(s, idea)
        alert = _alert(s, idea.idea_id)
        row = s.ideas(limit=1, idea_ids=[idea.idea_id], events="none")[0]
        seen[name] = (alert["status"], alert["category"], row["notify"], row["status"])
    assert seen["with"] == seen["without"]


def test_a_missing_list_is_no_fact_and_never_a_failed_save(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    idea = _stock()
    _save(store, idea)
    assert store.ideas(limit=1, idea_ids=[idea.idea_id], events="full")[0]["on_list"] is None


def test_the_fired_record_scores_listed_names_against_every_other_idea():
    body = _body()
    ideas = [{"idea_id": "a", "symbol": "HAL", "family": "INTRADAY_BREAKOUT", "side": "BUY", "kind": "OPTION"},
             {"idea_id": "b", "symbol": "S1", "family": "BREAKOUT", "side": "BUY", "kind": "EQUITY"},
             {"idea_id": "c", "symbol": "OTHER", "family": "BREAKOUT", "side": "BUY", "kind": "EQUITY"},
             {"idea_id": "d", "symbol": "ELSE", "family": "PULLBACK", "side": "BUY", "kind": "EQUITY"},
             {"idea_id": "e", "symbol": "NONE", "family": "PULLBACK", "side": "BUY", "kind": "EQUITY"}]
    records = [{"idea_id": "a", "kind": "OPTION", "state": "TARGET_HIT", "net_rupees_1_lot": 9000.0},
               {"idea_id": "b", "kind": "EQUITY", "state": "STOP_HIT", "net_rupees_1_lot": -1030.0},
               {"idea_id": "c", "kind": "EQUITY", "state": "STOP_HIT", "net_rupees_1_lot": -500.0},
               {"idea_id": "d", "kind": "EQUITY", "state": "TARGET_HIT", "net_rupees_1_lot": 200.0}]
    out = tw.fired(body, ideas, records)
    assert out["groups"] == {"listed": {"n": 2, "won": 1, "lost": 1, "net_rupees_1_lot": 7970.0},
                             "rest": {"n": 3, "won": 1, "lost": 1, "net_rupees_1_lot": -300.0}}
    assert (out["won"], out["lost"], out["net_rupees_1_lot"]) == (1, 1, 7970.0)   # the list's own figures, as before
    assert result.groups_words(out["groups"]) == (
        "Ideas on the list's names: 2, 1 made money, 1 lost, together +₹7,970 per lot (+₹3,985 an idea). "
        "Every other idea: 3, 1 made money, 1 lost, together −₹300 per lot (−₹100 an idea). "
        "Paper results after costs, not a tested edge.")


def test_the_previous_line_and_the_over_time_line_carry_the_groups(tmp_path):
    ledger = PaperLedger(tmp_path / "ledger.sqlite3")
    tw.write(ledger, _body())
    ideas = [{"idea_id": "a", "symbol": "HAL", "family": "BREAKOUT", "side": "BUY", "kind": "EQUITY"},
             {"idea_id": "c", "symbol": "OTHER", "family": "BREAKOUT", "side": "BUY", "kind": "EQUITY"}]
    records = [{"idea_id": "a", "state": "TARGET_HIT", "net_rupees_1_lot": 500.0},
               {"idea_id": "c", "state": "STOP_HIT", "net_rupees_1_lot": -200.0}]
    tw.save_fired(ledger, DAY.isoformat(), tw.fired(_body(), ideas, records), "2026-11-06T16:30:00+05:30")
    row = tw.read(ledger, DAY.isoformat())
    shown = twr.view(row, row, None, datetime(2026, 11, 6, 17, 0, tzinfo=IST))
    prev = shown["previous"]
    assert prev["text"].startswith("Fri 6 Nov list: 1 of 12 shares became ideas.")
    assert "Ideas on the list's names: 1, 1 made money, 0 lost" in prev["text"]
    assert "Every other idea: 1, 0 made money, 1 lost" in prev["text"] and prev["text"].endswith("not a tested edge.")
    assert prev["groups"]["rest"]["n"] == 1
    hal = [Bar(datetime(2026, 11, 5, tzinfo=IST), 100.0, 101.0, 99.0, 100.0, 1000.0),
           Bar(datetime(2026, 11, 6, tzinfo=IST), 100.0, 104.0, 99.5, 103.0, 1500.0)]
    later = datetime(2026, 11, 9, 10, 0, tzinfo=IST)   # Monday: Friday's day candle is final
    over = result.block([row, row], {"HAL": hal}, None, later)   # two recorded lists over time
    assert over["state"] == "READY"
    assert over["over_time"]["groups"] == {"listed": {"n": 2, "won": 2, "lost": 0, "net_rupees_1_lot": 1000.0},
                                           "rest": {"n": 2, "won": 0, "lost": 2, "net_rupees_1_lot": -400.0}}
    assert over["over_time"]["groups_text"].startswith("Ideas on the list's names: 2, 2 made money, 0 lost")


def test_an_older_record_without_groups_reads_as_before():
    fired = {"count": 12, "fired": 7, "won": 2, "lost": 5, "net_rupees_1_lot": 7970.0}
    body = {**_body(), "target_session": DAY.isoformat()}
    shown = twr.view({"body": body, "fired": fired}, {"body": body, "fired": fired}, None,
                     datetime(2026, 11, 6, 17, 0, tzinfo=IST))
    assert shown["previous"]["text"] == ("Fri 6 Nov list: 7 of 12 shares became ideas. On paper 2 made money and 5 lost. "
                                         "Together +₹7,970 per lot.")
    assert shown["previous"]["groups_text"] == ""
