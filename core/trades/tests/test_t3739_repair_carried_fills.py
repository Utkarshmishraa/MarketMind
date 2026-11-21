"""T-3739 (reopened 19 Nov 2026: account A's closed total still +4,23,459.61; two carried legs showed 44,313.75 and
44,244.00 "booked earlier" with only two fills each in their records).

Root cause: the carry-in kept only the MONEY a leg booked in earlier sessions (``carry_in.realised_before``). The next
fills read replaced the record's fill list with the lots still held and the new session's fills, so the fills of the
part exits were dropped from the record (and, before 17 Nov, their orders' charges were never counted). The money was
real (the server's stored fills of the two sessions book exactly it); the record just could not show it.

Fixed: the carry-in keeps those fills (``carry_in.fills_before``) and the leg lists them first, so a closed carried
leg's fills are every fill of the leg and add up to its gross. ``trades.repair_carried_fills`` rebuilds the fills and
the charges of legs stored before the fix from the server's stored fills: dry run by default, --apply refused in the
change freeze, idempotent, nothing else in the record changes.

Fixture: the shape of the reopened NIFTY leg on an anonymised contract: Thursday five buys (325), Friday four part
exits, one more lot bought and a fifth exit (65 carried), sold on Monday. Mocked server store, fixed clock, temporary
database; never live data."""
import copy
import json
from datetime import datetime

import pytest

import shared.session
from trades import fills_basis, repair_carried_fills
from trades.personal_trades import IST
from trades.personal_views import ViewsMixin
from trades.tests.test_personal_trades import fill
from trades.tests.test_t2809_carried_entry_fills import SYMBOL, at, env, read, row  # noqa: F401

THU, FRI, MON = (datetime(2026, 11, d, tzinfo=IST) for d in (5, 6, 9))
FILLS_THU = [fill("BUY", 65, 201.6, at(THU, 14, 33), "t1", SYMBOL), fill("BUY", 65, 201.65, at(THU, 14, 33, 1), "t2", SYMBOL),
             fill("BUY", 65, 201.7, at(THU, 14, 33, 2), "t3", SYMBOL), fill("BUY", 65, 193.9, at(THU, 15, 1), "t4", SYMBOL),
             fill("BUY", 65, 190.45, at(THU, 15, 5), "t5", SYMBOL)]
for _f in FILLS_THU[:3]:
    _f["order_id"] = "o1"   # one order filled in three parts
FILLS_FRI = [fill("SELL", 65, 290.0, at(FRI, 12, 30), "f1", SYMBOL), fill("SELL", 65, 290.0, at(FRI, 12, 30, 1), "f2", SYMBOL),
             fill("SELL", 65, 279.35, at(FRI, 12, 50), "f3", SYMBOL), fill("SELL", 65, 353.7, at(FRI, 14, 10), "f4", SYMBOL),
             fill("BUY", 65, 370.2, at(FRI, 14, 14), "f5", SYMBOL), fill("SELL", 65, 458.0, at(FRI, 15, 15), "f6", SYMBOL)]
FILLS_FRI[1]["order_id"] = "f1"
FILLS_MON = [fill("SELL", 65, 493.25, at(MON, 10, 0), "m1", SYMBOL)]
EVERY = FILLS_THU + FILLS_FRI + FILLS_MON
BOOKED_FRI = 44313.75   # five sales of Friday against Thursday's five buys, first bought first sold
GROSS = 52312.0         # every sale less every buy


def _whole_charges():
    """The charges of every order of the leg (the one formula), whatever session it traded in."""
    orders: dict[str, float] = {}
    for f in EVERY:
        orders[f["order_id"]] = orders.get(f["order_id"], 0.0) + f["quantity"] * f["price"]
    buy = sum(f["quantity"] * f["price"] for f in EVERY if f["side"] == "BUY")
    sell = sum(f["quantity"] * f["price"] for f in EVERY if f["side"] == "SELL")
    return fills_basis.charges("OPTION", "NRML", buy, sell, [round(v, 2) for v in orders.values()],
                               ViewsMixin._costs_cfg(), exchange="NFO", tradingsymbol=SYMBOL)["total"]


def _three_sessions(tracker, server):
    """Thursday to Monday as the Tracker reads them; returns the closed leg of Monday."""
    server.store = {"2026-11-05": FILLS_THU}
    read(server, tracker, at(THU, 15, 10), [row(325, 197.86, 205.0)])
    read(server, tracker, at(THU, 16, 0), [row(325, 197.86, 205.0)])
    read(server, tracker, at(FRI, 7, 45), [row(325, 197.86, 205.0, overnight=325, close=205.0)])   # Kite's book reset
    server.store["2026-11-06"] = FILLS_FRI
    read(server, tracker, at(FRI, 15, 20), [row(65, 370.2, 447.0, overnight=325, close=205.0)])
    read(server, tracker, at(FRI, 16, 0), [row(65, 370.2, 447.0, overnight=325, close=205.0)])
    read(server, tracker, at(MON, 7, 45), [row(65, 370.2, 447.0, overnight=65, close=447.0)])
    server.store["2026-11-09"] = FILLS_MON
    read(server, tracker, at(MON, 10, 5), [row(0, 0.0, 493.25, overnight=65, close=447.0)])
    read(server, tracker, at(MON, 16, 0), [row(0, 0.0, 493.25, overnight=65, close=447.0)])
    return _closed(tracker)


