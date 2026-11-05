"""T-2001 (P0, owner 26 Oct 2026): a buy linked to an idea the backtest gate held, or whose contract was THIN when the
idea was shown, raises ONE critical ENTRY_AGAINST_EVIDENCE warning in plain words instead of the neutral
"Entry found ... tracked with the idea's plan". A buy of a passed, liquid idea keeps the quiet ENTRY_DETECTED.
SIMULATED, no Kite; fixed clock."""
from __future__ import annotations

from datetime import date, datetime, time

from ideas.alerts import service
from ideas.ideas.backtest_gate import NEGATIVE_EXPECTANCY_HOLD
from ideas.ideas.series import IST
from ideas.ideas.store import IdeaStore

DAY = date(2026, 10, 26)
CONTRACT = {"tradingsymbol": "CGPOWER26NOV830CE", "instrument_token": 7, "exchange": "NFO", "underlying": "CGPOWER"}
HOLD = {"gate": "BACKTEST", "status": "HELD_BACKTEST", "code": NEGATIVE_EXPECTANCY_HOLD,
        "reason": "backtest expectancy after costs -380 rupees per lot is negative (n 579)",
        "figures": {"n": 579, "expectancy": -380.0}}


def at(hm: str) -> datetime:
    return datetime.combine(DAY, time.fromisoformat(hm), IST)


def _store(tmp_path, monkeypatch) -> IdeaStore:
    monkeypatch.setattr(service, "_now", lambda: at("10:06"))
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    return store


def _enter(store: IdeaStore, n: int) -> dict:
    item = {"event_id": f"e{n}", "category": "OPTION_IDEA", "payload": {"idea_id": f"i{n}", "event_type": "IDEA"}}
    link = store.create_link(item, {"contract": CONTRACT}, at("10:00").isoformat(), at("15:40").isoformat(),
                             DAY.isoformat())
    store.transition_link(link["link_id"], "ENTERED", only_from=("WAITING_ENTRY",), basis="AUTO_SYMBOL",
                          position_id=f"p{n}", at=at("10:05").isoformat(), reason="auto", by="auto-link")
    with store.connect() as conn:
        return next(a for a in service.read(conn, open_only=False, day=DAY.isoformat(), now=at("10:10"))
                    if a["subject"] == f"link:{link['link_id']}")


def _held(store: IdeaStore, n: int) -> None:
    with store.connect() as conn:
        store.inbox.accept_in(conn, event_id=f"h{n}", source="IDEAS", category="OPTION_IDEA", title="IDEA · CGPOWER",
                              message="m", payload={"idea_id": f"i{n}", "event_type": "IDEA", "backtest_hold": HOLD},
                              symbol="CGPOWER", event_at=at("10:01").isoformat(), status="HELD_BACKTEST")


def _thin(store: IdeaStore, n: int) -> None:
    with store.connect() as conn:
        conn.execute("INSERT INTO idea_alert_snapshots (event_id, idea_id, mode, first_shown_at, spread_pct,"
                     " quote_verdict) VALUES (?,?,?,?,?,?)", (f"s{n}", f"i{n}", "LIVE", at("10:01").isoformat(), 2.48,
                                                               "THIN"))


def test_buy_of_a_held_idea_is_one_critical_warning_with_the_backtest_line(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    _held(store, 1)
    alert = _enter(store, 1)
    assert (alert["kind"], alert["severity"]) == ("ENTRY_AGAINST_EVIDENCE", "critical")
    assert "you bought into an idea the backtest holds" in alert["title"]
    assert "579 past trades, -Rs 380 each on average" in alert["title"]
    assert "Entry found" not in alert["title"]


def test_buy_of_a_thin_idea_says_exits_may_be_costly(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    _thin(store, 2)
    alert = _enter(store, 2)
    assert (alert["kind"], alert["severity"]) == ("ENTRY_AGAINST_EVIDENCE", "critical")
    assert "thin when the idea was shown (bid-ask spread 2.48%): exits may be costly" in alert["title"]


def test_buy_of_a_passed_liquid_idea_stays_the_quiet_entry_detected(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    alert = _enter(store, 3)
    assert (alert["kind"], alert["severity"]) == ("ENTRY_DETECTED", "action")
    assert "Entry found" in alert["title"]


def _advisory(store: IdeaStore, n: int, verdict: str) -> None:
    """T-2945: the idea was shown (advisory mode: routed, nothing held) with its frozen backtest verdict."""
    gate = {"verdict": verdict, "code": "NEGATIVE_EXPECTANCY" if verdict == "HOLD" else "ELIGIBLE", "mode": "advisory",
            "reason": "expectancy after costs is negative", "n": 41, "expectancy": -205.0}
    with store.connect() as conn:
        store.inbox.accept_in(conn, event_id=f"a{n}", source="IDEAS", category="OPTION_IDEA", title="IDEA · MUTHOOTFIN",
                              message="m", payload={"idea_id": f"i{n}", "event_type": "IDEA", "backtest_gate": gate},
                              symbol="MUTHOOTFIN", event_at=at("10:01").isoformat())


def test_buy_of_an_idea_with_an_advisory_hold_verdict_is_warned_too(tmp_path, monkeypatch):
    """T-2945 (live 5 Nov, MUTHOOTFIN 2850 CE): the old code warned only on a HELD_BACKTEST inbox row, so a buy of an
    idea whose (advisory) backtest check said HOLD was the quiet ENTRY_DETECTED."""
    store = _store(tmp_path, monkeypatch)
    _advisory(store, 4, "HOLD")
    alert = _enter(store, 4)
    assert (alert["kind"], alert["severity"]) == ("ENTRY_AGAINST_EVIDENCE", "critical")
    assert "the backtest check said HOLD for this idea" in alert["title"]
    assert "41 past trades, -Rs 205 each on average" in alert["title"]
    assert "nothing was blocked" in alert["title"]


def test_buy_of_an_idea_with_an_advisory_eligible_verdict_stays_quiet(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    _advisory(store, 5, "ELIGIBLE")
    alert = _enter(store, 5)
    assert (alert["kind"], alert["severity"]) == ("ENTRY_DETECTED", "action")
