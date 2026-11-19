"""T-3887 (17 Nov 2026 live check, GET /api/ideas/ask/evidence): Ask's own-trade facts (the Trades view's open rows) had
``hit_at`` null on every target the price had passed (NIFTY 17 Nov 25200 Call: T1..T8 "hit_at": null on a row that said
"target hit"), and the Trades ladder never marked a target reached.

Root cause: view_file.targets read the tracker's ``level_hits.targets`` as a {number: hit} mapping; the tracker serves
a LIST of hits, each with its number (personal_rules.recorded_hits), so no hit was ever found. Now the one reader
(view_file.target_hits) reads the list. Fails on the old code: every hit_at is None. The tracker itself builds the view
(mocked server and ideas service, fixed clock, SIMULATED prices); no Kite, no orders."""
from __future__ import annotations

from trades import view_file, view_parts
from trades.tests.test_owner_5nov_targets_extend import at_price, env, opened  # noqa: F401 - the fixture


def test_each_passed_target_carries_its_hit_time_and_the_others_none(env):  # noqa: F811
    tracker, up = env
    opened(up)
    at_price(tracker, up, 0, 121.5)                        # entry 120, stop 96, T1-T3 150 / 170 / 190
    view = at_price(tracker, up, 1, 172.0)                 # past T1 and T2
    row = view_parts.open_row(view)
    hit = {t["n"]: t["hit_at"] for t in row["file"]["targets"]}
    recorded = {h["n"]: h["at"] for h in view["level_hits"]["targets"]}
    assert set(recorded) == {1, 2}
    assert hit[1] == recorded[1] and hit[2] == recorded[2] and hit[1] is not None   # old code: None for both
    assert hit[3] is None and all(hit[n] is None for n in hit if n > 2)             # never claimed when not reached


def test_the_hits_are_read_by_their_number_from_the_trackers_list():
    item = {"level_hits": {"targets_hit": 2, "targets": [{"n": 1, "at": "t1"}, {"n": 2, "at": "t2"}]}}
    assert {n: h["at"] for n, h in view_file.target_hits(item).items()} == {1: "t1", 2: "t2"}
    assert view_file.target_hits({}) == {} and view_file.target_hits({"level_hits": {"targets": []}}) == {}
