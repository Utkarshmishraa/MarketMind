"""T-4221 (live 19 Nov 2026, Trades > History > Gave back by session, both accounts): the closed column disagreed with
the closed-trade list (Account B: 19 Nov -16,410 against the list's +33,394; 12 Nov 0 against -948; Account A: 8 Nov
+37,357 against +1,24,928).

Root cause: the closed part of a session's close was the closed gross and charges kept WITH the close when it was
recorded (or, for a row with none, a second sum over the stored legs by the day's charges). Both are figures of their
time: they counted legs before the repairs ran and a close twice (T-4203, T-4223), and a leg carried over several days
only by its last day's part, while the list shows each closed trade's whole net on its exit day.

Fix: the closed part is the net of the account's closed trades per exit day read from the closed-trade list's own rows,
one source; a session with a trade whose net is unknown says no split. Fixed SIMULATED rows, a temporary store."""
from __future__ import annotations

import json

from trades.tests.test_t3313_kite_accounts import at, tracker, two  # noqa: F401 - fixtures


def item(account, day, net, hour=11):
    return {"position_key": f"{account}|NFO|X26NOV100CE|NRML", "exit_at": f"{day}T{hour:02d}:00:00+05:30",
            "net_since_entry": net}


def keep(tracker_, session, value, **extra):
    with tracker_.repo.connect() as conn:
        conn.execute("INSERT INTO personal_day_net(account, session, payload, kept_at) VALUES (?,?,?,?)",
                     ("second", session, json.dumps({"value": value, **extra}), "k"))


def test_the_closed_column_is_the_closed_list_not_the_figure_kept_with_the_close(tracker, two):  # noqa: F811
    tracker, _ = tracker
    # the kept figure of the time: closed gross 5,000 less 100 charges = 4,900; the list since repaired: 33,394.25
    keep(tracker, "2026-11-18", -26334.81, closed_gross=5000.0, charges_closed=100.0)
    keep(tracker, "2026-11-17", 16004.15)
    keep(tracker, "2026-11-10", -80706.7)
    body = {"from": "2026-11-10", "to": "2026-11-19", "items": [
        item("second", "2026-11-18", -20000.5), item("second", "2026-11-18", -983.77),
        item("second", "2026-11-17", 100.0), item("second", "2026-11-17", None),      # a net not known
        item("second", "2026-11-10", -947.98),
        item("second", "2026-11-18", 7777.0, hour=20),                                 # exit 20:00 IST: still that day
        item("primary", "2026-11-18", 99999.0)]}                                       # the other account's trade
    rows = {r["session"]: r for r in tracker.gave_back_record("second", at(10, 0, 10), body)["rows"]}
    assert rows["2026-11-18"]["closed_net"] == -13207.27                               # old: 4,900 (the kept figure)
    assert round(rows["2026-11-18"]["closed_net"] + rows["2026-11-18"]["open_from_entry"], 2) == -26334.81
    assert rows["2026-11-17"]["closed_net"] is None and rows["2026-11-17"]["open_from_entry"] is None   # never partial
    assert rows["2026-11-10"]["closed_net"] == -947.98                                 # old: none (no kept split)


def test_a_session_outside_the_lists_range_reads_its_own_day(tracker, two):  # noqa: F811
    tracker, _ = tracker
    keep(tracker, "2026-11-05", 1000.0)
    body = {"from": "2026-11-12", "to": "2026-11-19", "items": []}
    row_ = next(r for r in tracker.gave_back_record("second", at(10, 0, 10), body)["rows"] if r["session"] == "2026-11-05")
    assert row_["closed_net"] == 0.0 and row_["open_from_entry"] == 1000.0            # no closed trade stored that day
