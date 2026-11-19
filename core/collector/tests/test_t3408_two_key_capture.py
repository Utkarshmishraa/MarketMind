"""T-3408 (owner 12 Nov 2026 21:00, two Kite keys): the collector's WebSocket connections are spread over both keys.

* the plan: the engine key's extra connections take the best-ranked contracts, the second key's connections the next
  ones in the same order; no contract is on two lists (so never on two keys), at most 2 extras on the engine's key (its
  own connection is the third) and at most 3 on the other key (Kite: 3 connections x 3000 per API key);
* the engine's own connection stays on ONE key: a later login of the book's key does not move it; only a refused or
  removed session does;
* the second key's connections run only on a logged-in key that is NOT the engine's; while none is logged in they stay
  idle and say so; when the engine moves key, every extra connection restarts on its own key.
Old behaviour these fail on: every capture connection ran on the one active key (the second key's 3 connections unused),
and the engine's connection jumped to the book's key at its next reconnect. Fake tickers and session rows; no Kite."""
from __future__ import annotations

from datetime import date

import pytest

from collector import instruments as ins
from collector.capture_pool import RawCapture, other_key_idle
from collector.collector import KiteTickerAdapter, StreamKeys, _fingerprint

try:
    from .test_mvp_raw_capture import Clock, RULES, SPOT, VALUE, _near_money_universe, _universe
    from .fake_ticker import FakeTicker, ist
except ImportError:                                                     # pragma: no cover
    from test_mvp_raw_capture import Clock, RULES, SPOT, VALUE, _near_money_universe, _universe
    from fake_ticker import FakeTicker, ist

DAY = date(2026, 11, 10)


# --- the plan --------------------------------------------------------------------------------------------------------
def test_t3408_the_split_puts_the_best_contracts_on_the_engine_key_and_the_next_on_the_second_key():
    uni = _near_money_universe()
    ranked = ins.tiers(uni, set(), RULES, SPOT, VALUE)
    order = [i for t in ins.TIERS for i in ranked[t]]
    engine, other = ins.split(ranked, 1, 2, 20)
    assert [len(x) for x in engine] == [20] and [len(x) for x in other] == [20, 20]
    assert [i for x in engine + other for i in x] == order[:60]                 # one order, best first, engine key first
    tokens = [i.token for x in engine + other for i in x]
    assert len(tokens) == len(set(tokens))                                      # never one contract on two keys
    assert ins.cut(ranked, 1, 20) == engine                                     # the one-key plan is unchanged
    engine, other = ins.split(ranked, 9, 9, 99999)                              # Kite's caps per key
    assert len(engine) <= 2 and len(other) <= 3 and all(len(x) <= 3000 for x in engine + other)
    assert ins.split(ranked, 1, 0, 20)[1] == []


def test_t3408_a_plan_with_a_contract_on_two_connections_is_refused(tmp_path):
    uni = ins.intended_universe(_universe(), DAY)
    raw = RawCapture(tmp_path, extra_connections=1, other_key_connections=1, per_connection=5)
    with pytest.raises(ValueError):
        raw.set_plan(DAY, uni, [uni[:5]], other_lists=[uni[4:9]])


def test_t3408_the_engine_plans_the_second_keys_connections(tmp_path):
    from collector.collector import Universe
    from collector.config import load_config
    from collector.service import Engine
    try:
        from .test_mvp_raw_capture import opt, write_master
    except ImportError:                                                 # pragma: no cover
        from test_mvp_raw_capture import opt, write_master
    cache = tmp_path / "insight"
    write_master(cache, DAY, [opt(5000 + n, f"NIFTY{n}CE", "NIFTY", "2026-11-17", 23800 + 100 * n, "CE")
                              for n in range(6)])
    engine = Engine.__new__(Engine)
    engine.insight_cache, engine.mia_root, engine.cfg = cache, tmp_path, load_config()
    engine.universe = Universe({"NIFTY 50": 256265}, {}, {"NIFTY 50": "INDEX"})
    raw = RawCapture(tmp_path / "data", extra_connections=1, other_key_connections=2, per_connection=2)
    engine._plan_raw_capture(raw, DAY)
    assert [(c.key, len(c.tokens)) for c in raw.conns] == [("engine", 2), ("other", 2), ("other", 2)]
    assert len({t for c in raw.conns for t in c.tokens}) == 6
    assert raw.coverage(ist(2026, 11, 10, 18, 0).timestamp())["limits"]["other_key_connections"] == 2


