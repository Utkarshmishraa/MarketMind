"""T-3432 (owner 13 Nov 2026 00:45, live): Trades > History showed "12 Nov · best ₹75,002 · close -₹80,707 · gave back
₹1,55,708", which is false: two Kite accounts mixed. personal_day_best was keyed by the session only (migration 8), so
the day's best was recorded while one account was the main book (Account A) and the close after T-3391 made the other
the book (Account B): B's "gave back" was computed from A's best.

Fixed at the root: migration 13 keys the best and the kept day net by (account, session), the tracker records each
account's own figure under its own id, and every reader (kept today, the advisory lines, Gave back by session, the
Given back tile) serves the chosen account's own figures. Every test here fails on the old code (no account key: the
old record_best / best_row / gave_back_sessions take no account, the old table has one row per session).
Fixed clock, mocked server, SIMULATED figures; no Kite."""
from __future__ import annotations

import json
import sqlite3

import pytest

from shared.contracts import kite_session
from trades import keep_gains, trades_view, view_lines
from trades.personal_migrations import ensure_personal_schema
from trades.tests.test_t3313_kite_accounts import at, poll, row, tracker  # noqa: F401 - fixture

DAY = "2026-11-12"
A_BOOK = (kite_session.KiteAccount("primary", "Account A", "book"), kite_session.KiteAccount("second", "Account B", "tracked"))
B_BOOK = (kite_session.KiteAccount("primary", "Account A", "tracked"),
          kite_session.KiteAccount("second", "Account B (main)", "book"))


def live(value, tracked=None, state="LIVE"):
    return {"date": DAY, "value": value, "state": state, **({"tracked": tracked} if tracked is not None else {})}


def test_b_gives_back_from_bs_own_best_never_from_as(tracker, monkeypatch):
    """The live 12 Nov case: A's best +75,002 in the session while A was the book; B the book at the close at -80,707.
    Old code: one row for the session, best 75,002, close -80,707, gave back 1,55,708 shown as the day's."""
    tracker, _ = tracker
    tracker.initialize()
    monkeypatch.setattr(kite_session, "ACCOUNTS", A_BOOK)                  # in the session: A is the book
    tracker.note_day_net(live(75002.0, [{"account": "second", "value": -1000.0, "state": "LIVE"}]), at(11, 0))
    tracker.note_day_net(live(40000.0, [{"account": "second", "value": 2500.0, "state": "LIVE"}]), at(12, 0))
    monkeypatch.setattr(kite_session, "ACCOUNTS", B_BOOK)                  # T-3391 at 18:30: B is the book
    tracker.note_day_net(live(-80707.0, [{"account": "primary", "value": 30000.0, "state": "LIVE"}],
                              state="MARKET_CLOSED"), at(18, 40), close=True)
    with tracker.repo.connect() as c:
        b = keep_gains.best_row(c, DAY, account="second")
        a = keep_gains.best_row(c, DAY, account="primary")
        b_record = keep_gains.gave_back_sessions(c, None, "second")["rows"][0]
    assert (b["best"], b["close"], b["given_back"]) == (2500.0, -80707.0, 83207.0)   # B's own best, B's own close
    assert (a["best"], a["close"], a["given_back"]) == (75002.0, 30000.0, 45002.0)    # A's own best, A's own close
    assert b_record["given_back"] == 83207.0 and b_record["given_back"] != 155709.0


def test_a_tracked_accounts_figure_counts_only_when_live_in_the_session(tracker, monkeypatch):
    tracker, _ = tracker
    tracker.initialize()
    monkeypatch.setattr(kite_session, "ACCOUNTS", B_BOOK)
    tracker.note_day_net(live(100.0, [{"account": "primary", "value": 9999.0, "state": "STALE"}]), at(10, 0))
    with tracker.repo.connect() as c:
        assert keep_gains.best_row(c, DAY, account="primary") is None
        assert keep_gains.best_row(c, DAY, account="second")["best"] == 100.0


def test_the_day_block_and_notes_serve_each_accounts_own_best(tracker, monkeypatch):
    """The positions read's keep-the-gains facts: the top level the book's, ``by_account`` every account's own; the
    Trades view's notes part (Given back tile, advisory lines) picks the selector's account, Both side by side."""
    tracker, upstream = tracker
    monkeypatch.setattr(kite_session, "ACCOUNTS", B_BOOK)
    upstream.books = {"primary": [row(symbol="INFY26NOVFUT", qty=1500, avg=700.0, ltp=760.0)],
                      "second": [row(symbol="TCS26NOVFUT", qty=750, avg=800.0, ltp=810.0)]}
    poll(tracker, upstream, at(10, 0))
    with tracker.repo.connect() as c:   # each account's recorded best, far above its own day net now
        keep_gains.record_best(c, DAY, 500000.0, at(9, 30), account="primary")
        keep_gains.record_best(c, DAY, 20000.0, at(9, 30), account="second")
    body = tracker.positions(at(10, 0, 5), "open")
    day, net = body["day"], body["day"]["day_net"]
    a_now = net["tracked"][0]["value"]   # Kite-figure legs without fills: each account's day net may be unknown here
    assert day["kept_today"]["best"] == 20000.0 and day["kept_today"]["now"] == net["value"]          # the book: B
    assert day["by_account"]["second"]["kept_today"] == day["kept_today"]
    a = day["by_account"]["primary"]["kept_today"]
    assert (a["best"], a["now"]) == (500000.0, a_now)                                                 # A's alone
    # the Trades view's notes part as the selector serves it (a known day net: each one's given back of its own best)
    for account, now_value in (("primary", 470000.0), ("second", 15000.0)):
        kept = day["by_account"][account]["kept_today"]
        kept.update(state="OK", now=now_value, given_back=round(kept["best"] - now_value, 2))
    parts = {"notes": view_lines.day_notes(body)}
    assert trades_view.scoped(parts, ("primary",))["notes"]["given_back"] == 30000.0
    assert trades_view.scoped(parts, ("second",))["notes"]["given_back"] == 5000.0
    both = trades_view.scoped(parts, ("primary", "second"))["notes"]["accounts"]
    assert [(b["account"]["id"], b["best"], b["given_back"]) for b in both] == [
        ("primary", 500000.0, 30000.0), ("second", 20000.0, 5000.0)]                                  # never summed


