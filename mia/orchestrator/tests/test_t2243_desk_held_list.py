"""T-2243: /monitor?view=desk stays under its 400,000 B budget with 150 held cards.

Root cause (live 29 Oct 2026): view=desk was 399,516 B at 12:08 with 86 held cards and 416,924 B at 12:36 with 89: each
held card was ~4 KB, about 1.7 KB of it fields its list card never shows (the market-alignment block, the side-cap and
late-detection blocks, the display quote's bookkeeping: no reader in mia/web; the later idea reasons, the gate and hold
reasons, the plain block's next step and rupees, the status reason: read only by the case file, which takes the full
card from GET /inbox/{event_id} when it opens). read_views.DESK_HELD_LIST_CUT leaves them out of the held list rows only.
The lanes and their rows never change (T-1972): every lane lists the same event ids before and after.

Fixture: 150 held cards shaped like the live 29 Oct 12:36 cards in 5 families plus the rest of that body (~62 KB), every
value SIMULATED. No Kite, no network, no orders."""
from __future__ import annotations

import copy
import json
import re

from orchestrator.ideas import read_views
from orchestrator.tests.test_t1563_desk_backtest_families import held_card, join
from orchestrator.tests.test_t566_monitor_desk_diet import DESK_READERS

BUDGET_BYTES = 400_000           # test_t566_monitor_desk_diet's view=desk budget
REST_BYTES = 61_912              # live 29 Oct 12:36: everything in view=desk except the held lane
FAMILIES = (("STAGED_BREAKOUT", "CE", 120), ("STAGED_BREAKDOWN", "PE", 13), ("INTRADAY_BREAKOUT", "CE", 9),
            ("INTRADAY_BREAKDOWN", "PE", 5), ("BREAKOUT", "CE", 3))
LANES = ("items", "blocked", "hard_to_exit", "held", "notices", "watch")


def live_held(i: int, family: str, side: str) -> dict:
    """A held card as the default /monitor body carries it (T-1563 records + the live 29 Oct extras)."""
    card = held_card(i, family, side)
    sym = card["symbol"]
    pay = card["payload"]
    pay["event_type"] = "NEW_IDEA"
    pay["backtest_gate"]["reason"] = (f"{family} is UNPROVEN (class S5_ORB); previous build b7a6a1a128cc (as of "
                                      f"2026-10-28): n {200 + i % 9}, expectancy after costs -{290 + i % 7} rupees per lot "
                                      "(stressed -583), T1 41% vs break-even 54%; not yet rebuilt for the running code, so "
                                      "this figure never releases an idea")
    pay["intraday_regime"] = {"alignment": "AGAINST", "held": True, "hold_against": True,
                              "label": "AGAINST the market now: NIFTY TRENDING_BULLISH (TREND_UP) at 12:36, 0.4 min old; "
                                       "this idea is bearish (SIMULATED).",
                              "regime": {"age_minutes": round(0.1 * (i % 9), 1), "as_of": "2026-10-29T07:06:15+00:00",
                                         "basis": "CURRENT_INTRADAY", "canonical": "TREND_UP", "confidence": "STRONG",
                                         "direction": 1, "max_age_minutes": 15.0, "native": "TRENDING_BULLISH",
                                         "qualifier": None, "source": "live regime snapshot (NIFTY 5m)", "stale": False,
                                         "trend": "TREND_UP"}}
    pay["side_cap"] = None if i % 30 else {"capped": True, "direction": "bullish", "max_open_same_side": 3, "open_same_side": 3,
                                           "label": "SIDE CAP: 3 bullish option ideas already open (limit 3); this one is "
                                                    "information only.", "reason": "SIDE_CAP"}
    pay["contract"] = {"display_name": f"{sym} NOV 900 {side}", "exchange": "NFO", "expiry": "2026-11-23",
                       "expiry_display": "23 Nov 2026", "instrument_token": 35450370 + i, "label": f"{sym} NOV 900 {side}",
                       "lot_size": 625, "option_type": side, "strike": 900.0, "strike_display": "900", "tick_size": 0.05,
                       "tradingsymbol": f"{sym}26NOV900{side}", "underlying": sym}
    pay["detail"] = {"horizon": "OPTION", "score": None, "stop": 18.05, "targets": [25.75, 27.65, 30.85],
                     "underlying_invalidation": 927.09,
                     "late_detection": {"bar_time": "2026-10-29T12:35:00+05:30", "detected_at": "2026-10-29T07:06:39+00:00",
                                        "reason": "seen 99 s after its bar closed (target 90 s)", "seconds": 99.2,
                                        "target_seconds": 90.0},
                     "reasons": ["SIMULATED broke below opening-range low 925.20 and prior-day low 921.50",
                                 "SIMULATED below session VWAP 927.09", "SIMULATED 5m volume 3.4x the 12:30 average",
                                 "SIMULATED daily momentum negative (MACD histogram -10.40, close below EMA9)",
                                 "SIMULATED IV 33%, delta -0.376"]}
    card.update({
        "title": f"NEW IDEA · {sym} NOV 900 {side} · AGAINST MARKET (held) · LATE (SIMULATED)",
        "quote_display": {"display_only": True, "state": "LIVE", "bid": 21.95, "ask": 22.45, "ltp": 22.0,
                          "as_of": "2026-10-29T07:06:44+00:00", "age_s": 9.5, "source": "KITE_WS_LIVE", "read": "WEBSOCKET",
                          "cache_age_s": 0.0, "reason": None},
        "rr_basis": "t2", "reward_risk": 1.49, "rr_used": "T2", "rr_t1": 1.0, "rr_t2": 1.49, "rr_t3": 2.32,
        "desk_action": "WATCH", "watch_reason": f"Backtest loses: −₹{290 + i % 7}/lot after costs",
        "paper": "If bought at the trigger: +₹31 / lot (paper) · entry 2.5 % passed · stop 19.6 % away · T1 14.7 % away",
        "earlier_events": None if i % 3 else [
            {"event_id": f"x{i:05d}", "event_type": "APPROACHING", "event_at": "2026-10-29T10:55:00+05:30",
             "status": "HELD_BACKTEST", "lane": "held"}],
        "plain": {"q": [["RED", f"Backtest: this setup lost money - {200 + i % 9} past trades, -Rs 292 each on average"],
                        ["AMBER", "Risk Rs 2,406 to make Rs 3,594 (second target)"],
                        ["GREY", "Unknown: checked when the entry card is open"],
                        ["AMBER", "Late: this alert came 2 min after the move"]],
                  "next": "Backtest: this setup lost money - 203 past trades, -Rs 292 each on average. Watch only: this "
                          "idea raises no alert.",
                  "rs": [-2406, 2406, 3594, None],
                  "ch": ["PAST_ENTRY", 22.45, 21.9, 0.55, 343.75, 2.5, 14, 0.75, 1.18, "act", "live buy price", 9.5]},
        "idea_status": {"status": "SKIP", "word": "Skip",
                        "reason": "no expectancy after costs: " + pay["backtest_gate"]["reason"]}})
    return card


