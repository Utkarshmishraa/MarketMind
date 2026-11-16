"""T-1314 (T-1305 / T-1303 / T-1308, live 22 Oct 2026): the watch cap comes from config inside Kite's documented
3000 instruments per connection; universe tokens (NIFTY 50 ...) are PINNED, so a lease expiring or the cap filling can
never unsubscribe them; the Desk's contracts (tier C) evict chart leases (tier V) by least-recent use. SIMULATED tokens.
The test universe (test_collector.UNI) is AAA=11, BBB=22, NIFTY 50=99 and its FUT 77."""
import asyncio
import json
import logging
from datetime import date

from fastapi.testclient import TestClient
from types import SimpleNamespace

from collector import collector as col
from collector.collector import KiteTickerAdapter
from collector.config import load_config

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
    with caplog.at_level(logging.WARNING, logger="collector.collector"):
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
    from collector.service import create_app

    seen = []
    col_ = SimpleNamespace(want=lambda tokens, tier="D": seen.append(tier) or [],
                           watch_view=lambda tokens: {"ws": {"state": "connected", "connected": True}, "ticks": {}})
    client = TestClient(create_app(SimpleNamespace(collector=col_, disabled=False)))
    assert client.post("/ticks/latest", params={"tokens": "7", "tier": "V"}).status_code == 200
    assert seen == ["V"]


# --- T-1314 core set (T-2276, 29 Oct 2026: MIDCPNIFTY and India VIX were not on the socket; quotes of an F&O stock
# outside the universe were leases the cap could refuse). SIMULATED instrument master rows.
_COLS = "instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n"
VIX, MIDSEL, FINSERV, RELIANCE = 264969, 288009, 257801, 738561


def _master(tmp_path):
    hist = tmp_path / "minute_history" / "minute"
    hist.mkdir(parents=True)
    for sym, kind, tok in (("NIFTY 50", "INDEX", 256265), ("NIFTY BANK", "INDEX", 260105), ("AARTI", "STOCK", 1)):
        (hist / f"{sym.replace(' ', '_')}.json").write_text(json.dumps(
            {"symbol": sym, "kind": kind, "instrument_token": tok, "interval": "minute", "candles": []}))
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "instruments-NSE-2026-10-29.csv").write_text(_COLS + "".join(
        f"{tok},0,{sym},,0,,0,0.05,1,{typ},{seg},NSE\n" for tok, sym, typ, seg in (
            (256265, "NIFTY 50", "EQ", "INDICES"), (260105, "NIFTY BANK", "EQ", "INDICES"),
            (FINSERV, "NIFTY FIN SERVICE", "EQ", "INDICES"), (MIDSEL, "NIFTY MID SELECT", "EQ", "INDICES"),
            (VIX, "INDIA VIX", "EQ", "INDICES"), (1, "AARTI", "EQ", "NSE"), (RELIANCE, "RELIANCE", "EQ", "NSE"),
            (5, "OLDCO", "EQ", "NSE"))))
    (cache / "instruments-NFO-2026-10-29.csv").write_text(_COLS + "".join(
        f"{tok},0,{ts},{name},0,{exp},100,0.05,1,{typ},{seg},NFO\n" for tok, ts, name, exp, typ, seg in (
            (9001, "AARTI26NOV500CE", "AARTI", "2026-11-24", "CE", "NFO-OPT"),
            (9002, "RELIANCE26NOV1400CE", "RELIANCE", "2026-11-24", "CE", "NFO-OPT"),
            (9003, "NIFTY26NOV25000CE", "NIFTY", "2026-11-24", "CE", "NFO-OPT"),     # an index: no NSE equity row
            (9004, "OLDCO26SEP100CE", "OLDCO", "2026-09-29", "CE", "NFO-OPT"),       # expired: no longer in F&O
            (9005, "NIFTY26NOVFUT", "NIFTY", "2026-11-24", "FUT", "NFO-FUT"))))
    return hist, cache


