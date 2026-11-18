"""T-2961 (research batch 6 Nov 2026, local-data/reviews/2026-11-06-research-batch.txt section 6): NIFTY BANK
opening-range (INTRADAY_*) and STAGED index cards carry the visible verification line "No backtest support since
BANKNIFTY weekly options ended (Nov 2024, NSE/FAOP/64506)". D-013 (owner 12 Nov 2026: no alert blocked for backtest
reasons): the line is shown on the card, never a reason to keep it out of Ready. Other indices, stocks and other families carry nothing. Cards are SIMULATED
(fixed clock); no Kite, no network, no orders. Fails on the old code: no such fact, line or reason."""
from __future__ import annotations

from datetime import datetime

import pytest

from ideas.ideas import card_readiness, desk_action
from ideas.ideas import desk_why_none
from shared.contracts.ideas_params import load_params
from shared.session import IST

LINE = "No backtest support since BANKNIFTY weekly options ended (Nov 2024, NSE/FAOP/64506)"
NOW = datetime(2026, 11, 5, 10, 30, tzinfo=IST)


@pytest.fixture(scope="module")
def rcfg() -> dict:
    return card_readiness.settings(load_params())


def _item(symbol: str, family: str, kind: str = "OPTION") -> dict:
    return {"status": "PENDING_APPROVAL", "event_at": "2026-11-05T10:28:00+05:30",
            "payload": {"idea_id": f"{symbol}-{family}", "event_type": "ACTIVATED", "kind": kind, "symbol": symbol,
                        "family": family, "contract": {"underlying": symbol}}}


@pytest.mark.parametrize("symbol", ["BANKNIFTY", "NIFTY BANK"])
@pytest.mark.parametrize("family", ["INTRADAY_BREAKOUT", "INTRADAY_BREAKDOWN", "STAGED_BREAKOUT", "STAGED_BREAKDOWN"])
def test_bank_opening_range_and_staged_cards_carry_the_line(rcfg, symbol, family):
    item = _item(symbol, family)
    facts = card_readiness.annotate(item, {"family": family, "kind": "OPTION", "symbol": symbol}, NOW, rcfg, near=None)
    assert facts["no_backtest_support"] == LINE
    item[card_readiness.NOW_KEY] = facts
    out = desk_action.verdict(item, "items")
    assert out.get("watch_reason") != LINE and "not_actionable" not in out   # D-013: a line, never the block
    assert out["backtest_support"] == LINE


@pytest.mark.parametrize("symbol,family", [("NIFTY", "STAGED_BREAKOUT"), ("BANKNIFTY", "PULLBACK"),
                                           ("RELIANCE", "INTRADAY_BREAKOUT")])
def test_other_cards_carry_nothing(rcfg, symbol, family):
    facts = card_readiness.annotate(_item(symbol, family), {"family": family, "kind": "OPTION", "symbol": symbol}, NOW,
                                    rcfg, near=None)
    assert "no_backtest_support" not in facts
    assert card_readiness.backtest_support({"family": family, "symbol": symbol}, None) is None


def test_it_is_no_longer_a_why_none_reason():
    assert "no_backtest_support" not in desk_why_none.NOT_READY_WORDS
    assert "no_backtest_support" not in desk_action.NOT_ACTIONABLE