def test_t3408_the_shipped_config_stages_one_connection_on_the_second_key():
    from collector.config import load_config
    assert load_config().capture.other_key_connections == 2   # owner 14 Nov 2026: medium capture


# --- which key -------------------------------------------------------------------------------------------------------
class Sessions:
    """Logged-in rows (account, key, token) in key order, as kite_session.logged_in_keys gives them."""

    def __init__(self, *rows):
        self.rows = list(rows)

    def __call__(self):
        return list(self.rows)


A, B = ("primary", "keyA", "tokA"), ("second", "keyB", "tokB")


def test_t3408_the_engine_stays_on_one_key_and_the_capture_takes_the_other():
    sessions, now = Sessions(A), [0.0]
    keys = StreamKeys(reader=sessions, clock=lambda: now[0])
    assert keys.engine() == A and keys.engine_extra() == A
    assert keys.other() == (None, None, None) and not keys.other_ready()      # one key: the second key's share waits
    sessions.rows = [B, A]                                                      # the book logs in later (key order B, A)
    assert keys.engine() == A                                                   # old code: moved to B at the reconnect
    assert keys.other() == B and keys.engine_extra() == A
    keys.reject("primary", _fingerprint("tokA"))                                # A's session refused (403)
    assert keys.engine() == B and keys.other() == (None, None, None)            # moved; never both on B
    now[0] += 301.0                                                             # the refusal is re-checked later
    assert keys.engine() == B and keys.other() == A                             # the engine does not jump back


def test_t3408_the_port_reads_the_account_and_reports_a_refused_token():
    made, refused, states = [], [], []

    class Ticker:
        def __init__(self, api_key, access_token, reconnect=True):
            made.append((api_key, access_token))
            self.on_close = None

        def connect(self, threaded=True):
            pass

        def close(self, *a, **k):
            pass

    port = KiteTickerAdapter(credentials=lambda: B, ticker_factory=Ticker, on_rejected=lambda a, f: refused.append((a, f)))
    port.start([1], lambda ticks: None, lambda s, d: states.append(s))
    assert made == [("keyB", "tokB")] and port.account == "second"
    port._kt.on_close(port._kt, 1006, "403 Forbidden")
    assert refused == [("second", _fingerprint("tokB"))] and states == ["session_invalid"]
    idle = KiteTickerAdapter(credentials=lambda: (None, None, None), ticker_factory=Ticker, missing=other_key_idle("second"))
    idle.start([1], lambda ticks: None, lambda s, d: states.append((s, d)))
    assert states[-1] == ("session_invalid", other_key_idle("second")) and idle.account is None


# --- the pool --------------------------------------------------------------------------------------------------------
def _two_key_pool(tmp_path, clock, ready):
    made = {"engine": [], "other": []}

    def factory(kind):
        def build():
            port = FakeTicker()
            made[kind].append(port)
            return port
        return build
    raw = RawCapture(tmp_path, extra_connections=1, other_key_connections=2, per_connection=5, clock=clock,
                     port_factory=factory("engine"), other_port_factory=factory("other"),
                     other_ready=lambda: ready[0], rand=lambda: 0.0, reconnect=(5.0, 60.0, 0.0))
    uni = ins.intended_universe(_universe(), DAY)
    ranked = {"index_near_atm": uni}
    engine, other = ins.split(ranked, 1, 2, 5)
    raw.set_plan(DAY, uni, engine, other_lists=other)
    return raw, made


def test_t3408_the_second_keys_connections_wait_for_its_login_and_restart_when_the_engine_moves(tmp_path):
    clock, ready = Clock(ist(2026, 11, 10, 9, 20).timestamp()), [False]
    raw, made = _two_key_pool(tmp_path, clock, ready)
    raw.step(clock(), "connected", {11}, main_account="second")
    assert len(made["engine"]) == 1 and made["other"] == []                     # B alone: A's share is not captured
    view = raw.stats(clock())["connections"]
    assert [c["key"] for c in view[1:]] == ["the engine's key", "the second key", "the second key"]
    assert all(c["detail"] == other_key_idle("second") for c in view[2:])
    ready[0] = True                                                             # A logs in
    raw.step(clock(), "connected", {11}, main_account="second")
    assert len(made["other"]) == 2 and sum(len(p.tokens) for p in made["other"]) == 10
    planned = [set(p.tokens) for p in made["engine"] + made["other"]]
    assert sum(len(s) for s in planned) == len(set().union(*planned))           # no contract on two connections
    before = made["engine"] + made["other"]
    raw.step(clock(), "connected", {11}, main_account="primary")                # the engine moved key
    assert all(p.stopped == 1 for p in before)                                  # every extra connection closed ...
    raw.step(clock(), "connected", {11}, main_account="primary")
    assert len(made["engine"]) == 2 and len(made["other"]) == 4                 # ... and reopened on its key
    assert all(p.stopped == 0 for p in made["engine"][1:] + made["other"][2:])
    ready[0] = False                                                            # the second key logs out
    raw.step(clock(), "connected", {11}, main_account="primary")
    assert all(p.stopped == 1 for p in made["other"][2:]) and made["engine"][1].stopped == 0


