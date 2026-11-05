"""R11-25 (T-2720): the stock alert line uses the rupee sign like the web app (owner 30 Oct, T-2383), never "Rs"."""

from __future__ import annotations

import re

from src.services import ticker_intelligence_service as tis


def test_evidence_snippet_prices_use_the_rupee_sign():
    tech = {"price": {"current": 482.0, "pctChange": 2.1}, "liveQuote": {"ltp": 483.5, "source": "kite_api"}}
    snippet = tis._build_evidence_snippet(tech, "BREAKOUT", 0.89)
    assert "₹482.0 (+2.1%)." in snippet
    assert "Live ₹483.5 via kite api." in snippet
    assert not re.search(r"\bRs\b", snippet)


def test_no_rs_word_left_in_alert_text_builders():
    src = open(tis.__file__, encoding="utf-8").read()
    assert not re.search(r"\bRs [0-9{]", src)
