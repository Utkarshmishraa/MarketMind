"""T-2696 (System 'Data age at decision time', 2 Nov: 5 of 60 decision moments had no quote time at all, and nothing
said why). A card recorded with an OK / THIN live quote that carried no quote time was written with neither a quote
age nor a reason; the reliability read counted such moments without a reason. Now the card record names the reason
and the reliability read lists the reasons. Fixture data, fixed clock; SIMULATED quotes, no Kite, no network."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from ideas import reliability_day as rd
from ideas.ideas import journal
from ideas.ideas.store import IdeaStore

AT = datetime(2026, 11, 2, 5, 0, tzinfo=timezone.utc)   # 10:30 IST, Monday 2 Nov 2026
DAY = "2026-11-02"


def _card(event_id, liquidity):
    return {"event_id": event_id, "event_at": "2026-11-02T04:55:00+00:00", "status": "PENDING_APPROVAL",
            "payload": {"idea_id": f"i-{event_id}", "event_type": "IDEA"}, "liquidity": liquidity}


def test_an_ok_quote_without_a_quote_time_records_why():
    timed = journal.verdict_row(_card("e1", {"verdict": "OK", "as_of": "2026-11-02T04:59:58+00:00",
                                             "source": "KITE"}), AT)
    assert timed["quote_age_s"] == 2.0 and timed["quote_missing_reason"] is None
    untimed = journal.verdict_row(_card("e2", {"verdict": "OK", "as_of": None, "source": "KITE"}), AT)
    assert untimed["quote_age_s"] is None
    assert untimed["quote_missing_reason"] == "the KITE quote carried no quote time"   # old code: None
    assert journal.verdict_row(_card("e3", None), AT)["quote_missing_reason"] == "no live quote fetched for this card"


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "ideas.db", "LIVE")
    s.initialize()
    journal.ensure_schema(s)
    return s


def test_the_reliability_read_lists_why_each_moment_had_no_quote_time(store):
    with store.connect() as c:
        for event_id, age, why in (("e1", 4.0, None), ("e2", None, "no live quote fetched for this card"),
                                   ("e3", None, "no live quote fetched for this card"), ("e4", None, None)):
            c.execute("INSERT INTO idea_card_verdicts (event_id, idea_id, mode, session, recorded_at, quote_age_s, "
                      "quote_missing_reason) VALUES (?,?,?,?,?,?,?)",
                      (event_id, f"i-{event_id}", "LIVE", DAY, AT.isoformat(), age, why))
        out = rd.freshness(c, DAY, 60.0)
    assert out["no_time"] == 3
    assert out["no_time_reasons"] == [{"reason": "no live quote fetched for this card", "count": 2},
                                      {"reason": "card: a quote was read but carried no quote time", "count": 1}]