def result_with(held_n: int = 150) -> dict:
    held, i = [], 0
    scale = held_n / 150
    for family, side, count in FAMILIES:
        for _ in range(max(1, round(count * scale))):
            held.append(live_held(i, family, side))
            i += 1
    # the rest of the live body (positions, alerts, silenced, watch, ...): one SIMULATED block of the same size
    return {"mode": "LIVE", "as_of": "2026-10-29T07:06:53+00:00", "active": [{"key": "SIM", "fill": "x" * REST_BYTES}],
            "waiting": [], "alerts": [], "queue": {"items": [], "blocked": [], "hard_to_exit": [], "held": held,
                                                   "notices": [], "watch": []}}


def desk_bytes(result: dict) -> int:
    body, _etag, _idle = read_views.render_monitor(copy.deepcopy(result), "desk")
    return len(body)


def test_the_desk_body_fits_the_budget_with_150_held_cards():
    """Old code: ~4 KB per held card, ~0.66 MB here; new: under 400,000 B."""
    result = result_with(150)
    assert len(result["queue"]["held"]) == 150
    size = desk_bytes(result)
    print(f"T-2243 view=desk with 150 live-shaped held cards: {size} B")
    assert size < BUDGET_BYTES, size


def _get(block, path):
    for part in path.split("."):
        block = block.get(part) if isinstance(block, dict) else None
    return block


# every field the Desk list reads from a held card (desk-rows.js ideaRow / backtestHoldLine / premiumFacts / chaseOf,
# desk-model.js rowView / plainOf answers / levelsOfItem / lotOf, desk-view.js basis line); a new list reader of a
# field not named here must add it (and keep it out of DESK_HELD_LIST_CUT)
LIST_READS = ("event_id", "status", "category", "event_at", "received_at", "title", "symbol", "segment", "test", "source",
              "desk_action", "watch_reason", "paper", "rr_basis", "reward_risk", "rr_used", "rr_t1", "rr_t2", "rr_t3",
              "decided_at", "decision_note", "decision_snapshot", "provenance", "plain.q", "plain.ch",
              "idea_status.status", "idea_status.word", "quote_display.state", "quote_display.bid", "quote_display.ask",
              "quote_display.ltp", "quote_display.as_of", "quote_display.reason", "payload.contract",
              "payload.event_type", "payload.symbol", "payload.price", "payload.side", "payload.kind", "payload.mode",
              "payload.idea_id", "payload.detail.stop", "payload.detail.targets", "payload.detail.horizon",
              "payload.detail.score", "payload.detail.underlying_invalidation", "payload.backtest_gate.verdict",
              "payload.backtest_gate.code", "payload.backtest_gate.mode", "payload.backtest_gate.family",
              "payload.backtest_gate.cell", "payload.backtest_hold.code", "payload.backtest_hold.family")
