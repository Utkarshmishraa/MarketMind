"""T-4006 part 3 (live 19 Nov 2026, build a85f0aa3): 13 rows ended 'too thin a contract' (BANKEX 3, NIFTY Next 50 4, stocks
the rest) and the Ideas page said it nowhere as a line for the index: BANKEX, FINNIFTY and NIFTY Next 50 looked like
silence. The view now serves one line per index whose option rows say so, from those rows' own reasons (a count and the
latest time, no number of its own). Mocked monitor build, fixed times; fails on the code before."""
from __future__ import annotations

from ideas import desk_view
from ideas.ideas.option_lane import check
from ideas.tests.test_t3266_desk_view import monitor_result

AS_OF = "2026-11-19T08:00:00+00:00"
THIN = ("Not alerted yet: could not read the quote for 2 min; tried again on a later close "
        f"(its quote did not change since 13:00:24 (112 s, max 15 s): {check.THIN_CONTRACT})")


def _setup(ts: str, symbol: str, words: str, at: str = "2026-11-19T13:02:15+05:30", n: int = 1) -> dict:
    return {"trigger_id": f"t-{ts}-{n}", "symbol": symbol, "tradingsymbol": ts, "side": "CE", "status": "Not alerted",
            "words": words, "at": at, "idea_id": None, "rule": "Watchlist · staged breakout"}


def _view(lanes: list[dict]) -> dict:
    queue = {"items": [], "blocked": [], "hard_to_exit": [], "held": [], "notices": [], "watch": [],
             "why_none": {"text": "", "lane_rows": lanes}}
    return desk_view.build(monitor_result(queue=queue, alerts=[], waiting=[], active=[], as_of=AS_OF), {"version": "m"})


def test_each_index_with_thin_quote_rows_gets_one_line_with_its_count():
    body = _view([_setup("BANKEX26DEC70500CE", "BANKEX", THIN), _setup("BANKEX26NOV70400CE", "BANKEX", THIN, n=2),
                  _setup("NIFTYNXT5026DEC72500CE", "NIFTYNXT50", THIN, "2026-11-19T12:17:15+05:30")])
    lines = {x["underlying"]: x for x in body["thin_indices"]}
    assert set(lines) == {"BANKEX", "NIFTYNXT50"}, "old code: no such part of the view"
    assert lines["BANKEX"]["n"] == 2 and lines["NIFTYNXT50"]["n"] == 1
    assert lines["BANKEX"]["text"] == ("BANKEX: this index's options are too thin today. 2 of its option ideas were not "
                                       "alerted because a contract's quote had not changed (latest at 13:02).")
    assert lines["NIFTYNXT50"]["label"] == "NIFTY Next 50" and "(latest at 12:17)" in lines["NIFTYNXT50"]["text"]
    assert [x["underlying"] for x in body["thin_indices"]] == ["BANKEX", "NIFTYNXT50"]   # most rows first


def test_other_reasons_stocks_and_other_days_make_no_line():
    spread = "Not alerted: spread 1.18% (max 1%)"
    body = _view([_setup("FINNIFTY26DEC28300CE", "FINNIFTY", spread),
                  _setup("COROMANDEL26DEC1980CE", "COROMANDEL", THIN),
                  _setup("BANKEX26DEC70500CE", "BANKEX", THIN, "2026-11-18T13:02:15+05:30")])
    assert body["thin_indices"] == []   # a spread refusal is not a thin quote, a stock is not an index, yesterday is not today


def test_a_view_that_could_not_be_built_serves_no_line():
    assert desk_view.build(None, {"version": "m"}, error="down")["thin_indices"] == []
