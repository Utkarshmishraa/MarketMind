"""T-4203 (live 19 Nov 2026, Account B, NIFTY 25150 Call: 195 carried in, sold 09:29, bought again at 09:37, 10:06 and
10:37, each re-entry closed in turn): the closed list held FOUR records with one In (220.52), one Out (126.65) and one
exit time (09:29:33), three of them with no net, and the day's gross, net and charges counted the carried leg's loss
four times.

Root cause: the book-day rule of the old build (T-4013) read the next session's day after a same-day re-entry, so the
carry-in (``_mark_carried_in``) took the re-entry's OPEN record for a leg carried into that day and renumbered it leg 1,
the number of the CARRIED leg the 09:29 sale had closed. When the re-entry closed, the sync matched the record's number
1 to the carried leg and closed the record with that leg's entry, exit and fills; the re-entry's own closed leg (number
2, 3, 4) then had no record and was backfilled as a second one.

T-4013 stops the wrong day. This ticket makes a record close only as the leg it is: the leg its own entry fill started
(``personal_rules.own_leg``), never another leg that carries its number, so a record numbered wrongly (by that build or
any other cause) cannot take the carried leg's figures and cannot be closed while its own leg is still open.

Anonymised shape of the live leg; fixed clock, mocked journal, temporary database."""
import json
from datetime import datetime, timezone

import pytest

import shared.session
from trades import fills_basis, repair_duplicate_closes
from trades.personal_trades import IST
from trades.tests.test_personal_trades import fill, kite_row
from trades.tests.test_t2168_carry_in_realised import env, read  # noqa: F401  (fixture)

SYMBOL = "APLAPOLLO26OCT2140PE"
D4 = datetime(2026, 11, 4, tzinfo=IST)


def at(h, m):
    return D4.replace(hour=h, minute=m)


def net_row(qty, avg, ltp, bought, sold):
    """Kite's net row as the broker's read passes it: the overnight quantity stays all day."""
    return {**kite_row(qty, avg, ltp, overnight=350, close=110.0), "tradingsymbol": SYMBOL,
            "buy_quantity": bought, "sell_quantity": sold}


SOLD_AND_REENTERED = [fill("SELL", 350, 112.0, at(9, 16), "s1", SYMBOL), fill("BUY", 350, 118.0, at(9, 18), "b1", SYMBOL)]
CLOSED_AGAIN = SOLD_AND_REENTERED + [fill("SELL", 350, 121.0, at(9, 40), "s2", SYMBOL)]


def records(repo) -> list[dict]:
    with repo.connect() as conn:
        return [json.loads(r["payload"]) for r in conn.execute("SELECT payload FROM personal_positions").fetchall()]


def renumbered(env_, number):
    """Read the re-entry in, then store its OPEN record the way the old build left it: leg number 1 (the carried leg's)."""
    tracker, upstream, repo = env_
    read(upstream, tracker, at(9, 20), [net_row(350, 118.0, 120.0, 700, 350)], SOLD_AND_REENTERED)
    (pos,) = [r for r in records(repo) if r["status"] == "OPEN"]
    assert pos["leg_no"] == 2 and pos["opened_at_basis"] == "FIRST_FILL"
    with repo.connect() as conn:
        conn.execute("UPDATE personal_positions SET payload=? WHERE id=?",
                     (json.dumps({**pos, "leg_no": number}, sort_keys=True), pos["id"]))
    return pos["id"]


def test_a_record_numbered_as_the_carried_leg_closes_as_its_own_leg(env):  # noqa: F811
    tracker, upstream, repo = env
    mine = renumbered(env, 1)
    read(upstream, tracker, at(9, 41), [net_row(0, 0.0, 121.0, 700, 700)], CLOSED_AGAIN)
    by_id = {r["id"]: r for r in records(repo)}
    leg = by_id[mine]
    assert leg["status"] == "CLOSED" and leg["leg_no"] == 2                  # old: leg 1, the carried leg's figures
    assert (leg["entry_price"], leg["exit_price"]) == (118.0, 121.0)         # old: exit 112.0 (the 09:16 sale)
    assert leg["pnl_basis"] == fills_basis.BASIS and leg["realised"] == 350 * (121.0 - 118.0)
    assert sorted(r["leg_no"] for r in by_id.values()) == [1, 2]              # old: a third record, leg 2's backfill
    assert all(r["exit_price"] != 121.0 for r in by_id.values() if r["leg_no"] == 1)


def test_a_record_numbered_as_the_carried_leg_is_not_closed_while_its_own_leg_is_open(env):  # noqa: F811
    tracker, upstream, repo = env
    mine = renumbered(env, 1)
    read(upstream, tracker, at(9, 25), [net_row(350, 118.0, 121.0, 700, 350)], SOLD_AND_REENTERED)
    leg = {r["id"]: r for r in records(repo)}[mine]
    assert leg["status"] == "OPEN"                                            # old: closed with the carried leg's fills
    assert leg["leg_no"] == 2                                                 # healed from the leg's own number
    assert len([r for r in records(repo) if r["status"] == "OPEN"]) == 1