HOLD_LINE_FIGURES = ("n", "t1_rate", "break_even_t1_rate", "expectancy", "stressed_expectancy", "as_of", "family",
                     "regime_key", "source", "symbol", "peer_source")


def test_every_field_the_desk_list_reads_is_unchanged():
    result = result_with(150)
    old = {r["event_id"]: read_views.desk_row(r) for r in copy.deepcopy(result)["queue"]["held"]}
    body = json.loads(read_views.render_monitor(copy.deepcopy(result), "desk")[0])
    new = join(body)
    assert [r["event_id"] for r in new] == list(old)
    for card in new:
        was = old[card["event_id"]]
        for path in LIST_READS:
            assert _get(card, path) == _get(was, path), path
        assert card["payload"]["detail"]["reasons"] == was["payload"]["detail"]["reasons"][:1]   # the basis line's one
        figures = card["payload"]["backtest_hold"]["figures"]
        for k in HOLD_LINE_FIGURES:
            assert figures.get(k) == was["payload"]["backtest_hold"]["figures"].get(k), k
        n_old = len(was["earlier_events"]) if isinstance(was["earlier_events"], list) else 0
        n_new = len(card["earlier_events"]) if isinstance(card["earlier_events"], list) else 0
        assert n_new == n_old                                                      # "+n earlier events"


def test_the_cut_fields_are_left_out_of_the_held_list_and_kept_on_the_default_body():
    result = result_with(30)
    body = json.loads(read_views.render_monitor(copy.deepcopy(result), "desk")[0])
    for card in join(body):
        pay = card["payload"]
        assert not {"intraday_regime", "side_cap"} & set(pay)
        assert "late_detection" not in pay["detail"] and len(pay["detail"]["reasons"]) == 1
        assert "reason" not in pay.get("backtest_gate", {}) and "reason" not in pay["backtest_hold"]
        assert not {"ci_low", "sessions"} & set(pay["backtest_hold"]["figures"])
        assert set(card["quote_display"]) == {"state", "bid", "ask", "ltp", "as_of", "reason"}
        assert set(card["plain"]) == {"q", "ch"} and set(card["idea_status"]) == {"status", "word"}
    full = json.loads(read_views.render_monitor(copy.deepcopy(result), None)[0])
    one = full["queue"]["held"][0]
    assert one["payload"]["intraday_regime"]["alignment"] == "AGAINST" and one["payload"]["detail"]["late_detection"]
    assert len(one["payload"]["detail"]["reasons"]) == 5 and one["payload"]["backtest_gate"]["reason"]
    assert one["idea_status"]["reason"] and one["plain"]["next"]


def test_every_lane_lists_the_same_rows_before_and_after():
    """T-1972: the cut never changes which rows a lane reads."""
    result = result_with(30)
    q = result["queue"]
    q["items"] = [dict(held_card(900 + n, "STAGED_BREAKOUT", "CE"), status="PENDING_APPROVAL") for n in range(4)]
    q["blocked"] = [dict(held_card(910, "STAGED_BREAKOUT", "CE"), status="PENDING_APPROVAL")]
    q["notices"] = [dict(held_card(920, "STAGED_BREAKOUT", "CE"), status="PENDING_APPROVAL")]
    q["watch"] = [{"event_id": "w1", "category": "WATCHLIST", "payload": {"event_type": "WATCHLIST", "detail": {}}}]
    before = {lane: [r["event_id"] for r in q[lane]] for lane in LANES}
    desk = json.loads(read_views.render_monitor(copy.deepcopy(result), "desk")[0])["queue"]
    full = json.loads(read_views.render_monitor(copy.deepcopy(result), None)[0])["queue"]
    for lane in LANES:
        assert [r["event_id"] for r in desk[lane]] == before[lane] == [r["event_id"] for r in full[lane]], lane
    assert desk["items"][0]["payload"]["detail"]["reasons"] == q["items"][0]["payload"]["detail"]["reasons"]   # held only


def test_no_desk_reader_uses_a_field_with_no_reader():
    """If a Desk script starts reading one of these, this fails: take it out of DESK_HELD_LIST_CUT first."""
    for name in DESK_READERS:
        text = name.read_text(encoding="utf-8")
        for pattern in (r"\bintraday_regime\b", r"\bside_cap\b", r"\blate_detection\b", r"\bdisplay_only\b",
                        r"\bcache_age_s\b", r"quote_display\??\.(source|read|age_s)\b"):
            hit = re.search(pattern, text)
            assert hit is None, f"{name.name} reads {hit.group(0)!r}"
