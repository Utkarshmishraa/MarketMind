"""T-2930 (5 Nov: Desk page 4.0 s p95, its Watch read 1.4-2.2 s in the session): the Watch read's "no index idea
today" line read EVERY idea of the day through store.ideas (up to 1000: each payload decoded, with its annotations,
contract attachments and direction conflicts) on each read, only to count the NIFTY / BANKNIFTY ones. It now counts
them on the indexed columns (store.count_ideas). Fails on the old code: count_ideas did not exist and the route called
store.ideas. SIMULATED ideas, no network."""
from __future__ import annotations

import inspect

from ideas import desk_watch_router
from ideas.tests.test_t236_session_outcomes import ACT, DAY, T1, WATCH, make, store


def test_count_ideas_matches_the_decoded_count_and_leaves_out_withdrawn_quarantined_and_other_days(tmp_path):
    s = store(tmp_path)
    s.save_ideas([make("N1", [ACT, T1], "ACTIVE", symbol="NIFTY"), make("N2", [WATCH], "WATCH", symbol="NIFTY 50"),
                  make("NW", [WATCH], "WITHDRAWN", symbol="NIFTY"), make("B1", [ACT], "ACTIVE", symbol="BANKNIFTY"),
                  make("S1", [ACT], "ACTIVE", symbol="RELIANCE"),
                  make("NQ", [ACT], "ACTIVE", symbol="NIFTY"),
                  make("NX", [ACT], "ACTIVE", symbol="NIFTY", opened_session=DAY.replace(day=7))])
    with s.connect() as conn:
        conn.execute("INSERT INTO idea_quarantine (idea_id, provenance, reason, marked_at) VALUES ('NQ', "
                     "'REPLAYED_INTO_LIVE', 'test', '2026-10-06T16:00:00+05:30')")
    iso = DAY.isoformat()
    decoded = [i for i in s.ideas(None, 1000, iso, False, 0, "none")]
    old = sum(1 for i in decoded if str(i.get("symbol") or "").upper() in {"NIFTY", "NIFTY 50"}
              and i.get("status") != "WITHDRAWN")
    assert s.count_ideas(iso, {"NIFTY", "NIFTY 50"}, ("WITHDRAWN",)) == old == 2
    assert s.count_ideas(iso, {"banknifty"}, ("WITHDRAWN",)) == 1
    assert s.count_ideas(iso, set(), ("WITHDRAWN",)) == 0


def test_the_watch_route_no_longer_decodes_the_days_ideas():
    src = inspect.getsource(desk_watch_router.build_router)
    assert "idea_store.ideas(" not in src and "count_ideas(" in src
    # the contract chooser over every reading runs in a worker thread (it ran on the event loop)
    assert "asyncio.to_thread(dw.contract_with_hysteresis" in src and "= dw.contract_with_hysteresis(" not in src
