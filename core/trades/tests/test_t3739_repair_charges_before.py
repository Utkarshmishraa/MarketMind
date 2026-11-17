"""T-3739 follow-up: the off-market repair of legs carried in before the fix (their carry-in kept no charges for the part
exits booked in earlier sessions, so the closed net left them out). The repair recomputes ``charges_before`` from the
server's stored fills with the fix's own functions; dry run by default, --apply refused in the change freeze, nothing
else in the record changes. Fixture: the T-3739 Friday / Monday leg (NIFTY 24800 CE), its stored carry-in stripped
back to the pre-fix shape. Mocked server, fixed clock, temporary database; never live data."""
import copy
import json
from datetime import datetime

import pytest

import shared.session
from trades import fills_basis, repair_charges_before
from trades.personal_trades import IST
from trades.personal_views import ViewsMixin
from trades.tests.test_personal_trades import fill, setup  # noqa: F401
from trades.tests.test_t3180_kite_book_basis import A, at
from trades.tests.test_t3739_carried_closed_total import FILLS, _close_monday

FRIDAY, MONDAY = "2026-10-30", "2026-11-02"


def _payloads(repo):
    with repo.connect() as conn:
        return {r["id"]: json.loads(r["payload"]) for r in conn.execute("SELECT id, payload FROM personal_positions")}


def _old_record(tracker, upstream, repo):
    """The closed Monday leg as the code before T-3739 stored it: carry-in without charges_before. Returns (id, the
    charges_before the fixed code computed)."""
    leg = _close_monday(tracker, upstream)
    rid = leg["id"]
    stored = _payloads(repo)[rid]
    want = stored["carry_in"].pop("charges_before")
    stored["carry_in"].pop("charges_before_reason", None)
    with repo.connect() as conn:
        conn.execute("UPDATE personal_positions SET payload=? WHERE id=?", (json.dumps(stored, sort_keys=True), rid))
    # the server's store: every fill of both sessions (the Tracker keeps those of the asked session only)
    upstream.fills = [fill("BUY", 325, 200.0, at(FRIDAY, 9, 20), "a1", A), fill("BUY", 65, 370.2, at(FRIDAY, 10), "a2", A),
                      fill("SELL", 325, 336.35, at(FRIDAY, 14), "a3", A), fill("SELL", 65, 500.0, at(MONDAY, 10), "m1", A)]
    tracker._carry_entry_cache.clear()   # a fresh process: the store is read again
    return rid, want


def _closed_a(tracker):
    day = at(MONDAY, 0).date()
    return next(i for i in tracker.closed_trades(day, day)["items"] if i["tradingsymbol"] == A)


def _whole():
    buy = sum(q * p for s, q, p, _ in FILLS if s == "BUY")
    sell = sum(q * p for s, q, p, _ in FILLS if s == "SELL")
    return fills_basis.charges("OPTION", "NRML", buy, sell, [q * p for _, q, p, _ in FILLS], ViewsMixin._costs_cfg(),
                               exchange="NFO", tradingsymbol=A)["total"]


def _main(tmp_path, tracker, *extra):
    return repair_charges_before.main(["--db", str(tmp_path / "tracker.sqlite3"), "--out", str(tmp_path / "out"),
                                       *extra], tracker=tracker)


