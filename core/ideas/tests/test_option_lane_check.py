"""T-3266: the options alert lane's one check (four tests at their thresholds) and its words. Fixed instants, mocked
quotes; every price is SIMULATED. Fails on the code before T-3266 (no lane check existed: the old filter judged a cached
quote and kept its first verdict)."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from ideas.ideas.option_lane import check
from shared.contracts.ideas_params import load_params

UTC = timezone.utc
NOW = datetime(2026, 11, 6, 5, 0, tzinfo=UTC)   # 10:30 IST
CLOSE = NOW + timedelta(hours=5)
CFG = {"quote_max_age_s": 15, "max_half_spread_pct": 1.5, "min_oi_lots": 100, "min_minutes_left": 15, "order_lots": 1,
       "min_volume_lots": 100}
CONTRACT = {"tradingsymbol": "RELIANCE26NOV1500CE", "lot_size": 500}


def _quote(bid=100.0, ask=101.0, oi=50000, age_s=2.0, source="KITE_WS_LIVE", bid_qty=5000, ask_qty=5000, volume=60000):
    leg = {"bidprice": bid, "askPrice": ask, "openInterest": oi}
    leg.update({k: v for k, v in (("bidQty", bid_qty), ("askQty", ask_qty), ("totalTradedVolume", volume)) if v is not None})
    return ({"tradingsymbol": CONTRACT["tradingsymbol"], "source": source,
             "timestamp": (NOW - timedelta(seconds=age_s)).isoformat(), "leg": leg}, None)


def test_a_good_quote_passes_with_its_numbers():
    v = check.judge(_quote(), CONTRACT, NOW, CLOSE, CFG)
    assert v.passed and v.words == "Alert sent"
    assert v.facts["oi_lots"] == 100.0 and v.facts["half_spread_pct"] == pytest.approx(0.5, abs=0.01)


def test_each_check_passes_at_its_threshold_and_fails_just_past_it():
    # (a) quote age
    assert check.judge(_quote(age_s=15), CONTRACT, NOW, CLOSE, CFG).passed
    old = check.judge(_quote(age_s=16), CONTRACT, NOW, CLOSE, CFG)
    assert old.failed == check.PRICE and not old.final and old.words.startswith("Price could not be read: quote 16 s old")
    # (b) half-spread: 98.5 / 101.5 -> 3 % of the middle in full, 1.5 % half
    assert check.judge(_quote(bid=98.5, ask=101.5), CONTRACT, NOW, CLOSE, CFG).passed
    wide = check.judge(_quote(bid=98.4, ask=101.6), CONTRACT, NOW, CLOSE, CFG)
    assert wide.failed == check.SPREAD and wide.final and wide.words == "Not alerted: spread 1.6% (max 1.5%)"
    # (c) open interest: 100 lots of 500
    assert check.judge(_quote(oi=50000), CONTRACT, NOW, CLOSE, CFG).passed
    assert check.judge(_quote(oi=49999), CONTRACT, NOW, CLOSE, CFG).failed == check.OI
    thin = check.judge(_quote(oi=49000), CONTRACT, NOW, CLOSE, CFG)
    assert thin.failed == check.OI and thin.words == "Not alerted: OI 98 lots (min 100)"
    # (c2) T-3558: traded volume, 100 lots of 500
    assert check.judge(_quote(volume=50000), CONTRACT, NOW, CLOSE, CFG).passed
    assert check.judge(_quote(volume=49999), CONTRACT, NOW, CLOSE, CFG).failed == check.VOLUME
    quiet = check.judge(_quote(volume=49000), CONTRACT, NOW, CLOSE, CFG)
    assert quiet.failed == check.VOLUME and quiet.final and quiet.words == "Not alerted: volume 98 lots (min 100)"
    assert quiet.facts["volume_lots"] == 98.0
    # a quote without volume is never alerted (the approval's quote is never OK without it)
    blind = check.judge(_quote(volume=None), CONTRACT, NOW, CLOSE, CFG)
    # review A F-2 (P0): no volume in the quote is our read that failed, retried, never a final volume refusal
    assert blind.failed == check.PRICE and not blind.final and blind.words == "Could not read the quote: it had no traded volume"
    # (d) minutes left
    assert check.judge(_quote(), CONTRACT, NOW, NOW + timedelta(minutes=15), CFG).passed
    late = check.judge(_quote(), CONTRACT, NOW, NOW + timedelta(minutes=14), CFG)
    assert late.failed == check.TIME and late.final and late.words == "Not alerted: 14 min left (min 15)"


def test_a_failed_price_read_is_retried_never_final_and_says_why():
    for answer in ((None, "Kite returned no quote for this contract"), None, _quote(source="NSE_DELAYED"),
                   _quote(bid=0.0), _quote(ask=99.0)):
        v = check.judge(answer, CONTRACT, NOW, CLOSE, CFG)
        assert v.failed == check.PRICE and not v.final and v.words.startswith("Price could not be read: ")
        assert len(v.words) > len("Price could not be read: ")
    assert check.judge(None, CONTRACT, NOW, None, CFG).words == "Not alerted: session close could not be read"


def test_t3492_a_quote_stamped_in_the_future_is_a_price_read_failure_retried():
    """T-3492: the lane clamped a future stamp's age to 0 and passed it; the gate's rule (age < -5 s) now applies."""
    ahead = check.judge(_quote(age_s=-30), CONTRACT, NOW, CLOSE, CFG)
    assert not ahead.passed and ahead.failed == check.PRICE and not ahead.final
    assert ahead.words == "Price could not be read: quote stamped 30 s in the future"
    assert check.judge(_quote(age_s=-5), CONTRACT, NOW, CLOSE, CFG).passed   # clock skew within the gate's 5 s


def test_the_shipped_settings_are_the_owners_values_and_a_bad_block_fails_closed():
    cfg = check.settings(load_params())
    # T-3514: the half-spread follows the approval's full-spread limit (1.0 = 2 % full); the order size is 1 lot
    # T-3558: open interest and volume follow the approval's minimums (250 and 100 lots)
    assert (cfg["quote_max_age_s"], cfg["max_half_spread_pct"], cfg["min_oi_lots"], cfg["min_minutes_left"]) == (15, 1.0, 250, 120)   # owner 9 Dec 2026: 120 (was 15), no lane alert after 13:30
    assert cfg["min_volume_lots"] == 100
    assert cfg["order_lots"] == 1
    assert cfg["pick_candle_minutes"] == 5 and (cfg["target_delay_s"], cfg["hard_delay_s"]) == (10, 20)
    assert cfg["index_roots"] == ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SENSEX", "BANKEX")   # owner 13 Nov 2026
    with pytest.raises(check.LaneConfigError):
        check.settings({"option_lane": {**load_params()["option_lane"], "min_oi_lots": "many"}})
    with pytest.raises(check.LaneConfigError):
        check.settings({})
    lane = {k: v for k, v in load_params()["option_lane"].items() if k != "order_lots"}
    for bad in (None, 0, 1.5, True, 101):   # T-3514: no order size, or one out of range, fails closed
        with pytest.raises(check.LaneConfigError, match="order_lots"):
            check.settings({"option_lane": {**lane, **({} if bad is None else {"order_lots": bad})}})


LANE = Path(__file__).resolve().parents[1] / "ideas" / "option_lane"
CODE_WORD = re.compile(r"\b[A-Z][A-Z0-9]+_[A-Z0-9_]+\b")   # an internal code such as UNPROVEN_FAMILY
TICKET = re.compile(r"T-\d")


def _user_strings() -> list[str]:
    """Every string the lane can show: the check's and the record's words (f-strings included, comments excluded)."""
    import ast
    out = []
    for name in ("check.py", "record.py", "runner.py"):
        tree = ast.parse((LANE / name).read_text(encoding="utf-8"))
        docs = {id(n.body[0].value) for n in ast.walk(tree)
                if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body
                and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
        for node in ast.walk(tree):
            if id(node) in docs:
                continue
            if isinstance(node, ast.JoinedStr):
                out.append("".join(p.value for p in node.values if isinstance(p, ast.Constant)))
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and " " in node.value \
                    and not node.value.startswith(("SELECT", "INSERT", "option_lane_", "\n")) and "%" not in node.value:
                out.append(node.value)
    return out


def test_the_lanes_words_carry_no_ticket_numbers_or_internal_codes():
    strings = _user_strings()
    assert any(s.startswith("Not alerted: spread") for s in strings)
    for text in strings:
        assert not TICKET.search(text), text
        assert not CODE_WORD.search(text), text
    v = check.judge(_quote(bid=90.0, ask=110.0), CONTRACT, NOW, CLOSE, CFG)
    assert not TICKET.search(v.words) and not CODE_WORD.search(v.words)


# T-3514 (review 13 Nov 2026): depth for the order size, and the lane's spread against the approval's.

def test_t3514_narrow_spread_but_thin_depth_is_refused_at_the_order_size():
    """Fails on the code before T-3514: no best-level quantity was judged, so 1 lot of 500 passed on 40 at the ask."""
    for bid_qty, ask_qty, side in ((5000, 40, "ask"), (499, 5000, "bid")):
        v = check.judge(_quote(bid=100.0, ask=100.2, bid_qty=bid_qty, ask_qty=ask_qty), CONTRACT, NOW, CLOSE, CFG)
        assert not v.passed and v.failed == check.DEPTH and v.final
        assert v.words == f"Not alerted: best {side} holds {min(bid_qty, ask_qty):g} (needs 500: 1 lot of 500)"
        assert v.facts["order_qty"] == 500
    assert check.judge(_quote(bid_qty=500, ask_qty=500), CONTRACT, NOW, CLOSE, CFG).passed   # exactly the size
    two = check.judge(_quote(bid_qty=900, ask_qty=900), CONTRACT, NOW, CLOSE, {**CFG, "order_lots": 2})
    assert two.failed == check.DEPTH and two.words == "Not alerted: best ask holds 900 (needs 1000: 2 lots of 500)"


def test_t3514_no_depth_in_the_quote_is_a_price_read_failure_retried_never_a_pass():
    for kwargs in ({"bid_qty": None}, {"ask_qty": None}, {"bid_qty": None, "ask_qty": None}, {"ask_qty": 0}):
        v = check.judge(_quote(**kwargs), CONTRACT, NOW, CLOSE, CFG)
        assert not v.passed and v.failed == check.PRICE and not v.final
        assert v.words == "Price could not be read: no best bid and ask quantity"
    ended = check.retry_over(check.judge(_quote(bid_qty=None), CONTRACT, NOW, CLOSE, CFG), NOW - timedelta(minutes=2),
                             NOW, {**CFG, "max_retry_closes": 2})
    assert ended.final and not ended.passed


def test_t3514_depth_is_read_from_the_rest_book_and_the_taped_compact_book():
    quote, _ = _quote(bid_qty=None, ask_qty=None)
    rest = {**quote, "depth": {"buy": [{"price": 0, "quantity": 0}, {"price": 100.0, "quantity": 600}],
                               "sell": [{"price": 101.0, "quantity": 700, "orders": 3}]}}
    v = check.judge((rest, None), CONTRACT, NOW, CLOSE, CFG)
    assert v.passed and (v.facts["bid_qty"], v.facts["ask_qty"]) == (600, 700)
    taped = {**quote, "depth": {"buy": [[100.0, 450, 2]], "sell": [[101.0, 900, None]]}}
    v = check.judge((taped, None), CONTRACT, NOW, CLOSE, CFG)
    assert v.failed == check.DEPTH and v.words.startswith("Not alerted: best bid holds 450")


def test_t3514_a_2_5_pct_full_spread_is_refused_by_the_lane_as_by_the_approval():
    """Fails on the code before T-3514: the lane's 1.5 % half-spread (3 % full) sent this alert, then the approval's 2 %
    full-spread limit called it THIN and the Desk never showed it Ready to take."""
    import yaml
    cfg = check.settings(load_params())
    risk = yaml.safe_load((Path(__file__).resolve().parents[2] / "config" / "risk.yaml").read_text(encoding="utf-8"))
    approval_full = risk["option_quality"]["max_bid_ask_spread_percent"]
    assert 2 * cfg["max_half_spread_pct"] <= approval_full   # the lane is never wider than the approval
    wide = check.judge(_quote(bid=98.75, ask=101.25, oi=150000), CONTRACT, NOW, CLOSE, cfg)   # 2.5 % full, 1.25 % half
    assert not wide.passed and wide.failed == check.SPREAD and wide.final
    assert wide.words == "Not alerted: spread 1.25% (max 1%)" and wide.facts["spread_pct"] == 2.5
    # T-3558: 300 lots of open interest, as the shipped limit (250, the approval's) asks
    ok = check.judge(_quote(bid=99.0, ask=101.0, oi=150000), CONTRACT, NOW, CLOSE, cfg)   # 2 % full: the lane and approval pass
    assert ok.passed and ok.facts["spread_pct"] == approval_full


# T-3558 (14 Nov 2026, owner rule "verified-only alerts"): a lane alert is never one the approval refuses.

def _approval_limits() -> dict:
    import yaml
    risk = yaml.safe_load((Path(__file__).resolve().parents[2] / "config" / "risk.yaml").read_text(encoding="utf-8"))
    return risk["option_quality"]


def test_t3558_the_lanes_limits_are_never_looser_than_the_approvals_spread_oi_and_volume():
    """Fails on the config before T-3558: the lane asked 100 lots of open interest and no volume while the approval
    (risk.yaml option_quality, both in lots) asks 250 and 100, so a lane alert on 120 lots of OI sounded and the Desk
    never showed it Ready to take. Every enabled or disabled scenario's effective limits are held to the same bar."""
    from ideas.ideas.option_lane.scenarios import registry
    approval = _approval_limits()
    params = load_params()
    limits = [("lane", check.settings(params))]
    book = registry.load(params)
    limits += [(sid, s.settings["liquidity"]) for sid, s in (book.scenarios.items() if book else ())
               if s.available and isinstance(s.settings.get("liquidity"), dict)]
    assert len(limits) > 1   # the scenario entries were read, not skipped
    for name, cfg in limits:
        assert 2 * cfg["max_half_spread_pct"] <= approval["max_bid_ask_spread_percent"], name
        assert cfg["min_oi_lots"] >= approval["min_option_oi"], name
        assert cfg["min_volume_lots"] >= approval["min_option_volume"], name


