"""T-3129 (owner, 6 Nov 2026: "charts on the results that ran so user can verify if that crossover actually happened and how long
before our system detected"): one idea's chart of a Test a setup run. RESEARCH ONLY.

A run (the jobs worker, ``backtest.setup_runs.compute``) saves one small file per idea its page lists, from the same recorded bars
and through the evaluator's own view (``setup_evaluator.chart_lines``): only candles closed by the idea's time, so the chart cannot
show a bar the idea could not know. The read serves that file: no bars, no store and no Kite on a read.

The gap stated is from the crossing candle's close to an idea the system already had. It is not how fast a live version of the
setup would be: nothing here watches for the crossing.
"""
from __future__ import annotations

import gzip
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path

import shared.session
from shared.contracts import setup_evaluator as af
from backtest import setup_view

FOLDER = "charts"
CANDLES_SHOWN = 160        # the usual window, up to the idea's time
CANDLES_MOST = 400         # a window reaching back to an older cross stops here; the words still name that cross
BEFORE_CROSS = 12          # candles kept before the crossing candle, so its lead-in is on the chart
GAP_NOTE = "This is the gap to an idea the system already had, not how fast a live version of this setup would be."
STATE_WORDS = {af.PASS: "Passed", af.FAIL: "Failed", af.NO_DATA: "No data"}
VERDICT_WORDS = {af.QUALIFIES: "Qualified", af.FAILS: "Did not qualify", af.UNKNOWN: "No data to judge"}


def _file(folder: Path, idea_id: str) -> Path:
    return Path(folder) / FOLDER / f"{hashlib.sha256(str(idea_id).encode('utf-8')).hexdigest()[:24]}.json.gz"


def save(folder: Path, idea_id: str, body: dict) -> None:
    path = _file(folder, idea_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(json.dumps(body, separators=(",", ":")).encode("utf-8"), mtime=0))


def load(folder: Path, idea_id: str) -> dict | None:
    """The saved chart, None when this run holds none for that idea. The id is hashed, so it is never a path."""
    path = _file(folder, idea_id)
    return json.loads(gzip.decompress(path.read_bytes())) if path.is_file() else None


def _when(moment: datetime, day) -> str:
    local = moment.astimezone(shared.session.IST)
    return f"{local:%H:%M}" if local.date() == day else f"{local:%H:%M} on {local:%d %b}"


def span_words(gap: timedelta) -> str:
    minutes = round(gap.total_seconds() / 60)
    if minutes < 120:
        return f"{minutes} minute{'' if minutes == 1 else 's'}"
    hours, rest = divmod(minutes, 60)
    if hours < 48:
        return f"{hours} hours {rest} minutes"
    return f"{hours // 24} days {hours % 24} hours"


def _points(times: list[int], values: list, first: int) -> list[dict]:
    return [{"time": t, "value": round(v, 2)} for t, v in zip(times, values[first:]) if v is not None]


def _volume(lines: dict, bar, is_index: bool, config: dict) -> dict:
    """The candle's volume and its usual; an index's is the near-month future's as recorded, and the rule may be off for it."""
    state = lines["volume"] or {}
    value = state.get("value") or {}
    rule = "on" if lines["volume_rule_applies"] else "off"
    note = ("An index has no traded volume: the bars carry the near-month future's as recorded." if is_index else "")
    if rule == "off":
        note = " ".join(w for w in ("The volume rule is off for this setup or idea.", note) if w)
    return {"rule": rule, "note": note, "volume": value.get("volume", bar.volume if bar else None), "usual": value.get("usual"),
            "ratio": value.get("ratio"), "min_ratio": config["volume"]["min_ratio"], "unknown": state.get("why") if not value else ""}


def payload(line: dict, row: dict, facts: af.IdeaFacts, bars, config: dict, memo: dict | None = None) -> dict:
    """The chart of one idea. ``line``: its saved line (``idea_line``); ``row``: its evaluated row (conditions, levels)."""
    lines = af.chart_lines(facts, bars, config, memo)
    rows, cross_at = lines["candles"], lines["cross_index"]
    tf, last = config["timeframe_minutes"], len(rows) - 1
    first = max(0, last - CANDLES_SHOWN + 1)
    if cross_at is not None:
        first = max(min(first, cross_at - BEFORE_CROSS), last - CANDLES_MOST + 1, 0)
    times = [int(b.ts.timestamp()) for b in rows[first:]]
    day = facts.at.astimezone(shared.session.IST).date()
    side = "above" if facts.direction > 0 else "below"
    ema = config["ema"]
    cross = {"found": False, "words": f"The fast line did not cross {side} the slow line in the {len(rows)} candles held up to this idea."}
    gap = {"found": False, "words": "No crossing candle to measure from."}
    if cross_at is not None:
        bar = rows[cross_at]
        closed = bar.ts + timedelta(minutes=tf)
        cross = {"found": True, "time": int(bar.ts.timestamp()), "on_chart": cross_at >= first, "candles_before_idea": last - cross_at,
                 "words": f"The fast line crossed {side} the slow line on the candle that closed at {_when(closed, day)}, {last - cross_at} candle{'' if last == cross_at + 1 else 's'} before the last closed one."}
        between = facts.at - closed
        gap = {"found": True, "minutes": round(between.total_seconds() / 60),
               "words": f"The crossing candle closed at {_when(closed, day)}; the recorded idea is at {_when(facts.at, day)}: {span_words(between)} later. {GAP_NOTE}"}
    rules = [{"label": setup_view.condition_label(c["key"]), "state": STATE_WORDS.get(c["state"], c["state"]), "why": c["why"]} for c in row.get("conditions") or []]
    outcome = setup_view.idea_row(line)
    is_option = row["kind"] == "OPTION"
    return {
        "id": row["id"], "idea": row["label"], "session": row["session"], "at": facts.at.isoformat(), "time": _when(facts.at, day), "minutes": tf,
        "average": f"{ema['average']} {ema['fast']}/{ema['slow']}", "verdict": VERDICT_WORDS.get(row["verdict"], row["verdict"]),
        "candles": [{"time": t, "open": round(b.open, 2), "high": round(b.high, 2), "low": round(b.low, 2), "close": round(b.close, 2), "volume": b.volume}
                    for t, b in zip(times, rows[first:])],
        "fast": {"label": f"{ema['average']} {ema['fast']}", "points": _points(times, lines["fast"], first)},
        "slow": {"label": f"{ema['average']} {ema['slow']}", "points": _points(times, lines["slow"], first)},
        "direction": facts.direction, "cross": cross, "gap": gap, "rules": rules,
        "supertrend_minutes": lines["supertrend_minutes"],
        "supertrends": [{"id": f"st-{s['period']}-{s['multiplier']:g}", "label": f"Supertrend {s['period']},{s['multiplier']:g}", "points": _points(times, s["values"], first)}
                        for s in lines["supertrends"]],
        "volume": _volume(lines, rows[cross_at if cross_at is not None else -1] if rows else None, facts.is_index, config),
        "usual": _points(times, lines["usual"], first),
        # an option's levels are premiums and its candles the underlying's, so they are stated, never drawn on the price
        "levels": {"basis": "option premium" if is_option else "stock price", "draw": not is_option, "entry": row.get("card"), "stop": row.get("stop"),
                   "targets": row.get("targets") or []},
        "outcome": {k: outcome[k] for k in ("outcome", "has_result", "net_r", "net_rs", "targets", "note")},
        "note": f"Recorded candles only, up to the idea's time. Nothing after it is on this chart. Supertrend is read on {lines['supertrend_minutes']}-minute candles.",
    }
