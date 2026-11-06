"""T-591 (user decision 9 Oct 2026): the index underlyings the staged previous-day high / low rule scans.

The list is ``config/ideas.yaml staged.index_targets`` (option roots, e.g. ``[NIFTY, BANKNIFTY]``). The spot name and
Kite instrument token of each index come from its ``config/instruments.yaml`` segment INDEX row (``option_root``,
``zerodha_symbol``, ``zerodha_token``). Lot size, strike grid and expiries are NEVER taken from here: the staged engine
reads them from the Kite NFO instrument list (R-068) through ``IdeasService.catalogue``.

NIFTY keeps its historical names (spot "NIFTY 50", daily bars stored as "NIFTY_50"), so nothing already stored moves.
Any other index uses its option root everywhere (spot symbol, daily-bar key, idea symbol): ``staged.simulate_staged``
then names the idea after the root, ``staged.is_index_symbol`` treats it as an index (no volume, index strike rule,
``index_min_sessions_to_expiry``) and the backtest-gate / card-risk daily lookups find its bars under the idea's symbol.

A configured root without a NSE INDEX row or token is left out (fail closed, logged by the caller); a missing
``index_targets`` key keeps the old behaviour exactly (NIFTY only).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

INSTRUMENTS_PATH = Path(__file__).resolve().parents[2] / "config" / "instruments.yaml"


@dataclass(frozen=True)
class IndexTarget:
    symbol: str      # the staged engine's symbol for the spot (cache key, lane key)
    token: int       # Kite instrument token of the index spot (1-minute and daily bars)
    root: str        # NFO option root: contracts.get(root), idea symbol
    daily_key: str   # IdeaStore daily-bar key
    quote: str       # Kite quote instrument, e.g. "NSE:NIFTY BANK"


NIFTY = IndexTarget("NIFTY 50", 256265, "NIFTY", "NIFTY_50", "NSE:NIFTY 50")
DEFAULT_ROOTS = ("NIFTY",)


_CACHE: dict[tuple[str, float], list[dict]] = {}


def _rows(path: Path | None) -> list[dict]:
    """INDEX rows of instruments.yaml, cached per file modification time (read on every staged pass)."""
    source = Path(path or INSTRUMENTS_PATH)
    try:
        key = (str(source), source.stat().st_mtime)
        if key not in _CACHE:
            raw = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
            rows = raw.get("instruments") if isinstance(raw, dict) else None
            _CACHE.clear()
            _CACHE[key] = [r for r in rows or [] if isinstance(r, dict)
                           and str(r.get("segment") or "").upper() == "INDEX"]
        return _CACHE[key]
    except (OSError, ValueError, yaml.YAMLError):
        return []


def index_tokens(path: Path | None = None) -> frozenset[int]:
    """T-3141: the Kite tokens of every segment INDEX row, enabled or not, and always NIFTY's (an index trades no volume)."""
    out = {NIFTY.token}
    for row in _rows(path):
        try:
            out.add(int(row["zerodha_token"]))
        except (KeyError, TypeError, ValueError):
            continue
    return frozenset(out)


def configured_roots(staged: dict | None) -> tuple[str, ...]:
    """Upper-cased option roots from ``staged.index_targets``; absent or malformed -> NIFTY only (the old behaviour)."""
    listed = (staged or {}).get("index_targets") if isinstance(staged, dict) else None
    if not isinstance(listed, (list, tuple)):
        return DEFAULT_ROOTS
    roots = tuple(dict.fromkeys(str(r).upper().strip() for r in listed if str(r or "").strip()))
    return roots


def index_targets(staged: dict | None, path: Path | None = None) -> tuple[list[IndexTarget], list[str]]:
    """(targets in config order, roots left out with the reason). NIFTY first whenever it is configured."""
    targets: list[IndexTarget] = []
    skipped: list[str] = []
    rows = None
    for root in configured_roots(staged):
        if root == "NIFTY":
            targets.append(NIFTY)
            continue
        rows = _rows(path) if rows is None else rows
        row = next((r for r in rows if str(r.get("segment") or "").upper() == "INDEX"
                    and str(r.get("option_root") or "").upper() == root
                    and str(r.get("exchange") or "").upper() == "NSE"), None)
        try:
            token = int(row["zerodha_token"]) if row else 0
        except (KeyError, TypeError, ValueError):
            token = 0
        quote = str((row or {}).get("zerodha_symbol") or "")
        if token <= 0 or not quote:
            skipped.append(f"{root}: no NSE segment INDEX row with zerodha_token / zerodha_symbol in instruments.yaml")
            continue
        targets.append(IndexTarget(root, token, root, root, quote))
    targets.sort(key=lambda t: t.root != "NIFTY")
    return targets, skipped
