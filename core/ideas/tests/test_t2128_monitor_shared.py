"""T-2128 / T-2131: GET /monitor sends market-wide facts once (ideas/ideas/monitor_shared.py).

Old code: every queue card carried its own copy of the India VIX block, the option_quality limits, the risk config
stamp, the backtest build stamp and each calendar event of its window; these tests fail on it (no body.shared, the
copies still on every card). Rows are SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import copy

from ideas.ideas import monitor_shared, read_views
from ideas.tests.test_t566_monitor_desk_diet import joined

VIX = {"state": "OK", "close": 12.5, "session": "2026-10-28", "change_pct": -1.2, "percentile_1y": 20.0, "n": 250,
       "basis": "previous completed session's close", "label": "context only"}
LIMITS = {"max_spread_pct": 2.0, "min_volume_lots": 100.0, "min_oi_lots": 250.0}
RBI = {"kind": "RBI_POLICY", "date": "2026-10-30", "label": "RBI MPC policy decision", "symbol": None,
       "sources": ["rbi_mpc"], "source_url": "https://www.rbi.org.in/"}


def card(n: int, **extra) -> dict:
    results = {"kind": "RESULTS", "date": "2026-10-31", "label": "Financial results", "symbol": f"S{n}",
               "sources": ["nse_event_calendar"], "source_url": "https://www.nseindia.com/"}
    return {"event_id": f"e{n}", "vix": copy.deepcopy(VIX),
            "liquidity": {"verdict": "OK", "bid": 10.0 + n, "limits": dict(LIMITS)},
            "risk_gate": {"verdict": "PASS", "checks": [], "config_source": {"file": "config/risk.yaml", "version": "v1"}},
            "event_check": {"flag": "RBI_POLICY", "state": "EVENT", "detail": "RBI on 30 Oct",
                            "events": [copy.deepcopy(RBI), results]}, **extra}


def body(rows: list[dict], watch: list[dict] | None = None) -> dict:
    return {"mode": "LIVE", "queue": {"items": rows, "blocked": [], "watch": watch or []}}


def test_market_wide_facts_are_sent_once_and_join_back_exactly():
    rows = [card(n) for n in range(3)]
    before = copy.deepcopy(body(rows))
    out = monitor_shared.share(copy.deepcopy(before))
    facts = out["shared"]["facts"]
    assert facts["vix"] == {"path": [], "key": "vix", "value": VIX}
    assert facts["liquidity_limits"]["value"] == LIMITS and facts["risk_config"]["value"]["version"] == "v1"
    for row in out["queue"]["items"]:
        assert "vix" not in row and "limits" not in row["liquidity"] and "config_source" not in row["risk_gate"]
        assert row["event_check"]["events"][0] == "RBI_POLICY|2026-10-30|"          # the RBI day: one table entry
    assert len(out["shared"]["events"]) == 4                                      # 1 RBI + 3 own results
    assert joined(out) == {**before, "queue": before["queue"]}                    # nothing lost, nothing added


def test_a_card_with_its_own_value_keeps_it_and_a_card_without_the_fact_never_borrows_it():
    odd = card(2)
    odd["liquidity"]["limits"] = {"max_spread_pct": 5.0}
    bare = {"event_id": "w1", "liquidity": {"verdict": "NO_QUOTE"}}               # never had limits or vix
    out = monitor_shared.share(body([card(0), card(1), odd], watch=[bare]))
    items = out["queue"]["items"]
    assert items[2]["liquidity"]["limits"] == {"max_spread_pct": 5.0}
    assert out["queue"]["watch"][0]["vix"] is None and out["queue"]["watch"][0]["liquidity"]["limits"] is None
    back = joined(out)
    assert back["queue"]["watch"][0]["vix"] is None and back["queue"]["items"][0]["liquidity"]["limits"] == LIMITS


def test_a_fact_only_one_card_carries_stays_on_the_card():
    out = monitor_shared.share(body([card(0), {"event_id": "e9"}]))
    assert "vix" not in out["shared"]["facts"] and out["queue"]["items"][0]["vix"] == VIX


def test_shape_monitor_shares_on_the_default_and_desk_views_and_never_changes_the_build():
    result = body([card(0), card(1)])
    kept = copy.deepcopy(result)
    for view in (None, "desk"):
        shaped = read_views.shape_monitor(result, view)
        assert shaped["shared"]["facts"]["vix"]["value"] == VIX, view
        assert all("vix" not in r for r in shaped["queue"]["items"]), view
    assert result == kept                                                         # the build is shared by every view
    assert "shared" not in read_views.shape_monitor(result, "alerts")


def test_a_backtest_verdict_two_cards_carry_is_sent_once_and_a_cards_own_stays():
    """D-013 put a backtest chip on every card (~240 B each, the same for a family): old code repeated it per card."""
    family = {"text": "Backtest: no past evidence (X is UNPROVEN) — advisory, not a block", "tone": "warn",
              "grade": "NOT TESTED", "n": None}
    own = {"text": "Backtest (managed exit): makes ₹120 / lot after costs (88 past trades) — advisory", "tone": "good",
           "grade": "SMALL EDGE", "n": 88}
    rows = [card(0, backtest_advisory=dict(family)), card(1, backtest_advisory=dict(family)),
            card(2, backtest_advisory=dict(own)), card(3)]
    before = copy.deepcopy(body(rows))
    out = monitor_shared.share(copy.deepcopy(before))
    items = out["queue"]["items"]
    assert out["shared"]["advisories"] == {"a0": family}
    assert items[0]["backtest_advisory"] == items[1]["backtest_advisory"] == "a0"
    assert items[2]["backtest_advisory"] == own and "backtest_advisory" not in items[3]
    assert joined(out) == {**before, "queue": before["queue"]}
