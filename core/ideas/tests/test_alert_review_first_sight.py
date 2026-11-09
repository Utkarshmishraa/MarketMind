"""Alert review 6 Nov 2026, finding 9 (ideas/ideas/first_sight.py): bar close -> first saved, for every first-sight event,
routed to the Desk or not. Status said entries were 92.9 % within target while the event data gives 77.8 %: an entry too
late to offer left the Desk's entry group. Fixed clock, SIMULATED ideas and contracts; no Kite, no network, no orders."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from types import SimpleNamespace

from ideas.ideas import first_sight
from ideas.ideas.lifecycle import Idea
from ideas.ideas.pacing import PassTuning
from ideas.ideas.series import IST
from ideas.ideas.service import IdeasService
from ideas.ideas.store import IdeaStore
from ideas.inbox import latency_summary

DAY = date(2026, 10, 1)
CONTRACT = {"tradingsymbol": "X26OCT105CE", "instrument_token": 1100105, "underlying": "X", "expiry": "2026-10-27",
            "strike": 105.0, "option_type": "CE", "lot_size": 100, "exchange": "NFO", "label": "X OCT 105 CE",
            "strike_display": "105", "expiry_display": "27 Oct 2026"}


def at(hm: str) -> datetime:
    return datetime.combine(DAY, datetime.strptime(hm, "%H:%M").time(), IST)


def _row(kind: str, bar: str, seconds: float, family: str = "STAGED_BREAKDOWN") -> dict:
    return {"event_type": kind, "event_at": at(bar).isoformat(), "received_at": (at(bar) + timedelta(seconds=seconds)).isoformat(),
            "symbol": "RVNL", "family": family, "category": "OPTION_IDEA", "event_id": f"{kind}{bar}"}


def test_an_entry_too_late_to_offer_still_counts_in_the_first_sight_figure():
    """6 Nov shape: the late entry reaches the Desk as ENTRY_MISSED (a notice), so the Desk figure improves by failing
    closed; the first-sight figure reads the same event from idea_events."""
    on_time = [_row("IDEA", f"10:{m:02d}", 10) for m in range(10, 19)]
    late = _row("IDEA", "10:02", 17471)
    desk = latency_summary(on_time + [{**late, "event_type": "ENTRY_MISSED"}], 90)
    assert desk["groups"]["entry"]["within_target_pct"] == 100.0                # what status said
    sight = first_sight.first_sight_latency(on_time + [late], 90)
    assert sight["groups"]["entry"]["within_target_pct"] == 90.0 and sight["groups"]["entry"]["max_seconds"] == 17471.0
    assert sight["worst"][0]["symbol"] == "RVNL"
    assert sight["entry_by_family"]["STAGED_BREAKDOWN"]["events"] == 10


def test_status_reports_first_sight_for_events_never_routed(tmp_path):
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    idea = Idea(idea_id="first-sight", kind="OPTION", symbol="X", side="BUY", family="STAGED_BREAKOUT", horizon="OPTION",
                entry=5.1, entry_at=at("10:06"), stop=4.2, targets=[6.0, 6.5, 7.2], reasons=["SIMULATED"],
                opened_session=DAY, contract=dict(CONTRACT), status="PENDING")
    idea.emit("WATCHLIST", at("10:00"), 5.0, level=100.0, spot=101.0)
    idea.emit("IDEA", at("10:06"), 5.1, condition="above", stop=4.2, targets=[6.0, 6.5, 7.2], reasons=["SIMULATED"])
    store.save_ideas([idea], detected_at=at("14:53"), live_session=DAY)        # everything found hours late
    fake = SimpleNamespace(store=store, sessions=None, tuning=PassTuning(), clock=lambda: at("15:00"))
    view = IdeasService.alert_latency_view(fake, at("15:00"))
    assert view["first_sight"]["groups"]["notice"]["events"] == 1               # the WATCHLIST
    assert view["first_sight"]["groups"]["entry"]["within_target_pct"] == 0.0   # the IDEA
