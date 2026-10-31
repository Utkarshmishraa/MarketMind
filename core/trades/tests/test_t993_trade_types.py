"""T-993 parts 3 and 5 (owner 17 Oct 2026; finding T-981 on his own trades): on Trades > History > Performance,

* part 3: the trade types that have lost him money over a lookback (guardrails.yaml losing_types_lookback_days,
  UNCALIBRATED): thin contracts (the liquidity band the order record already gives, trades.order_history) and own calls
  (the recorded idea match, T-2512), his record each, only types with a net below zero; an idea taken before it
  triggered cannot be told from the stored data and is said so;
* part 5: the alert trades vs own calls scoreboard inside "Results by idea type": the same groups as by_idea_type summed
  (trades, wins, win rate, net, net per trade), the one P&L basis.

Before this round analytics had no losing_types, by_idea_type had no scoreboard, order_history had no leg_band and the
config had no lookback: every test here fails on that code. Fixed dates, SIMULATED legs, no Kite. Advisory facts only
(D-006): nothing here blocks, sizes or advises."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from trades import analytics, analytics_router, order_history
from trades.personal_rules import advisory_limits
from trades.personal_trades import PersonalTracker

UTC = timezone.utc
TODAY = date(2026, 10, 30)
NOW = datetime(2026, 10, 30, 12, tzinfo=UTC)


def _closed(leg_id: str, net: float | None, day: date = TODAY) -> dict:
    exit_at = datetime(day.year, day.month, day.day, 5, 35, tzinfo=UTC)
    return {"id": leg_id, "tradingsymbol": "NIFTY26NOV24500CE", "entry_at": (exit_at - timedelta(hours=1)).isoformat(),
            "exit_at": exit_at.isoformat(), "net_pnl": net, "gross_pnl": net, "costs": {"total": 40.0}, "side": "BUY",
            "kind": "OPTION"}


IDEA = {"state": "IDEA", "idea_type": "ORB_BREAKOUT"}
OWN = {"state": "OWN_CALL", "idea_type": None}


def _report(rows, matches, bands, lookback=60, period="month"):
    start, end = analytics.period_bounds(period, TODAY)
    return analytics.report(rows, start, end, period, "net", NOW, idea_matches=matches, bands=bands,
                            losing_lookback_days=lookback)


# ── part 3: trade types with a losing record ──────────────────────────────────────────────────────────────────────

def test_lists_thin_contracts_and_own_calls_with_a_losing_record_over_the_lookback():
    rows = [_closed("own1", -1500.0), _closed("own2", 400.0), _closed("own3", -800.0, TODAY - timedelta(days=40)),
            _closed("thin1", -600.0), _closed("thin2", -300.0), _closed("liq", 2000.0),
            _closed("old", -9000.0, TODAY - timedelta(days=61)),        # outside the 60-day lookback
            _closed("unpriced", None)]
    matches = {"own1": OWN, "own2": OWN, "own3": OWN, "thin1": IDEA, "thin2": OWN, "liq": IDEA, "old": OWN,
               "unpriced": OWN}
    bands = {"thin1": "THIN", "thin2": "THIN", "liq": "LIQUID", "old": "THIN"}
    body = _report(rows, matches, bands)["losing_types"]
    assert body["state"] == "OK" and body["lookback_days"] == 60 and body["from"] == "2026-08-31"
    assert body["rows"] == [
        {"type": "OWN_CALL", "trades": 5, "priced": 4, "wins": 1, "losses": 3, "net_pnl": -2200.0, "n_unpriced": 1},
        {"type": "THIN", "trades": 2, "priced": 2, "wins": 0, "losses": 2, "net_pnl": -900.0, "n_unpriced": 0}]
    assert body["band_unknown"] == 4          # own1, own2, own3, unpriced: no order record, never counted as thin
    assert body["not_checked"] == 0 and body["trades"] == 7
    assert [n["type"] for n in body["not_told"]] == ["BEFORE_TRIGGER"]
    # the period's own figures are untouched by the lookback rows (month = October only)
    assert _report(rows, matches, bands)["coverage"]["trades"] == 6


def test_a_type_with_a_net_at_or_above_zero_is_not_listed_and_a_not_checked_trade_is_neither_type():
    rows = [_closed("own", 500.0), _closed("thin", 0.0), _closed("new", -700.0)]
    body = _report(rows, {"own": OWN, "thin": IDEA}, {"thin": "THIN"})["losing_types"]
    assert body["rows"] == [] and body["state"] == "OK"
    assert body["not_checked"] == 1, "a trade with no recorded match is never an own call"


def test_an_unreadable_lookback_says_so_never_a_guess():
    body = _report([_closed("own", -500.0)], {"own": OWN}, {}, lookback=None)["losing_types"]
    assert body["state"] == "UNAVAILABLE" and body["rows"] == [] and "losing_types_lookback_days" in body["reason"]


def test_leg_band_is_the_entry_orders_band_and_unknown_without_an_order_record():
    def fact(band):
        return {"liquidity": {"band": band}}
    assert order_history.leg_band({"status": "AVAILABLE", "entries": [fact("THIN")], "exits": [fact("LIQUID")]}) == "THIN"
    assert order_history.leg_band({"status": "AVAILABLE", "entries": [fact("UNKNOWN")], "exits": [fact("LIQUID")]}) == "LIQUID"
    assert order_history.leg_band({"status": "UNAVAILABLE", "entries": [], "exits": []}) == "UNKNOWN"
    assert order_history.leg_band(None) == "UNKNOWN"


def test_the_lookback_is_the_one_config_value():
    assert advisory_limits()["losing_types_lookback_days"] == 60.0


def test_analytics_route_reads_back_over_the_lookback_with_bands_and_matches(tmp_path, monkeypatch):
    from trades.storage import TradeRepository
    from trades.personal_trades import PersonalConfig
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    t = PersonalTracker(repo, PersonalConfig())
    t.initialize()
    with repo.connect() as conn:
        for pid, state in (("a", "OWN_CALL"), ("b", "OWN_CALL")):
            conn.execute("INSERT INTO personal_idea_match (position_id, state, idea_id, idea_type, shown_at, entry_at, "
                         "basis, window_minutes, matched_at) VALUES (?,?,?,?,?,?,?,?,?)",
                         (pid, state, None, None, None, None, "RULE", 60.0, NOW.isoformat()))
    asked = []
    thin = {"status": "AVAILABLE", "entries": [{"liquidity": {"band": "THIN"}}], "exits": []}

    def closed(start, end):
        asked.append((start, end))
        return {"items": [{**_closed("a", -400.0), "execution": thin},
                          {**_closed("b", -100.0, TODAY - timedelta(days=45)), "execution": thin}]}
    monkeypatch.setattr(t, "closed_trades", closed)
    monkeypatch.setattr(PersonalTracker, "_adv_limits", {"losing_types_lookback_days": 60.0})
    body = analytics_router.compute(t, "today", now=NOW)
    assert asked == [(TODAY - timedelta(days=60), TODAY)], "one read reaching back over the lookback"
    assert body["coverage"]["trades"] == 1, "the period (today) keeps its own trades"
    assert {r["type"]: (r["trades"], r["net_pnl"]) for r in body["losing_types"]["rows"]} == \
        {"OWN_CALL": (2, -500.0), "THIN": (2, -500.0)}


# ── part 5: the ideas vs own calls scoreboard ─────────────────────────────────────────────────────────────────────

def test_scoreboard_sums_the_idea_type_groups_on_the_one_basis():
    rows = [_closed("a", 1200.0), _closed("b", -300.0), _closed("c", 500.0), _closed("d", -900.0),
            _closed("e", None), _closed("f", 50.0), _closed("g", 100.0)]
    matches = {"a": IDEA, "b": IDEA, "c": {"state": "IDEA", "idea_type": "VWAP_RECLAIM"}, "d": OWN, "e": OWN, "g": OWN}
    body = _report(rows, matches, {}, period="today")["by_idea_type"]
    assert body["scoreboard"] == [
        {"kind": "IDEA", "trades": 3, "priced": 3, "wins": 2, "losses": 1, "net_pnl": 1400.0, "n_unpriced": 0,
         "win_rate_pct": 66.7, "avg_net": 466.67},
        {"kind": "OWN_CALL", "trades": 3, "priced": 2, "wins": 1, "losses": 1, "net_pnl": -800.0, "n_unpriced": 1,
         "win_rate_pct": 50.0, "avg_net": -400.0}]
    # the same groups as the per-type rows: no second matching
    ideas = [r for r in body["rows"] if r["kind"] == "IDEA"]
    assert sum(r["trades"] for r in ideas) == body["scoreboard"][0]["trades"]
    assert sum(r["net_pnl"] for r in ideas) == body["scoreboard"][0]["net_pnl"]
    assert body["not_checked"] == 1      # f: never counted on either side


def test_scoreboard_with_no_trades_on_a_side_is_unknown_never_zero():
    body = _report([_closed("a", 300.0)], {"a": IDEA}, {}, period="today")["by_idea_type"]
    own = body["scoreboard"][1]
    assert own == {"kind": "OWN_CALL", "trades": 0, "priced": 0, "wins": 0, "losses": 0, "net_pnl": None,
                   "n_unpriced": 0, "win_rate_pct": None, "avg_net": None}
