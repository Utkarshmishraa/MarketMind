"""The other stored results the option buying study mines besides ``trades.jsonl``. RESEARCH ONLY, read only.

* ``paper_rows``: the PAPER ledger (``orchestrator-paper-ledger.sqlite3``, table ``paper_ledger``): live alerts followed on the real tape with
  the measured friction table, closed rows with a net R after costs. Only OPTION BUY rows, one R per row. Fills are quote-tape or candle fills
  of live paper alerts, so this is the closest stored evidence to a real fill, and the shortest (a few weeks of one rising market).
* ``library_rows``: the nightly research rule library (``research_rules/dev/*.json``): per rule line and reading the development-window
  summary (n, mean net % of the underlying or futures move, win %, t, session-clustered t, both halves) with the whole-search correction's t
  and ``beats_search`` from ``search_correction.json``. Those are RULES ON THE UNDERLYING (net %, not R): a different unit from the option
  trades, never mixed with them.
* ``forward_trials``: the forward paper trial ledger (``forward_trials/ledger.jsonl``): per session and variant the nets of the day's trades.
"""
from __future__ import annotations

import json
import math
import sqlite3
from pathlib import Path
from typing import Iterable

from jobs.store_move import _read_only   # the one read-only open of a store (never creates, never checkpoints the WAL into it)


def paper_rows(path: str | Path) -> list[dict]:
    """Closed OPTION BUY paper rows as study rows (``layer`` PAPER_LIVE; ``net_r`` and ``gross_r`` as stored; ``cost_r`` = gross - net)."""
    db = _read_only(Path(path).resolve())
    db.row_factory = sqlite3.Row
    try:
        out = []
        for r in db.execute("SELECT * FROM paper_ledger WHERE kind = 'OPTION' AND side = 'BUY' AND status = 'CLOSED' AND net_r IS NOT NULL"):
            net, gross = float(r["net_r"]), (float(r["gross_r"]) if r["gross_r"] is not None else None)
            out.append({"family": r["family"], "layer": "PAPER_LIVE", "side": "BUY", "symbol": r["symbol"], "session": r["session"],
                        "entry_at": r["entry_at"], "net_r": net, "gross_r": gross, "cost_r": (gross - net if gross is not None else None),
                        "slip_r": None, "risk_frac": _risk_frac(r), "exit_type": r["exit_type"], "outcome": r["outcome"], "regime": r["regime_label"],
                        "entry": _num(r["entry_fill"]) or _num(r["card_entry"]), "entry_fill_basis": r["entry_fill_basis"],
                        "exit_fill_basis": r["exit_fill_basis"], "gate_verdict": r["gate_verdict"], "tradingsymbol": r["tradingsymbol"]})
        return out
    finally:
        db.close()


def idea_outcomes(path: str | Path) -> dict:
    """Where OPTION ideas of the idea-outcome record end: counts by outcome, and for the ideas that were never entered the reason (the record's
    ``state``: invalidated before entry, filtered out, never triggered, missed late, unscorable data). The share that never got a chance."""
    db = _read_only(Path(path).resolve())
    try:
        outcome = dict(db.execute("SELECT outcome, COUNT(*) FROM idea_outcome_records WHERE kind = 'OPTION' GROUP BY outcome").fetchall())
        reasons = dict(db.execute("SELECT state, COUNT(*) FROM idea_outcome_records WHERE kind = 'OPTION' AND outcome = 'NOT_ENTERED' "
                                  "GROUP BY state ORDER BY 2 DESC").fetchall())
        total = sum(outcome.values())
        never = outcome.get("NOT_ENTERED", 0)
        return {"ideas": total, "by_outcome": outcome, "never_entered": never, "never_entered_share": round(never / total, 4) if total else None,
                "never_entered_by_state": reasons,
                "label": "paper idea-outcome records of OPTION ideas (all provenances); an idea that never entered is not a loss, it is a trade the data or the rules never allowed"}
    finally:
        db.close()


def _risk_frac(r) -> float | None:
    entry, risk = _num(r["entry_fill"]) or _num(r["card_entry"]), _num(r["risk_points"])
    return risk / entry if entry and risk and entry > 0 and risk > 0 else None


