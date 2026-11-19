"""T-3922, the remainder (17 Nov 2026 click audit, Trades > Open, Account B, NIFTY 17 Nov 25000 Call): the row said
"Last alert Target 2 hit 11:17" but 'Alerts on your trades' listed only "Target 1 hit 10:18".

Root cause: the card reads the alert feed of the ideas service, and the trades service keeps every target after the
first quiet on purpose (position_state.decide: one target alert a session, the later ones are the state line; they are
stored FOLDED and never delivered). So a later target could never be on the card. The view now serves those quiet
target events of the session as its own part (``quiet``), each event of a leg says whether it rang (``sounds``), and
the card lists them marked "no sound". Nothing new rings.

The tracker itself builds the view (mocked server and ideas service, fixed clock, SIMULATED prices); no Kite."""
from __future__ import annotations

from datetime import timedelta

from shared.contracts import kite_session
from trades import view_lines
from trades.tests.test_owner_5nov_targets_extend import at_price, env, opened  # noqa: F401 - the fixture
from trades.tests.test_t400_alerts import NOW
from trades.trades_view import TradesView, scoped


def test_only_the_first_target_rings_and_the_later_ones_are_served_as_quiet(env):  # noqa: F811
    tracker, up = env
    opened(up)
    at_price(tracker, up, 0, 121.5)                        # entry 120, stop 96, T1-T3 150 / 170 / 190
    at_price(tracker, up, 1, 152.0)                        # T1 150 reached: this one rings
    item = at_price(tracker, up, 2, 172.0)                 # T2 170 a minute later: kept quiet on purpose
    rang = {e["type"]: e["sounds"] for e in item["events"] if e["type"].startswith("TARGET_") and e["type"].endswith("_HIT")}
    assert rang == {"TARGET_1_HIT": True, "TARGET_2_HIT": False}             # old: no `sounds` on a served event
    delivered = [e["event_type"] for e in up.inbox if e["event_type"].startswith("TARGET_")]
    assert delivered == ["TARGET_1_HIT"]                                     # still one alert: nothing new rings
    view = TradesView(tracker, clock=lambda: NOW + timedelta(minutes=3))
    view.build()
    quiet = view.parts["quiet"]                                               # old: no such part
    assert quiet["state"] == "ok" and [(r["type"], r["n"], r["level"]) for r in quiet["rows"]] == [("TARGET_2_HIT", 2, 170.0)]
    row = quiet["rows"][0]
    assert row["position_id"] == item["id"] and row["name"] and row["at"] and "No sound" in row["why"]
    assert "quiet" in view.body()["parts"]


def test_quiet_targets_are_of_the_session_newest_first_and_never_a_guess():
    def ev(kind, at, sounds, level=None):
        return {"type": kind, "at": at, "sounds": sounds, "level": level, "price": level}
    items = [{"id": "p1", "name": "NIFTY 17th w NOV 25000 CE", "tradingsymbol": "NIFTY26N1725000CE", "events": [
                ev("TARGET_1_HIT", "2026-11-17T04:48:00+00:00", True, 420.0),      # 10:18 IST: it rang
                ev("TARGET_2_HIT", "2026-11-17T05:47:00+00:00", False, 452.45),    # 11:17 IST: quiet
                ev("TARGET_3_HIT", "2026-11-17T06:10:00+00:00", False, 504.5),
                ev("STOP_HIT", "2026-11-17T06:30:00+00:00", False, 421.05),        # a quiet stop repeat is not a target
                ev("TARGET_2_HIT", "2026-11-14T05:00:00+00:00", False, 300.0)]},   # another session
             {"id": "p2", "name": "old leg", "events": [ev("TARGET_2_HIT", "2026-11-17T05:00:00+00:00", None, 10.0)]}]
    rows = view_lines.quiet_targets(items, "2026-11-17")
    assert [(r["position_id"], r["n"], r["level"]) for r in rows] == [("p1", 3, 504.5), ("p1", 2, 452.45)]
    assert view_lines.quiet_targets(items, None)[-1]["at"] == "2026-11-14T05:00:00+00:00"   # no session known: every day
    assert view_lines.quiet_targets([], "2026-11-17") == []


def test_the_quiet_rows_follow_the_account_choice(monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", (kite_session.KiteAccount("primary", "Account A", "tracked"),
                                                   kite_session.KiteAccount("second", "Account B (main)", "book")))
    rows = [{"id": "a", "n": 2, "account": {"id": "primary"}}, {"id": "b", "n": 2}]   # a tracked leg is tagged
    part = {"quiet": {"state": "ok", "rows": rows}}
    assert [r["id"] for r in scoped(part, ("second",))["quiet"]["rows"]] == ["b"]
    assert [r["id"] for r in scoped(part, ("primary",))["quiet"]["rows"]] == ["a"]
    both = scoped(part, ("primary", "second"))["quiet"]["rows"]
    assert [(r["id"], r["account"]["label"]) for r in both] == [("a", "Account A"), ("b", "Account B (main)")]
