"""Every pullback read, its facts, who answered, and what happened next (table pullback_reads, aiad.sqlite3).

The record is the point: it says whether these reads work. It counts every scored read of a provider, a bad record
shows exactly as a good one, and nothing here filters, hides or rounds it away. Plain base rate: how often the line held
across ALL scored triggers, whatever was read, so "HOLDING 14 of 20" can be set against "the line held 15 of 20 anyway".

Right, on the same-day outcome: HOLDING when the line held through that session, FAILING when it did not. UNCLEAR is
never right or wrong; it is counted apart. The next two sessions are recorded beside it.

T-3623 (owner 15 Nov 2026): each row keeps its own read and outcome, so the record is counted read by read, never from a
tally. The AI's call and the verdict (numeric model or base rate, `pullback_verdict`) are each set against saying "fails"
every time on THE SAME reads: "AI right N of M; saying 'fails' every time: K of M". An answer rejected for a figure or a fact
the evidence does not hold is counted as a hallucination.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any

PENDING = "PENDING"
NO_RECORD = "AI record: no record yet"
NO_VERDICT_RECORD = "Verdict record: no record yet"
# the check_answer / text.validate reasons that mean the model stated a figure or cited a fact it was not given
HALLUCINATION_MARKS = ("states figures its cited facts do not hold", "cites a fact that was not given",
                       "numbers are not in the evidence")
HORIZONS = ("held_day", "held_next", "held_second")
PREMIUM_CLOSES = {"held_day": "price_day_close", "held_next": "price_next_close", "held_second": "price_second_close"}
JSON_COLUMNS = {"facts": "facts_json", "why": "why_json", "add": "add_json", "outcome": "outcome_json"}


def _iso(at: datetime) -> str:
    return at.astimezone(UTC).isoformat()


def create(conn: sqlite3.Connection, read_id: str, row: dict[str, Any], now: datetime) -> bool:
    """One row per read id (position, level, candle): False when it already exists."""
    with conn:
        cursor = conn.execute(
            "INSERT OR IGNORE INTO pullback_reads (read_id, position_id, tradingsymbol, underlying, timeframe, candle_at,"
            " trigger_at, facts_json, state, limit_seconds, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (read_id, row["position_id"], row.get("tradingsymbol"), row.get("underlying"), row["timeframe"],
             row["candle_at"], row["trigger_at"], json.dumps(row["facts"], default=str), PENDING,
             row["limit_seconds"], _iso(now)))
    return cursor.rowcount == 1


def finish(conn: sqlite3.Connection, read_id: str, outcome: dict[str, Any], now: datetime) -> None:
    """Store a finished run. Only a PENDING row changes: an answer later than the stated limit stays not available."""
    with conn:
        conn.execute(
            "UPDATE pullback_reads SET state=?, read=?, confidence=?, why_json=?, add_json=?, provider=?, model=?, "
            "seconds=?, reason=?, answered_at=? WHERE read_id=? AND state=?",
            (outcome["state"], outcome.get("read"), outcome.get("confidence"),
             json.dumps(outcome["why"]) if outcome.get("why") else None,
             json.dumps(outcome["add"]) if outcome.get("add") else None,
             outcome.get("provider"), outcome.get("model"), outcome.get("seconds"), outcome.get("reason"), _iso(now),
             read_id, PENDING))


def _expire(conn: sqlite3.Connection, now: datetime, reason: str) -> None:
    """A read still pending past its stated limit is over: the queue dropped it or the model ran out of time."""
    rows = conn.execute("SELECT read_id, created_at, limit_seconds FROM pullback_reads WHERE state=?", (PENDING,))
    late = [r[0] for r in rows.fetchall()
            if datetime.fromisoformat(r[1]) + timedelta(seconds=float(r[2])) < now]
    for read_id in late:
        finish(conn, read_id, {"state": "NOT_AVAILABLE", "reason": reason}, now)


def _row(row: sqlite3.Row | tuple, names: list[str]) -> dict[str, Any]:
    out = dict(zip(names, row))
    for key, column in JSON_COLUMNS.items():
        raw = out.pop(column, None)
        out[key] = json.loads(raw) if raw else None
    return out


def _select(conn: sqlite3.Connection, where: str, args: tuple) -> list[dict[str, Any]]:
    cursor = conn.execute(f"SELECT * FROM pullback_reads {where}", args)
    names = [d[0] for d in cursor.description]
    return [_row(r, names) for r in cursor.fetchall()]


def reads_for(conn: sqlite3.Connection, position_id: str, now: datetime, reason: str, limit: int = 20) -> list[dict]:
    """A position's reads, newest first."""
    _expire(conn, now, reason)
    return _select(conn, "WHERE position_id=? ORDER BY trigger_at DESC, created_at DESC LIMIT ?", (position_id, limit))


