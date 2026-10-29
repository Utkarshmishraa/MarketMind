"""T-405: a position carried overnight is ONE record across the day boundary.

Reproduces (a) the original bug: at the first sync of D a carried record whose stored leg number (2, a re-entry on
D-1) differs from D's renumbered carried leg 1 was closed and reopened (false PERSONAL_CLOSED, duplicate record:
22550 CE on 8 Oct), and a carried leg 1 closed on D got a second, backfilled record (TATASTEEL on 8 Oct); and (b) the
double count of the reverted first fix d19616b (docs/reviews/2026-10/test_review_d19616b.py): over the live morning
state (D-1 record already mis-closed by the old code + a carried record of D) it counted the carried leg twice, and
it let a stale OPEN row of an earlier session blank the day's figures."""
import json
from datetime import datetime, timedelta

import pytest

import market_schedule

from trade_tracker.tests.test_personal_trades import (NOW, _stored, fill, kite_row, run, scenario, setup,  # noqa: F401
                                                      sync)


def _yesterday(upstream, tracker, reentered):
    # D-1 is the previous SESSION (Thu 1 Oct: 2 Oct holiday, weekend), never the calendar day before (T-2158: a fill's
    # session is market_schedule's, so a fill dated Sunday 4 Oct belongs to the 1 Oct session)
    d1 = datetime.combine(market_schedule.previous_session(NOW.date()), NOW.timetz())
    t1 = [d1 + timedelta(minutes=m) for m in (0, 5, 10)]
    fills = ([fill("BUY", 350, 95.0, t1[0], "y1"), fill("SELL", 350, 97.0, t1[1], "y2"),
              fill("BUY", 350, 100.0, t1[2], "y3")] if reentered else [fill("BUY", 350, 100.0, t1[2], "y3")])
    scenario(upstream, [kite_row(350, 100.0, 101.0)], fills)
    run(sync(upstream, tracker, t1[2] + timedelta(minutes=1), price_alerts=False))
    return d1


def _events(upstream, kind):
    return [e["event_type"] for e in upstream.inbox].count(kind)


@pytest.mark.parametrize("reentered", [False, True], ids=["leg1-yesterday", "leg2-yesterday"])
@pytest.mark.parametrize("fill_late", [False, True], ids=["exit-fill-present", "exit-fill-late"])
def test_carried_leg_is_one_record_never_closed_and_reopened(setup, reentered, fill_late):
    tracker, upstream, repo = setup
    d1 = _yesterday(upstream, tracker, reentered)
    assert [r["leg_no"] for r in _stored(repo) if r["status"] == "OPEN"] == [2 if reentered else 1]
    yesterday = len(_stored(repo))
    opened_before = _events(upstream, "PERSONAL_OPENED")

    t = [NOW + timedelta(minutes=m) for m in (0, 5, 6, 7)]
    scenario(upstream, [kite_row(350, 100.0, 95.0, overnight=350, close=100.0)], [])          # D: carried, no fills yet
    run(sync(upstream, tracker, t[0], price_alerts=False))
    assert _events(upstream, "PERSONAL_CLOSED") == 0                             # T-405: no false close
    assert _events(upstream, "PERSONAL_OPENED") == opened_before                 # ... and no reopen
    assert len(_stored(repo)) == yesterday
    held = [r for r in _stored(repo) if r["status"] == "OPEN"]
    assert len(held) == 1 and held[0]["carried_into"] == NOW.date().isoformat() and held[0]["leg_no"] == 1
    assert held[0]["carry_in"]["from_leg_no"] == (2 if reentered else 1)
    view = tracker.positions(t[0], "all")
    assert view["day"]["open_legs"] == 1 and view["day"]["entries_today"] == 0  # carried, not an entry of today
    assert len(view["items"]) == 1

    flat = kite_row(0, 0.0, 90.0, overnight=350, realised=0.0, pnl=-3500.0, close=100.0)
    scenario(upstream, [flat], [] if fill_late else [fill("SELL", 350, 90.0, t[1], "s")])
    run(sync(upstream, tracker, t[1], price_alerts=False))
    if fill_late:
        assert tracker.closed_trades(NOW.date(), NOW.date())["items"][0]["gross_pnl"] is None
        scenario(upstream, [flat], [fill("SELL", 350, 90.0, t[1], "s")])
        run(sync(upstream, tracker, t[2], price_alerts=False))
    run(sync(upstream, tracker, t[3], price_alerts=False))

    assert len(_stored(repo)) == yesterday                                       # closed in place, no second record
    today_items = tracker.closed_trades(NOW.date(), NOW.date())["items"]
    assert len(today_items) == 1 and today_items[0]["gross_pnl"] == -3500.0 and today_items[0]["carried"] is True
    both = tracker.closed_trades(d1.date(), NOW.date())["items"]
    assert len(both) == (2 if reentered else 1)                                  # D-1 leg 1 (if any) + the carried leg
    carried = [r for r in _stored(repo) if r["status"] == "CLOSED" and r["realised"] == -3500.0]
    assert len(carried) == 1 and carried[0]["session_date"] == d1.date().isoformat()
    assert carried[0]["pnl_basis"] == "FILLS_FIFO_V1" and carried[0]["leg_no"] == 1
    assert _events(upstream, "PERSONAL_CLOSED") == 1
    day = tracker.positions(t[3], "all")["day"]
    assert day["trades"] == 1 and day["realised"] == -3500.0 and day["entries_today"] == 0
    budget = day["budget"]                                                       # the loss is counted exactly once
    assert "used" not in budget["unavailable"] and -7000.0 < budget["realised_net"] < -3500.0


