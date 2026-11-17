"""T-3910 (17 Nov 2026, Trades > Open, NIFTY 17 Nov 25300 CE): the row said "Exit now / the stop is hit" for a trade whose
stop price the system itself doubted ("Price not believable" on the same tick) while the price was back above the stop.

* a price through the stop that the stop read doubts (``stop_doubt`` open at the stop in force) never reads as a stop
  hit: the verdict says the price is doubted and what was last believed; the row word is "price doubted";
* a stop hit recorded earlier with the price back on its good side reads "touched at HH:MM, LTP now ... back above it"
  (back below it for a short); the row word is "stop touched", never "stop hit";
* a believable price still through the stop keeps "stop hit" (the safety word stays).

Fixed SIMULATED legs, no clock, no I/O. Old code: STOP / STOP_HIT_RECORDED, word "stop hit", headline "Exit — ..."."""
from __future__ import annotations

from trades import view_parts
from trades.personal_rules import verdict_for

HIT = {"type": "TRAILING_STOP_HIT", "at": "2026-11-17T06:00:10+00:00", "level": 152.0, "traded": 152.0}


def leg(ltp, events=(), doubt=None, side="BUY", stop=152.0):
    short = side == "SELL"
    return {"ltp": ltp, "anchor_entry": 138.24, "avg_price": 138.24 if not short else 170.0,
            "quantity": -260 if short else 260, "lots": 4, "side": side, "events": list(events),
            "levels": {"stop": 124.0 if not short else 190.0, "targets": [152.0, 163.3, 182.1] if not short else [150.0],
                       "trailing_stop": stop},
            "level_sources": {"in_force": {"stop": stop, "source": "MIA_RULE"}},
            **({"stop_doubt": doubt} if doubt else {})}


def row_of(item: dict) -> dict:
    v = verdict_for(item)
    return view_parts.open_row({**item, "verdict": v, "risk_now": {"stop": v["stop"]},
                                "price": {"ltp": item["ltp"], "state": "live", "stale": False, "label": "live"}})


def test_a_doubted_price_through_the_stop_is_not_a_stop_hit():
    doubt = {"at": "2026-11-17T06:00:10+00:00", "level": 152.0, "believed": 152.35, "believed_basis": "best bid"}
    v = verdict_for(leg(151.75, doubt=doubt))
    assert v["reason"] == "STOP_DOUBT" and v["action"] == "HOLD"           # old: STOP / EXIT
    assert v["headline"].startswith("Price doubted") and "last believed best bid 152.35" in v["headline"]
    assert "Exit" not in v["headline"]
    assert row_of(leg(151.75, doubt=doubt))["word"] == "price doubted"      # old: "stop hit"


def test_a_doubt_on_another_level_does_not_hide_a_believed_stop():
    v = verdict_for(leg(150.0, doubt={"at": "2026-11-17T05:00:00+00:00", "level": 129.35}))
    assert v["reason"] == "STOP" and row_of(leg(150.0))["word"] == "stop hit"


def test_a_recorded_hit_with_the_price_back_above_reads_touched():
    v = verdict_for(leg(160.1, [HIT]))
    assert v["reason"] == "STOP_HIT_RECORDED" and v["back"] is True
    assert v["headline"] == ("The trailing stop 152.00 was touched Tue 11:30 (traded 152.00); LTP now 160.10 is back "
                             "above it")                                   # old: "Exit — ... was hit ...; LTP now 160.10"
    assert row_of(leg(160.1, [HIT]))["word"] == "stop touched"              # old: "stop hit" -> "Exit now"


def test_a_short_back_below_its_stop_reads_back_below():
    hit = {**HIT, "level": 180.0, "traded": 180.5}
    v = verdict_for(leg(172.0, [hit], side="SELL", stop=180.0))
    assert v["reason"] == "STOP_HIT_RECORDED" and v["headline"].endswith("LTP now 172.00 is back below it")
