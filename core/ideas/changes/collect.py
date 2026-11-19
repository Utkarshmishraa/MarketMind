"""One pass of the what-changed feed (T-3755 slice 2): the readings a pass holds -> the detectors' candidates. Pure: no
clock, no I/O; the worker (worker.py) reads the sources and ``ChangesFeed.ingest`` stores what comes back.

readings = {
  "indices":   [{"subject", "tier", "bars", "levels"}],           LEVEL_BREAK on the named levels (yesterday's high / low)
  "vix":       {"subject", "bars", "threshold_pct"} | None,       VIX_JUMP when the history gives a threshold
  "positions": [{"subject", "before", "now"}],                    POSITION_STATE, mirrored from the trades service
  "walls":     [{"subject", "tier", "before", "now", "at"}],      OI_WALL_SHIFT on two stored chain reads
  "breadth":   [{"subject", "tier", "shares"}],                   BREADTH_TURN on the index's share above its day average price
}
A reading the pass could not get is left out of ``readings`` (no item, never a guess).
"""
from __future__ import annotations

from ideas.changes import detectors as D


def collect(readings: dict, cfg: dict, now) -> list[dict]:
    out: list[dict] = []
    for row in readings.get("indices") or []:
        out += D.level_break(row["subject"], row.get("tier", "market"), row["bars"], row.get("levels") or {}, cfg)
    vix = readings.get("vix")
    if vix:
        out += D.vix_jump(vix["subject"], vix["bars"], vix.get("threshold_pct"), cfg)
    for row in readings.get("positions") or []:
        out += D.position_state(row["subject"], row.get("before"), row.get("now"), now, cfg)
    for row in readings.get("breadth") or []:
        out += D.breadth_turn(row["subject"], row.get("tier", "market"), row["shares"], cfg)
    for row in readings.get("walls") or []:
        out += D.oi_wall_shift(row["subject"], row.get("tier", "market"), row.get("before"), row.get("now"), row.get("at") or now, cfg)
    return out


def index_levels(backdrop_row: dict | None) -> dict[str, dict]:
    """The named levels of one index from the pre-market plan's backdrop row (``pdh``, ``pdl``: the previous session's
    high and low from the stored closed daily candle). A level the plan does not hold is left out."""
    levels: dict[str, dict] = {}
    for key, word, way in (("pdh", "yesterday's high", "above"), ("pdl", "yesterday's low", "below")):
        value = (backdrop_row or {}).get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
            levels[key] = {"value": float(value), "break": way, "label": word}
    return levels


STATE_WORDS = {"HOLD": "hold", "BOOK": "book part", "EXIT": "exit"}


def position_state_word(action) -> str | None:
    """The trades service's verdict action in plain words; an action this table does not know says nothing."""
    return STATE_WORDS.get(str(action or "").upper())
