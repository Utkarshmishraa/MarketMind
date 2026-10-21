"""T-143: Kite-derived Insight data is the same source as Zerodha, never independent confirmation."""
from types import SimpleNamespace

from orchestrator.contracts import Source
from orchestrator.engine import independence_key


def snap(upstream, source=Source.INSIGHT):
    return SimpleNamespace(metadata=SimpleNamespace(upstream_source=upstream, source=source))


def test_kite_backed_insight_counts_as_zerodha():
    assert independence_key(snap("INSIGHT / KITE_LIVE")) == Source.ZERODHA.value
    assert independence_key(snap("KITE_API")) == Source.ZERODHA.value
    assert independence_key(snap("ZERODHA")) == Source.ZERODHA.value


def test_independent_feeds_keep_their_identity():
    # owner 20 Oct: the remote Fyers feed is retired; a Fyers label gets no key of its own any more
    assert independence_key(snap("INSIGHT / FYERS_LIVE")) == Source.INSIGHT.value
    assert independence_key(snap("INSIGHT / NSE_LIVE")) == Source.INSIGHT.value
