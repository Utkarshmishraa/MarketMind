"""Owner 21 Nov 2026, BANKNIFTY NOV 63200 CE (Account B, 20 Nov), the closed trade file: the entry time the Tracker first
SAW (14:53) instead of the first fill (10:23), a stop slip of Rs 23,914 that compared the AVERAGE of a profit sale and
the stop exit with the final trailed stop, and a "what happened" list with no time, no price and nothing at all on a
trade with no recorded levels.

The numbers are the real leg's: buy 60 at 318.90 (04:53:50 UTC), sell 30 at 650.00 (06:26:08), sell 30 at 1438.55
(09:43:29), the stop at entry 263.05, trailed up to 1442.85. Every test fails on the code before this change."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from shared.observability.sqlite_pool import close_thread
from trades import fills_basis as fb
from trades.closed_story import event_rows, story
from trades.personal_rules import closed_r, closed_rule_review, exit_slip, first_fill_entry
from trades.personal_trades import IST, PersonalConfig, PersonalTracker
from trades.storage import TradeRepository

KEY = "NFO|BANKNIFTY26NOV63200CE|NRML"
SEEN = "2026-11-20T09:23:37.732891+00:00"      # 14:53 IST: when the late-started Tracker first saw the leg
BUY_AT, PARTIAL_AT, EXIT_AT = "2026-11-20T04:53:50+00:00", "2026-11-20T06:26:08+00:00", "2026-11-20T09:43:29+00:00"
LIMITS = {"last_entry": "15:15", "plan_exit": "15:15"}


def utc(hms: str) -> str:
    return f"2026-11-20T{hms}+00:00"


FILLS = [{"time": BUY_AT, "side": "BUY", "qty": 60, "price": 318.9, "effect": "OPEN", "trade_id": "810319", "order_id": "o1"},
         {"time": PARTIAL_AT, "side": "SELL", "qty": 30, "price": 650.0, "effect": "CLOSE", "trade_id": "1487766", "order_id": "o2"},
         {"time": EXIT_AT, "side": "SELL", "qty": 30, "price": 1438.55, "effect": "CLOSE", "trade_id": "3773943", "order_id": "o3"}]
STOP_AT_ENTRY, TRAILED = 263.05, 1442.85
TARGETS = [374.75, 402.65, 449.05]


def leg_pos(**over) -> dict:
    pos = {"id": "9cb6f9ae62be", "position_key": KEY, "side": "BUY", "product": "NRML", "tradingsymbol": "BANKNIFTY26NOV63200CE",
           "lot_size": 30, "entry_price": 318.9, "avg_price": 318.9, "exit_price": 1044.275, "quantity": 60,
           "closed_quantity": 60, "current_stop": TRAILED, "opened_at": SEEN, "opened_at_basis": "FIRST_SEEN_BY_TRACKER",
           "closed_at": EXIT_AT, "first_seen": SEEN, "fill_list": [dict(f) for f in FILLS],
           "levels_requested_at": SEEN, "levels_at_entry": {"stop": STOP_AT_ENTRY, "targets": TARGETS, "entry_price": 318.9}}
    return {**pos, **over}


def hit(kind, hms, level, traded=None) -> dict:
    return {"type": kind, "at": utc(hms), "level": level, "traded": traded if traded is not None else level}


# the stop moved up four times, targets 1 to 21 were reached, and the trailing stop was recorded twice at the end
STOP_HITS = [hit("TRAILING_STOP_HIT", "09:43:25", TRAILED, 1438.55), hit("TRAILING_STOP_HIT", "09:43:31", TRAILED, 1438.55)]
MOVES = [hit("TRAIL_MOVED", "05:10:00", 318.9), hit("TRAIL_MOVED", "06:40:00", 700.0), hit("TRAIL_MOVED", "08:00:00", 1100.0),
         hit("TRAIL_MOVED", "09:30:00", TRAILED)]
TARGET_HITS = [hit(f"TARGET_{n}_HIT", f"05:{10 + n:02d}:00", 374.75 + 40 * (n - 1)) for n in range(1, 22)]
EVENTS = [hit("PERSONAL_OPENED", "09:23:40", None), *TARGET_HITS, *MOVES, *STOP_HITS]


# ── 1: the entry time and the hold ────────────────────────────────────────────────────────────────────────────────────

def test_the_entry_time_is_the_first_fill_not_the_trackers_first_sight():
    fixed = first_fill_entry(leg_pos())
    assert fixed["opened_at"] == "2026-11-20T04:53:50+00:00" and fixed["opened_at_basis"] == "FIRST_FILL"
    assert fixed["tracked_from"] == SEEN                                    # the first sight stays as "tracked from"
    held = (datetime.fromisoformat(EXIT_AT) - datetime.fromisoformat(fixed["opened_at"])).total_seconds() / 60
    assert round(held) == 290                                               # 4 h 50 min, not the 19 min of the old file


def test_a_leg_already_on_its_first_fill_a_carried_leg_and_a_later_fill_are_left_alone():
    on_fill = leg_pos(opened_at=BUY_AT, opened_at_basis="FIRST_FILL")
    assert first_fill_entry(on_fill) is on_fill
    carried = leg_pos(carried=True)
    assert first_fill_entry(carried) is carried
    late = leg_pos(opened_at="2026-11-20T04:53:50+00:00")                   # first sight == first fill: no gap
    assert first_fill_entry(late) is late
    no_fills = leg_pos(fill_list=[])
    assert first_fill_entry(no_fills) is no_fills                           # nothing in the journal: the sight stays


def test_every_rule_check_uses_the_first_fill_entry_time():
    pos = first_fill_entry(leg_pos())
    review = closed_rule_review(pos, event_types=[e["type"] for e in EVENTS], idea_linked=False, limits=LIMITS,
                                slip=exit_slip(pos, STOP_HITS, None))
    window = next(c for c in review["checks"] if c["id"] == "window")
    assert window["status"] == "KEPT" and "entry 10:23" in window["detail"] and "14:53" not in window["detail"]


# ── 2: the stop slip ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_slip_is_the_final_stop_fill_against_the_trailed_stop_not_the_whole_trade_average():
    pos = leg_pos()
    risk = closed_r(pos, 20_000.0)["trade_risk"]
    slip = exit_slip(pos, [*MOVES, *STOP_HITS], risk)
    assert slip["stop"] == TRAILED and slip["exit"] == 1438.55 and slip["quantity"] == 30
    assert slip["points"] == 4.3 and slip["rupees"] == 129.0                # 30 x 4.30, not Rs 23,914.50
    assert slip["stop_kind"] == "TRAILED" and slip["stop_at_entry"] == STOP_AT_ENTRY
    assert "1,442.85" in slip["text"] and "trailed stop" in slip["text"] and "263.05" in slip["text"]
    assert "1,044" not in slip["text"] and "398" not in slip["text"]
    assert slip["of_trade_risk"] == round(129.0 / risk, 3) < 0.05


def test_the_partial_profit_sale_before_any_stop_hit_is_never_judged_against_a_later_stop():
    slip = exit_slip(leg_pos(), STOP_HITS, None)
    assert slip["quantity"] == 30                                           # only the 30 sold after the stop was hit
    sold_at_650_only = leg_pos(fill_list=[FILLS[0], FILLS[1]], closed_at=PARTIAL_AT)
    assert exit_slip(sold_at_650_only, STOP_HITS, None) is None             # the 650 sale came before the stop hit


def test_the_rule_tally_after_the_fix_keeps_exit_at_or_before_the_stop_only_for_the_real_slip():
    pos = first_fill_entry(leg_pos())
    slip = exit_slip(pos, STOP_HITS, closed_r(pos, 20_000.0)["trade_risk"])
    review = closed_rule_review(pos, event_types=[e["type"] for e in EVENTS], idea_linked=False, limits=LIMITS, slip=slip)
    check = next(c for c in review["checks"] if c["id"] == "exitStop")
    assert check["status"] == "BROKEN" and "closing fill 1,438.55" in check["detail"] and "4.30 pts" in check["detail"]
    assert "1,044" not in check["detail"] and "129.00" in review["learn"]


def test_a_stop_hit_whose_exit_fills_were_not_kept_cannot_be_judged_and_says_so():
    pos = leg_pos(fill_list=[], opened_at_basis="FIRST_FILL", opened_at=BUY_AT)
    assert exit_slip(pos, STOP_HITS, None) is None
    review = closed_rule_review(pos, event_types=["TRAILING_STOP_HIT"], idea_linked=False, limits=LIMITS, slip=None)
    check = next(c for c in review["checks"] if c["id"] == "exitStop")
    assert check["status"] == "UNAVAILABLE" and "fills were not kept" in check["detail"]


def test_each_closing_fill_is_judged_against_the_stop_in_force_when_it_filled():
    # two stop stages in one trade: 65 sold at 140 against the first stop 150, then 65 at 395 against the trailed 400
    fills = [FILLS[0], {"time": utc("05:00:00"), "side": "SELL", "qty": 30, "price": 140.0, "effect": "CLOSE"},
             {"time": utc("07:00:00"), "side": "SELL", "qty": 30, "price": 395.0, "effect": "CLOSE"}]
    events = [hit("STOP_HIT", "04:59:50", 150.0), hit("TRAILING_STOP_HIT", "06:59:55", 400.0)]
    slip = exit_slip(leg_pos(fill_list=fills), events, None)
    assert slip["rupees"] == round(30 * 10 + 30 * 5, 2) and slip["points"] == 7.5 and slip["quantity"] == 60


def test_a_short_leg_is_judged_the_other_way_round():
    fills = [{"time": utc("04:00:00"), "side": "SELL", "qty": 30, "price": 200.0, "effect": "OPEN"},
             {"time": utc("05:00:00"), "side": "BUY", "qty": 30, "price": 212.0, "effect": "CLOSE"}]
    pos = leg_pos(side="SELL", fill_list=fills, current_stop=210.0, levels_at_entry={"stop": 210.0}, entry_price=200.0,
                  avg_price=200.0)
    slip = exit_slip(pos, [hit("STOP_HIT", "04:59:55", 210.0)], None)
    assert slip["points"] == 2.0 and slip["rupees"] == 60.0 and slip["stop_kind"] == "AT_ENTRY"


# ── 3: what happened, the same block on every closed trade ──────────────────────────────────────────────────────────

def test_the_banknifty_file_says_targets_stop_moves_and_exit_once_each_with_times_and_prices():
    pos = leg_pos()
    s = story(pos, EVENTS, STOP_AT_ENTRY, exit_slip(pos, EVENTS, None))
    assert s["targets"]["state"] == "REACHED" and s["targets"]["hit"] == 21 and s["targets"]["known"] == 21
    assert s["targets"]["first"]["level"] == 374.75 and s["targets"]["last"]["n"] == 21
    assert s["targets"]["text"].startswith("21 of 21 targets reached: target 1 374.75 at 10:41")
    assert s["stop_moves"]["count"] == 4 and s["stop_moves"]["last"]["level"] == TRAILED
    assert "from 263.05 at entry" in s["stop_moves"]["text"] and "last to 1,442.85 at 15:00" in s["stop_moves"]["text"]
    assert s["exit"]["kind"] == "TRAILING_STOP" and s["exit"]["text"].count("was hit") == 1   # recorded twice, said once
    assert "at 15:13" in s["exit"]["text"]


def test_a_trade_with_no_recorded_levels_says_so_in_a_plain_sentence_never_a_ladder():
    pos = leg_pos(levels_at_entry=None, levels=None, levels_requested_at=None, current_stop=None)
    s = story(pos, [hit("PERSONAL_OPENED", "09:23:40", None)], None, None)
    assert s["targets"]["state"] == "NOT_TRACKED" and s["targets"]["known"] == 0
    assert s["targets"]["text"].startswith("No targets were tracked for this trade: no rule levels were recorded (")
    assert "no levels were requested" in s["targets"]["text"]
    assert s["stop_moves"]["text"] == "No stop was recorded, so none moved."
    assert s["exit"]["kind"] == "EXIT_ORDER" and "No stop was hit" in s["exit"]["text"]


def test_a_trade_with_levels_and_no_target_reached_says_how_many_were_set():
    s = story(leg_pos(), [hit("PERSONAL_OPENED", "09:23:40", None)], STOP_AT_ENTRY, None)
    assert s["targets"] == {"state": "NONE_REACHED", "hit": 0, "known": 3, "first": None, "last": None,
                            "text": "No target was reached: 0 of 3 targets, the first at 374.75."}
    assert s["stop_moves"]["text"] == "The stop did not move."


def test_stored_event_payloads_become_rows_with_time_level_and_traded_price():
    rows = event_rows([{"event_type": "TARGET_2_HIT", "event_timestamp": utc("05:12:00"), "price": 410.0, "level": 402.65},
                       {"event_type": "TRAIL_MOVED", "event_timestamp": utc("06:40:00"), "price": 700.0, "new_stop": 650.0}])
    assert rows == [{"type": "TARGET_2_HIT", "at": utc("05:12:00"), "level": 402.65, "traded": 410.0},
                    {"type": "TRAIL_MOVED", "at": utc("06:40:00"), "level": 650.0, "traded": 700.0}]


# ── the closed view of the real leg, end to end ──────────────────────────────────────────────────────────────────────

@pytest.fixture
def tracker(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    t = PersonalTracker(repo, PersonalConfig())
    t.initialize()
    yield t
    close_thread()


def payload(row: dict) -> dict:
    return {"event_type": row["type"], "event_timestamp": row["at"], "price": row["traded"], "level": row["level"]}


def test_the_served_closed_file_carries_the_first_fill_entry_the_real_slip_and_the_story(tracker):
    leg = fb.build_legs([{"trade_id": f["trade_id"], "order_id": f["order_id"], "exchange": "NFO", "symbol": "BANKNIFTY26NOV63200CE",
                          "product": "NRML", "side": f["side"], "quantity": f["qty"], "price": f["price"], "at": f["time"]}
                         for f in FILLS])[KEY][0]
    pos = {"id": "9cb6f9ae62be", "position_key": KEY, "status": "CLOSED", "first_seen": SEEN, "opened_at": SEEN,
           "opened_at_basis": "FIRST_SEEN_BY_TRACKER", "tradingsymbol": "BANKNIFTY26NOV63200CE", "exchange": "NFO",
           "product": "NRML", "kind": "OPTION", "side": "BUY", "lot_size": 30, "carried": False, "current_stop": TRAILED,
           "levels": None, "levels_at_entry": {"stop": STOP_AT_ENTRY, "targets": TARGETS}, "levels_requested_at": SEEN}
    PersonalTracker._close_fields(pos, leg, datetime(2026, 11, 20, 15, 14, tzinfo=IST))
    lookups = {"events": {pos["id"]: [payload(e) for e in EVENTS]}, "links": {}, "matches": {}}
    item = tracker._closed_view(pos, tracker._costs_cfg(), None, lookups)
    assert item["entry_at"] == BUY_AT and item["entry_at_basis"] == "FIRST_FILL" and item["tracked_from"] == SEEN
    assert item["hold_minutes"] == pytest.approx(289.6, abs=0.1)
    assert item["exit_slip"]["rupees"] == 129.0 and item["exit_slip"]["exit"] == 1438.55
    exit_stop = next(c for c in item["review"]["checks"] if c["id"] == "exitStop")
    assert exit_stop["status"] == "BROKEN" and "4.30 pts" in exit_stop["detail"]
    assert item["story"]["targets"]["hit"] == 21 and item["story"]["stop_moves"]["count"] == 4
    assert all(r["at"] for r in item["event_log"]) and len(item["event_log"]) == len(EVENTS)
    assert item["events"][0] == "PERSONAL_OPENED"                           # the plain list stays for the other readers
