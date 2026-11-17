"""T-3381 (board review 12 Nov 2026, trader workflow: 37 Desk rows at decision time, 20 of them stock ideas whose type is
not proven on paper with R:R 0.5-0.8, mixed in with the rest). Owner rules: every idea notifies (6 Nov), a sent alert is
never retracted, noise is ordered and labelled, never switched off. So an unproven-type row keeps its status, band and
alert, carries ``fold`` (the page folds them under one line) and ranks below the proven rows of its band; an R:R under 1
is labelled on the row. Fixed instants, mocked monitor build. Fails on the old code: no ``fold``, no chip, newest first."""
from __future__ import annotations

from ideas import desk_view
from ideas.ideas.card_readiness import NOW_KEY
from ideas.tests.test_t3266_desk_view import idea, monitor_result


def _unproven(eid: str, sym: str, hm: str, **extra) -> dict:
    return idea(eid, sym, hm, kind="EQUITY", **{NOW_KEY: {"unproven": "Watch only: this idea type is not proven on paper"}},
                **extra)


def _desk(items: list[dict]) -> list[dict]:
    queue = {"items": items, "blocked": [], "hard_to_exit": [], "held": [], "notices": [], "watch": []}
    return desk_view.build(monitor_result(queue=queue, alerts=[], waiting=[], active=[]), {"version": "m"})["rows"]


def test_unproven_rows_rank_below_proven_rows_of_their_band_and_keep_their_status():
    rows = _desk([_unproven("U1", "SBIN", "10:10"), _unproven("U2", "ACUTAAS", "10:10"),
                  idea("P1", "RELIANCE", "10:10", kind="EQUITY"), idea("O1", "TATAMOTORS", "10:10")])   # T-3825: same change time, so the rank below breaks the tie (newest change is first otherwise)
    ideas = [r for r in rows if r["kind"] == "idea"]
    assert [r["key"] for r in ideas] == ["idea:O1", "idea:P1", "idea:U1", "idea:U2"]   # old: U1 and U2 above P1
    by = {r["key"]: r for r in ideas}
    assert by["idea:U1"]["fold"] == desk_view.UNPROVEN_FOLD and "fold" not in by["idea:P1"]
    assert {r["status"] for r in ideas} == {"Ready"} and {r["band"] for r in ideas} == {"act"}   # never demoted or hidden


def test_an_rr_under_one_is_labelled_on_the_row():
    low = _unproven("U1", "SBIN", "10:50", payload={"idea_id": "I-U1", "kind": "EQUITY", "side": "BUY", "symbol": "SBIN",
                                                    "price": 120.5, "detail": {"stop": 110.0, "targets": [125.0]}})
    rows = {r["key"]: r for r in _desk([low, idea("P1", "RELIANCE", "10:10", kind="EQUITY")])}
    assert desk_view.LOW_RR_CHIP in rows["idea:U1"]["chips"]
    assert desk_view.LOW_RR_CHIP not in rows["idea:P1"]["chips"]   # entry 120.5, stop 101.25, T1 140: R:R about 1.0
