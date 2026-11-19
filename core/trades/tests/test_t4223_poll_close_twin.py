"""T-4223 (live 19 Nov 2026, Account B): two closed rows read "Net not known: its Kite fills were not read" (NIFTY 25250
Call closed 10:58 IST, HYUNDAI 2160 Call 10:24), each with a same-minute twin that has a net.

What happened: the tracker saw each leg open and close by polling the positions read alone (the trade journal of the lead
account was not read, T-3844), so it stored a poll-based record (``UNKNOWN_NO_FILLS``: exit = the last polled price, no
fills). The old build's book-day rule (T-4013) stored every record of that window with the NEXT session's date, so when
the fills came the pass of the real day did not list the poll-based record among today's records: it was never
reconciled with its fills leg and the leg was stored a SECOND time from the fills (first seen 15 s and 6 min after the
poll close). Two more gaps hid the same twin: a poll-based record keeps the LAST quantity the positions read showed
(HYUNDAI: one lot left after two of three were sold), so even listed it matched no leg of three lots.

Fix: a poll-based close seen closing today but dated after today is today's record (``_dated_after_its_close``), and a
poll-based record that kept only what was left after part sales still matches the leg it lies inside. The stored twins
are retired by trades.repair_poll_copies (dry run by default). Anonymised live shapes; fixed clock, mocked journal."""
import json
from datetime import datetime, timezone

import pytest

import shared.session
from trades import fills_basis, repair_poll_copies
from trades.personal_trades import IST
from trades.tests.test_personal_trades import fill, kite_row
from trades.tests.test_t2168_carry_in_realised import env, read  # noqa: F401  (fixture)

SYMBOL = "NIFTYB26NOV25250CE"
D19 = datetime(2026, 11, 19, tzinfo=IST)


def at(h, m, s=0):
    return D19.replace(hour=h, minute=m, second=s)


def row(qty, avg, ltp):
    return {**kite_row(qty, avg, ltp), "tradingsymbol": SYMBOL, "lot_size": 65, "lots": qty // 65 if qty else None,
            "underlying": "NIFTYB", "strike": 25250.0, "option_type": "CE", "expiry": "2026-11-26"}


def records(repo) -> list[dict]:
    with repo.connect() as conn:
        return [json.loads(r["payload"]) for r in conn.execute("SELECT payload FROM personal_positions").fetchall()]


def _closed(repo):
    return [r for r in records(repo) if r["status"] == "CLOSED"]


def _misdated(repo, session="2026-11-20"):
    """What the old build left: the poll-based record carries the next session's date."""
    with repo.connect() as conn:
        for pos in records(repo):
            conn.execute("UPDATE personal_positions SET payload=? WHERE id=?",
                         (json.dumps({**pos, "session_date": session}, sort_keys=True), pos["id"]))


FILLS = [fill("BUY", 65, 181.8, at(10, 51, 2), "b1", SYMBOL), fill("BUY", 65, 194.7, at(10, 53, 4), "b2", SYMBOL),
         fill("SELL", 130, 172.1, at(10, 58, 3), "s1", SYMBOL)]
FILLS_3_LOTS = [fill("BUY", 195, 34.0, at(10, 12, 13), "b1", SYMBOL), fill("SELL", 130, 31.95, at(10, 19, 50), "s1", SYMBOL),
                fill("SELL", 65, 30.0, at(10, 24, 28), "s2", SYMBOL)]


def _poll_only_whole_quantity(env_):
    tracker, upstream, repo = env_
    read(upstream, tracker, at(10, 51, 5), [row(65, 181.8, 182.0)], None)
    read(upstream, tracker, at(10, 54, 0), [row(130, 188.25, 190.0)], None)
    read(upstream, tracker, at(10, 58, 40), [row(0, 0.0, 173.0)], None)
    (copy,) = records(repo)
    assert copy["status"] == "CLOSED" and copy["pnl_basis"] == "UNKNOWN_NO_FILLS" and copy.get("leg_no") is None
    return copy


def _poll_only_part_sold(env_):
    tracker, upstream, repo = env_
    read(upstream, tracker, at(10, 12, 20), [row(195, 34.0, 34.5)], None)
    read(upstream, tracker, at(10, 20, 0), [row(65, 34.0, 31.0)], None)       # two of the three lots sold meanwhile
    read(upstream, tracker, at(10, 24, 30), [row(0, 0.0, 30.0)], None)
    (copy,) = records(repo)
    assert copy["status"] == "CLOSED" and abs(copy["quantity"]) == 65
    return copy


def test_a_misdated_poll_close_is_one_trade_once_its_fills_are_read(env):  # noqa: F811
    tracker, upstream, repo = env
    _poll_only_whole_quantity(env)
    _misdated(repo)
    read(upstream, tracker, at(11, 5), [row(0, 0.0, 173.0)], FILLS)
    closed = _closed(repo)
    assert len(closed) == 1 and closed[0]["pnl_basis"] == fills_basis.BASIS   # old: two, one with no net
    assert closed[0]["exit_price"] == 172.1 and closed[0]["leg_no"] == 1
    items = tracker.closed_trades(D19.date(), D19.date())["items"]
    assert len(items) == 1 and items[0]["net_pnl"] is not None
    assert [r["status"] for r in records(repo)] == ["CLOSED"]                  # reconciled in place: nothing duplicated


