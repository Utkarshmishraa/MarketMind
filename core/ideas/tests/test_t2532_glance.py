"""T-2532 (owner 31 Oct, "rows of sentences"): every readiness item the board serves (header.readiness.items) carries a
short ``glance`` for the System > Health card face, at most the web layout's glanceWords words
(core/config/ui/layout.json), never the full sentence; the sentence stays in ``words`` for the drawer.

Old code: the items had no ``glance`` (KeyError), so the card face showed ``words``, e.g. "Kite login needed: the token
has expired" (7 words). SIMULATED inputs, a fixed clock; no network, no Kite."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

import shared.session
from ideas import header_facts as hf
from ideas.tests.test_t2509_header_facts import BAN, CARDS, GOOD, build

LAYOUT = json.loads((Path(__file__).resolve().parents[2] / "config" / "ui" / "layout.json").read_text(encoding="utf-8"))
WORD = re.compile(r"[\w'’:₹%.,-]*\w")


def words(text: str) -> int:
    """Words as the web's guard counts them: runs with a letter or digit ("·" and "+" are not words)."""
    return len(WORD.findall(text))


def every_item(**kw):
    return build(**kw)["readiness"]["items"]


SAT = datetime(2026, 10, 31, 9, 30, tzinfo=timezone.utc)   # Sat 31 Oct 2026 15:00 IST
EXPIRED = {**GOOD, "sources": {**GOOD["sources"], "kite": {"status": "FAULT", "state": "expired"}}}
CLOSED = {**GOOD, "market_open": False,
          "sources": {**GOOD["sources"], "data": {"nifty_context_age_seconds": 85740.0, "budget_seconds": 180.0,
                                                   "market_trading": False}}}
CASES = {
    "fine": {},
    "expired, ban missing": {"status": EXPIRED, "ban": {"check": "FAIL", "reason": "no list"}},
    "weekend": {"status": CLOSED, "now": SAT, "rest": {"collector": True},
                "cash": {"read_at": "2026-10-30T09:00:05+05:30", "day": "2026-10-30", "trading_day": False},
                "recorder": {"checks": [{"name": "Session recorder", "status": "PASS",
                                         "detail": "No session today (weekend or exchange holiday): no recording expected"}]}},
    "down": {"cards": [{**c, "health": "FAULT"} if c["id"] in ("collector", "market-data") else c for c in CARDS],
             "cash": {"trading_day": True, "preopen": "09:00"}, "ban": {"check": "WARN", "reason": "Previous list"}},
}


@pytest.mark.parametrize("case", list(CASES))
def test_every_item_has_a_short_glance_never_the_sentence(case):
    for item in every_item(**CASES[case]):
        g = item["glance"]                                   # old code: KeyError
        assert g and words(g) <= LAYOUT["glanceWords"], (item["id"], g)
        assert g != item["words"], item["id"]


def test_the_glance_words_of_the_owner_screenshot():
    by = {i["id"]: i for i in every_item(**CASES["expired, ban missing"])}
    assert by["kite"]["glance"] == "Log in" and by["kite"]["words"] == "Kite login needed: the token has expired"
    assert by["ban"]["glance"] == "Missing"
    week = {i["id"]: i for i in every_item(**CASES["weekend"])}
    nxt = shared.session.next_session(SAT.astimezone(shared.session.IST).date())
    assert week["cal"]["glance"] == f"Opens {hf._day(nxt)}"
    assert week["market"]["glance"] == "Closed · 23 h"
    assert week["market"]["words"].startswith("Market closed: last update 23 h 49 min ago")
    assert week["cash"]["glance"] == "Read 09:00 Fri"
    assert week["data"]["glance"] == "Resting"
    assert week["rec"]["glance"] == "Not expected"
    fine = {i["id"]: i for i in every_item()}
    assert fine["kite"]["glance"] == "OK until 06:00" and fine["ban"]["glance"] == f"{BAN['list']['count']} names"
    assert fine["services"]["glance"] == "All up" and fine["rec"]["glance"] == "Recording"