def test_the_entry_fill_tells_which_leg_a_record_is():
    from trades.personal_rules import entered_on, own_leg
    carried = {"leg_no": 1, "status": "CLOSED", "side": "BUY", "carried": True, "entry_at": None}
    reentry = {"leg_no": 2, "status": "CLOSED", "side": "BUY", "carried": False, "entry_at": "2026-11-04T03:48:00+00:00"}
    pos = {"leg_no": 1, "side": "BUY", "opened_at": "2026-11-04T03:48:00+00:00", "opened_at_basis": "FIRST_FILL"}
    assert own_leg(pos, [carried, reentry], "CLOSED") is reentry
    assert entered_on(pos, carried) is False and entered_on(pos, reentry) is True
    assert own_leg({**pos, "opened_at_basis": "FIRST_SEEN_BY_TRACKER"}, [carried, reentry], "CLOSED") is carried   # no entry time: its number
    assert own_leg({**pos, "leg_no": 1, "opened_at": "2026-11-04T05:00:00+00:00"}, [carried, reentry], "CLOSED") is None
    assert own_leg({**pos, "side": "SELL"}, [carried, reentry], "CLOSED") is None


# ── the repair of the records the old build stored (trades.repair_duplicate_closes) ──────────────────────────────────
def _stored_copy(tracker, repo):
    """The live shape: the carried leg's closed record, the re-entry's own closed record and a COPY of the carried leg's
    close under the re-entry's entry time (what the old build stored). Returns (copy id, {id: payload})."""
    by_leg = {r["leg_no"]: r for r in records(repo) if r["status"] == "CLOSED"}
    carried, own = by_leg[1], by_leg[2]
    dup = {**own, "id": "dup000000001", "leg_no": 1, "entry_price": carried["entry_price"],
           "avg_price": carried["avg_price"], "exit_price": carried["exit_price"], "closed_at": carried["closed_at"],
           "quantity": carried["quantity"], "realised": carried["realised"]}
    with repo.connect() as conn:
        tracker._save(conn, dup, datetime(2026, 11, 4, 10, 0, tzinfo=timezone.utc))
    return dup["id"], {r["id"]: r for r in records(repo)}


def _flow(env_):
    tracker, upstream, repo = env_
    read(upstream, tracker, at(9, 20), [net_row(350, 118.0, 120.0, 700, 350)], SOLD_AND_REENTERED)
    read(upstream, tracker, at(9, 41), [net_row(0, 0.0, 121.0, 700, 700)], CLOSED_AGAIN)
    return _stored_copy(tracker, repo)


def _repair(tmp_path, *extra):
    return repair_duplicate_closes.main(["--db", str(tmp_path / "tracker.sqlite3"), "--out", str(tmp_path / "out"),
                                         *extra])


def _closed_ids(repo):
    return sorted(r["id"] for r in records(repo) if r["status"] == "CLOSED")


def _last_plan(tmp_path):
    plans = sorted((tmp_path / "out").glob(repair_duplicate_closes.PLAN_PREFIX + "-*.json"))
    return json.loads(plans[-1].read_text(encoding="utf-8"))


def test_the_repair_supersedes_the_copy_dry_run_first_then_once(env, tmp_path, monkeypatch, capsys):  # noqa: F811
    tracker, upstream, repo = env
    dup_id, before = _flow(env)
    assert len(_closed_ids(repo)) == 3                                        # one close, three closed records
    refusal = shared.session.live_data_write_refusal

    def clock(hour):
        now = datetime(2026, 11, 19, hour, 0, tzinfo=IST)
        monkeypatch.setattr(shared.session, "live_data_write_refusal",
                            lambda _now, what, schedule=None: refusal(now, what, schedule))
    assert _repair(tmp_path) == 0
    assert {r["id"]: r for r in records(repo)} == before                      # the dry run never writes
    assert "SUPERSEDED" in capsys.readouterr().out
    clock(10)
    with pytest.raises(SystemExit, match="change freeze"):
        _repair(tmp_path, "--apply", "--plan", "latest")
    assert {r["id"]: r for r in records(repo)} == before
    clock(20)
    assert _repair(tmp_path, "--apply", "--plan", "latest") == 0
    assert list((tmp_path / "out").glob("tracker-before-*.sqlite3"))          # the backup came first
    after = {r["id"]: r for r in records(repo)}
    assert after[dup_id]["status"] == "SUPERSEDED"
    assert after[dup_id]["repair_history"][-1]["type"] == "DUPLICATE_CLOSE_OF_ANOTHER_LEG"
    assert _closed_ids(repo) == sorted(i for i in before if i != dup_id) and len(_closed_ids(repo)) == 2
    assert {k: v for k, v in after[dup_id].items() if k not in ("status", "repair_history")} == \
        {k: v for k, v in before[dup_id].items() if k not in ("status", "repair_history")}   # only the status + audit
    assert all(after[i] == before[i] for i in before if i != dup_id)           # the real legs are untouched
    capsys.readouterr()
    assert _repair(tmp_path, "--apply", "--plan", "latest") == 0               # idempotent
    assert "applied 0, already applied 1" in capsys.readouterr().out
    assert _repair(tmp_path) == 0
    assert _last_plan(tmp_path)["changes"] == []                              # nothing left to repair


def test_a_copy_with_no_record_of_its_own_leg_is_left_alone(env, tmp_path):  # noqa: F811
    tracker, upstream, repo = env
    dup_id, before = _flow(env)
    own = next(i for i, r in before.items() if r["leg_no"] == 2)
    with repo.connect() as conn:
        conn.execute("DELETE FROM personal_positions WHERE id=?", (own,))
    assert _repair(tmp_path) == 0
    plan = _last_plan(tmp_path)
    assert plan["changes"] == [] and "would lose the trade" in plan["legs"][0]["reason"]