def test_history_gave_back_is_the_chosen_accounts(tracker, monkeypatch):
    tracker, _ = tracker
    tracker.initialize()
    monkeypatch.setattr(kite_session, "ACCOUNTS", B_BOOK)
    with tracker.repo.connect() as c:
        keep_gains.record_best(c, "2026-11-11", 5000.0, at(10, 0), account="primary")
        keep_gains.record_best(c, "2026-11-11", 1000.0, at(15, 50), close=True, account="primary")
        keep_gains.record_best(c, "2026-11-11", 900.0, at(15, 50), close=True, account="second")
    evening = at(20, 0)
    assert [(r["best"], r["given_back"]) for r in tracker.gave_back_record("primary", evening)["rows"]] == [(5000.0, 4000.0)]
    assert [(r["best"], r["given_back"]) for r in tracker.gave_back_record("second", evening)["rows"]] == [(900.0, 0.0)]


# ── migration 13 on a live-shaped (version 12) file ──────────────────────────────────────────────────────────────────
def test_migration_13_keys_by_account_and_drops_the_mixed_best(tmp_path, monkeypatch):
    from shared.observability.sqlite_migrations import migrate
    from trades.migrations import MIGRATIONS
    monkeypatch.setattr(kite_session, "ACCOUNTS", B_BOOK)
    path = tmp_path / "tracker.sqlite3"
    migrate(path, MIGRATIONS[:12], foreign_keys=False)
    book_close = {"value": -80707.0, "scope": "BOOK", "scope_label": "Account B (main)", "version": 2,
                  "tracked": [{"account": "primary", "label": "Account A", "value": 30000.0, "state": "MARKET_CLOSED"}]}
    total = {"value": 900.0, "scope": "ALL_ACCOUNTS", "version": 2,
             "accounts": [{"account": "primary", "value": 400.0}, {"account": "second", "value": 500.0}]}
    with sqlite3.connect(path) as c:
        c.executemany("INSERT INTO personal_day_net(session, payload, kept_at) VALUES (?,?,?)",
                      [("2026-11-05", '{"value": 1.5}', "x"), (DAY, json.dumps(book_close), "y"),
                       ("2026-11-11", json.dumps(total), "z")])
        c.executemany("INSERT INTO personal_day_best(session, best, best_at, close, close_at, given_back, updated_at) "
                      "VALUES (?,?,?,?,?,?,?)", [("2026-11-05", 10.0, "t", 1.5, "t", 8.5, "t"),
                                                 (DAY, 75002.0, "t", -80707.0, "t", 155709.0, "t"),
                                                 ("2026-11-11", 900.0, "t", 900.0, "t", 0.0, "t")])
    result = ensure_personal_schema(path)
    assert 13 in result.applied and result.backup_path                       # backed up before it ran
    with sqlite3.connect(path) as c:
        best = c.execute("SELECT account, session, best, given_back FROM personal_day_best ORDER BY session").fetchall()
        nets = {(a, s): json.loads(p) for a, s, p in c.execute("SELECT account, session, payload FROM personal_day_net")}
    assert best == [("primary", "2026-11-05", 10.0, 8.5)]                    # one-account row: primary's; mixed: gone
    assert nets[("primary", "2026-11-05")] == {"value": 1.5}
    assert nets[("second", DAY)]["value"] == -80707.0 and nets[("primary", DAY)]["value"] == 30000.0
    assert nets[("primary", "2026-11-11")]["value"] == 400.0 and nets[("second", "2026-11-11")]["value"] == 500.0
    with sqlite3.connect(path) as c:
        c.row_factory = sqlite3.Row
        rows = keep_gains.gave_back_sessions(c, None, "second")["rows"]
    assert [(r["session"], r["close"], r["best"], r["recorded"]) for r in rows] == [
        (DAY, -80707.0, None, False), ("2026-11-11", 500.0, None, False)]  # B's own close, best honestly not recorded
    assert ensure_personal_schema(path).applied == []


@pytest.mark.parametrize("call", [lambda c: keep_gains.best_row(c, DAY),
                                  lambda c: keep_gains.gave_back_sessions(c, None)])
def test_every_read_names_its_account(tmp_path, call):
    path = tmp_path / "t.sqlite3"
    ensure_personal_schema(path)
    with sqlite3.connect(path) as c, pytest.raises(TypeError):
        call(c)