def _closed(tracker):
    items = [i for i in tracker.closed_trades(MON.date(), MON.date())["items"] if i["tradingsymbol"] == SYMBOL]
    assert len(items) == 1, items
    return items[0]


def _adds_up_to(fills):
    return round(sum((1 if f["side"] == "SELL" else -1) * f["qty"] * f["price"] for f in fills), 2)


def test_a_closed_carried_leg_lists_every_fill_and_they_add_up_to_its_gross(env):
    tracker, server = env
    leg = _three_sessions(tracker, server)
    assert leg["gross_since_entry"] == GROSS and leg["booked_earlier"] == BOOKED_FRI
    # old code: only the carried lot's buy and Monday's sale were listed (2 fills adding up to 7,998.25)
    assert [f["trade_id"] for f in leg["fills"]] == ["t1", "t2", "t3", "t4", "t5", "f1", "f2", "f3", "f4", "f6", "f5", "m1"]
    assert _adds_up_to(leg["fills"]) == GROSS and leg["fill_count"] == 12 and leg["fills_earlier_reason"] is None
    earlier = [f for f in leg["fills"] if f.get("earlier_session")]
    assert [f["session"] for f in earlier] == ["2026-11-05"] * 5 + ["2026-11-06"] * 5
    assert _adds_up_to(earlier) == BOOKED_FRI                      # the fills behind the money booked earlier
    whole = _whole_charges()
    assert leg["charges_since_entry_scope"] == fills_basis.CHARGES_SCOPE_ALL
    assert abs(leg["charges_since_entry"] - whole) <= 0.05 and abs(leg["net_since_entry"] - (GROSS - whole)) <= 0.05


def _payloads(repo):
    with repo.connect() as conn:
        return {r["id"]: json.loads(r["payload"]) for r in conn.execute("SELECT id, payload FROM personal_positions")}


def _old_record(tracker, server):
    """The closed Monday leg as the code before the fix stored it: a carry-in with the money booked earlier but
    neither its fills nor its charges. Returns (id, what the fixed code kept)."""
    leg = _three_sessions(tracker, server)
    rid = leg["id"]
    stored = _payloads(tracker.repo)[rid]
    want = {k: stored["carry_in"].pop(k) for k in ("fills_before", "charges_before")}
    for k in ("fills_before_reason", "charges_before_reason"):
        stored["carry_in"].pop(k, None)
    with tracker.repo.connect() as conn:
        conn.execute("UPDATE personal_positions SET payload=? WHERE id=?", (json.dumps(stored, sort_keys=True), rid))
    tracker._carry_entry_cache.clear()   # a fresh process: the store is read again
    tracker._closed_kept.clear()         # T-4199: ... and its kept closed-trades answers are empty
    return rid, want


def _main(tmp_path, tracker, *extra):
    return repair_carried_fills.main(["--db", str(tmp_path / "tracker.sqlite3"), "--out", str(tmp_path / "out"),
                                      *extra], tracker=tracker)


def _plan(tmp_path):
    return json.loads(sorted((tmp_path / "out").glob(repair_carried_fills.PLAN_PREFIX + "-*.json"))[-1].read_text(encoding="utf-8"))


_REFUSAL = shared.session.live_data_write_refusal


def _clock(monkeypatch, hour):
    """The tool's freeze check at a fixed time of Mon 16 Nov 2026 (the rule itself is the real one)."""
    now = datetime(2026, 11, 16, hour, 0, tzinfo=IST)
    monkeypatch.setattr(shared.session, "live_data_write_refusal",
                        lambda _now, what, schedule=None: _REFUSAL(now, what, schedule))


def test_dry_run_plans_the_fills_and_charges_the_fix_keeps_and_changes_nothing(env, tmp_path, capsys):
    tracker, server = env
    rid, want = _old_record(tracker, server)
    old = _closed(tracker)
    assert old["fill_count"] == 2 and _adds_up_to(old["fills"]) == 7998.25        # the reopened leg: 2 fills on screen
    assert old["fills_earlier_reason"] == fills_basis.FILLS_BEFORE_NOT_KEPT
    assert old["charges_since_entry_scope"] == fills_basis.CHARGES_SCOPE_WITHOUT_EARLIER
    before = _payloads(tracker.repo)
    assert _main(tmp_path, tracker) == 0
    assert _payloads(tracker.repo) == before                                      # the dry run never writes
    plan = _plan(tmp_path)
    after = json.loads(next(c for c in plan["changes"] if c["id"] == rid)["after"])
    assert after["carry_in"]["fills_before"] == want["fills_before"]              # the same rows the fixed carry-in keeps
    assert after["carry_in"]["charges_before"] == want["charges_before"] and want["charges_before"] > 0
    leg = next(r for r in plan["legs"] if r["id"] == rid)
    assert (leg["before"]["fills_listed"], leg["before"]["fills_add_up_to"]) == (2, 7998.25)
    assert (leg["after"]["fills_listed"], leg["after"]["fills_add_up_to"]) == (12, GROSS)
    assert leg["after"]["gross_since_entry"] == leg["before"]["gross_since_entry"] == GROSS   # the money never moves
    assert abs(leg["before"]["net_since_entry"] - leg["after"]["net_since_entry"] - want["charges_before"]) <= 0.01
    # nothing but the carry-in's fills and charges and the audit row changes
    old_payload = copy.deepcopy(before[rid])
    assert {k: v for k, v in after.items() if k not in ("carry_in", "repair_history")} == \
        {k: v for k, v in old_payload.items() if k not in ("carry_in", "repair_history")}
    assert {k: v for k, v in after["carry_in"].items()
            if not k.startswith(("charges_before", "fills_before"))} == old_payload["carry_in"]
    assert after["repair_history"][-1]["type"] == "CARRY_IN_PART_EXITS"
    out = capsys.readouterr().out
    assert "2 fill(s) listed adding up to 7998.25 of gross 52312.0" in out and "DRY RUN" in out


