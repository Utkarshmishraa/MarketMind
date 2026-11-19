"""T-4075 item 4 and T-3864 (live 19 Nov 2026 09:33:13 IST): the collector stood still for 20 s at its memory limit;
the first check after the pause read "no ticks for 20 s", closed a healthy Kite socket and lost 24.5 s of ticks on 516
symbols. The silence watchdog measured the wall time since the last FED tick, so a pause of this process, or a drain
that took longer than ``ws.stale_after_s`` to feed, looked like a silent feed. Now it counts only the silence it was
awake to see, a pause is counted and said (``collector_stalled``), and the receive side (newest frame, newest packet,
newest fed tick, queue, last drain) is in the status and on the ``ws_stale`` line, so a later silence can be told
apart: Kite, the link or this process. Each test fails on the old code. Fixed clock, fake ports; no Kite, no network."""
import logging

from collector.collector import KiteTickerAdapter

try:
    from .fake_ticker import FakeTicker, ist, kite_tick
    from .test_collector import drain_now, make, make_cfg
except ImportError:                                                     # pragma: no cover
    from fake_ticker import FakeTicker, ist, kite_tick
    from test_collector import drain_now, make, make_cfg

T0 = ist(2026, 11, 19, 9, 32, 50).timestamp()


def _step(c, sink=lambda t: None):
    c._apply_states()
    drain_now(c, sink)
    c._supervise()


def _connected(tmp_path, clock, **kw):
    c, fake, _ = make(tmp_path, cfg=make_cfg(stale_after_s=10.0), clock=lambda: clock[0], rand=lambda: 0.0, **kw)
    _step(c)
    _step(c)
    assert fake.running and c.stats()["ws"]["state"] == "connected"
    return c, fake


def _events(caplog, name):
    return [r for r in caplog.records if getattr(r, "log_event", None) == name]


def test_a_pause_of_the_process_is_not_a_silent_feed(tmp_path, caplog):
    caplog.set_level(logging.INFO, logger="collector.collector")
    clock = [T0]
    c, fake = _connected(tmp_path, clock)
    fake.push([kite_tick(11, ist(2026, 11, 19, 9, 32, 50), 100.0, 10)])
    _step(c)
    clock[0] += 0.05
    _step(c)
    clock[0] += 20.0                                 # the whole process stood still: no thread ran, nothing was read
    _step(c)
    assert fake.stopped == 0 and c.stats()["ws"]["state"] == "connected"      # old: "no ticks for 20 s", socket closed
    assert not _events(caplog, "ws_stale") and c._gaps.lost is False
    stalled = _events(caplog, "collector_stalled")
    assert len(stalled) == 1 and stalled[0].log_fields["seconds"] == 20.0
    from shared.observability.console_text import sentence
    assert sentence("collector_stalled", "collector_stalled", stalled[0].log_fields).startswith(
        "Data collector paused for 20.0 s (its own pause, not a silent Kite feed")   # the owner's log, plain words
    receive = c.stats()["receive"]
    assert receive["stalls"] == 1 and receive["last_stall"]["seconds"] == 20.0
    fake.push([kite_tick(11, ist(2026, 11, 19, 9, 33, 10), 100.5, 20)])       # the backlog arrives once threads run
    clock[0] += 0.05
    _step(c)
    assert c._quiet_s < 0.1 and fake.stopped == 0                             # the count started again


def test_a_real_silence_is_still_found_after_the_stale_limit_and_says_the_receive_side(tmp_path, caplog):
    caplog.set_level(logging.INFO, logger="collector.collector")
    clock = [T0]
    port = FakeTicker()
    port.last_frame_at = None
    c, fake = _connected(tmp_path, clock, port=port)
    fake.push([kite_tick(11, ist(2026, 11, 19, 9, 32, 50), 100.0, 10)])
    _step(c)
    for _ in range(199):                             # 9.95 s of checks every 50 ms with no packet: not yet
        clock[0] += 0.05
        port.last_frame_at = clock[0]                # Kite still sends frames (keep-alives), no market data
        _step(c)
    assert fake.stopped == 0
    for _ in range(2):                               # 10.0 s is the limit, 10.05 s is past it
        clock[0] += 0.05
        _step(c)
    assert fake.stopped == 1 and c.stats()["ws"]["state"] == "stale"          # found just past the limit, as before
    line, = _events(caplog, "ws_stale")
    fields = line.log_fields
    assert 10.0 <= fields["age_s"] <= 10.1 and fields["packet_age_s"] == fields["fed_age_s"] == fields["age_s"]
    assert fields["frame_age_s"] <= 0.1 and fields["queued"] == 0             # frames without packets: Kite's side
    assert not _events(caplog, "collector_stalled") and c.stats()["receive"]["stalls"] == 0


def test_a_drain_slower_than_the_stale_limit_does_not_close_the_socket(tmp_path):
    clock = [T0]
    c, fake = _connected(tmp_path, clock)
    fake.push([kite_tick(11, ist(2026, 11, 19, 9, 32, 50), 100.0, 10)])

    def slow_sink(_tick):
        clock[0] += 12.0                             # the bar path (or work between its slices) took 12 s

    _step(c, slow_sink)
    assert fake.stopped == 0 and c.stats()["ws"]["state"] == "connected"      # old: stale, the socket was closed
    assert c.stats()["receive"]["stalls"] == 1 and c.stats()["receive"]["fed_age_s"] == 12.0


def test_the_count_starts_again_when_the_feed_is_judged_again(tmp_path):
    clock, open_ = [T0], [True]
    c, fake = _connected(tmp_path, clock, in_session=lambda now: open_[0])
    for _ in range(100):                             # 5 s of silence seen in session
        clock[0] += 0.05
        _step(c)
    open_[0] = False                                 # out of session: not judged
    clock[0] += 3600.0
    _step(c)
    open_[0] = True
    for _ in range(120):                             # 6 s more: 11 s in all, but only 6 s since it was judged again
        clock[0] += 0.05
        _step(c)
    assert fake.stopped == 0


def test_the_port_stamps_every_frame_and_clears_the_stamp_on_a_new_connection():
    class Ticker:
        def __init__(self, api_key, access_token, reconnect=True):
            pass

        def connect(self, threaded=True):
            pass

    port = KiteTickerAdapter(credentials=lambda: ("key", "tok"), ticker_factory=Ticker)
    port.start([1], lambda ticks: None, lambda s, d: None)
    assert port.last_frame_at is None
    port._kt.on_message(port._kt, b"\x00", True)     # a one-byte binary frame carries no tick
    first = port.last_frame_at
    assert first is not None
    port.start([1], lambda ticks: None, lambda s, d: None)
    assert port.last_frame_at is None
