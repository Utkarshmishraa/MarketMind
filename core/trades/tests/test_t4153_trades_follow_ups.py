"""T-4153 (follow-ups of the 19 Nov 2026 trades batch), the two the trades service owns:

(1) Two targets reached in one pass carry the same time; the row's last alert was the FIRST of them (T1) because the
    newest was picked by time alone. Now the later recorded one (the higher target) is the last alert.
(2) Before the day's first positions read the Trades advisory lines are about the last session, yet said "today's P&L
    has given back ..." and "you re-entered ..." as if it were today (live 19 Nov 08:05, over Wednesday's figures). Now
    they name that day in the past tense; a read of today's session says "today" as before.

Fixture rows, fixed clock; no Kite."""
from datetime import datetime, timezone

from trades import keep_gains, view_lines
from trades.personal_trades import IST
from trades.tests.test_t2691_give_back_reentry_advisory import KEPT_2NOV, leg

PASS = "2026-11-17T04:48:00+00:00"


def test_two_targets_hit_in_one_pass_show_the_higher_as_the_last_alert():
    item = {"events": [{"type": "STOP_NEAR", "at": "2026-11-17T04:40:00+00:00", "summary": "near the stop"},
                       {"type": "TARGET_1_HIT", "at": PASS, "summary": "T1 115.00 reached"},
                       {"type": "TARGET_2_HIT", "at": PASS, "summary": "T2 122.00 reached"}]}
    alert = view_lines.latest_alert(item)
    assert alert == {"type": "TARGET_2_HIT", "at": PASS, "help": "T2 122.00 reached", "action": None}   # old: TARGET_1_HIT
    # a later alert still wins over both
    later = {"events": item["events"] + [{"type": "STOP_NEAR", "at": "2026-11-17T05:00:00+00:00", "summary": "near"}]}
    assert view_lines.latest_alert(later)["type"] == "STOP_NEAR"


def test_the_advisory_lines_of_a_past_session_name_that_day_never_today():
    line = keep_gains.give_back_advisory(KEPT_2NOV, 50.0, "Mon 2 Nov")
    assert line["text"] == ("Advisory: Mon 2 Nov's P&L gave back 70% of its best (best ₹39,918 at 12:16, ended "
                            "₹11,839, 10 trades since; your give-back line is 50%). A fact about your own trades, "
                            "not advice; nothing is blocked.")
    legs = [leg("12:20", "12:31", -2600.0), leg("12:35", "12:50", 900.0)]
    again = keep_gains.reentry_after_loss(legs, 30.0, "Mon 2 Nov")
    assert again["text"].startswith("Advisory: on Mon 2 Nov you re-entered NIFTY 4 min after a losing exit (exit 12:31")
    both = keep_gains.advisories(KEPT_2NOV, legs, 50.0, 30.0, "Mon 2 Nov")
    assert [a["kind"] for a in both] == ["give_back", "reentry_after_loss"] and all("today" not in a["text"] for a in both)
    # today's session keeps its words
    assert "today's P&L has given back" in keep_gains.advisories(KEPT_2NOV, legs, 50.0, 30.0)[0]["text"]


def test_the_tracker_names_the_session_of_its_lines_when_it_is_not_todays(tmp_path, monkeypatch):
    """The day block's advisory lines get the session's words from the tracker (``_keep_gains``): the read of Wed
    18 Nov's figures before Thursday's open names Wednesday; the same read on Wednesday says today."""
    from trades.personal_config import PersonalConfig
    from trades.personal_trades import PersonalTracker
    from trades.storage import TradeRepository

    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    tracker = PersonalTracker(repo, PersonalConfig())
    tracker.initialize()
    seen = []
    monkeypatch.setattr(keep_gains, "advisories", lambda kept, legs, pct, minutes, day_words=None: seen.append(day_words) or [])
    monkeypatch.setattr(type(tracker), "_adv_limits", {"guardrails_enabled": True, "giveback_advisory_pct": 50.0,
                                                       "cooldown_after_loss_minutes": 30.0, "after_exit_minutes": None,
                                                       "reentry_lookback_days": None})
    net = {"date": "2026-11-18", "value": 100.0}
    tracker._keep_gains(net, [], [], datetime(2026, 11, 19, 8, 5, tzinfo=IST).astimezone(timezone.utc))
    tracker._keep_gains(net, [], [], datetime(2026, 11, 18, 14, 0, tzinfo=IST).astimezone(timezone.utc))
    assert seen[0] == "Wed 18 Nov" and seen[-1] is None and len(set(seen)) == 2