def _num(value) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def library_rows(payloads: dict[str, dict], per_try: dict[str, dict] | None = None) -> list[dict]:
    """One row per rule x line x reading. ``payloads``: {rule name: the parsed ``dev/<rule>.json``}; ``per_try``: ``search_correction``'s
    ``per_try`` ({"rule\\tline\\treading": {"t", "beats_search"}})."""
    out = []
    for rule, payload in sorted(payloads.items()):
        development = (payload or {}).get("development") or {}
        for line, readings in sorted((development.get("lines") or {}).items()):
            for reading, block in sorted((readings or {}).items()):
                got = (block or {}).get("all") or {}
                if not got.get("n"):
                    continue
                halves = (block.get("halves") or {})
                first, second = (halves.get("first") or {}).get("mean"), (halves.get("second") or {}).get("mean")
                corrected = (per_try or {}).get(f"{rule}\t{line}\t{reading}") or {}
                out.append({"rule": rule, "line": line, "reading": reading, "n": got.get("n"), "days": got.get("days"),
                            "mean_net_pct": got.get("mean"), "gross_mean_pct": got.get("gross_mean"), "cost_mean_pct": got.get("cost_mean"),
                            "win_pct": got.get("win_pct"), "t_trade": got.get("t_trade"), "t_cluster": got.get("t_cluster"),
                            "sharpe_per_day": got.get("sr"), "both_halves_positive": bool(first is not None and second is not None and first > 0 and second > 0),
                            "search_t": corrected.get("t"), "beats_search": corrected.get("beats_search"),
                            "unit": "net % of the underlying (or futures) move per trade, not R"})
    return out


def library_summary(rows: list[dict]) -> dict:
    """How the library's lines look as a WHOLE against what chance alone would give: the share of lines with a positive mean, and the number with a
    session-clustered |t| of at least 2 and 3 against the number expected if every line were pure noise (two-sided normal tails). A library whose lines
    centre on zero and clear |t| >= 2 about as often as chance did is a library with no edge in it; the lines that clear the whole-search correction
    (``beats_search``) are the only ones that count as more than a lucky draw."""
    t = [r["t_cluster"] for r in rows if r.get("t_cluster") is not None]
    n = len(t)

    def tail(z: float) -> float:
        return math.erfc(z / math.sqrt(2.0))   # P(|N(0,1)| >= z)
    return {"lines": len(rows), "lines_with_t": n,
            "positive_mean_share": round(sum(1 for r in rows if (r.get("mean_net_pct") or 0) > 0) / len(rows), 4) if rows else None,
            "abs_t_ge_2": sum(1 for v in t if abs(v) >= 2), "abs_t_ge_2_expected_if_noise": round(n * tail(2.0), 1),
            "abs_t_ge_3": sum(1 for v in t if abs(v) >= 3), "abs_t_ge_3_expected_if_noise": round(n * tail(3.0), 1),
            "positive_t_ge_3": sum(1 for v in t if v >= 3),
            "beats_whole_search": [f"{r['rule']} | {r['line']} | {r['reading']}" for r in rows if r.get("beats_search")]}


def forward_trials(lines: Iterable[str]) -> list[dict]:
    """Per variant, summed over sessions: sessions, trades and the nets (rupees) of the forward paper trials, labelled PAPER TRIAL / SIMULATED."""
    by: dict[tuple, dict] = {}
    for line in lines:
        if not line.strip():
            continue
        r = json.loads(line)
        key = (r.get("trial"), r.get("variant"), r.get("layer"))
        got = by.setdefault(key, {"trial": key[0], "variant": key[1], "layer": key[2], "sessions": 0, "n": 0, "nets": [], "net_total": 0.0})
        got["sessions"] += 1
        got["n"] += int(r.get("n") or 0)
        got["nets"].extend(float(x) for x in (r.get("nets") or []))
        got["net_total"] += float(r.get("net_total") or 0.0)
    for got in by.values():
        nets = got.pop("nets")
        got["trades_with_nets"] = len(nets)
        got["win_pct"] = round(100.0 * sum(1 for x in nets if x > 0) / len(nets), 2) if nets else None
        got["net_total"] = round(got["net_total"], 2)
        got["label"] = "PAPER TRIAL / SIMULATED: forward sessions only; rupees on one lot, not R"
    return sorted(by.values(), key=lambda g: (str(g["trial"]), str(g["variant"]), str(g["layer"])))