def test_dry_run_plans_the_fix_s_charges_and_changes_nothing(setup, tmp_path, capsys):
    tracker, upstream, repo = setup
    rid, want = _old_record(tracker, upstream, repo)
    old = _closed_a(tracker)
    assert old["charges_since_entry_scope"] == fills_basis.CHARGES_SCOPE_WITHOUT_EARLIER   # the pre-fix leg
    before = _payloads(repo)
    assert _main(tmp_path, tracker) == 0
    assert _payloads(repo) == before                                    # the dry run never writes
    plan = json.loads(next((tmp_path / "out").glob("t3739-charges-before-plan-*.json")).read_text(encoding="utf-8"))
    change = next(c for c in plan["changes"] if c["id"] == rid)
    after = json.loads(change["after"])
    assert after["carry_in"]["charges_before"] == want and want > 0     # the same figure the fixed carry-in keeps
    leg = next(row for row in plan["legs"] if row["id"] == rid)
    assert leg["before"]["charges_before"] is None
    assert leg["after"]["charges_since_entry_scope"] == fills_basis.CHARGES_SCOPE_ALL
    assert abs(leg["before"]["net_since_entry"] - leg["after"]["net_since_entry"] - want) <= 0.01
    # nothing but the carry-in's charges and the audit row changes
    old_payload = copy.deepcopy(before[rid])
    assert {k: v for k, v in after.items() if k not in ("carry_in", "repair_history")} == \
        {k: v for k, v in old_payload.items() if k not in ("carry_in", "repair_history")}
    assert {k: v for k, v in after["carry_in"].items() if not k.startswith("charges_before")} == old_payload["carry_in"]
    assert after["repair_history"][-1]["type"] == "CARRY_IN_CHARGES_BEFORE"
    out = capsys.readouterr().out
    assert "before: charges_before None" in out and "DRY RUN" in out


def test_apply_is_refused_in_the_change_freeze_and_off_market_makes_the_net_every_order(setup, tmp_path, monkeypatch):
    tracker, upstream, repo = setup
    rid, _ = _old_record(tracker, upstream, repo)
    assert _main(tmp_path, tracker) == 0
    before = _payloads(repo)
    real = shared.session.live_data_write_refusal
    held = datetime(2026, 11, 16, 10, 0, tzinfo=IST)
    monkeypatch.setattr(shared.session, "live_data_write_refusal",
                        lambda now, what, schedule=None: real(held, what, schedule))
    with pytest.raises(SystemExit, match="change freeze"):
        _main(tmp_path, tracker, "--apply", "--plan", "latest")
    assert _payloads(repo) == before
    quiet = datetime(2026, 11, 16, 20, 0, tzinfo=IST)
    monkeypatch.setattr(shared.session, "live_data_write_refusal",
                        lambda now, what, schedule=None: real(quiet, what, schedule))
    assert _main(tmp_path, tracker, "--apply", "--plan", "latest") == 0
    assert list((tmp_path / "out").glob("tracker-before-*.sqlite3"))   # backup first
    leg = _closed_a(tracker)
    gross, whole = leg["gross_since_entry"], _whole()
    assert leg["charges_since_entry_scope"] == fills_basis.CHARGES_SCOPE_ALL
    assert abs(leg["charges_since_entry"] - whole) <= 0.05 and abs(leg["net_since_entry"] - (gross - whole)) <= 0.05
    # a second dry run finds nothing left to repair
    for p in (tmp_path / "out").glob("t3739-charges-before-plan-*.json"):
        p.unlink()
    assert _main(tmp_path, tracker) == 0
    plan = json.loads(next((tmp_path / "out").glob("t3739-charges-before-plan-*.json")).read_text(encoding="utf-8"))
    assert all(c["id"] != rid for c in plan["changes"])


def test_a_leg_whose_stored_fills_book_another_sum_is_left_alone(setup, tmp_path):
    tracker, upstream, repo = setup
    rid, _ = _old_record(tracker, upstream, repo)
    upstream.fills = [f for f in upstream.fills if f["trade_id"] != "a3"]   # the store misses the Friday sale
    tracker._carry_entry_cache.clear()
    assert _main(tmp_path, tracker) == 0
    plan = json.loads(next((tmp_path / "out").glob("t3739-charges-before-plan-*.json")).read_text(encoding="utf-8"))
    leg = next(row for row in plan["legs"] if row["id"] == rid)
    assert leg["ok"] is False and ("do not match" in leg["reason"] or "book" in leg["reason"])
    assert all(c["id"] != rid for c in plan["changes"])