def _old_code_false_close(repo, at):
    """What the pre-fix code stored at the first sync of D for a re-entered carried leg (T-405, live 8 Oct): the
    D-1 record closed with no leg (UNKNOWN_NO_FILLS, closed_at = D)."""
    with repo.connect() as conn:
        for r in conn.execute("SELECT payload FROM personal_positions WHERE status='OPEN'").fetchall():
            p = json.loads(r["payload"])
            p.update(status="CLOSED", closed_at=at.isoformat(), realised=None, pnl_basis="UNKNOWN_NO_FILLS",
                     unrealised=0.0, pnl=None, leg_pnl=None)
            conn.execute("UPDATE personal_positions SET status='CLOSED', closed_at=?, payload=? WHERE id=?",
                         (p["closed_at"], json.dumps(p), p["id"]))
            return p["id"]


def test_deploy_over_the_legacy_morning_state_counts_the_carried_leg_once(setup):
    """The reverted d19616b counted the carried leg twice over this state (the mis-closed D-1 record re-labelled as
    D's carried leg AND D's carried record): realised -7000 for one -3500 loss."""
    tracker, upstream, repo = setup
    _yesterday(upstream, tracker, reentered=True)
    t = [NOW + timedelta(minutes=m) for m in (0, 1, 5, 6)]
    legacy = _old_code_false_close(repo, t[0])
    scenario(upstream, [kite_row(350, 100.0, 95.0, overnight=350, close=100.0)], [])
    run(sync(upstream, tracker, t[1], price_alerts=False))      # no OPEN stored: a carried record of D is opened
    day = tracker.positions(t[1], "all")["day"]
    assert day["open_legs"] == 1 and day["trades"] == 0 and "used" not in day["budget"]["unavailable"]
    flat = kite_row(0, 0.0, 90.0, overnight=350, realised=0.0, pnl=-3500.0, close=100.0)
    scenario(upstream, [flat], [fill("SELL", 350, 90.0, t[2], "s")])
    run(sync(upstream, tracker, t[2], price_alerts=False))
    run(sync(upstream, tracker, t[3], price_alerts=False))
    view = tracker.positions(t[3], "all")
    assert view["day"]["trades"] == 1 and view["day"]["realised"] == -3500.0
    assert -7000.0 < view["day"]["budget"]["realised_net"] < -3500.0
    assert legacy in view["superseded"] and legacy not in [i["id"] for i in view["items"]]
    closed = tracker.closed_trades(NOW.date(), NOW.date())
    assert [i["gross_pnl"] for i in closed["items"]] == [-3500.0] and closed["superseded"] == [legacy]