def _ucfg(**kw):
    u = dict(indices=("NIFTY 50", "NIFTY BANK"), stocks="fno_all", max_symbols=300,
             core_indices=("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "INDIA VIX"), core_fno_underlyings=True)
    u.update(kw)
    return SimpleNamespace(universe=SimpleNamespace(**u))


def test_committed_core_set_names_the_indices_and_the_fno_underlyings():
    u = load_config().universe
    assert set(u.core_indices) >= {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "INDIA VIX"}
    assert u.core_fno_underlyings is True


def test_core_set_comes_from_the_cached_master_and_is_subscribed_quote_only(tmp_path):
    hist, cache = _master(tmp_path)
    u = col.load_universe(_ucfg(), tmp_path, cache, history_dir=hist, today=date(2026, 10, 29))
    # NIFTY / BANKNIFTY / AARTI are universe symbols (pinned with it); the rest are quote-only core instruments, except
    # the index spots of kite_names, whose ticks are stored and bars built since T-3709 (stream indices)
    assert u.core == {"INDIA VIX": VIX, "RELIANCE": RELIANCE}
    assert u.stream_indices == {"NIFTY FIN SERVICE": FINSERV, "NIFTY MID SELECT": MIDSEL}
    assert {FINSERV, MIDSEL, VIX, RELIANCE} <= set(u.subscribe_tokens())          # old code: not subscribed at all
    assert not {VIX, RELIANCE} & set(u.token_symbols())                            # no bars / scanner for them
    off = col.load_universe(_ucfg(core_indices=None, core_fno_underlyings=False), tmp_path, cache, history_dir=hist,
                            today=date(2026, 10, 29))
    assert off.core == {} and set(off.stream_indices) == {"NIFTY FIN SERVICE", "NIFTY MID SELECT"}


def test_core_name_missing_from_the_master_is_a_warning(tmp_path, caplog):
    hist, _cache = _master(tmp_path)
    with caplog.at_level(logging.WARNING, logger="collector.collector"):
        u = col.load_universe(_ucfg(), tmp_path, None, history_dir=hist, today=date(2026, 10, 29))
    assert u.core == {}
    lines = [r for r in caplog.records if r.getMessage() == "core_instrument_missing"]
    assert len(lines) == 1 and lines[0].log_fields["master"] == "absent"
    assert "INDIA VIX" in lines[0].log_fields["symbols"]


def test_core_quotes_are_never_leased_refused_or_unsubscribed_when_the_cap_fills(tmp_path):
    clock = [1000.0]
    port = WatchTicker()
    uni = col.Universe({"AAA": 11, "NIFTY 50": NIFTY}, {}, {"AAA": "STOCK", "NIFTY 50": "INDEX"},
                       {"INDIA VIX": VIX, "RELIANCE": RELIANCE})
    c, _, spool = make(tmp_path, port=port, universe=uni, cfg=make_cfg(watch_max=1), clock=lambda: clock[0])
    assert c.want([5001], tier="C") == []
    assert c.want([VIX, RELIANCE], tier="V") == []                       # old code: leased -> refused at the cap
    assert c.want([5002], tier="C") == [5002]                            # the cap still binds on contracts
    c._apply_watch()
    clock[0] += col.WATCH_LEASE_S + 1
    c._apply_watch()
    assert port.unsubs == [[5001]] and port.subs == [[5001]]             # VIX / RELIANCE never (un)subscribed
    assert c.stats()["pinned"] == {"subscribed": 4, "core": ["INDIA VIX", "RELIANCE"]}
    got = []

    async def drive():
        assert await until(lambda: port.running)
        assert {VIX, RELIANCE} <= set(port.tokens)                       # on the socket from connect
        port.push([kite_tick(VIX, ist(2026, 10, 29, 10, 0, 1), 11.85)])
        assert await until(lambda: VIX in c.latest)

    asyncio.run(run_with(c, got.append, drive))
    assert c.latest[VIX]["ltp"] == 11.85
    assert got == [] and spool.last_seq == 0 and c.unknown_tokens == 0   # quote only: no bar, no spool, not unknown
