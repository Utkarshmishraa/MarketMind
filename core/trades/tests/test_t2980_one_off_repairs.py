"""T-2980: the one-off repairs of two stored Tracker records (the 4 Nov NIFTY 24500 CE stored carried, T-2810; the 4 Nov
NIFTY 23450 CE trailing stop stored 594.30 instead of 593.35, T-2793). Dry run read-only; --apply backs up, applies the
exact plan once, is idempotent. SIMULATED records in a temporary database; never live data."""
import json
from datetime import datetime, timedelta

from trades import fills_basis, repair_t2980
from trades.personal_trades import IST, PersonalTracker
from trades.storage import TradeRepository

NOW = datetime(2026, 11, 12, 1, 0, tzinfo=IST)
FIRST = "2026-11-04T09:20:00+05:30"


def _rec(rid, symbol, **kw):
    base = {"id": rid, "position_key": f"NFO|{symbol}|NRML", "source": "PERSONAL", "tradingsymbol": symbol,
            "exchange": "NFO", "product": "NRML", "kind": "OPTION", "side": "BUY", "status": "CLOSED",
            "session_date": "2026-11-04", "first_seen": FIRST, "closed_at": "2026-11-04T15:00:00+05:30"}
    base.update(kw)
    return base


def _db(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    tracker = PersonalTracker(repo)
    tracker.initialize()
    carried = _rec("c24500", "NIFTY26NOV24500CE", carried=True, leg_no=2, pnl_basis=fills_basis.BASIS,
                   session_realised={"session": "2026-11-04"},
                   fill_list=[{"side": "BUY", "qty": 65, "price": 118.0, "time": "2026-11-04T09:18:00+05:30"}])
    real_carry = _rec("realcarry", "NIFTY26NOV24600CE", carried=True, leg_no=1, pnl_basis=fills_basis.BASIS)
    stop = _rec("s23450", "NIFTY26NOV23450CE", carried=False, leg_no=1,
                trail={"stop": 594.3, "peak": 656.0}, levels={"stop": 436.1, "trailing_stop": 594.3,
                                                               "targets": [576.65, 627.9, 681.15]})
    other = _rec("other", "NIFTY26NOV23500CE", carried=False, leg_no=1, trail={"stop": 594.3})
    with repo.connect() as conn:
        for p in (carried, real_carry, stop, other):
            tracker._save(conn, p, NOW)
        conn.execute("INSERT INTO personal_events (event_id, position_id, type, at, payload) VALUES (?,?,?,?,?)",
                     ("e1", "s23450", "TRAIL_MOVED", "2026-11-04T04:30:00+00:00", json.dumps({"new_stop": 594.3})))
    return repo


def _payloads(repo):
    with repo.connect() as conn:
        return {r["id"]: json.loads(r["payload"]) for r in conn.execute("SELECT id, payload FROM personal_positions")}


def test_dry_run_plans_both_repairs_and_changes_nothing(tmp_path, capsys):
    repo = _db(tmp_path)
    before = _payloads(repo)
    assert repair_t2980.main(["--db", str(tmp_path / "tracker.sqlite3"), "--out", str(tmp_path / "out")]) == 0
    assert _payloads(repo) == before                                     # the dry run never writes
    plan = json.loads(next((tmp_path / "out").glob("t2980-plan-*.json")).read_text(encoding="utf-8"))
    by_id = {c["id"]: json.loads(c["after"]) for c in plan["changes"]}
    assert sorted(by_id) == ["c24500", "s23450"]                         # the real carry and the other contract stay
    assert by_id["c24500"]["carried"] is False and by_id["c24500"]["carry_corrected"]["ticket"] == "T-2810"
    assert by_id["s23450"]["trail"]["stop"] == 593.35 and by_id["s23450"]["levels"]["trailing_stop"] == 593.35
    assert by_id["s23450"]["levels"]["stop"] == 436.1 and by_id["s23450"]["trail"]["peak"] == 656.0
    assert any("e1 TRAIL_MOVED" in n for n in plan["notes"])             # history listed, not rewritten
    assert "DRY RUN" in capsys.readouterr().out


def test_apply_refused_in_the_change_freeze_and_latest_plan_is_found(tmp_path, monkeypatch):
    """T-2980 prepared run: --apply stops while the change freeze holds (fixed clock: Mon 16 Nov 2026 10:00 IST, a
    session) and changes nothing; off-market --plan latest takes the newest dry-run plan."""
    import shared.session
    repo = _db(tmp_path)
    db, out = str(tmp_path / "tracker.sqlite3"), str(tmp_path / "out")
    repair_t2980.main(["--db", db, "--out", out])
    before = _payloads(repo)
    held = datetime(2026, 11, 16, 10, 0, tzinfo=IST)
    real = shared.session.live_data_write_refusal
    monkeypatch.setattr(shared.session, "live_data_write_refusal",
                        lambda now, what, schedule=None: real(held, what, schedule))
    try:
        repair_t2980.main(["--db", db, "--out", out, "--apply", "--plan", "latest"])
        raise AssertionError("not refused")
    except SystemExit as exc:
        assert "change freeze" in str(exc)
    assert _payloads(repo) == before
    quiet = datetime(2026, 11, 16, 20, 0, tzinfo=IST)
    monkeypatch.setattr(shared.session, "live_data_write_refusal",
                        lambda now, what, schedule=None: real(quiet, what, schedule))
    assert repair_t2980.main(["--db", db, "--out", out, "--apply", "--plan", "latest"]) == 0
    assert _payloads(repo)["s23450"]["trail"]["stop"] == 593.35


def test_apply_backs_up_applies_once_and_a_new_plan_is_empty(tmp_path, monkeypatch):
    import shared.session
    monkeypatch.setattr(shared.session, "live_data_write_refusal", lambda now, what, schedule=None: None)
    repo = _db(tmp_path)
    db, out = str(tmp_path / "tracker.sqlite3"), str(tmp_path / "out")
    repair_t2980.main(["--db", db, "--out", out])
    plan_file = next((tmp_path / "out").glob("t2980-plan-*.json"))
    assert repair_t2980.main(["--db", db, "--out", out, "--apply", "--plan", str(plan_file)]) == 0
    assert list((tmp_path / "out").glob("tracker-before-t-2980-*.sqlite3"))
    rows = _payloads(repo)
    assert rows["c24500"]["carried"] is False and rows["s23450"]["trail"]["stop"] == 593.35
    assert rows["other"]["trail"]["stop"] == 594.3 and rows["realcarry"]["carried"] is True
    with repo.connect() as conn:
        assert json.loads(conn.execute("SELECT payload FROM personal_events WHERE event_id='e1'").fetchone()[0]) == {
            "new_stop": 594.3}
    plan = repair_t2980.build_plan(*_load(repo), NOW + timedelta(hours=1))
    assert plan["changes"] == [] and plan["already_corrected_by_tracker"] == ["c24500"]


def _load(repo):
    from trades import carry_repair
    with repo.connect() as conn:
        return carry_repair.load_records(conn), repair_t2980.load_events(conn)