def get(conn: sqlite3.Connection, read_id: str, now: datetime, reason: str) -> dict | None:
    _expire(conn, now, reason)
    found = _select(conn, "WHERE read_id=?", (read_id,))
    return found[0] if found else None


def due(conn: sqlite3.Connection, before: datetime, limit: int = 500) -> list[dict]:
    """Reads triggered before ``before`` whose outcome is not complete: the job fills in what is known each session."""
    rows = _select(conn, "WHERE trigger_at < ? ORDER BY trigger_at LIMIT ?", (_iso(before), limit * 4))
    return [r for r in rows if not (r["outcome"] or {}).get("complete")][:limit]


def set_outcome(conn: sqlite3.Connection, read_id: str, outcome: dict[str, Any], now: datetime) -> bool:
    with conn:
        cursor = conn.execute("UPDATE pullback_reads SET outcome_json=?, scored_at=? WHERE read_id=?",
                              (json.dumps(outcome, default=str), _iso(now), read_id))
    return cursor.rowcount == 1


def _money_if_stayed(row: dict[str, Any], close_key: str) -> float | None:
    """Rupees per lot of staying in from the read until that close (negative: staying cost money)."""
    out = row["outcome"] or {}
    start, end, lot = out.get("price_at_read"), out.get(close_key), out.get("lot_size")
    if start is None or end is None or lot is None:
        return None
    return round((end - start) * (1 if out.get("gains_when_price", "rises") == "rises" else -1) * lot, 2)


def _kind_row(rows: list[dict], kind: str, base_held: float | None, horizon: str) -> dict[str, Any]:
    judged = [r for r in rows if (r["outcome"] or {}).get(horizon) is not None]
    right = sum(1 for r in judged if bool(r["outcome"][horizon]) == (kind == "HOLDING"))
    money = [m for m in (_money_if_stayed(r, PREMIUM_CLOSES[horizon]) for r in judged) if m is not None]
    worse = [m for m in money if m < 0]
    base = None if base_held is None else (base_held if kind == "HOLDING" else round(1 - base_held, 4))
    return {"n": len(judged), "right": right, "hit_rate": round(right / len(judged), 4) if judged else None,
            "base_rate": base, "priced": len(money), "staying_lost": len(worse),
            "rupees_per_lot_lost": round(sum(worse) / len(worse), 2) if worse else None,
            "rupees_per_lot_mean": round(sum(money) / len(money), 2) if money else None}


def record(conn: sqlite3.Connection) -> dict[str, Any]:
    """The whole record: one row per provider and read kind on each horizon. FAILING's ``staying_lost`` is how often the
    read would have saved money; HOLDING's is how often it would have cost money."""
    rows = _select(conn, "WHERE outcome_json IS NOT NULL", ())
    out: dict[str, Any] = {"horizons": {}, "providers": {}}
    base: dict[str, float | None] = {}
    for horizon in HORIZONS:
        known = [bool(r["outcome"][horizon]) for r in rows if (r["outcome"] or {}).get(horizon) is not None]
        base[horizon] = round(sum(known) / len(known), 4) if known else None
        out["horizons"][horizon] = {"triggers": len(known), "line_held": sum(known), "base_rate_held": base[horizon]}
    answered = [r for r in rows if r.get("state") == "READY" and r.get("provider")]
    for provider in sorted({r["provider"] for r in answered}):
        mine = [r for r in answered if r["provider"] == provider]
        kinds = {kind: {h: _kind_row([r for r in mine if r["read"] == kind], kind, base[h], h) for h in HORIZONS}
                 for kind in ("HOLDING", "FAILING")}
        out["providers"][provider] = {
            "model": sorted({r["model"] for r in mine if r.get("model")}), "reads": len(mine), "kinds": kinds,
            "unclear": sum(1 for r in mine if r["read"] == "UNCLEAR"),
            "not_scored_yet": sum(1 for r in mine if (r["outcome"] or {}).get("held_day") is None)}
    out["reads_unanswered"] = sum(1 for r in rows if r.get("state") != "READY")
    out["model"] = model_record(rows)
    out["versus_fails"] = {provider: against_fails([(r["read"], r["outcome"]["held_day"]) for r in answered
                                                    if r["provider"] == provider and (r["outcome"] or {}).get("held_day") is not None])
                           for provider in out["providers"]}
    out["verdict"] = verdict_record(rows)
    out["grounding"] = grounding_record(conn)
    return out


