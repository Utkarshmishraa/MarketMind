"""Alert-flow audit 9 Oct 2026 (docs/reviews/2026-10/alert-flow-audit-2026-10-09.md): nothing the user must see is
pushed off the desk by our own plumbing. SIMULATED rows only; no Kite, no orders."""
from __future__ import annotations

from orchestrator.tests.test_monitor_links import DAY, at, build, env  # noqa: F401 - env is a fixture


def _personal(store, event_id: str, event_type: str, when: str) -> None:
    store.inbox.accept(event_id=event_id, source="TRACKER", category="PERSONAL_TRADE",
                       title=f"{event_type} · X26OCT100CE (personal)", message=f"{event_type} SIMULATED",
                       payload={"event_type": event_type, "position_id": "p1", "tradingsymbol": "X26OCT100CE"},
                       symbol="X", event_at=at(when).isoformat(), status="ALERT_ONLY")


def _notice(store, n: int, when: str) -> None:
    store.inbox.accept(event_id=f"notice-{n}", source="IDEAS", category="OPTION_IDEA",
                       title=f"IDEA WITHDRAWN · S{n}", message="SIMULATED notice",
                       payload={"event_type": "IDEA_WITHDRAWN", "idea_id": f"i{n}"}, symbol=f"S{n}",
                       event_at=at(when).isoformat(), status="ALERT_ONLY")


def test_a_flood_of_idea_notices_never_pushes_a_stop_hit_on_a_held_position_off_the_feed(env):  # noqa: F811
    store, _ = env
    _personal(store, "stop-1", "STOP_HIT", "10:00")
    for n in range(45):                                    # 45 newer notices about ideas nobody holds (feed size 30)
        _notice(store, n, f"10:{10 + n % 40:02d}")
    alerts = build(store, "11:00")["alerts"]
    ids = [a["event_id"] for a in alerts]
    assert "stop-1" in ids                                 # old feed: the newest 30 of everything, the stop was gone
    stop = next(a for a in alerts if a["event_id"] == "stop-1")
    assert stop["tier"] == "critical"
    assert len([i for i in ids if i.startswith("notice-")]) == 30   # the other rows keep their own size


def test_an_old_critical_alert_of_today_survives_many_newer_personal_rows(env):  # noqa: F811
    store, _ = env
    _personal(store, "stop-early", "STOP_HIT", "09:40")
    for n in range(40):
        _personal(store, f"opened-{n}", "PERSONAL_OPENED", f"10:{n:02d}")
    ids = [a["event_id"] for a in build(store, "11:00")["alerts"]]
    assert "stop-early" in ids


def test_an_action_alert_on_a_held_position_is_not_pushed_out_by_newer_idea_notices(env):  # noqa: F811
    store, _ = env
    _personal(store, "t1-held", "TARGET_1_HIT", "10:00")
    for n in range(45):
        _notice(store, n, f"10:{10 + n % 40:02d}")
    assert "t1-held" in [a["event_id"] for a in build(store, "11:00")["alerts"]]


def test_monitor_lists_each_kept_out_entry_with_its_rule_not_only_counts(env, monkeypatch):  # noqa: F811
    from orchestrator import aiad_validation
    from orchestrator.ideas.policy import apply_staged_budget
    from orchestrator.tests.test_silenced_visibility import SECTORS, four_ideas, staged_params
    store, _ = env
    monkeypatch.setattr(aiad_validation, "submit_idea", lambda *a, **k: None)
    ideas = four_ideas()
    apply_staged_budget(ideas, staged_params(2), SECTORS)   # test-local copy with the old count limits ON
    store.save_ideas(ideas)
    silenced = build(store, "11:30")["silenced"]
    items = silenced["items"]
    assert len(items) == silenced["total"] == 4
    assert [i["at"][11:16] for i in items] == ["11:05", "10:50", "10:20", "10:05"]       # newest first
    assert {i["reason"] for i in items} == {"window", "sector", "session_budget"}
    assert all(i["label"] and i["type"] == "IDEA" and i["segment"] == "FNO" for i in items)


# ── slow-pass work order (8 Oct live: equity NEW_IDEA p50 2 h after its bar close) ────────────────────────────────────

def test_equity_shortfall_marks_symbols_at_beyond_or_near_a_trigger_only():
    from orchestrator.ideas.service import equity_shortfall
    levels = {"UP": [("BUY", 100.0, 4.0)], "NEAR": [("BUY", 100.0, 4.0)], "FAR": [("BUY", 100.0, 4.0)],
              "DOWN": [("SELL", 50.0, 2.0)], "NOSETUP": [], "NOQUOTE": [("BUY", 10.0, 1.0)]}
    prices = {"UP": 101.0, "NEAR": 99.5, "FAR": 90.0, "DOWN": 49.0, "NOSETUP": 5.0}
    short = equity_shortfall(levels, prices)
    assert short == {"UP": -0.25, "NEAR": 0.125, "FAR": 2.5, "DOWN": -0.5}     # no setup / no quote: left out
    assert {s for s, d in short.items() if d <= 0.25} == {"UP", "NEAR", "DOWN"}


def test_slow_pass_visits_a_triggered_watchlist_symbol_before_older_unseen_ones(tmp_path, monkeypatch):
    import asyncio
    from datetime import timezone
    from orchestrator.ideas.service import PassTuning
    from orchestrator.tests.fake_kite import SESSION, at_ist, build_service
    service, kite, names = build_service(tmp_path, symbols=12, watch=8, scale=100.0, monkeypatch=monkeypatch)
    service.tuning = PassTuning(fast_budget_s=30.0, slow_budget_s=30.0, cycle_sleep_s=1.0, quote_screen=True)
    late = names[7]                                             # alphabetically last of the watchlist
    service._equity_triggers = {n: ([("BUY", 100.0, 1.0)] if n == late else []) for n in names}
    monkeypatch.setattr(service, "_reset_day", lambda today: None)   # keep the planted setups for this pass
    order: list[int] = []
    real = service._prefetch

    async def spy(requests, now, urgent, deadline):
        order.extend(token for token, interval, _ in requests if interval == "15m")
        return await real(requests, now, urgent, deadline)
    monkeypatch.setattr(service, "_prefetch", spy)
    asyncio.run(service.slow_pass(at_ist(SESSION, "10:00").astimezone(timezone.utc)))
    tokens, _ = asyncio.run(service.catalogue())
    assert order and order[0] == tokens[late]                  # old order: least recently seen, then by name (last)
