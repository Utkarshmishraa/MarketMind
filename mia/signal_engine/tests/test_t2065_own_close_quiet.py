"""T-2065 (live 26 Oct 15:40 IST): pykiteconnect's KiteTicker._on_close always logs ERROR "Connection closed: <code> -
<reason>", so the engine's own market-quiet stop reached Operations as an ERROR every day. Our own close drops that
one library record; a close of a running connection (not ours) keeps it. SIMULATED ticker, no Kite."""
import logging

from signal_engine.collector import KiteTickerAdapter

KITE_LOG = logging.getLogger("kiteconnect.ticker")


class LoudKT:
    """Fake KiteTicker whose close behaves like the library's: it logs the ERROR line, then calls on_close."""
    MODE_FULL = "full"

    def __init__(self, *_a, **_k):
        self.on_close = None

    def connect(self, threaded=False):
        pass

    def close(self):
        self.drop("None", "None")

    def drop(self, code, reason):
        KITE_LOG.error("Connection closed: {} - {}".format(code, reason))
        if self.on_close:
            self.on_close(self, code, reason)


def _adapter(states):
    made = []

    def factory(*a, **k):
        made.append(LoudKT())
        return made[-1]
    ad = KiteTickerAdapter(credentials=lambda: ("k", "t"), ticker_factory=factory)
    ad.start([1, 2], lambda t: None, lambda s, d: states.append(s))
    return ad, made


def _errors(caplog):
    return [r for r in caplog.records if r.name == "kiteconnect.ticker" and r.levelno >= logging.ERROR]


def test_our_own_stop_is_not_a_library_error(caplog):
    states = []
    ad, _ = _adapter(states)
    with caplog.at_level(logging.INFO):
        ad.stop()
    assert _errors(caplog) == []                    # old code: one ERROR "Connection closed: None - None"
    assert states == ["disconnected"]               # the close is still reported to the collector


def test_a_close_we_did_not_ask_for_keeps_its_error(caplog):
    states = []
    ad, made = _adapter(states)
    with caplog.at_level(logging.INFO):
        ad.stop()
        ad.start([1, 2], lambda t: None, lambda s, d: states.append(s))
        made[-1].drop(1006, "connection lost")      # Kite dropped the running connection
    assert [r.getMessage() for r in _errors(caplog)] == ["Connection closed: 1006 - connection lost"]