def test_a_stale_open_row_of_an_earlier_session_is_not_a_leg_of_today(setup):
    """d19616b took every OPEN row of any earlier day into today's legs: one stale row with an unknown figure made
    the day's realised and budget unknown. Only a record Kite showed carried into today (carried_into) counts."""
    tracker, upstream, repo = setup
    t = [NOW + timedelta(minutes=m) for m in (0, 5, 6)]
    scenario(upstream, [kite_row(0, 0.0, 51.0, pnl=1750.0)],
             [fill("BUY", 350, 50.0, t[0], "a"), fill("SELL", 350, 55.0, t[1], "b")])
    run(sync(upstream, tracker, t[2], price_alerts=False))
    old = (NOW - timedelta(days=3)).isoformat()
    stale = {"id": "stale-open-row", "position_key": "NFO|OLDCONTRACT|NRML", "status": "OPEN", "first_seen": old,
             "session_date": (NOW - timedelta(days=3)).date().isoformat(), "tradingsymbol": "OLDCONTRACT",
             "exchange": "NFO", "product": "NRML", "side": "BUY", "quantity": 65, "realised": None,
             "unrealised": None, "carried": False, "leg_no": 1}
    with repo.connect() as conn:
        conn.execute("INSERT INTO personal_positions (id, position_key, status, opened_at, first_seen, closed_at,"
                     " updated_at, payload) VALUES (?,?,?,?,?,?,?,?)",
                     (stale["id"], stale["position_key"], "OPEN", old, old, None, old, json.dumps(stale)))
    view = tracker.positions(t[2], "all")
    day = view["day"]
    assert day["trades"] == 1 and day["realised"] == 1750.0
    assert "used" not in day["budget"]["unavailable"] and day["budget"]["realised_net"] is not None
    # rehearsal 9 Oct: the open count / open P&L follow the OPEN rows the same read lists ("0 open" next to a listed
    # open leg was the contradiction); its unknown P&L makes the open total unknown, never 0. Realised is unaffected.
    listed_open = [i for i in view["items"] if i["status"] == "OPEN"]
    assert day["open_legs"] == len(listed_open) == 1
    assert day["unrealised"] is None and day["total"] is None


def test_day_open_figures_match_the_listed_open_rows_for_every_filter(setup):
    """Rehearsal 9 Oct: header "Open P&L ₹0.00 · 0 open" while the list showed OPEN NOW 1 (an earlier session's OPEN
    record not yet marked carried into today). The open figures equal the listed OPEN legs, whatever the filter."""
    tracker, upstream, repo = setup
    _yesterday(upstream, tracker, reentered=False)              # an OPEN leg recorded in yesterday's session
    for status in ("open", "all", "closed"):
        day = tracker.positions(NOW, status)["day"]
        assert day["open_legs"] == 1, status
        assert day["unrealised"] == 350.0, status               # (101 - 100) x 350 from yesterday's read, fills basis
        assert day["entries_today"] == 0 and day["trades"] == 0, status
    assert len(tracker.positions(NOW, "open")["items"]) == 1


def test_an_earlier_open_record_without_kite_overnight_quantity_is_not_carried_in(setup):
    """The carried-in mark needs Kite's overnight quantity on the record's side; nothing else marks it."""
    tracker, upstream, repo = setup
    _yesterday(upstream, tracker, reentered=False)
    scenario(upstream, [kite_row(350, 100.0, 95.0, overnight=-350)], [])   # opposite side: not this record's carry
    run(sync(upstream, tracker, NOW, price_alerts=False))
    assert not any(r.get("carried_into") for r in _stored(repo))
