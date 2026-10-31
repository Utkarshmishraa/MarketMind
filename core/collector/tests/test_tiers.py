"""DF-4 / T-808: Kite WebSocket subscription tiers. Pure rules + the collector's priority eviction (SIMULATED tokens)."""
import pytest

from collector import tiers as T

try:
    from .test_collector import make, make_cfg
    from .test_watch_ticks import WatchTicker
except ImportError:                                                     # pragma: no cover
    from test_collector import make, make_cfg
    from test_watch_ticks import WatchTicker


def test_priority_order_modes_and_what_may_be_leased():
    assert T.ORDER == ("D", "C", "P", "V", "B", "A")                   # T-2526: P (fast-pass picks) below C
    assert T.MODE == {"D": "full", "C": "full", "P": "full", "V": "full", "B": "full", "A": "ltp"}
    assert T.normalise(None) == "D" and T.normalise("c") == "C" and T.normalise("v") == "V" and T.normalise("p") == "P"
    assert T.normalise("B") == "D" and T.normalise("x") == "D"          # B/A are not leased: positions by default


def test_only_a_strictly_lower_tier_is_evicted_lowest_tier_then_oldest():
    leases = {1: ("C", 10.0), 2: ("C", 5.0), 3: ("D", 1.0)}
    assert T.eviction_victim(leases, "D") == 2                          # the oldest C makes room for a position
    assert T.eviction_victim(leases, "C") is None                       # a contract never evicts a contract
    assert T.eviction_victim({3: ("D", 1.0)}, "D") is None              # positions are never evicted
    assert T.eviction_victim({**leases, 4: ("P", 20.0)}, "C") == 4      # T-2526: an idea evicts a pick


def test_report_never_claims_coverage_a_tier_does_not_have():
    r = T.report(universe=213, leases={1: ("D", 0.0), 2: ("C", 0.0)}, capacity=3000, refused={"C": 4}, evicted={"C": 1})
    assert {t: r["tiers"][t]["subscribed"] for t in T.ORDER} == {"D": 1, "C": 1, "P": 0, "V": 0, "B": 213, "A": 0}
    assert r["tiers"]["A"]["note"].startswith("not configured") and r["used"] == 215 and r["free"] == 2785
    assert r["tiers"]["C"]["refused"] == 4 and r["tiers"]["C"]["evicted"] == 1


def test_a_position_evicts_a_contract_when_the_watch_is_full(tmp_path):
    clock = [1000.0]
    c, _, _ = make(tmp_path, port=WatchTicker(), cfg=make_cfg(watch_max=2), clock=lambda: clock[0])
    assert c.want([501], tier="C") == [] and c.want([502], tier="C") == []
    clock[0] += 1
    assert c.want([503], tier="C") == [503]                             # a contract does not evict a contract
    assert c.want([601]) == []                                          # a position (default D) evicts the oldest C
    assert set(c._watch_lease) == {502, 601} and c.tier_evicted == {"C": 1} and c.tier_refused == {"C": 1}
    assert c.want([602]) == [] and set(c._watch_lease) == {601, 602}    # the next position evicts the last contract
    assert c.want([603]) == [603] and c.tier_refused == {"C": 1, "D": 1}   # two positions fill it: refused, never evicted
    subs = c.stats()["subscriptions"]
    assert subs["tiers"]["D"]["subscribed"] == 2 and subs["tiers"]["C"]["subscribed"] == 0 and subs["tiers"]["C"]["evicted"] == 2


def test_a_contract_lease_renewed_as_a_position_is_upgraded(tmp_path):
    c, _, _ = make(tmp_path, port=WatchTicker(), cfg=make_cfg(watch_max=2), clock=lambda: 1000.0)
    c.want([501], tier="C")
    c.want([501])                                                       # the contract was bought: now a position
    assert c._watch_tier[501][0] == "D"



def test_engine_health_carries_the_tier_report(tmp_path):
    import asyncio
    pytest.importorskip("pyarrow")
    from collector.tests.test_service import at, make_engine
    eng, _, _ = make_engine(tmp_path, [at(10, 0, 5)])
    asyncio.run(eng.start())
    try:
        subs = eng.health()["subscriptions"]
        assert subs["tiers"]["B"]["subscribed"] == len(eng.collector.universe.tokens) > 0
        assert subs["tiers"]["A"]["subscribed"] == 0 and subs["capacity"] == 3000
    finally:
        asyncio.run(eng.shutdown())
