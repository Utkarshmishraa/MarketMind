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
import sqlite3
from pathlib import Path
from typing import Iterable


def paper_rows(path: str | Path) -> list[dict]:
    """Closed OPTION BUY paper rows as study rows (``layer`` PAPER_LIVE; ``net_r`` and ``gross_r`` as stored; ``cost_r`` = gross - net)."""
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        out = []
        for r in db.execute("SELECT * FROM paper_ledger WHERE kind = 'OPTION' AND side = 'BUY' AND status = 'CLOSED' AND net_r IS NOT NULL"):
            net, gross = float(r["net_r"]), (float(r["gross_r"]) if r["gross_r"] is not None else None)
            out.append({"family": r["family"], "layer": "PAPER_LIVE", "side": "BUY", "symbol": r["symbol"], "session": r["session"],
                        "entry_at": r["entry_at"], "net_r": net, "gross_r": gross, "cost_r": (gross - net if gross is not None else None),
                        "slip_r": None, "exit_type": r["exit_type"], "outcome": r["outcome"], "regime": r["regime_label"],
                        "entry": _num(r["entry_fill"]) or _num(r["card_entry"]), "entry_fill_basis": r["entry_fill_basis"],
                        "exit_fill_basis": r["exit_fill_basis"], "gate_verdict": r["gate_verdict"], "tradingsymbol": r["tradingsymbol"]})
        return out
    finally:
        db.close()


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
