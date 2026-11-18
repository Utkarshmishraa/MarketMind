"""T-3914 (live 17 Nov 2026, Ideas click audit): 32 of 205 Info rows were exact pairs (Buy INDIGO26DEC5650CE 11:30 twice,
HYUNDAI, AMBUJACEM, ...), identical in every field but the key: the options lane logs one trigger per rule, so two rules
on one contract and candle with one outcome were two lane rows. The Desk view keeps one row per contract, candle and
outcome, so the band's count is the kept rows. A different candle, outcome or contract stays its own row. Mocked monitor
build; fails on the old code (both twins served)."""
from __future__ import annotations

import json

from ideas import desk_view
from ideas.tests.test_t3266_desk_view import monitor_result


def _lane(tid: str, ts: str = "INDIGO26DEC5650CE", at: str = "2026-11-09T11:30:00+05:30", words: str = "OI 25 lots (min 250)",
          state: str = "Not alerted") -> dict:
    return {"trigger_id": tid, "symbol": ts[:6], "tradingsymbol": ts, "side": "CE", "status": state,
            "words": f"Not alerted: {words}", "at": at, "idea_id": None}


def _rows(lanes: list[dict]) -> list[dict]:
    queue = {"items": [], "blocked": [], "hard_to_exit": [], "held": [], "notices": [], "watch": [],
             "why_none": {"text": "", "lane_rows": lanes}}
    return desk_view.build(monitor_result(queue=queue, alerts=[], waiting=[], active=[]), {"version": "m"})["rows"]


def test_two_triggers_of_one_setup_are_one_row():
    rows = [r for r in _rows([_lane("facde051"), _lane("e258f854"), _lane("aa", at="2026-11-09T11:45:00+05:30"),
                              _lane("bb", words="spread 1.18% (max 1%)"), _lane("cc", ts="HYUNDAI26DEC2140CE")])
            if r["key"].startswith("lane:")]
    # old: 5 (the INDIGO 11:30 pair twice); T-4054 (owner 17 Nov 2026): one card per contract, newest speaks for it
    assert [r["key"] for r in rows] == ["lane:aa", "lane:cc"]
    assert {"name": "Signals today", "value": "3"} in rows[0]["facts"]   # the 11:30 twin already dropped
    content = [json.dumps({k: v for k, v in r.items() if k != "key"}, sort_keys=True) for r in rows]
    assert len(set(content)) == len(content)   # never two rows that read the same