def against_fails(pairs: list[tuple[str | None, bool]]) -> dict[str, int]:
    """(read, held) of scored reads -> how often the read was right and how often "fails" every time was right on the same
    HOLDING / FAILING reads. UNCLEAR is counted apart, never as right or wrong."""
    called = [(read, held) for read, held in pairs if read in ("HOLDING", "FAILING")]
    return {"n": len(called), "right": sum(1 for read, held in called if (read == "HOLDING") == bool(held)),
            "fails_right": sum(1 for _, held in called if not held), "unclear": sum(1 for read, _ in pairs if read == "UNCLEAR")}


def verdict_record(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The verdict's record by its source (numeric model, base rate), read by read on the same-day outcome."""
    out: dict[str, Any] = {}
    for r in rows:
        v = (r.get("facts") or {}).get("verdict") or {}
        held = (r["outcome"] or {}).get("held_day")
        if v.get("read") and held is not None:
            out.setdefault(v.get("source") or "none", []).append((v["read"], held))
    return {source: against_fails(pairs) for source, pairs in out.items()}


def grounding_record(conn: sqlite3.Connection) -> dict[str, Any]:
    """Every answer the model gave (READY or REJECTED, whether scored or not) and how many were rejected for stating a
    figure or citing a fact the evidence does not hold."""
    rows = conn.execute("SELECT state, reason FROM pullback_reads WHERE state IN ('READY','REJECTED')").fetchall()
    bad = sum(1 for state, reason in rows if state == "REJECTED" and any(m in (reason or "") for m in HALLUCINATION_MARKS))
    return {"answers": len(rows), "hallucinations": bad, "rate": round(bad / len(rows), 4) if rows else None}


def fails_words(who: str, row: dict[str, int]) -> str:
    return f"{who} right {row['right']} of {row['n']}; saying 'fails' every time: {row['fails_right']} of {row['n']}"


def model_record(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """T-3207: the numeric model's record, scored on the same outcomes as every read: what it said on average, how often the
    line held, and its Brier score against the base rate it was fitted with (lower is better). Every scored read counts."""
    out: dict[str, Any] = {}
    for horizon in ("held_day", "held_second"):
        pairs = [(float(m[horizon]["probability"]), float(m[horizon]["base_rate"]), bool(r["outcome"][horizon]))
                 for r in rows for m in [((r.get("facts") or {}).get("model_read") or {})]
                 if horizon in m and (r["outcome"] or {}).get(horizon) is not None]
        if not pairs:
            out[horizon] = {"n": 0}
            continue
        n = len(pairs)
        out[horizon] = {"n": n, "said": round(sum(p for p, _, _ in pairs) / n, 4), "held": round(sum(h for _, _, h in pairs) / n, 4),
                        "brier": round(sum((p - h) ** 2 for p, _, h in pairs) / n, 4),
                        "brier_base_rate": round(sum((b - h) ** 2 for _, b, h in pairs) / n, 4)}
    return out


def model_record_line(rec: dict[str, Any]) -> str:
    day = (rec.get("model") or {}).get("held_day") or {}
    if not day.get("n"):
        return "Model record: no record yet"
    return (f"Model record: said {day['said'] * 100:.0f} % on {day['n']} scored, line held {day['held'] * 100:.0f} %; "
            f"Brier {day['brier']:.3f} against {day['brier_base_rate']:.3f} for the base rate (lower is better)")


def record_line(rec: dict[str, Any], provider: str | None = None) -> str:
    """The line on the alert and the read: "AI right N of M; saying 'fails' every time: K of M", same day, on the same
    reads. All answered reads of ``provider``, or of every provider when none is named. Nothing is left out for being bad."""
    names = [provider] if provider else sorted(rec.get("versus_fails") or {})
    rows = [(rec.get("versus_fails") or {}).get(name) or {} for name in names]
    total = {k: sum(int(r.get(k) or 0) for r in rows) for k in ("n", "right", "fails_right", "unclear")}
    if not total["n"]:
        return NO_RECORD
    unclear = f" ({total['unclear']} unclear not counted)" if total["unclear"] else ""
    return f"{fails_words('AI', total)}, same day{unclear}"


def verdict_record_line(rec: dict[str, Any]) -> str:
    """The verdict's record by source: "Numeric model right N of M; saying 'fails' every time: K of M; base rate ..."."""
    parts = [fails_words(source.capitalize(), row) for source, row in sorted((rec.get("verdict") or {}).items()) if row.get("n")]
    return "Verdict record: " + "; ".join(parts) + ", same day" if parts else NO_VERDICT_RECORD


def hallucination_line(rec: dict[str, Any]) -> str:
    g = rec.get("grounding") or {}
    if not g.get("answers"):
        return "Hallucinations: no AI answer yet"
    return f"Hallucinations: {g['hallucinations']} of {g['answers']} AI answers stated a figure or fact not in the evidence"
