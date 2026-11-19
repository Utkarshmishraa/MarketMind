"""T-2691 (2 Nov 2026 alerts-vs-trades review: best +39,918 at 12:16, closed +11,839 after 10 more trades; 30-day
re-entries within 5 min: 47, 14 won, net -21,692): Trades shows a plain ADVISORY line when today's P&L (realised + open,
the one day net) has given back more than ``giveback_advisory_pct`` of today's best, and when a leg is opened within the
owner's cool-down minutes (``cooldown_after_loss_minutes``) after a losing exit on the same underlying. Never a gate:
nothing is blocked, sized or approved (D-006). Legs and figures are SIMULATED on the 2 Nov shape (fixed times); no Kite,
no network, no orders. Fails on the old code: no such lines, no setting."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import yaml

from trades import keep_gains
from trades.personal_rules import advisory_limits
from trades.personal_trades import IST, PersonalTracker
from trades.tests.test_personal_trades import NOW, fill, kite_row, run, scenario, setup, sync  # noqa: F401

DAY = "2026-11-02"


def at(hm: str) -> datetime:
    return datetime.fromisoformat(f"{DAY}T{hm}:00").replace(tzinfo=IST)


def leg(opened: str, closed: str | None, realised: float | None, costs: float | None = 40.0,
        underlying: str = "NIFTY", **extra) -> dict:
    return {"status": "CLOSED" if closed else "OPEN", "opened_at": at(opened).isoformat(),
            "closed_at": at(closed).isoformat() if closed else None, "realised": realised,
            "costs": costs if closed else None, "underlying": underlying, "tradingsymbol": f"{underlying}X", **extra}


KEPT_2NOV = {"session": DAY, "state": "OK", "best": 39918.0, "best_at": at("12:16").astimezone(timezone.utc).isoformat(),
             "now": 11839.0, "kept_pct": 30, "given_back": 28079.0, "trades_since": 10}


def test_give_back_past_the_line_says_so_in_plain_words():
    line = keep_gains.give_back_advisory(KEPT_2NOV, 50.0)
    assert line["kind"] == "give_back" and line["given_back_pct"] == 70
    assert line["text"] == ("Advisory: today's P&L has given back 70% of its best (best ₹39,918 at 12:16, now "
                            "₹11,839, 10 trades since; your give-back line is 50%). A fact about your own trades, "
                            "not advice; nothing is blocked.")
    assert keep_gains.give_back_advisory(KEPT_2NOV, 75.0) is None                       # 70% is not past 75%
    assert keep_gains.give_back_advisory({**KEPT_2NOV, "state": "NO_GAIN"}, 50.0) is None
    assert keep_gains.give_back_advisory(KEPT_2NOV, None) is None                       # no setting: no line


def test_a_reentry_within_the_cool_down_after_a_losing_exit_is_named():
    legs = [leg("12:20", "12:31", -2600.0),                       # NIFTY lost, out 12:31
            leg("12:35", "12:50", 900.0),                          # back in 4 min later
            leg("13:10", "13:20", 500.0, underlying="BANKNIFTY"),  # other underlying, after a win: nothing
            leg("13:24", None, None, underlying="BANKNIFTY")]
    line = keep_gains.reentry_after_loss(legs, 30.0)
    assert (line["underlying"], line["minutes"]) == ("NIFTY", 4)
    assert line["text"] == ("Advisory: you re-entered NIFTY 4 min after a losing exit (exit 12:31, re-entry 12:35; "
                            "your cool-down preference is 30 min). A fact about your own trades, not advice; nothing "
                            "is blocked.")
    assert keep_gains.reentry_after_loss(legs, 3.0) is None                             # outside a 3-min window
    assert keep_gains.reentry_after_loss(legs[1:], 30.0) is None                       # no losing exit before
    assert keep_gains.reentry_after_loss(None, 30.0) is None and keep_gains.reentry_after_loss(legs, None) is None
    still_open = [leg("12:20", "12:31", -2600.0), leg("12:33", None, None)]           # an open re-entry counts
    assert keep_gains.reentry_after_loss(still_open, 30.0)["minutes"] == 2


def test_the_minutes_said_equal_the_gap_of_the_two_clock_times_shown():
    """T-3935 (live 17 Nov: '5 min after a losing exit (exit 10:31, re-entry 10:37)'): the exit at 10:31:50 and the
    re-entry at 10:37:10 are 5 min 20 s apart; the line shows 10:31 and 10:37, so it says 6 min. Fails on the old code
    (floor of the seconds: 5)."""
    out = at("10:31").replace(second=50).isoformat()
    back = at("10:37").replace(second=10).isoformat()
    legs = [{**leg("10:20", "10:31", -900.0, underlying="MIDCPNIFTY"), "closed_at": out},
            {**leg("10:37", None, None, underlying="MIDCPNIFTY"), "opened_at": back}]
    line = keep_gains.reentry_after_loss(legs, 30.0)
    assert line["minutes"] == 6
    assert "MIDCPNIFTY 6 min after a losing exit (exit 10:31, re-entry 10:37;" in line["text"]


def test_advisories_list_both_and_never_block():
    lines = keep_gains.advisories(KEPT_2NOV, [leg("12:20", "12:31", -2600.0), leg("12:35", None, None)], 50.0, 30.0)
    assert [a["kind"] for a in lines] == ["give_back", "reentry_after_loss"]
    assert not any(k in a for a in lines for k in ("blocking", "block", "gate"))


def test_the_settings_are_read_from_guardrails_yaml(tmp_path):
    (tmp_path / "guardrails.yaml").write_text(yaml.safe_dump({"enabled": True, "giveback_advisory_pct": 50,
                                                              "cooldown_after_loss_minutes": 30}), encoding="utf-8")
    limits = advisory_limits(tmp_path)
    assert (limits["giveback_advisory_pct"], limits["cooldown_after_loss_minutes"]) == (50.0, 30.0)
    real = advisory_limits()
    assert real["giveback_advisory_pct"] == 50.0                                        # the shipped value


def test_the_day_summary_serves_the_lines_only_while_advisories_are_on(setup, monkeypatch):
    """End to end on the tracker: a leg closed at a loss at 10:10 and a re-entry at 10:13 -> the day block carries the
    re-entry line; with the advisory warnings off (guardrails.yaml enabled false) it carries none."""
    tracker, upstream, _repo = setup
    t = [NOW + timedelta(minutes=m) for m in (0, 10, 13)]
    scenario(upstream, [kite_row(350, 51.0, 49.0)],
             [fill("BUY", 350, 55.0, t[0], "a"), fill("SELL", 350, 50.0, t[1], "b"), fill("BUY", 350, 50.5, t[2], "c")])
    run(sync(upstream, tracker, t[2]))
    base = {"after_exit_minutes": 5.0, "reentry_lookback_days": 30.0, "giveback_advisory_pct": 50.0,
            "cooldown_after_loss_minutes": 30.0}
    monkeypatch.setattr(PersonalTracker, "_hist_cache", None)
    monkeypatch.setattr(PersonalTracker, "_adv_limits", {**base, "guardrails_enabled": True})
    lines = tracker.positions(t[2] + timedelta(minutes=1), "all")["day"]["keep_advisories"]
    assert [a["kind"] for a in lines] == ["reentry_after_loss"] and "3 min after a losing exit" in lines[0]["text"]
    monkeypatch.setattr(PersonalTracker, "_hist_cache", None)
    monkeypatch.setattr(PersonalTracker, "_adv_limits", {**base, "guardrails_enabled": False})
    assert tracker.positions(t[2] + timedelta(minutes=1), "all")["day"]["keep_advisories"] == []
