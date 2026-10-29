"""T-2139: the Tracker's critical stop alert fires on the stop IN FORCE (level_sources.in_force, T-2050), not on MIA's
trailed stop.

Before: T-2050 made every reader and the Desk use the stop in force (your plan > your broker GTT > MIA's rule stop with
its trail), but the Tracker's price check still compared the price with MIA's current_stop, so a tighter MIA trail
raised a critical STOP_HIT / TRAILING_STOP_HIT (siren, banner) while the GTT stop the owner runs still held.
Lead decision 29 Oct (industry practice: the alarm is on the stop the trader runs): STOP_HIT on the stop in force; a
tighter MIA level crossed while yours holds is one informational MIA_STOP_REACHED notice (no tier: INFO, no sound).
Directional for long and short, options, futures and equity. Fixed clock, mocked server."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest

from orchestrator import alert_budget
from orchestrator.alerts.facts import from_inbox
from trade_tracker.personal_trades import ALERT_CLASS, MIA_STOP_REACHED, PersonalConfig, PersonalTracker
from trade_tracker.storage import TradeRepository
from trade_tracker.tests.test_personal_trades import NOW, Upstream, run, sync, types
from trade_tracker.tests.test_t400_alerts import Up, env, gtt_stop, open_b, poll  # noqa: F401
from trade_tracker.tests.test_t400_alerts import NOW as T400_NOW

STOP_KINDS = ("STOP_HIT", "TRAILING_STOP_HIT")


class GttUpstream(Upstream):
    """test_personal_trades' server (MIA trail apply: 42 -> 54.25 at peak 61) plus the broker GTT read."""

    def __init__(self, gtts):
        super().__init__()
        self.gtts = gtts

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/broker/kite/gtts":
            stamp = (self.clock or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
            return httpx.Response(200, json={"status": "AVAILABLE", "as_of": stamp, "items": self.gtts})
        return super().handler(request)


def gtt(trigger, side="SELL", qty=700, symbol="APLAPOLLO26OCT2140PE", exchange="NFO", product="NRML", token=1):
    return {"id": 5, "status": "active", "type": "single", "exchange": exchange, "tradingsymbol": symbol,
            "instrument_token": token, "legs": [{"exchange": exchange, "tradingsymbol": symbol, "product": product,
                                                 "transaction_type": side, "quantity": qty, "trigger": trigger,
                                                 "price": trigger}]}


def trailed_with_gtt(tmp_path, gtt_trigger):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    upstream = GttUpstream([gtt(gtt_trigger)])
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds = "/api/orchestrator/inbox/personal-events", 0
    tracker = PersonalTracker(repo, cfg, transport=httpx.MockTransport(upstream.handler))
    run(sync(upstream, tracker, NOW))
    upstream.ltp = 61.0                                       # T1 60 reached; MIA trails its stop 42 -> 54.25
    run(sync(upstream, tracker, NOW + timedelta(minutes=5)))
    run(sync(upstream, tracker, NOW + timedelta(minutes=6)))
    assert types(tracker)[-1] == "TRAIL_MOVED"
    item = tracker.positions(NOW + timedelta(minutes=6))["items"][0]
    assert item["level_sources"]["in_force"] == {"stop": gtt_trigger, "source": "BROKER_GTT",
                                                 "label": "your broker GTT stop"}
    return tracker, upstream


def test_a_tighter_mia_trail_crossed_while_your_gtt_stop_holds_is_a_notice_not_a_critical_stop(tmp_path):
    tracker, upstream = trailed_with_gtt(tmp_path, 45.0)
    upstream.ltp = 54.0                                       # through MIA's trail 54.25, above the GTT stop 45
    run(sync(upstream, tracker, NOW + timedelta(minutes=7)))
    run(sync(upstream, tracker, NOW + timedelta(minutes=8)))
    sent = [e["event_type"] for e in upstream.inbox]
    assert not set(STOP_KINDS) & set(sent)                    # old: TRAILING_STOP_HIT (critical) on MIA's trail
    notices = [e for e in upstream.inbox if e["event_type"] == MIA_STOP_REACHED]
    assert len(notices) == 1                                  # once per MIA level, never on every poll
    note = notices[0]
    assert "MIA trail 54.25 crossed; your broker GTT stop 45.0 is the stop in force and still holds" in note["message"]
    assert (note["stop_source"], note["stop_in_force"], note["mia_stop"]) == ("BROKER_GTT", 45.0, 54.25)
    assert note["detail"]["trail"]["initial_stop"] == 42.0
    fact = from_inbox({"event_id": note["event_id"], "status": "ALERT_ONLY", "category": "PERSONAL_TRADE",
                       "source": "TRACKER", "payload": note, "event_at": note["event_timestamp"]},
                      alert_budget.load_config())
    assert fact.severity == alert_budget.INFO and ALERT_CLASS[MIA_STOP_REACHED] == "INFO"   # no tier, no sound

    upstream.ltp = 44.5                                       # now through the stop in force
    run(sync(upstream, tracker, NOW + timedelta(minutes=9)))
    run(sync(upstream, tracker, NOW + timedelta(minutes=10)))
    hits = [e for e in upstream.inbox if e["event_type"] in STOP_KINDS]
    assert len(hits) == 1 and hits[0]["event_type"] == "STOP_HIT"
    assert "at or through your broker GTT stop 45.0" in hits[0]["message"] and hits[0]["stop_source"] == "BROKER_GTT"


def test_a_gtt_stop_tighter_than_mias_fires_the_stop_hit_on_the_gtt_first(env):
    """The T-400 long option: the GTT stop 100 in force, MIA's rule stop 96 farther. The stop in force is hit first and
    the critical alert names it (old: nothing until MIA's 96)."""
    tracker, up = env
    up.gtts = [gtt_stop(100.0, 100.0)]
    open_b(up)
    poll(tracker, up, T400_NOW)
    up.rows[0]["last_price"] = 99.5
    poll(tracker, up, T400_NOW + timedelta(minutes=1))
    hits = [e for e in up.inbox if e["event_type"] in STOP_KINDS]
    assert len(hits) == 1 and "at or through your broker GTT stop 100.0" in hits[0]["message"]
    up.rows[0]["last_price"] = 95.0
    poll(tracker, up, T400_NOW + timedelta(minutes=2))
    assert len([e for e in up.inbox if e["event_type"] in STOP_KINDS]) == 1
    assert MIA_STOP_REACHED not in up.types()                 # after your stop: nothing more


def test_mias_rule_stop_crossed_under_a_farther_gtt_stop_is_not_a_stop_hit(env):
    """The T-400 long option: MIA rule stop 96 (untrailed), the GTT stop 80 in force."""
    tracker, up = env
    up.gtts = [gtt_stop(80.0, 80.0)]
    open_b(up)
    poll(tracker, up, T400_NOW)
    up.rows[0]["last_price"] = 95.0
    poll(tracker, up, T400_NOW + timedelta(minutes=1))
    assert "STOP_HIT" not in up.types()                       # old: STOP_HIT 'the MIA rule stop 96.0'
    note = [e for e in up.inbox if e["event_type"] == MIA_STOP_REACHED][0]
    assert "MIA rule stop 96.0 crossed; your broker GTT stop 80.0 is the stop in force" in note["message"]
    up.rows[0]["last_price"] = 79.0
    poll(tracker, up, T400_NOW + timedelta(minutes=2))
    assert [e for e in up.inbox if e["event_type"] == "STOP_HIT"][0]["message"].count("your broker GTT stop 80.0") == 1


def test_without_your_stop_mias_stop_is_the_stop_in_force_and_alerts_as_before(env):
    tracker, up = env
    open_b(up)
    poll(tracker, up, T400_NOW)
    up.rows[0]["last_price"] = 95.0
    poll(tracker, up, T400_NOW + timedelta(minutes=1))
    hit = [e for e in up.inbox if e["event_type"] == "STOP_HIT"]
    assert len(hit) == 1 and "the MIA rule stop 96.0" in hit[0]["message"] and hit[0]["stop_source"] == "MIA_RULE"
    assert MIA_STOP_REACHED not in up.types()


# ── short positions, futures and equity: the comparison is directional (a short's stop sits above the price) ──

class ShortUp(Up):
    """A SELL position: MIA's rule stop 130 above the 120 entry, targets below; no trailing."""

    def __init__(self, kind, symbol, exchange):
        super().__init__()
        self.kind, self.symbol, self.exchange = kind, symbol, exchange

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/orchestrator/levels":
            return httpx.Response(200, json={
                "status": "AVAILABLE", "label": "MIA rule levels", "stop": 130.0, "targets": [110.0, 100.0, 90.0],
                "method": "test", "config_version": "t", "entry_price": 120.0,
                "trailing": {"mode": "off", "trailing_stop": 130.0, "moved": False, "state": {}},
                "risk": {"rupees_to_stop": 650.0, "reward_risk_t1": 1.0}})
        if request.url.path == "/broker/kite/trade-journal":
            return httpx.Response(200, json={"status": "AVAILABLE", "items": self.fills})
        return super().handler(request)

    def short_row(self, ltp):
        return {"tradingsymbol": self.symbol, "exchange": self.exchange, "instrument_token": 7, "product": "MIS",
                "quantity": -65, "overnight_quantity": 0, "average_price": 120.0, "last_price": ltp,
                "kind": self.kind, "underlying": "STKX", "expiry": "2026-10-27" if self.kind == "FUTURE" else None,
                "strike": None, "option_type": None, "lot_size": 65 if self.kind == "FUTURE" else 1,
                "lots": 1 if self.kind == "FUTURE" else None, "realised": None}


@pytest.mark.parametrize("kind,symbol,exchange", [("FUTURE", "STKX26OCTFUT", "NFO"), ("EQUITY", "STKX", "NSE")])
def test_a_short_positions_stop_alert_is_on_its_gtt_stop_in_force_above_the_price(tmp_path, kind, symbol, exchange):
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    up = ShortUp(kind, symbol, exchange)
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds = "/api/orchestrator/inbox/personal-events", 0
    tracker = PersonalTracker(repo, cfg, transport=httpx.MockTransport(up.handler))
    up.gtts = [gtt(140.0, side="BUY", qty=65, symbol=symbol, exchange=exchange, product="MIS", token=7)]
    up.rows = [up.short_row(121.0)]
    up.fills = [{"trade_id": "s1", "order_id": "s1", "symbol": symbol, "exchange": exchange, "product": "MIS",
                 "side": "SELL", "quantity": 65, "price": 120.0,
                 "at": (T400_NOW - timedelta(minutes=5)).astimezone(timezone.utc).isoformat()}]
    poll(tracker, up, T400_NOW)
    item = tracker.positions(T400_NOW)["items"][0]
    assert item["side"] == "SELL" and item["level_sources"]["in_force"]["source"] == "BROKER_GTT"
    assert item["level_sources"]["in_force"]["stop"] == 140.0
    up.rows = [up.short_row(131.0)]                           # above MIA's 130, below the GTT stop 140
    poll(tracker, up, T400_NOW + timedelta(minutes=1))
    assert "STOP_HIT" not in up.types()                       # old: STOP_HIT on MIA's 130
    assert up.types().count(MIA_STOP_REACHED) == 1
    up.rows = [up.short_row(119.0)]                           # back below: nothing more
    poll(tracker, up, T400_NOW + timedelta(minutes=2))
    assert "STOP_HIT" not in up.types()
    up.rows = [up.short_row(141.0)]                           # through the stop in force (above it, a short)
    poll(tracker, up, T400_NOW + timedelta(minutes=3))
    hits = [e for e in up.inbox if e["event_type"] == "STOP_HIT"]
    assert len(hits) == 1 and "at or through your broker GTT stop 140.0" in hits[0]["message"]
