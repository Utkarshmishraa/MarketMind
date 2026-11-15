"""T-3623 round 3 Track C (owner 15 Nov 2026 night): the live alerts' market-data lessons. Old code had no Track C: no
holdout cut before parsing, no unknown-not-zero facts, no date split with an embargo and a purge, no one-label check."""
from __future__ import annotations

import json

from aiad.intelligence import alert_lessons


def alert(session, label=1, closed=None, pcr=0.8, change="UNKNOWN", own="UNKNOWN", key=None):
    return {"key": key or f"k-{session}-{label}-{pcr}", "session": session, "at": f"{session}T10:15:00+05:30", "label": label,
            "outcome": {"label": label, "closed_at": f"{closed or session}T14:00:00+05:30"},
            "facts": {"family": "STAGED_BREAKOUT", "side": "CE", "symbol": "TCS", "is_index": False, "direction": 1,
                      "market_chain": {"status": "OK", "pcr": pcr, "pcr_change": change, "atm_iv": 12.5},
                      "own_chain": {"status": own}, "news": {"status": "UNKNOWN"}, "similar": {"status": "UNKNOWN"}}}


def test_holdout_lines_are_never_parsed():
    lines = [json.dumps(alert("2026-11-05")), '{"session": "2026-11-06", not parsed', '{"session":"2026-11-13", "x": ']
    assert [a["session"] for a in alert_lessons.development(lines)] == ["2026-11-05"]


def test_unknown_is_written_unknown_never_zero():
    f = alert_lessons.facts_of(alert("2026-10-20", change="UNKNOWN"), 0.49)
    assert f["nifty_chain"]["pcr"] == 0.8 and f["nifty_chain"]["pcr_change"] == "unknown"
    assert f["own_chain"] == "unknown" and f["news"] == "unknown" and f["similar_alerts"] == "unknown"
    assert 0 not in f["nifty_chain"].values()


def test_split_embargoes_and_purges_alerts_whose_outcome_reaches_practice():
    alerts = [alert("2026-10-20"), alert("2026-10-28", closed="2026-10-30"), alert("2026-10-29"), alert("2026-11-02")]
    parts = alert_lessons.split(alerts)
    assert [a["session"] for a in parts["train"]] == ["2026-10-20"]   # 28 Oct purged (closed in practice), 29 Oct embargo
    assert [a["session"] for a in parts["practice"]] == ["2026-11-02"]


def test_target_is_one_letter_of_the_one_label():
    row = alert_lessons.row_of(alert("2026-10-20", label=0), 0.49, True)
    assert row["messages"][1]["content"].startswith("F\n") and row["positive"] is False
    assert "0.8" in row["messages"][0]["content"] and "unknown" in row["messages"][0]["content"]
