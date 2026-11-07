"""T-2002 (live 26 Oct 2026: 60 of 92 shown alerts were LIQUIDITY_WORSENED; IREDA26NOV105CE re-fired 10 times on a
2.48% spread around the 2% limit). A leg whose thin read the user was already told re-opens LIQUIDITY_WORSENED only on
a material step (alerts.yaml liquidity_hysteresis.refire_step), and a leg whose idea was THIN when shown (said in the
buy's ENTRY_AGAINST_EVIDENCE, T-2001) opens none for the same thin read. SIMULATED quotes, fixed clock, no Kite."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ideas.alert_history import default_source
from ideas.alerts import service
from ideas.alerts.facts import LIQUIDITY_WORSENED
from ideas.ideas.store import IdeaStore

UTC = timezone.utc
T0 = datetime(2026, 10, 26, 4, 0, tzinfo=UTC)   # 09:30 IST, SIMULATED
DAY = "2026-10-26"
LIMITS = {"max_spread_pct": 2.0, "min_volume_lots": 100, "min_oi_lots": 250}


def _quote(spread: float, at_: datetime, bid: float = 9.9) -> dict:
    thin = spread > LIMITS["max_spread_pct"]
    return {"verdict": "THIN" if thin else "OK", "bid": bid, "ask": bid * (1 + spread / 100), "spread_pct": spread,
            "volume_lots": 900, "oi_lots": 900, "limits": LIMITS, "as_of": at_.isoformat(),
            "reasons": [f"Bid-ask spread: spread {spread}% vs maximum 2%"] if thin else []}


def _leg(pos: str, spread: float, at_: datetime) -> dict:
    return {"subject": f"pos:{pos}", "position_id": pos, "tradingsymbol": "IREDA26NOV105CE", "fresh": True, "age_s": 3.0,
            "quote": _quote(spread, at_), "title": "SIMULATED IREDA NOV 105 CE"}


def _store(tmp_path) -> IdeaStore:
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    return store


def _worsened(store: IdeaStore, pos: str) -> list[dict]:
    with store.connect() as conn:
        return [a for a in service.read(conn, open_only=False, day=DAY, now=T0 + timedelta(hours=6))
                if a["kind"] == LIQUIDITY_WORSENED and a["subject"] == f"pos:{pos}"]


def test_a_spread_flapping_around_the_limit_alerts_once_until_a_material_step(tmp_path):
    store = _store(tmp_path)
    for n in range(30):   # T-3201: past the hard-to-exit line (2 x the 2% limit): 4.96% / 1.5% every 10 minutes for 5 hours (old code: a re-fire after every cooldown)
        at_ = T0 + timedelta(minutes=10 * n)
        with store.connect() as conn:
            service.report_liquidity_in(conn, [_leg("P1", 4.96 if n % 2 == 0 else 1.5, at_)], at_)
    (alert,) = _worsened(store, "P1")
    assert alert["fire_no"] == 1
    history = [h for h in default_source(store)(DAY) if h["event_type"] == LIQUIDITY_WORSENED]
    assert len(history) == 1
    at_ = T0 + timedelta(minutes=310)   # +50% of the told 4.96% spread: a material step re-fires
    with store.connect() as conn:
        service.report_liquidity_in(conn, [_leg("P1", 7.6, at_)], at_)
    (alert,) = _worsened(store, "P1")
    assert alert["fire_no"] == 2


def test_a_leg_whose_idea_was_thin_when_shown_is_not_told_again(tmp_path):
    store = _store(tmp_path)
    item = {"event_id": "e2", "category": "OPTION_IDEA", "payload": {"idea_id": "i2", "event_type": "IDEA"}}
    contract = {"tradingsymbol": "IREDA26NOV105CE", "instrument_token": 7, "exchange": "NFO", "underlying": "IREDA"}
    link = store.create_link(item, {"contract": contract}, T0.isoformat(), (T0 + timedelta(hours=6)).isoformat(), DAY)
    store.transition_link(link["link_id"], "ENTERED", only_from=("WAITING_ENTRY",), basis="AUTO_SYMBOL",
                          position_id="P2", at=T0.isoformat(), reason="auto", by="auto-link")
    with store.connect() as conn:
        conn.execute("INSERT INTO idea_alert_snapshots (event_id, idea_id, mode, first_shown_at, spread_pct,"
                     " quote_verdict) VALUES ('s2','i2','LIVE',?,4.96,'THIN')", (T0.isoformat(),))
        service.report_liquidity_in(conn, [_leg("P2", 5.0, T0 + timedelta(minutes=1))], T0 + timedelta(minutes=1))
    assert _worsened(store, "P2") == []
    at_ = T0 + timedelta(minutes=2)
    with store.connect() as conn:
        service.report_liquidity_in(conn, [_leg("P2", 8.0, at_)], at_)
    assert [a["fire_no"] for a in _worsened(store, "P2")] == [1]


def test_a_leg_never_told_still_alerts_at_once(tmp_path):
    store = _store(tmp_path)
    with store.connect() as conn:
        service.report_liquidity_in(conn, [_leg("P3", 4.5, T0)], T0)
    assert [a["fire_no"] for a in _worsened(store, "P3")] == [1]