def test_t3558_every_quote_the_lane_passes_is_ok_for_the_approval():
    """The behaviour behind the limits: the same leg judged by the lane and by the approval's quote builder
    (liquidity.build_quote, what the Desk's Ready to take reads). Fails before T-3558 on the 120-lot OI and the
    no-volume quotes, which the lane passed and the approval called THIN / NO_QUOTE."""
    from ideas.ideas import liquidity
    cfg, limits = check.settings(load_params()), _approval_limits()
    stamp = (NOW - timedelta(seconds=2)).isoformat()
    cases = [dict(oi=oi, volume=vol, bid=bid, ask=ask)
             for oi in (60000, 124999, 125000, 500000) for vol in (None, 49999, 50000, 400000)
             for bid, ask in ((100.0, 101.0), (99.0, 101.0), (98.9, 101.1))]
    passed = 0
    for case in cases:
        lane = check.judge(_quote(**case), CONTRACT, NOW, CLOSE, cfg)
        leg = {"tradingsymbol": CONTRACT["tradingsymbol"], "bidprice": case["bid"], "askPrice": case["ask"],
               "lastPrice": case["ask"], "openInterest": case["oi"], "totalTradedVolume": case["volume"],
               "timestamp": stamp}
        chain = {"source": "KITE_LIVE", "timestamp": stamp, "strikes": [{"strikePrice": 1500.0, "CE": leg, "PE": {}}]}
        approval = liquidity.build_quote(chain, CONTRACT, limits, NOW)
        if lane.passed:
            passed += 1
            assert approval["verdict"] == "OK", (case, approval["reasons"])
    assert passed   # the sweep holds quotes both sides of every limit