def test_apply_is_refused_in_the_change_freeze_and_off_market_repairs_once(env, tmp_path, monkeypatch, capsys):
    tracker, server = env
    rid, _ = _old_record(tracker, server)
    assert _main(tmp_path, tracker) == 0
    before = _payloads(tracker.repo)
    _clock(monkeypatch, 10)
    with pytest.raises(SystemExit, match="change freeze"):
        _main(tmp_path, tracker, "--apply", "--plan", "latest")
    assert _payloads(tracker.repo) == before
    _clock(monkeypatch, 20)
    assert _main(tmp_path, tracker, "--apply", "--plan", "latest") == 0
    assert list((tmp_path / "out").glob("tracker-before-*.sqlite3"))              # backup first
    leg, whole = _closed(tracker), _whole_charges()
    assert leg["fill_count"] == 12 and _adds_up_to(leg["fills"]) == GROSS == leg["gross_since_entry"]
    assert leg["charges_since_entry_scope"] == fills_basis.CHARGES_SCOPE_ALL
    assert abs(leg["net_since_entry"] - (GROSS - whole)) <= 0.05
    # idempotent: the same plan again changes nothing, and a new dry run finds nothing left to repair
    repaired = _payloads(tracker.repo)
    capsys.readouterr()
    assert _main(tmp_path, tracker, "--apply", "--plan", "latest") == 0
    assert "applied 0, already applied 1" in capsys.readouterr().out and _payloads(tracker.repo) == repaired
    tracker._carry_entry_cache.clear()
    assert _main(tmp_path, tracker) == 0
    assert _plan(tmp_path)["changes"] == [] and _payloads(tracker.repo) == repaired


def test_a_leg_whose_stored_fills_book_another_sum_is_left_alone(env, tmp_path):
    tracker, server = env
    rid, _ = _old_record(tracker, server)
    server.store["2026-11-06"] = [f for f in FILLS_FRI if f["trade_id"] != "f3"]   # the store misses a Friday sale
    assert _main(tmp_path, tracker) == 0
    plan = _plan(tmp_path)
    leg = next(r for r in plan["legs"] if r["id"] == rid)
    assert leg["ok"] is False and ("do not match" in leg["reason"] or "book" in leg["reason"])
    assert plan["changes"] == []


def test_charges_the_fixed_carry_in_already_kept_are_not_replaced(env, tmp_path):
    """A leg carried in between 17 and 19 Nov 2026 has its earlier charges but not the fills: only the fills are added."""
    tracker, server = env
    leg = _three_sessions(tracker, server)
    stored = _payloads(tracker.repo)[leg["id"]]
    kept = stored["carry_in"]["charges_before"]
    stored["carry_in"].pop("fills_before")
    stored["carry_in"].pop("fills_before_reason", None)
    stored["carry_in"]["charges_before"] = round(kept + 1.0, 2)                    # a figure only the record holds
    with tracker.repo.connect() as conn:
        conn.execute("UPDATE personal_positions SET payload=? WHERE id=?", (json.dumps(stored, sort_keys=True), leg["id"]))
    tracker._carry_entry_cache.clear()
    assert _main(tmp_path, tracker) == 0
    after = json.loads(_plan(tmp_path)["changes"][0]["after"])
    assert after["carry_in"]["charges_before"] == round(kept + 1.0, 2) and len(after["carry_in"]["fills_before"]) == 10


def test_a_leg_still_open_is_left_for_a_run_after_it_has_closed():
    """The running Tracker rewrites an open record at every read: planned, it would stop the whole apply (a record
    changed since the plan aborts the one transaction) and the closed legs would stay as they are."""
    carry = {"day": "2026-11-09", "from_session": "2026-11-05", "overnight_quantity": 65, "realised_before": 44313.75}
    assert repair_carried_fills.missing({"status": "CLOSED", "carry_in": carry}) == (True, True)
    assert repair_carried_fills.missing({"status": "OPEN", "carry_in": carry}) == (False, False)