def test_a_poll_copy_that_kept_only_the_last_quantity_is_one_trade_too(env):  # noqa: F811
    tracker, upstream, repo = env
    _poll_only_part_sold(env)
    _misdated(repo)
    read(upstream, tracker, at(10, 30), [row(0, 0.0, 30.0)], FILLS_3_LOTS)
    closed = _closed(repo)
    assert len(closed) == 1 and closed[0]["pnl_basis"] == fills_basis.BASIS   # old: two
    assert abs(closed[0]["quantity"]) == 195 and closed[0]["leg_no"] == 1
    items = tracker.closed_trades(D19.date(), D19.date())["items"]
    assert len(items) == 1 and items[0]["net_pnl"] is not None


def test_a_poll_close_that_overlaps_no_fills_leg_is_left_alone(env):  # noqa: F811
    tracker, upstream, repo = env
    read(upstream, tracker, at(9, 20, 5), [row(65, 150.0, 151.0)], None)
    read(upstream, tracker, at(9, 40, 0), [row(0, 0.0, 152.0)], None)
    _misdated(repo)
    read(upstream, tracker, at(11, 5), [row(0, 0.0, 173.0)], FILLS)
    (earlier,) = _closed(repo)                                                 # never merged into a later trade
    assert earlier["pnl_basis"] == "UNKNOWN_NO_FILLS" and earlier["exit_price"] == 151.0 and not earlier.get("leg_no")


# ── the repair of the twins already stored (trades.repair_poll_copies) ──────────────────────────────────────────────
def _stored_twins(env_, fills, poll):
    """The live shape: the poll-based record (misdated) and the fills leg's own record stored beside it. Built with the
    OLD flow's outcome: the fills record is saved by hand next to the untouched poll record."""
    tracker, upstream, repo = env_
    copy = poll(env_)
    read(upstream, tracker, at(11, 5), [row(0, 0.0, 173.0)], fills)          # the fixed flow: one record
    (done,) = _closed(repo)
    # the fills leg's own record, as the backfill stores it: opened on its first fill, a record of its own
    own = {**done, "id": "fills0000001", "opened_at": fills[0]["at"], "opened_at_basis": "FIRST_FILL"}
    twin = {**copy, "session_date": "2026-11-20", "id": "poll00000001"}
    with repo.connect() as conn:
        conn.execute("DELETE FROM personal_positions")
        for pos in (twin, own):
            tracker._save(conn, pos, datetime(2026, 11, 19, 6, 0, tzinfo=timezone.utc))
    return own["id"], twin["id"], {r["id"]: r for r in records(repo)}


def _repair(tmp_path, *extra):
    return repair_poll_copies.main(["--db", str(tmp_path / "tracker.sqlite3"), "--out", str(tmp_path / "out"), *extra])


def _last_plan(tmp_path):
    plans = sorted((tmp_path / "out").glob(repair_poll_copies.PLAN_PREFIX + "-*.json"))
    return json.loads(plans[-1].read_text(encoding="utf-8"))


@pytest.mark.parametrize("fills,poll", [(FILLS, _poll_only_whole_quantity), (FILLS_3_LOTS, _poll_only_part_sold)])
def test_the_repair_supersedes_the_poll_twin_dry_run_first_then_once(env, tmp_path, monkeypatch, capsys,  # noqa: F811
                                                                        fills, poll):
    tracker, upstream, repo = env
    own_id, twin_id, before = _stored_twins(env, fills, poll)
    assert len(_closed(repo)) == 2
    refusal = shared.session.live_data_write_refusal

    def clock(hour):
        now = datetime(2026, 11, 19, hour, 0, tzinfo=IST)
        monkeypatch.setattr(shared.session, "live_data_write_refusal",
                            lambda _now, what, schedule=None: refusal(now, what, schedule))
    assert _repair(tmp_path) == 0
    assert {r["id"]: r for r in records(repo)} == before                       # the dry run never writes
    assert "SUPERSEDED" in capsys.readouterr().out
    clock(10)
    with pytest.raises(SystemExit, match="change freeze"):
        _repair(tmp_path, "--apply", "--plan", "latest")
    assert {r["id"]: r for r in records(repo)} == before
    clock(20)
    assert _repair(tmp_path, "--apply", "--plan", "latest") == 0
    assert list((tmp_path / "out").glob("tracker-before-*.sqlite3"))           # the backup came first
    after = {r["id"]: r for r in records(repo)}
    assert after[twin_id]["status"] == "SUPERSEDED"
    assert after[twin_id]["repair_history"][-1]["type"] == "POLL_COPY_OF_FILLS_LEG"
    assert after[twin_id]["repair_history"][-1]["own_leg_record"] == own_id
    assert [r["id"] for r in _closed(repo)] == [own_id]
    assert after[own_id] == before[own_id]                                     # the real leg is untouched
    capsys.readouterr()
    assert _repair(tmp_path, "--apply", "--plan", "latest") == 0                # idempotent
    assert "applied 0, already applied 1" in capsys.readouterr().out
    assert _repair(tmp_path) == 0
    assert _last_plan(tmp_path)["changes"] == []                               # nothing left to repair


def test_a_poll_record_with_no_fills_leg_record_of_its_own_is_left_alone(env, tmp_path):  # noqa: F811
    tracker, upstream, repo = env
    own_id, twin_id, _ = _stored_twins(env, FILLS, _poll_only_whole_quantity)
    with repo.connect() as conn:
        conn.execute("DELETE FROM personal_positions WHERE id=?", (own_id,))
    assert _repair(tmp_path) == 0
    plan = _last_plan(tmp_path)
    assert plan["changes"] == [] and "stays a close with no fills" in plan["legs"][0]["reason"]
