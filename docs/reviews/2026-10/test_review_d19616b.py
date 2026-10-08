import json
from datetime import timedelta
from trade_tracker.tests.test_personal_trades import (NOW, setup, run, sync, fill, scenario, kite_row, _stored)  # noqa


def _old_code_false_close(repo, at):
    """What the pre-d19616b code stored at the first sync of D for a re-entered carried leg (T-405, live 8 Oct):
    the D-1 record closed with no leg (UNKNOWN_NO_FILLS, closed_at = D)."""
    with repo.connect() as conn:
        for r in conn.execute("SELECT payload FROM personal_positions WHERE status='OPEN'").fetchall():
            p = json.loads(r["payload"])
            p.update(status="CLOSED", closed_at=at.isoformat(), realised=None, pnl_basis="UNKNOWN_NO_FILLS",
                     unrealised=0.0, pnl=None, leg_pnl=None)
            conn.execute("UPDATE personal_positions SET status='CLOSED', closed_at=?, payload=? WHERE id=?",
                         (p["closed_at"], json.dumps(p), p["id"]))


def test_deploy_over_morning_state(setup):
    tracker, upstream, repo = setup
    d1 = NOW - timedelta(days=1)
    t1 = [d1 + timedelta(minutes=m) for m in (0, 5, 10)]
    scenario(upstream, [kite_row(350, 100.0, 101.0)],
             [fill("BUY", 350, 95.0, t1[0], "y1"), fill("SELL", 350, 97.0, t1[1], "y2"), fill("BUY", 350, 100.0, t1[2], "y3")])
    run(sync(upstream, tracker, t1[2] + timedelta(minutes=1), price_alerts=False))
    t = [NOW + timedelta(minutes=m) for m in (0, 1, 5, 6)]
    _old_code_false_close(repo, t[0])
    scenario(upstream, [kite_row(350, 100.0, 95.0, overnight=350)], [])
    run(sync(upstream, tracker, t[1], price_alerts=False))      # new code: opens a D record (no OPEN stored)
    day = tracker.positions(t[1], "all")["day"]
    print("\nwhile open:", {k: day[k] for k in ("trades", "open_legs", "realised")}, day["budget"]["unavailable"])
    flat = kite_row(0, 0.0, 90.0, overnight=350, realised=0.0, pnl=-3500.0)
    scenario(upstream, [flat], [fill("SELL", 350, 90.0, t[2], "s")])
    run(sync(upstream, tracker, t[2], price_alerts=False))
    run(sync(upstream, tracker, t[3], price_alerts=False))
    day = tracker.positions(t[3], "all")["day"]
    items = tracker.closed_trades(NOW.date(), NOW.date())["items"]
    print("after close:", {k: day[k] for k in ("trades", "realised")}, "realised_net", day["budget"].get("realised_net"),
          "closed today gross", [i["gross_pnl"] for i in items])
    print("PERSONAL_CLOSED count", [e["event_type"] for e in upstream.inbox].count("PERSONAL_CLOSED"))
