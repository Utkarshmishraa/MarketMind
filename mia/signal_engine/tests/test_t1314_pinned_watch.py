"""T-1314 (T-1305 / T-1303 / T-1308, live 22 Oct 2026): the watch cap comes from config inside Kite's documented
3000 instruments per connection; universe tokens (NIFTY 50 ...) are PINNED, so a lease expiring or the cap filling can
never unsubscribe them; the Desk's contracts (tier C) evict chart leases (tier V) by least-recent use. SIMULATED tokens.
The test universe (test_collector.UNI) is AAA=11, BBB=22, NIFTY 50=99 and its FUT 77."""
import asyncio
import logging

from fastapi.testclient import TestClient
from types import SimpleNamespace

from signal_engine import collector as col
from signal_engine.collector import KiteTickerAdapter
from signal_engine.config import load_config

try:
    from .fake_ticker import ist, kite_tick
    from .test_collector import FakeKT, make, make_cfg, run_with, until
    from .test_watch_ticks import WatchTicker
except ImportError:                                                     # pragma: no cover
    from fake_ticker import ist, kite_tick
    from test_collector import FakeKT, make, make_cfg, run_with, until
    from test_watch_ticks import WatchTicker

NIFTY = 99


def test_watch_cap_is_read_from_config_and_the_committed_value_is_well_inside_kite():
    cfg = load_config()
    assert cfg.ws.watch_max == 1000                                     # was a hard-coded 50 (82 017 refusals 22 Oct)
    assert cfg.ws.watch_max + 300 + 3 < col.KITE_INSTRUMENTS_PER_CONNECTION   # universe max_symbols + index FUTs


def test_watch_cap_follows_config(tmp_path):
    c, _, _ = make(tmp_path, cfg=make_cfg(watch_max=7))
    assert c.watch_max == 7
    assert c.want(range(1001, 1009)) == [1008]


def test_lease_expiry_never_unsubscribes_a_universe_token(tmp_path):
    clock = [1000.0]
    port = WatchTicker()
    c, _, _ = make(tmp_path, port=port, clock=lambda: clock[0])
    assert c.want([NIFTY, 5001]) == []
    c._apply_watch()
    assert port.subs == [[5001]]                                        # NIFTY 50 is already on the socket
    clock[0] += col.WATCH_LEASE_S + 1
    c._apply_watch()
    assert port.unsubs == [[5001]]                                      # old code: [[99, 5001]] -> NIFTY 50 went silent
    assert NIFTY not in c._watch_lease and c.stats()["watch"]["subscribed"] == 0


def test_filling_the_cap_never_drops_or_refuses_nifty_50(tmp_path):
    port = WatchTicker()
    c, _, _ = make(tmp_path, port=port, cfg=make_cfg(watch_max=2), clock=lambda: 1000.0)
    assert c.want([5001, 5002], tier="C") == []
    assert c.want([NIFTY, 77, 11], tier="V") == []                      # pinned: never counted, never refused
    assert c.want([5003], tier="V") == [5003]                           # the cap still binds on contracts
    c._apply_watch()
    assert port.unsubs == [] and set(c._watch_lease) == {5001, 5002}


def test_a_pinned_read_is_answered_from_its_ticks(tmp_path):
    port = WatchTicker()
    c, _, _ = make(tmp_path, port=port)
    got = []

    async def drive():
        assert await until(lambda: port.running)
        c.want([NIFTY], tier="V")
        port.push([kite_tick(NIFTY, ist(2026, 10, 22, 11, 30, 1), 25010.5)])
        assert await until(lambda: str(NIFTY) in c.watch_view([NIFTY])["ticks"])
        assert c.watch_view([NIFTY])["ticks"][str(NIFTY)]["ltp"] == 25010.5

    asyncio.run(run_with(c, got.append, drive))
    assert port.subs == [] and len(got) == 1                            # the bar path still gets the tick


def test_desk_contracts_evict_chart_leases_least_recently_read_first(tmp_path):
    clock = [1000.0]
    c, _, _ = make(tmp_path, port=WatchTicker(), cfg=make_cfg(watch_max=2), clock=lambda: clock[0])
    c.want([501], tier="V")
    clock[0] += 1
    c.want([502], tier="V")
    clock[0] += 1
    c.want([501], tier="V")                                             # 501 read again: 502 is now least recent
    assert c.want([601], tier="C") == []
    assert set(c._watch_lease) == {501, 601} and c.tier_evicted == {"V": 1}
    assert c.want([602], tier="C") == [] and set(c._watch_lease) == {601, 602}
    assert c.want([503], tier="V") == [503]                             # a chart never evicts a Desk contract


class UnsubKT(FakeKT):
    def unsubscribe(self, tokens):
        self.calls.append(("unsubscribe", tokens))


def test_adapter_never_unsubscribes_or_resubscribes_its_universe():
    FakeKT.instances.clear()
    ad = KiteTickerAdapter(credentials=lambda: ("k", "t"), ticker_factory=UnsubKT, mode="full")
    ad.start([1, 2], lambda t: None, lambda s, d: None)
    kt = FakeKT.instances[-1]
    kt.on_connect(kt, {})
    ad.subscribe([2, 500])
    assert ("subscribe", [500]) in kt.calls and ("subscribe", [2, 500]) not in kt.calls
    ad.unsubscribe([2, 500])
    assert [c for c in kt.calls if isinstance(c, tuple) and c[0] == "unsubscribe"] == [("unsubscribe", [500])]
    assert ad.subscribed() == {1, 2}


def test_a_pinned_token_missing_from_the_socket_is_a_warning(tmp_path, caplog):
    class Holey(WatchTicker):
        def subscribed(self):
            return {11, 22, 77}                                         # NIFTY 50 (99) is not on the socket

    c, _, _ = make(tmp_path, port=Holey())
    c._state = "connected"
    with caplog.at_level(logging.WARNING, logger="signal_engine.collector"):
        c._apply_watch()
        c._apply_watch()                                                # rate-limited: one line a minute
    lines = [r for r in caplog.records if r.getMessage() == "pinned_subscription_missing"]
    assert len(lines) == 1 and lines[0].log_fields == {"missing": 1, "tokens": [NIFTY]}


def test_review_watch_view_reports_which_tokens_the_socket_still_holds(tmp_path):
    """Review 23 Oct: the Tracker keeps an old tick as "no trade since" only for a token the socket confirms it holds."""
    class Holey(WatchTicker):
        def subscribed(self):
            return {11, 22, 77}

    c, _, _ = make(tmp_path, port=Holey())
    c._state = "connected"
    assert c.watch_view([11, NIFTY])["subscribed"] == [11]               # NIFTY's subscription is gone
    c._state = "reconnecting"
    assert c.watch_view([11])["subscribed"] is None                      # not connected: cannot say
    plain, _, _ = make(tmp_path / "b", port=WatchTicker())
    plain._state = "connected"
    assert plain.watch_view([11])["subscribed"] is None                  # port cannot report its subscriptions


def test_ticks_endpoints_accept_the_chart_tier():
    from signal_engine.service import create_app

    seen = []
    col_ = SimpleNamespace(want=lambda tokens, tier="D": seen.append(tier) or [],
                           watch_view=lambda tokens: {"ws": {"state": "connected", "connected": True}, "ticks": {}})
    client = TestClient(create_app(SimpleNamespace(collector=col_, disabled=False)))
    assert client.get("/ticks/latest", params={"tokens": "7", "tier": "V"}).status_code == 200
    assert seen == ["V"]