# --- committee review 13 Nov 2026 (market data P2, action 10): never 4 connections on one key -------------------------
def test_review_the_capture_leaves_a_key_before_the_engine_connects_there(tmp_path):
    """The engine runs on B with 2 extras there; A holds the second key's 3 capture connections (the documented full
    setting). B's session is refused, so the engine's connection reopens on A. At the moment the engine's ticker is
    made on A, the capture connections on A must already be closed: at most 3 open on any key at every instant.
    Old code: the pool stopped them only on its next loop step, after the engine had connected - 4 on A."""
    clock, now = Clock(ist(2026, 11, 10, 9, 20).timestamp()), [0.0]
    sessions = Sessions(B, A)
    keys = StreamKeys(reader=sessions, clock=lambda: now[0])
    open_on = {"primary": [], "second": []}             # the ports now open, per key

    class KeyedTicker(FakeTicker):
        def __init__(self, account):
            super().__init__()
            self.account = account

        def start(self, tokens, on_tick, on_state):
            super().start(tokens, on_tick, on_state)
            open_on[self.account].append(self)

        def stop(self):
            super().stop()
            if self in open_on[self.account]:
                open_on[self.account].remove(self)

    def capture(pick):
        return lambda: KeyedTicker(pick()[0])
    raw = RawCapture(tmp_path, extra_connections=2, other_key_connections=3, per_connection=4, clock=clock,
                     port_factory=capture(keys.engine_extra), other_port_factory=capture(keys.other),
                     other_ready=keys.other_ready, rand=lambda: 0.0, reconnect=(5.0, 60.0, 0.0))
    keys.on_engine_move = raw.release_key               # as the collector service wires it
    uni = ins.intended_universe(_universe(), DAY)
    engine_lists, other_lists = ins.split({"index_near_atm": uni}, 2, 3, 4)
    raw.set_plan(DAY, uni, engine_lists, other_lists=other_lists)
    most = {"primary": 0, "second": 0}

    class EngineTicker:
        """The engine's own Kite connection, made by KiteTickerAdapter.start with the key StreamKeys picked."""

        def __init__(self, api_key, access_token, reconnect=True):
            account = {"keyA": "primary", "keyB": "second"}[api_key]
            for k in open_on:                          # the engine's connection counts on its key from here on
                most[k] = max(most[k], len(open_on[k]) + (k == account))
            self.on_close = None

        def connect(self, threaded=True):
            pass

        def close(self, *a, **k):
            pass

    engine = KiteTickerAdapter(credentials=keys.engine, ticker_factory=EngineTicker, on_rejected=keys.reject)
    engine.start([11], lambda ticks: None, lambda s, d: None)
    assert engine.account == "second"
    raw.step(clock(), "connected", {11}, main_account=engine.account)
    assert (len(open_on["second"]), len(open_on["primary"])) == (2, 3)    # B: engine + 2 extras; A: 3 capture
    engine._kt.on_close(engine._kt, 1006, "403 Forbidden")                # B's session refused
    engine.start([11], lambda ticks: None, lambda s, d: None)              # the engine reopens: on A now
    assert engine.account == "primary"
    assert most["primary"] <= 3                                             # old code: 4 (engine + 3 capture)
    assert open_on["primary"] == [] and open_on["second"] == []             # every capture connection left first
    raw.step(clock(), "connected", {11}, main_account=engine.account)
    assert len(open_on["primary"]) == 2 and open_on["second"] == []         # A: engine + 2 extras; B refused: idle
    assert max(most.values()) <= 3 and len(open_on["primary"]) + 1 <= 3
