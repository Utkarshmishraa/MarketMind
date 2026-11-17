"""T-993 (owner 17 Oct 2026; finding T-981 on his own trades: gains peak around 10:40 and are then given back, quick
re-entries lose): the trades service records the day's best point (the running maximum of THE day net, per session
from shared.session), serves "Kept today" (best, share kept, trades since), the after-exit card's re-entry record on
the SAME underlying (options, futures and equity) and the per-session gave-back record. Advisory facts only (D-006).

Before this round the day summary had only a realised-only peak of closed legs (a second running net), a re-entry
record over any contract with no net and no lookback, no stored best point and no per-session store: every test here
fails on that code (no trades.keep_gains, no migration 8, no day.kept_today / after_exit / gave_back_sessions).
Fixed clock (IST datetimes), SIMULATED legs, no Kite."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta, timezone

import pytest

from trades import keep_gains
from trades.personal_migrations import ensure_personal_schema
from trades.personal_trades import IST, PersonalTracker
from trades.personal_config import session_day
from trades.tests.test_personal_trades import NOW, fill, kite_row, run, scenario, setup, sync  # noqa: F401

DAY = "2026-10-05"   # a Monday trading session (NOW = 10:00 IST that day)
A = "primary"        # the one-account machine's Kite account (T-3432: every best row is one account's)


def at(hm: str, day: str = DAY) -> datetime:
    return datetime.fromisoformat(f"{day}T{hm}:00").replace(tzinfo=IST)


def iso(hm: str, day: str = DAY) -> str:
    """How the store writes an instant (UTC ISO)."""
    return at(hm, day).astimezone(timezone.utc).isoformat()


@pytest.fixture
def conn(tmp_path):
    path = tmp_path / "tracker.sqlite3"
    ensure_personal_schema(path)
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    yield c
    c.close()


def leg(opened: str, closed: str | None, realised: float | None, costs: float | None = 20.0, day: str = DAY,
        underlying: str | None = "NIFTY", symbol: str = "NIFTY26N0624500CE", **extra) -> dict:
    return {"status": "CLOSED" if closed else "OPEN", "opened_at": at(opened, day).isoformat(),
            "closed_at": at(closed, day).isoformat() if closed else None, "realised": realised,
            "costs": costs if closed else None, "underlying": underlying, "tradingsymbol": symbol, **extra}


# ── data integrity: migration 8 on a live-shaped (version 7) file ──────────────────────────────────────────────────
def test_migration_8_backs_up_first_and_keeps_every_existing_row(tmp_path):
    from shared.observability.sqlite_migrations import migrate
    from trades.migrations import MIGRATIONS
    path = tmp_path / "tracker.sqlite3"
    migrate(path, MIGRATIONS[:7], foreign_keys=False)                         # the live file before this change
    with sqlite3.connect(path) as c:
        c.execute("INSERT INTO personal_day_net(session, payload, kept_at) VALUES ('2026-10-30', '{\"value\": 1.5}', 'x')")
        c.execute("INSERT INTO personal_positions VALUES ('p1','k','CLOSED',NULL,'2026-10-30','2026-10-30',"
                  "'2026-10-30','{}')")
    result = ensure_personal_schema(path)
    assert result.applied == [m.version for m in MIGRATIONS if m.version >= 8] and result.backup_path                        # backed up before the pending one
    with sqlite3.connect(path) as c:
        assert c.execute("SELECT account, payload FROM personal_day_net").fetchall() == [(A, '{"value": 1.5}')]
        assert c.execute("SELECT id FROM personal_positions").fetchall() == [("p1",)]
        assert c.execute("SELECT COUNT(*) FROM personal_day_best").fetchone() == (0,)   # past days: not recorded
        cols = [r[1] for r in c.execute("PRAGMA table_info(personal_day_best)")]
    # T-3432 (migration 13): keyed by account and session
    assert cols == ["account", "session", "best", "best_at", "close", "close_at", "given_back", "updated_at"]
    assert ensure_personal_schema(path).applied == []                          # applied once


# ── the running max and the close (migration 8, keep_gains.record_best) ─────────────────────────────────────────────
def test_running_max_keeps_the_highest_day_net_and_when(conn):
    for hm, value in (("09:30", 1200.0), ("10:41", 8200.0), ("11:15", 6100.0), ("12:00", 8199.0)):
        keep_gains.record_best(conn, DAY, value, at(hm), account=A)
    row = keep_gains.best_row(conn, DAY, account=A)
    assert (row["best"], row["best_at"]) == (8200.0, iso("10:41"))
    assert row["close"] is None and row["given_back"] is None   # no close before the read after the close


def test_the_close_stores_the_amount_given_back(conn):
    keep_gains.record_best(conn, DAY, 8200.0, at("10:41"), account=A)
    row = keep_gains.record_best(conn, DAY, 3100.0, at("15:50"), close=True, account=A)
    assert (row["best"], row["close"], row["given_back"]) == (8200.0, 3100.0, 5100.0)
    # a close above every sampled pass is the best itself: nothing given back
    keep_gains.record_best(conn, "2026-10-06", 500.0, at("10:00", "2026-10-06"), account=A)
    row = keep_gains.record_best(conn, "2026-10-06", 900.0, at("15:50", "2026-10-06"), close=True, account=A)
    assert (row["best"], row["given_back"]) == (900.0, 0.0)


# ── Kept today ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_kept_today_share_and_trades_since_the_best_point():
    row = {"best": 8200.0, "best_at": at("10:41").isoformat()}
    net = {"date": DAY, "value": 5084.0, "as_of": at("12:00").isoformat()}
    legs = [leg("09:30", "10:00", 500.0), leg("10:20", "10:40", 900.0),        # before the best point
            leg("10:45", "11:00", -800.0), leg("11:10", "11:30", -400.0), leg("11:40", None, None),   # 3 since
            leg("10:50", None, None, carried=True)]                              # carried in: not an entry today
    k = keep_gains.kept_today(row, net, legs)
    assert (k["state"], k["best"], k["best_at"], k["kept_pct"]) == ("OK", 8200.0, iso("10:41"), 62)
    assert (k["given_back"], k["trades_since"], k["now"]) == (3116.0, 3, 5084.0)
    assert keep_gains.kept_today(row, net, None)["trades_since"] is None   # stored legs unreadable: unknown, not 0


def test_kept_today_says_not_recorded_no_gain_and_a_new_high_between_passes():
    net = {"date": DAY, "value": 1500.0, "as_of": at("13:00").isoformat()}
    assert keep_gains.kept_today(None, net, [])["state"] == "NOT_RECORDED"
    loss = keep_gains.kept_today({"best": -200.0, "best_at": at("09:30").isoformat()}, {**net, "value": -900.0}, [])
    assert (loss["state"], loss["kept_pct"], loss["given_back"]) == ("NO_GAIN", None, 700.0)
    up = keep_gains.kept_today({"best": 1000.0, "best_at": at("10:00").isoformat()}, net, [leg("12:00", None, None)])
    assert (up["best"], up["best_at"], up["kept_pct"], up["trades_since"]) == (1500.0, iso("13:00"), 100, 0)
    unknown = keep_gains.kept_today({"best": 1000.0, "best_at": at("10:00").isoformat()},
                                    {"date": DAY, "value": None, "reason": "no positions read yet"}, [])
    assert unknown["state"] == "UNKNOWN" and unknown["kept_pct"] is None


def test_a_loss_below_zero_keeps_nothing_and_says_how_much_went():
    k = keep_gains.kept_today({"best": 4000.0, "best_at": at("10:40").isoformat()}, {"date": DAY, "value": -1000.0}, [])
    assert (k["kept_pct"], k["given_back"]) == (0, 5000.0)


# ── the tracker: one row per session (shared.session), LIVE figures only ───────────────────────────────────────────
def test_day_rolls_over_at_the_ist_session_boundary(setup):
    tracker, _, repo = setup
    tracker.initialize()
    live = lambda day, value: {"date": day, "value": value, "state": "LIVE", "stale": False}   # noqa: E731
    assert tracker.note_day_net(live(DAY, 3000.0), at("10:40"))["best"] == 3000.0
    assert tracker.note_day_net(live(DAY, 2000.0), at("11:00"))["best"] == 3000.0
    # 00:20 IST on the 6th still belongs to the 5th's session (shared.session): a figure dated the 6th is not recorded
    assert tracker.note_day_net(live("2026-10-06", 900.0), at("00:20", "2026-10-06")) is None
    # stale, kept (an earlier session's) or unknown figures are never recorded
    assert tracker.note_day_net({**live(DAY, 9999.0), "state": "STALE"}, at("11:30")) is None
    assert tracker.note_day_net({**live(DAY, 9999.0), "kept": True}, at("11:31")) is None
    assert tracker.note_day_net(live(DAY, None), at("11:32")) is None
    # the next session's first pass starts its own row
    assert tracker.note_day_net(live("2026-10-06", 400.0), at("09:20", "2026-10-06"))["best"] == 400.0
    with repo.connect() as c:
        assert keep_gains.best_row(c, DAY, account=A)["best"] == 3000.0
        assert keep_gains.best_row(c, "2026-10-06", account=A)["best"] == 400.0


def test_the_read_after_the_close_records_the_close(setup):
    tracker, _, repo = setup
    tracker.initialize()
    tracker.note_day_net({"date": DAY, "value": 5200.0, "state": "LIVE"}, at("10:41"))
    closed = {"date": DAY, "value": 1700.0, "state": "MARKET_CLOSED"}
    assert tracker.note_day_net(closed, at("15:50")) is None                    # not LIVE and not the close read
    row = tracker.note_day_net(closed, at("15:50"), close=True)
    assert (row["best"], row["close"], row["given_back"]) == (5200.0, 1700.0, 3500.0)


# ── per-session gave-back record ───────────────────────────────────────────────────────────────────────────────────
def test_gave_back_record_newest_first_with_past_days_not_recorded(conn):
    conn.execute("INSERT INTO personal_day_net(account, session, payload, kept_at) VALUES (?,?,?,?)",
                 (A, "2026-10-01", '{"value": -450.5}', "x"))                         # kept before recording began
    keep_gains.record_best(conn, "2026-10-05", 8200.0, at("10:41"), account=A)
    keep_gains.record_best(conn, "2026-10-05", 3100.0, at("15:50"), close=True, account=A)
    keep_gains.record_best(conn, "2026-10-06", 700.0, at("10:00", "2026-10-06"), account=A)   # still running: left out
    out = keep_gains.gave_back_sessions(conn, "2026-10-06", A)
    assert [r["session"] for r in out["rows"]] == ["2026-10-05", "2026-10-01"]
    assert out["rows"][0] == {"session": "2026-10-05", "best": 8200.0, "best_at": iso("10:41"),
                              "close": 3100.0, "given_back": 5100.0, "recorded": True,
                              "closed_net": None, "open_from_entry": None}   # T-3913: no kept split, none said
    assert out["account"] == A
    assert out["rows"][1] == {"session": "2026-10-01", "best": None, "best_at": None, "close": -450.5,
                              "given_back": None, "recorded": False,
                              "closed_net": None, "open_from_entry": None}
    for d in range(10, 25):
        keep_gains.record_best(conn, f"2026-09-{d}", 100.0, at("15:50", f"2026-09-{d}"), close=True, account=A)
    assert len(keep_gains.gave_back_sessions(conn, None, A)["rows"]) == keep_gains.GAVE_BACK_SESSIONS_SHOWN == 10


# ── re-entries on the same underlying (options, futures, equity) ───────────────────────────────────────────────────
def test_reentries_count_the_same_underlying_for_options_futures_and_equity():
    days = {DAY: [
        leg("09:30", "10:00", 1000.0),                                             # NIFTY CE exit at 10:00
        leg("10:03", "10:20", -620.0, symbol="NIFTY26N0624400PE"),                # NIFTY PE 3 min later: lost
        leg("10:22", "10:40", 420.0, symbol="NIFTY26NOVFUT"),                     # NIFTY future 2 min later: won
        leg("10:41", "11:00", -300.0, underlying="BANKNIFTY", symbol="BANKNIFTY26NOVFUT"),   # other underlying
        leg("11:00", "11:20", 50.0, underlying=None, symbol="RELIANCE"),          # equity, first trade
        leg("11:24", "11:40", -180.0, underlying=None, symbol="RELIANCE"),         # equity 4 min after: lost
        leg("11:41", None, None, underlying=None, symbol="RELIANCE"),              # open re-entry: not counted
        leg("10:44", "10:59", None, symbol="NIFTY26N0624600CE")],                 # NIFTY 4 min after 10:40: unknown
        "2026-09-01": [leg("09:30", "10:00", 10.0, day="2026-09-01"),            # outside the 30-day lookback
                       leg("10:01", "10:10", -5000.0, day="2026-09-01")]}
    rec = keep_gains.reentry_record(days, date(2026, 10, 5), 5, 30)
    assert (rec["reentries"], rec["won"], rec["net"], rec["unknown"]) == (3, 1, -440.0, 1)   # -640 + 400 - 200
    assert (rec["window_minutes"], rec["lookback_days"]) == (5, 30)
    assert keep_gains.reentry_record(days, date(2026, 10, 5), 5, 60)["reentries"] == 4   # the old day comes in
    assert keep_gains.reentry_record({}, date(2026, 10, 5), 5, 30)["net"] is None


def test_after_exit_card_shows_for_the_window_after_the_last_exit_only():
    recs = [leg("09:30", "10:00", 100.0), leg("10:05", "10:30", -50.0, symbol="NIFTY26N0624400PE"),
            leg("10:35", None, None)]
    record = {"reentries": 7, "won": 1, "net": -3400.0}
    card = keep_gains.after_exit(recs, at("10:34"), 5, record)
    assert (card["exit_at"], card["underlying"], card["show_until"]) == (iso("10:30"), "NIFTY", iso("10:35"))
    assert card["active"] is True and card["record"] == record
    assert keep_gains.after_exit(recs, at("10:35"), 5, record)["active"] is False   # gone after 5 minutes
    assert keep_gains.after_exit([leg("09:30", None, None)], at("10:00"), 5, record) is None   # no exit today
    unread = keep_gains.after_exit(recs, at("10:31"), None, None)
    assert unread["active"] is False and "after_exit_card_minutes" in unread["reason"]


def test_the_day_summary_serves_the_three_facts(setup, monkeypatch):
    """End to end on the tracker: an APLAPOLLO PE leg closed at 10:10 and a re-entry at 10:13; the day block carries
    kept_today (the recorded best, the trades opened since), after_exit (shown for 5 minutes, then not) and
    gave_back_sessions."""
    monkeypatch.setattr(PersonalTracker, "_adv_limits", {"after_exit_minutes": 5.0, "reentry_lookback_days": 30.0})
    monkeypatch.setattr(PersonalTracker, "_hist_cache", None)
    tracker, upstream, repo = setup
    t = [NOW + timedelta(minutes=m) for m in (0, 10, 13)]
    scenario(upstream, [kite_row(350, 51.0, 54.0)],
             [fill("BUY", 350, 50.0, t[0], "a"), fill("SELL", 350, 55.0, t[1], "b"), fill("BUY", 350, 52.0, t[2], "c")])
    run(sync(upstream, tracker, t[2]))
    tracker.note_day_net({"date": DAY, "value": 9000.0, "state": "LIVE"}, t[1])   # the best pass, at the exit
    day = tracker.positions(t[2] + timedelta(minutes=1), "all")["day"]
    kept, now_net = day["kept_today"], day["day_net"]["value"]
    assert (kept["state"], kept["best"], kept["best_at"], kept["trades_since"]) == (
        "OK", 9000.0, t[1].astimezone(timezone.utc).isoformat(), 1)
    assert kept["now"] == now_net and kept["kept_pct"] == round(now_net / 9000 * 100)   # the one day net, not a copy
    card = day["after_exit"]
    assert card["underlying"] == "APLAPOLLO" and card["window_minutes"] == 5.0 and card["active"] is True
    assert day["gave_back_sessions"]["rows"] == []                              # today's session has no close yet
    assert tracker.positions(t[1] + timedelta(minutes=6), "all")["day"]["after_exit"]["active"] is False
    # an off-market read (the evening, a weekend) belongs to the last session (shared.session), which is finished: its
    # close is listed, not skipped as "still running" (live 31 Oct: 30 Oct was missing from the record on a Saturday)
    with repo.connect() as c:   # the close kept only in the day-net store (no close read recorded on the best row)
        c.execute("INSERT OR REPLACE INTO personal_day_net(account, session, payload, kept_at) VALUES (?,?,?,?)",
                  (A, DAY, '{"value": 2500.0}', "x"))
    evening = at("20:00")
    assert session_day(evening, tracker.cfg) == DAY
    rows = tracker.positions(evening, "all")["day"]["gave_back_sessions"]["rows"]
    assert [r["session"] for r in rows] == [DAY] and rows[0]["given_back"] == 6500.0
    for gone in ("peak_realised_net", "given_back_from_peak", "reentry_record", "gave_back_days",
                 "minutes_since_last_exit"):
        assert gone not in day, gone
