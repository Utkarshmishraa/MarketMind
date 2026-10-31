"""T-2526: the bar-lease cap (leases.max_contracts) is tier-aware: D open positions > C ideas and Desk cards > P the
fast pass's picks. When the cap is full a higher-tier lease evicts the lowest-tier, oldest lease instead of being
refused, so a position's D lease is never refused while a C or P lease is held. Fixed clock, fakes only: no Kite,
no network, no order API."""
import asyncio

import pytest

try:
    from .test_collector import make
    from .test_t1552_leases import leases_cfg
    from .test_watch_ticks import WatchTicker
except ImportError:                                                     # pragma: no cover
    from test_collector import make
    from test_t1552_leases import leases_cfg
    from test_watch_ticks import WatchTicker

P1, P2, C1, C2, D1, D2 = 13001, 13002, 13003, 13004, 13005, 13006


def sym(token):
    return f"NIFTY26OCT{token}CE"


def full_cap(tmp_path, leases, max_contracts):
    """A collector whose bar-lease cap is filled by ``leases`` [(token, tier)], one started per second from 1000."""
    clock = [1000.0]
    port = WatchTicker()
    c, _, _ = make(tmp_path, port=port, cfg=leases_cfg(max_contracts=max_contracts), clock=lambda: clock[0])
    ended = []
    c.on_bar_lease_end = lambda token, symbol, reason: ended.append((token, reason))
    for token, tier in leases:
        assert c.lease_bars({token: sym(token)}, tier=tier)["started"] == [token]
        clock[0] += 1
    c._apply_watch()
    return c, clock, port, ended


def test_a_position_lease_evicts_the_oldest_pick_when_the_cap_is_full(tmp_path):
    c, _, port, ended = full_cap(tmp_path, [(C1, "C"), (P1, "P"), (P2, "P")], max_contracts=3)
    out = c.lease_bars({D1: sym(D1)}, tier="D")
    assert out == {"started": [D1], "renewed": [], "refused": {}}
    assert ended == [(P1, "EVICTED_BY_TIER")]                           # the lowest tier, then the oldest
    assert sorted(c._bar_lease) == [P2, C1, D1] and c._bar_lease[D1]["tier"] == "D"
    c._apply_watch()
    assert port.unsubs == [[P1]] and P1 not in c._watch_lease           # its subscription goes with it
    assert c.bar_lease_view()["evicted"] == {"P": 1} and c.bar_lease_refused == {}


def test_a_position_lease_is_never_refused_while_a_lower_tier_lease_is_held(tmp_path):
    c, _, _, ended = full_cap(tmp_path, [(C1, "C"), (C2, "C")], max_contracts=2)
    assert c.lease_bars({D1: sym(D1)}, tier="D")["started"] == [D1]     # no pick left: the oldest idea lease goes
    assert ended == [(C1, "EVICTED_BY_TIER")]
    assert c.lease_bars({D2: sym(D2)}, tier="D")["started"] == [D2]
    assert ended[-1] == (C2, "EVICTED_BY_TIER") and sorted(c._bar_lease) == [D1, D2]
    assert c.lease_bars({P1: sym(P1)}, tier="D")["refused"] == {P1: "CAP"}   # only positions held: refused
    assert c.bar_lease_refused == {"CAP": 1} and c.bar_lease_evicted == {"C": 2}


def test_an_idea_lease_evicts_only_picks_and_a_pick_never_evicts(tmp_path):
    c, _, _, ended = full_cap(tmp_path, [(D1, "D"), (P1, "P")], max_contracts=2)
    assert c.lease_bars({C1: sym(C1)}, tier="C")["started"] == [C1]
    assert ended == [(P1, "EVICTED_BY_TIER")]
    assert c.lease_bars({C2: sym(C2)}, tier="C")["refused"] == {C2: "CAP"}   # D and C held: nothing lower
    assert c.lease_bars({P2: sym(P2)}, tier="P")["refused"] == {P2: "CAP"}
    assert sorted(c._bar_lease) == [C1, D1] and len(ended) == 1


def test_a_full_cap_of_one_tier_refuses_the_same_tier_and_renewals_still_pass(tmp_path):
    c, clock, _, ended = full_cap(tmp_path, [(P1, "P"), (P2, "P")], max_contracts=2)
    assert c.lease_bars({C1: sym(C1)}, tier="P")["refused"] == {C1: "CAP"}   # a newer pick never displaces an older
    clock[0] += 10
    assert c.lease_bars({P1: sym(P1)}, tier="C")["renewed"] == [P1]          # a renewal needs no room; it upgrades
    assert c._bar_lease[P1]["tier"] == "C"
    assert c.lease_bars({C2: sym(C2)}, tier="C")["started"] == [C2] and ended == [(P2, "EVICTED_BY_TIER")]


def test_an_evicted_pick_keeps_the_subscription_a_higher_tier_reader_holds(tmp_path):
    c, _, port, ended = full_cap(tmp_path, [(P1, "P")], max_contracts=1)
    c.want([P1], 30, "D")                                               # the Tracker reads the same contract
    assert c.lease_bars({D1: sym(D1)}, tier="D")["started"] == [D1] and ended == [(P1, "EVICTED_BY_TIER")]
    c._apply_watch()
    assert not c.bar_leased(P1) and P1 in c._watch_lease and port.unsubs == []


def test_the_lease_route_takes_the_pick_tier_and_evicts_through_the_engine(tmp_path):
    pytest.importorskip("fastapi")
    try:
        from .test_t1552_contract_bars import at, call, make as make_engine
    except ImportError:                                                 # pragma: no cover
        from test_t1552_contract_bars import at, call, make as make_engine
    eng, _ = make_engine(tmp_path, at(10, 0, 30), backfill=False)
    eng.collector.bar_lease_max = 1

    def post(token, tier):
        body = {"contracts": [{"token": token, "symbol": sym(token)}], "tier": tier, "ttl_s": 60}
        return asyncio.run(call(eng, "post", "/leases", json=body))

    assert post(P1, "P").json()["started"] == [P1] and P1 in eng.contracts
    assert post(D1, "D").json()["started"] == [D1]
    assert sorted(eng.contracts) == [D1] and eng.collector.bar_lease_view()["evicted"] == {"P": 1}
    assert post(P2, "V").status_code == 422                             # chart prices are never bar leases
