"""T-3163 (from T-3146, 7 Nov 2026): setup settings the owner could not express yet, in the one alert filter that Test a
setup, the setup search and the live My strategy alerts all read: days to expiry counted in trading sessions, a strength
threshold over NIFTY, and NIFTY and BANKNIFTY together as one group. Defaults keep every tested setup as it was.
SIMULATED bars on the verified 2026 calendar; no Kite, no orders. Each test fails on the old code (unknown settings were
refused by validate_config, and no such choice existed)."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import shared.session
from shared.contracts import setup_evaluator as af
from backtest import setup_view
from shared.contracts.bar import Bar

IST = timezone(timedelta(hours=5, minutes=30))
AT = datetime(2026, 11, 6, 11, 0, tzinfo=IST)
BASE = {"timeframe_minutes": 15, "ema": {"fast": 2, "slow": 3, "cross_within_bars": 20}, "volume": {"enabled": False}, "supertrend": {"settings": [[2, 1]], "require_green": False}}


def bars(day6_open=110.0, step=0.2) -> list[Bar]:
    """5-minute bars: 5 Nov closes at 100; 6 Nov opens at ``day6_open`` and moves by ``step`` a bar."""
    out = []
    for k in range(75):
        out.append(Bar(datetime(2026, 11, 5, 9, 15, tzinfo=IST) + timedelta(minutes=5 * k), 100.0, 100.0, 100.0, 100.0, 1000))
    for k in range(75):
        price = day6_open + step * k
        out.append(Bar(datetime(2026, 11, 6, 9, 15, tzinfo=IST) + timedelta(minutes=5 * k), price, price + 0.1, price - 0.1, price, 1000))
    return out


def verdict(extras: dict, *, direction=1, symbol="ABC", is_index=False, expiry=None, the_bars=None, nifty=None, key=None) -> dict:
    cfg = af.validate_config({**BASE, "extras": extras})
    idea = af.IdeaFacts("i", symbol, direction, AT, is_index, None, None, expiry)
    out = af.evaluate_idea(idea, the_bars or bars(), cfg, nifty)
    return next(c for c in out["conditions"] if c["key"] == key)


def test_days_to_expiry_can_be_counted_in_trading_sessions():
    expiry = "2026-11-13"
    calendar = verdict({"days_to_expiry": {"enabled": True, "min": 0, "max": 30}}, expiry=expiry, key="days_to_expiry")
    assert calendar["value"] == 7
    sessions = shared.session.trading_sessions_to_expiry(AT.date(), date(2026, 11, 13))
    got = verdict({"days_to_expiry": {"enabled": True, "min": 0, "max": 30, "unit": "sessions"}}, expiry=expiry,
                  key="days_to_expiry")
    assert got["value"] == sessions and sessions < 7 and got["state"] == af.PASS
    tight = verdict({"days_to_expiry": {"enabled": True, "min": 0, "max": sessions - 1, "unit": "sessions"}}, expiry=expiry,
                    key="days_to_expiry")
    assert tight["state"] == af.FAIL and tight["why"] == f"{sessions} sessions, needs 0 to {sessions - 1}"


def test_stronger_than_nifty_can_need_a_margin():
    nifty = bars(100.0, 0.001)   # SIMULATED: the stock moved further than NIFTY since the open
    base = verdict({"strength": {"enabled": True}}, nifty=nifty, key="strength")
    assert base["state"] == af.PASS and base["value"] > 0                     # default: any amount more, as tested before
    below, above = round(base["value"] / 2, 2), round(base["value"] + 1, 2)
    assert verdict({"strength": {"enabled": True, "min_pct": below}}, nifty=nifty, key="strength")["state"] == af.PASS
    got = verdict({"strength": {"enabled": True, "min_pct": above}}, nifty=nifty, key="strength")
    assert got["state"] == af.FAIL and got["why"] == f"not {above:g} points stronger than NIFTY the idea's way"


def test_nifty_and_banknifty_together_is_one_choice():
    for symbol, state in (("NIFTY", af.PASS), ("BANKNIFTY", af.PASS), ("FINNIFTY", af.FAIL)):
        got = verdict({"who": {"enabled": True, "kind": "NIFTY_BANKNIFTY"}}, symbol=symbol, is_index=True, key="who")
        assert got["state"] == state, symbol
    assert verdict({"who": {"enabled": True, "kind": "NIFTY_BANKNIFTY"}}, key="who")["state"] == af.FAIL   # a stock


def test_the_new_settings_are_checked_and_on_the_form():
    cfg = af.validate_config({})
    assert cfg["extras"]["days_to_expiry"]["unit"] == "calendar" and cfg["extras"]["strength"]["min_pct"] == 0.0
    try:
        af.validate_config({"extras": {"days_to_expiry": {"unit": "weeks"}, "strength": {"min_pct": -1}}})
        raise AssertionError("refused")
    except af.ConfigError as bad:
        text = " ".join(bad.problems)
    assert "extras.days_to_expiry.unit" in text and "extras.strength.min_pct" in text
    fields = {f["path"]: f for g in setup_view.form_fields() for f in g["fields"]}
    assert fields["extras.days_to_expiry.unit"]["kind"] == "choice"
    assert {c["value"] for c in fields["extras.days_to_expiry.unit"]["choices"]} == {"calendar", "sessions"}
    assert fields["extras.strength.min_pct"]["kind"] == "number" and fields["extras.strength.min_pct"]["needs"] == "extras.strength.enabled"
    assert "NIFTY_BANKNIFTY" in {c["value"] for c in fields["extras.who.kind"]["choices"]}


def test_a_choice_is_a_few_plain_words_and_its_aside_is_in_the_help_line():
    """T-3969: Research > Test > Your setup cut the choice 'the entry (else the first card)' off in its box ('the entry
    (else the first can'). The choice is the plain words; the help line of the setting says what happens to an idea
    that never entered. No choice of the form carries an aside in brackets."""
    fields = {f["path"]: f for g in setup_view.form_fields() for f in g["fields"]}
    when = fields["evaluate_at"]
    assert [(c["value"], c["label"]) for c in when["choices"]] == [("entry", "the entry"), ("card", "the first card")]
    assert "never entered is judged at its first card" in when["help"]
    assert setup_view.value_words("evaluate_at", "entry") == "the entry"
    asides = [(f["path"], c["label"]) for f in fields.values() for c in f.get("choices", ()) if "(" in str(c["label"])]
    assert asides == []
