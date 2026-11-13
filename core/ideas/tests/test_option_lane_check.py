"""T-3266: the options alert lane's one check (four tests at their thresholds) and its words. Fixed instants, mocked
quotes; every price is SIMULATED. Fails on the code before T-3266 (no lane check existed: the old filter judged a cached
quote and kept its first verdict)."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from ideas.ideas.option_lane import check
from ideas.ideas.params import load_params

UTC = timezone.utc
NOW = datetime(2026, 11, 6, 5, 0, tzinfo=UTC)   # 10:30 IST
CLOSE = NOW + timedelta(hours=5)
CFG = {"quote_max_age_s": 15, "max_half_spread_pct": 1.5, "min_oi_lots": 100, "min_minutes_left": 15}
CONTRACT = {"tradingsymbol": "RELIANCE26NOV1500CE", "lot_size": 500}


def _quote(bid=100.0, ask=101.0, oi=50000, age_s=2.0, source="KITE_WS_LIVE"):
    return ({"tradingsymbol": CONTRACT["tradingsymbol"], "source": source,
             "timestamp": (NOW - timedelta(seconds=age_s)).isoformat(),
             "leg": {"bidprice": bid, "askPrice": ask, "openInterest": oi}}, None)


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
    assert (cfg["quote_max_age_s"], cfg["max_half_spread_pct"], cfg["min_oi_lots"], cfg["min_minutes_left"]) == (15, 1.5, 100, 15)
    assert cfg["pick_candle_minutes"] == 5 and (cfg["target_delay_s"], cfg["hard_delay_s"]) == (10, 20)
    assert cfg["index_roots"] == ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SENSEX", "BANKEX")   # owner 13 Nov 2026
    with pytest.raises(check.LaneConfigError):
        check.settings({"option_lane": {**load_params()["option_lane"], "min_oi_lots": "many"}})
    with pytest.raises(check.LaneConfigError):
        check.settings({})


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
