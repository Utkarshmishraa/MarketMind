"""Recorded LIVE ideas as timelines, and the session-paired bootstrap of a difference in means, for the T-928, T-1460
and T-1461 studies (pre-registrations: docs/designs/T-928-study.md, T-1460-study.md, T-1461-study.md).

Research only: the database is opened read-only (``mode=ro``) and must be a COPY of a backup, never the live file.
The timeline keys are those of ``replay_lab.tools.direction_rules_study`` so its ``arbiter`` (the one implementation
of the T-1353 pairing) runs unchanged on live ideas.
"""
from __future__ import annotations

import json
import random
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Sequence

from orchestrator.ideas.direction_arbiter import direction
from replay_lab.tools.direction_rules_study import END, POST, SINCE


def _at(value) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def timeline(payload: dict, events: list[dict], outcome: dict | None) -> dict:
    """One idea as the study sees it. ``events``: dicts with type / at / detail (parsed). ``outcome``: the
    idea_outcomes row as a dict, or None. ``act`` is the first ACTIVATED event, else the recorded entry bar time."""
    events = sorted(events, key=lambda e: _at(e["at"]))
    first = lambda types: next((_at(e["at"]) for e in events if e["type"] in types), None)  # noqa: E731
    entry_event = next((e for e in events if e["type"] in ("ACTIVATED", "NEW_IDEA")), None)
    evidence = ((entry_event or {}).get("detail") or {}).get("evidence") or {}
    out = outcome or {}
    entry_at = _at(out.get("entry_bar_time"))
    act = first(("ACTIVATED",)) or entry_at
    contract = payload.get("contract") or {}
    return {"id": payload["idea_id"], "session": str(payload.get("opened_session")), "symbol": payload.get("symbol"),
            "family": payload.get("family"), "kind": payload.get("kind"), "side": payload.get("side"),
            "contract": contract, "tradingsymbol": contract.get("tradingsymbol") or out.get("tradingsymbol"),
            "direction": direction(payload.get("kind"), payload.get("side"), contract),
            "since": first(SINCE), "post": first(POST), "act": act, "end": first(END), "entry_at": entry_at,
            "entered": entry_at is not None, "entry_price": out.get("entry_price"), "risk_points": out.get("risk_points"),
            "realised_r": out.get("realised_r"), "first_outcome": out.get("first_outcome"),
            "regime_native": (json.loads(out["regime_json"]) if out.get("regime_json") else {}).get("native"),
            "intraday_evidence": evidence.get("intraday_regime")}


def load(db: str | Path, mode: str = "LIVE") -> list[dict]:
    """Every idea of ``mode`` with a first notice, as :func:`timeline` rows (sorted as direction_rules_study)."""
    con = sqlite3.connect(f"file:{Path(db).as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        payloads = [json.loads(r["payload_json"]) for r in con.execute(
            "SELECT payload_json FROM ideas WHERE mode = ?", (mode,))]
        events: dict[str, list[dict]] = {}
        for r in con.execute("SELECT idea_id, type, at, detail_json FROM idea_events WHERE mode = ? AND void_reason IS NULL",
                             (mode,)):
            events.setdefault(r["idea_id"], []).append(
                {"type": r["type"], "at": r["at"], "detail": json.loads(r["detail_json"] or "{}")})
        outcomes = {r["idea_id"]: dict(r) for r in con.execute("SELECT * FROM idea_outcomes WHERE mode = ?", (mode,))}
    finally:
        con.close()
    rows = [timeline(p, events.get(p["idea_id"], []), outcomes.get(p["idea_id"])) for p in payloads]
    rows = [r for r in rows if r["since"] is not None or r["entered"]]
    rows.sort(key=lambda r: (r["session"], str(r["symbol"]), r["since"] or r["act"], r["id"]))
    return rows


def paired_difference(a: Sequence[tuple[str, float]], b: Sequence[tuple[str, float]], samples: int = 2000,
                      seed: int = 293, ci_level: float = 0.95) -> dict:
    """mean(a) - mean(b) with a bootstrap that draws whole sessions (the same draw for both groups, since trades of
    one day share the market). ``a`` / ``b``: (session, value). Draws where a group is empty are skipped and counted."""
    if not a or not b:
        return {"n_a": len(a), "n_b": len(b), "diff": None, "ci": None}
    mean = lambda xs: sum(xs) / len(xs)  # noqa: E731
    diff = mean([v for _, v in a]) - mean([v for _, v in b])
    sessions = sorted({s for s, _ in a} | {s for s, _ in b})
    if len(sessions) < 2:
        return {"n_a": len(a), "n_b": len(b), "diff": round(diff, 4), "ci": None, "sessions": len(sessions)}
    ga, gb = {}, {}
    for s, v in a:
        ga.setdefault(s, []).append(v)
    for s, v in b:
        gb.setdefault(s, []).append(v)
    rng, diffs, skipped = random.Random(seed), [], 0
    for _ in range(int(samples)):
        pick = [sessions[rng.randrange(len(sessions))] for _ in sessions]
        xa = [v for s in pick for v in ga.get(s, [])]
        xb = [v for s in pick for v in gb.get(s, [])]
        if not xa or not xb:
            skipped += 1
            continue
        diffs.append(mean(xa) - mean(xb))
    diffs.sort()
    alpha = (1.0 - ci_level) / 2.0
    ci = ([round(diffs[int(alpha * len(diffs))], 4), round(diffs[min(len(diffs) - 1, int((1 - alpha) * len(diffs)))], 4)]
          if diffs else None)
    return {"n_a": len(a), "n_b": len(b), "diff": round(diff, 4), "ci": ci, "sessions": len(sessions),
            "skipped_draws": skipped}
