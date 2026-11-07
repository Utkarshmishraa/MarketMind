"""Owner 7 Nov 2026 ("have some mechanism in place to control the flow but dont block them all"; quant review 7 Nov, findings 1, 6, 7).

One alert per stock and side for the named setups, each signal kept whole; each live row runs what was tested or says it does not; a plain weight on
every row. Old code: every row's signal was its own alert and sound, late-day and strong trend read FINNIFTY and MIDCPNIFTY, strong trend closed the
same day, evidence lines left out the after-decay figure, no row said its weight. Mocked data, fixed clock; nothing reads the network."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from ideas import alert_budget
from ideas.alerts import service, signal_groups as sg
from ideas.alerts.model import Fact
from ideas.ideas import my_strategies as my
from ideas.ideas.store import IdeaStore
from ideas.tests.test_signal_router import cfg_file, no_gate_block  # noqa: F401 - fixtures
from ideas.tests.test_t3144_my_strategies import REAL, at, make, route_signal, strategy_raw

DAY = date(2026, 11, 3)
CFG = {"window_seconds": 1800}
CARDS = Path(__file__).resolve().parents[2] / "backtest" / "setup_cards.json"
ALERTS = Path(__file__).resolve().parents[2] / "config" / "alerts.yaml"


@pytest.fixture
def store(tmp_path):
    live = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    live.initialize()
    return live


def fact(n: int, when: datetime, *, symbol="RELIANCE", side="CE", family=None, setup=True) -> Fact:
    family = family or f"MY_ROW_{n}"
    return Fact(kind="NEW_IDEA", subject=f"idea:{n}", severity="action", producer="IDEAS:OPTION_IDEA", producer_ref=f"ref{n}", at=when, entry=True, symbol=symbol,
                tradingsymbol=f"{symbol}26NOV1400{side}", idea_id=str(n), category="OPTION_IDEA",
                detail={"setup": {"family": family, "name": f"Row {n}", "weight": f"Weight {n}"}} if setup else {})


def fire(live, f: Fact, cfg=CFG) -> dict:
    with live.connect() as conn:
        service.report_in(conn, service.grouped(conn, f, f.at, cfg), f.at)
        return json.loads(service.get(conn, f.alert_id)["detail_json"]).get(sg.KEY) or {}


def lead_setups(live, f: Fact) -> list[str]:
    with live.connect() as conn:
        return [s["name"] for s in json.loads(service.get(conn, f.alert_id)["detail_json"])[sg.KEY]["setups"]]


def test_rows_on_one_stock_and_side_inside_the_window_are_one_alert_that_lists_them(store):
    first, second, third = fact(1, at(DAY, "10:00")), fact(2, at(DAY, "10:15")), fact(3, at(DAY, "10:30"))
    a = fire(store, first)
    b = fire(store, second)
    c = fire(store, third)
    assert a["lead"] is True and b["lead"] is False and c["lead"] is False and a["id"] == b["id"] == c["id"]
    assert b["into"] == first.alert_id
    assert lead_setups(store, first) == ["Row 1", "Row 2", "Row 3"]   # updated in place


def test_a_joining_row_never_fires_the_first_alert_again_and_leaves_an_audit_row(store):
    first = fact(1, at(DAY, "10:00"))
    fire(store, first)
    with store.connect() as conn:
        service.record_ack(conn, first.alert_id, "ACK", symbol="RELIANCE", kind="NEW_IDEA", by="owner", source="test", now=first.at)
        before = dict(service.get(conn, first.alert_id))
    fire(store, fact(2, at(DAY, "10:15")))
    with store.connect() as conn:
        after = dict(service.get(conn, first.alert_id))
        actions = [r[0] for r in conn.execute("SELECT action FROM alert_events WHERE alert_id=? ORDER BY id", (first.alert_id,))]
    assert (after["fire_no"], after["fired_at"], after["state"]) == (before["fire_no"], before["fired_at"], before["state"])
    assert sg.JOINED in actions


def test_the_other_side_another_stock_and_after_the_window_open_their_own_alert(store):
    first = fact(1, at(DAY, "10:00"))
    fire(store, first)
    assert fire(store, fact(2, at(DAY, "10:15"), side="PE"))["lead"] is True
    assert fire(store, fact(3, at(DAY, "10:15"), symbol="SBIN"))["lead"] is True
    assert fire(store, fact(4, at(DAY, "10:30")))["lead"] is False                 # exactly the window: still in
    assert fire(store, fact(5, at(DAY, "10:30") + timedelta(seconds=1)))["lead"] is True
    assert lead_setups(store, first) == ["Row 1", "Row 4"]


def test_every_signal_keeps_its_own_alert_record_and_a_repeat_changes_nothing(store):
    first, second = fact(1, at(DAY, "10:00")), fact(2, at(DAY, "10:15"))
    fire(store, first)
    fire(store, second)
    fire(store, second)
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 2
    assert lead_setups(store, first) == ["Row 1", "Row 2"]


def test_no_valid_block_or_an_idea_of_another_kind_stays_as_it_was(store):
    with store.connect() as conn:
        plain = fact(1, at(DAY, "10:00"))
        assert service.grouped(conn, plain, plain.at, None) is plain
        other = fact(2, at(DAY, "10:00"), setup=False)
        assert service.grouped(conn, other, other.at, CFG) is other


def test_the_window_comes_from_the_file_and_a_bad_block_costs_the_grouping_only():
    raw = yaml.safe_load(ALERTS.read_text(encoding="utf-8"))
    assert alert_budget._signal_groups(raw) == {"window_seconds": raw["signal_groups"]["window_seconds"]}
    assert alert_budget._signal_groups({}) is None
    assert alert_budget._signal_groups({"signal_groups": {"window_seconds": -1}}) is None
    assert alert_budget.load_config()["signal_groups"]["window_seconds"] > 0
    assert "UNCALIBRATED" in ALERTS.read_text(encoding="utf-8").split("signal_groups:")[1].split("grouping:")[0]


def test_clearing_the_one_alert_clears_what_is_folded_under_it_and_history_keeps_all(store):
    first, second = fact(1, at(DAY, "10:00")), fact(2, at(DAY, "10:15"))
    fire(store, first)
    fire(store, second)
    fire(store, fact(3, at(DAY, "10:15"), symbol="SBIN"))
    with store.connect() as conn:
        out = service.dismiss(conn, [first.alert_id], now=at(DAY, "10:20"))
        states = {r[0]: r[1] for r in conn.execute("SELECT idea_id, resolve_reason FROM alerts")}
    assert set(out["dismissed"]) == {first.alert_id, second.alert_id}
    assert states == {"1": "DISMISSED", "2": "DISMISSED", "3": None}


def feed_row(f: Fact, store) -> dict:
    with store.connect() as conn:
        return {"alert_key": f.alert_id, "event_at": f.at.isoformat(), "alert_detail": json.loads(service.get(conn, f.alert_id)["detail_json"])}


def test_the_feed_row_says_who_speaks_for_the_group_and_a_joined_row_is_marked(store):
    first, second = fact(1, at(DAY, "10:00")), fact(2, at(DAY, "10:15"))
    fire(store, first)
    fire(store, second)
    rows = [feed_row(first, store), feed_row(second, store)]
    sg.stamp_feed(rows)
    assert rows[0]["signal_group"]["head"] is True and rows[0]["signal_group"]["joined"] is False
    assert [s["name"] for s in rows[0]["signal_group"]["setups"]] == ["Row 1", "Row 2"] and rows[0]["signal_group"]["setups"][0]["weight"] == "Weight 1"
    assert rows[1]["signal_group"] == {"id": rows[0]["signal_group"]["id"], "joined": True}


def test_with_the_first_alert_gone_the_earliest_speaks_quietly_and_lists_what_is_open(store):
    first, second, third = fact(1, at(DAY, "10:00")), fact(2, at(DAY, "10:15")), fact(3, at(DAY, "10:20"))
    for f in (first, second, third):
        fire(store, f)
    rows = [feed_row(third, store), feed_row(second, store)]   # the first alert has left the feed
    sg.stamp_feed(rows)
    assert rows[1]["signal_group"]["head"] is True and rows[1]["signal_group"]["joined"] is True
    assert {s["name"] for s in rows[1]["signal_group"]["setups"]} == {"Row 2", "Row 3"}


@pytest.fixture
def two_rows(tmp_path, monkeypatch):
    path = tmp_path / "my.yaml"
    data = yaml.safe_load(REAL.read_text(encoding="utf-8"))
    data["strategies"] = [strategy_raw(weight="One month only"), strategy_raw(family="MY_OTHER", name="Other cross", weight="Lost after time decay")]
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    monkeypatch.setenv(my.CONFIG_ENV, str(path))
    return path


def test_through_the_route_two_rows_stay_two_ideas_of_their_own_families_with_one_alert_speaking(tmp_path, cfg_file, no_gate_block, two_rows, monkeypatch):  # noqa: F811
    h = make(tmp_path, cfg_file, monkeypatch, at(date(2026, 10, 6), "10:31"))
    assert asyncio.run(h.accept(route_signal()))["status"] == "accepted"
    assert asyncio.run(h.accept(route_signal(family="MY_OTHER", signal_id="cd" * 16)))["status"] == "accepted"
    assert sorted(i["family"] for i in h.live.ideas(limit=5)) == ["MY_OTHER", "MY_TEST"]   # the forward record is per idea, so per row
    assert len(h.inbox()) == 2
    with h.live.connect() as conn:
        views = service.read(conn, open_only=False, day="2026-10-06", now=at(date(2026, 10, 6), "10:32"))
    assert len(views) == 2
    groups = {v["detail"]["setup"]["family"]: v["detail"][sg.KEY] for v in views}
    assert groups["MY_TEST"]["lead"] is True and groups["MY_OTHER"]["lead"] is False
    assert [s["name"] for s in groups["MY_TEST"]["setups"]] == ["Test cross", "Other cross"]
    assert groups["MY_TEST"]["setups"][1]["weight"] == "Lost after time decay"
    lines = next(r for r in h.inbox() if r["payload"]["detail"]["my_strategy"]["family"] == "MY_TEST")["payload"]["idea_lines"]
    assert f"{my.WEIGHT_LINE}One month only" in lines   # on the alert and the Desk row


def test_a_joined_signal_is_not_a_second_alert_today_and_the_desk_gets_long_and_short(tmp_path, cfg_file, no_gate_block, two_rows, monkeypatch):  # noqa: F811
    from ideas.ideas import monitor
    clock = at(date(2026, 10, 6), "10:31")
    h = make(tmp_path, cfg_file, monkeypatch, clock)
    asyncio.run(h.accept(route_signal()))
    asyncio.run(h.accept(route_signal(family="MY_OTHER", signal_id="cd" * 16)))
    asyncio.run(h.accept(route_signal(family="MY_OTHER", signal_id="ef" * 16, side="PE", invalidation=24620.0)))
    assert h.live.my_signal_sides(clock.date()) == {"long": 2, "short": 1}
    assert h.live.my_signal_sides(date(2026, 10, 7)) == {"long": 0, "short": 0}
    with h.live.connect() as conn:
        views = [v for v in service.read(conn, open_only=False, day="2026-10-06", now=clock) if v["detail"].get(sg.KEY)]
    alerts = [{"event_id": v["event_id"], "event_at": clock.isoformat(), "event_type": v["kind"], "category": "OPTION_IDEA", "idea_id": v["idea_id"], "symbol": v["symbol"], "tier": "action",
               "alert_detail": v["detail"]} for v in views]
    sg.stamp_feed(alerts)
    _policy, stats = monitor._alert_load(h.live, {"queue_categories": []}, alerts, [], clock)
    assert stats["my_signals"] == {"long": 2, "short": 1}
    assert stats["total"] == 2   # the call group is one, the put another; three signals stay in the record


# ── the rows match what was tested ───────────────────────────────────────────────────────────────────────────────
def rows() -> dict:
    return {s.id: s for s in my.load(REAL).strategies}


def test_all_23_rows_stay_live_and_every_one_states_a_weight():
    loaded = my.load(REAL)
    assert loaded.problems == () and len(loaded.live()) == 23
    for s in loaded.live():
        assert s.weight, s.id
        assert f"{my.WEIGHT_LINE}{s.weight}" in my.alert_lines(my.detail_of(s, loaded.line))
    by = rows()
    assert "passed" in by["index-ema-9-20-45-breakout"].weight and "model gain" in by["index-ema-9-20-45-breakout"].weight
    assert by["ema-9-20-45-breakout"].weight == "One month only"
    assert by["stock-ema-9-20-45-hold-2-sessions"].weight == "Lost after the model gain"
    assert by["nifty-trend-puts-same-day"].weight.startswith("Cover")


def test_the_weight_changes_no_order_or_rank():
    from ideas.ideas import idea_rank
    assert "weight" not in idea_rank.INPUTS


def test_late_day_reads_the_two_indexes_of_its_own_study_on_the_real_scan():
    row = rows()["late-day-index-calls"]
    assert row.watchlist == frozenset({"NIFTY", "BANKNIFTY"}) and row.min_days_to_expiry == 15
    assert "FINNIFTY -4.6" in row.evidence and "MIDCPNIFTY -2.5" in row.evidence


def test_strong_trend_holds_to_the_next_open_as_the_study_paid_and_says_where_it_was_not_tested():
    row = rows()["strong-running-trend"]
    assert row.holds_to_next_open and row.min_days_to_expiry == 15 and row.watchlist == frozenset({"NIFTY", "BANKNIFTY"})   # owner 8 Nov 2026: only where its edge was measured
    assert "only next open paid" in row.live_note and "stocks were not tested" in row.live_note
    assert "+2.4 % NIFTY" in row.evidence and "-0.8 %" in row.evidence
    assert "same day" in row.evidence.lower()


@pytest.mark.parametrize("key", ["index-ema-9-20-45-breakout", "index-ema-9-20-45-breakdown"])
def test_the_index_45_rows_say_the_tested_trade_differs_on_the_alert_and_the_card(key):
    row = rows()[key]
    assert "finds its own crosses" in row.live_note
    facts = json.loads(CARDS.read_text(encoding="utf-8"))["cards"][key]["facts"]
    assert any(f["label"] == "Live differs" and "finds its own crosses" in f["value"] for f in facts)
    assert row.live_note in my.alert_lines(my.detail_of(row, "x"))


@pytest.mark.parametrize("key", ["banknifty-trend-calls-same-day", "banknifty-trend-puts-same-day"])
def test_the_banknifty_same_day_rows_say_the_contract_tested_is_gone_with_its_circular(key):
    assert "NSE/FAOP/64506" in rows()[key].live_note and "weeklies" in rows()[key].live_note
    assert any("NSE/FAOP/64506" in str(f["value"]) for f in json.loads(CARDS.read_text(encoding="utf-8"))["cards"][key]["facts"])
    assert "https://archives.nseindia.com/content/circulars/FAOP64506.pdf" in REAL.read_text(encoding="utf-8")


@pytest.mark.parametrize("key,after", [("index-breakout-ema-45", -0.144), ("stock-breakdown-ema-30", -0.031), ("stock-breakout-ema-45", -0.074),
                                       ("other-index-breakdown-dema-45", -0.357), ("banknifty-breakdown-dema-15", 0.178)])
def test_the_evidence_shows_the_figure_after_decay(key, after):
    row = rows()[key]
    assert f"after modelled time decay {after:+.3f} R" in row.evidence
    assert row.backtest["after_decay_r"] == after
    facts = json.loads(CARDS.read_text(encoding="utf-8"))["cards"][key]["facts"]
    assert any(f["label"] == "After modelled time decay" and f["value"] == after for f in facts)


def test_the_router_carries_the_weight_to_the_card(tmp_path, monkeypatch):
    from ideas.my_strategies_router import view
    from ideas.paper_ledger import PaperLedger
    monkeypatch.setenv(my.CONFIG_ENV, str(REAL))
    body = view(PaperLedger(tmp_path / "none.sqlite3"), {})
    assert all(item["weight"] for item in body["strategies"])
