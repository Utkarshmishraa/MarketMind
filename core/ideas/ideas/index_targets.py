"""The index underlyings the ideas service follows (paper trials, daily bars, card context) and which names are indices.

The list is ``config/ideas.yaml option_levels.index_targets`` (option roots, e.g. ``[NIFTY, BANKNIFTY]``). The spot name
and Kite instrument token of each index come from its ``config/instruments.yaml`` segment INDEX row (``option_root``,
``zerodha_symbol``, ``zerodha_token``). Lot size, strike grid and expiries are NEVER taken from here: they come from the
Kite NFO instrument list (R-068) through ``IdeasService.catalogue``.

NIFTY keeps its historical names (spot "NIFTY 50", daily bars stored as "NIFTY_50"), so nothing already stored moves.
Any other index uses its option root everywhere (spot symbol, daily-bar key, idea symbol); ``is_index_symbol`` treats it
as an index (no volume) and the backtest-gate / card-risk daily lookups find its bars under the idea's symbol.

A configured root without an INDEX row or token is left out (fail closed, logged by the caller); a missing
``index_targets`` key keeps the old behaviour exactly (NIFTY only). Owner 13 Nov 2026 ("include sensex, finnifty and
others"): a row names its F&O root by ``option_root`` (the NSE rows the contract-facts refresh and option chain read) or
by ``kite_option_name`` (SENSEX / BANKEX, whose options are on BFO, and NIFTYNXT50: rows that must stay out of that
refresh); the spot may be NSE or BSE. Contracts still come only from the Kite catalogue (NFO and BFO lists).
"""
from __future__ import annotations

import functools
import logging
from dataclasses import dataclass
from pathlib import Path

import yaml

from shared.contracts.kite_names import CHAIN_ROOT_KEYS, INDEX_ROOT_ALIASES

_log = logging.getLogger(__name__)

INSTRUMENTS_PATH = Path(__file__).resolve().parents[2] / "config" / "instruments.yaml"
# T-905 / SSOT-02: the fixed NSE fallback roots (BSE indices come from instruments.yaml) in every alias form from the one
# index-name home (shared.contracts.kite_names), e.g. "NIFTY FIN SERVICE"
FALLBACK_INDEX_ROOTS = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")
INDEX_ROOTS = frozenset(a for a, r in INDEX_ROOT_ALIASES.items() if r in FALLBACK_INDEX_ROOTS)


@dataclass(frozen=True)
class IndexTarget:
    symbol: str      # the spot's symbol (bar cache key)
    token: int       # Kite instrument token of the index spot (1-minute and daily bars)
    root: str        # NFO option root: contracts.get(root), idea symbol
    daily_key: str   # IdeaStore daily-bar key
    quote: str       # Kite quote instrument, e.g. "NSE:NIFTY BANK"


NIFTY = IndexTarget("NIFTY 50", 256265, "NIFTY", "NIFTY_50", "NSE:NIFTY 50")
ROOT_KEYS = CHAIN_ROOT_KEYS   # how an INDEX row names its F&O root (module docstring; the one rule in kite_names)
SPOT_EXCHANGES = frozenset({"NSE", "BSE"})       # the spot's exchange: NSE indices and BSE's SENSEX / BANKEX
DEFAULT_ROOTS = ("NIFTY",)


_CACHE: dict[tuple[str, float], list[dict]] = {}


def _rows(path: Path | None) -> list[dict]:
    """INDEX rows of instruments.yaml, cached per file modification time (read on every pass)."""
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


def index_token_names(path: Path | None = None) -> dict[int, str]:
    """{Kite token: spot name} of every segment INDEX row, enabled or not, and always NIFTY's. T-4065: a log line names
    an index by this (the catalogue's stock names do not hold the index spots)."""
    out = {NIFTY.token: NIFTY.symbol}
    for row in _rows(path):
        try:
            token = int(row["zerodha_token"])
        except (KeyError, TypeError, ValueError):
            continue
        out.setdefault(token, str(row.get("zerodha_symbol") or row.get("underlying") or token))
    return out


def index_tokens(path: Path | None = None) -> frozenset[int]:
    """T-3141: the Kite tokens of every segment INDEX row, enabled or not, and always NIFTY's (an index trades no volume)."""
    return frozenset(index_token_names(path))


@functools.lru_cache(maxsize=8)
def configured_index_roots(path: str | None = None) -> frozenset[str]:
    """Names of config/instruments.yaml rows with segment INDEX (underlying, option_root, instrument_id, upper-cased;
    enabled or not). Cached. Missing or unreadable file: empty set (callers fall back to INDEX_ROOTS), never raises."""
    try:
        raw = yaml.safe_load(Path(path or INSTRUMENTS_PATH).read_text(encoding="utf-8")) or {}
        names: set[str] = set()
        for row in (raw.get("instruments") or []) if isinstance(raw, dict) else []:
            if isinstance(row, dict) and str(row.get("segment") or "").upper() == "INDEX":
                names |= {str(row[k]).upper() for k in ("underlying", "option_root", "instrument_id") if row.get(k)}
        return frozenset(names)
    except (OSError, ValueError, TypeError, AttributeError, yaml.YAMLError):
        return frozenset()


def is_index_symbol(symbol: str, path: str | None = None) -> bool:
    """NIFTY / BANKNIFTY / FINNIFTY / MIDCPNIFTY (and the 'NIFTY 50' spot name) plus every segment INDEX row of
    config/instruments.yaml (e.g. SENSEX): index instruments have no traded volume (Kite index candles and ticks carry
    none), so no volume-based quantity is ever computed for them (D-002)."""
    return (str(symbol).strip().upper() in INDEX_ROOTS or symbol.startswith("NIFTY")
            or str(symbol).upper() in configured_index_roots(None if path is None else str(path)))


def configured_roots(levels: dict | None) -> tuple[str, ...]:
    """Upper-cased option roots from ``option_levels.index_targets``; absent or malformed -> NIFTY only."""
    listed = (levels or {}).get("index_targets") if isinstance(levels, dict) else None
    if not isinstance(listed, (list, tuple)):
        return DEFAULT_ROOTS
    roots = tuple(dict.fromkeys(str(r).upper().strip() for r in listed if str(r or "").strip()))
    return roots


def index_targets(levels: dict | None, path: Path | None = None) -> tuple[list[IndexTarget], list[str]]:
    """(targets in config order, roots left out with the reason). NIFTY first whenever it is configured."""
    targets: list[IndexTarget] = []
    skipped: list[str] = []
    rows = None
    for root in configured_roots(levels):
        if root == "NIFTY":
            targets.append(NIFTY)
            continue
        rows = _rows(path) if rows is None else rows
        row = next((r for r in rows if str(r.get("segment") or "").upper() == "INDEX"
                    and root in {str(r.get(k) or "").upper() for k in ROOT_KEYS}
                    and str(r.get("exchange") or "").upper() in SPOT_EXCHANGES), None)
        try:
            token = int(row["zerodha_token"]) if row else 0
        except (KeyError, TypeError, ValueError):
            token = 0
        quote = str((row or {}).get("zerodha_symbol") or "")
        if token <= 0 or not quote:
            skipped.append(f"{root}: no NSE / BSE segment INDEX row with zerodha_token / zerodha_symbol in instruments.yaml")
            continue
        targets.append(IndexTarget(root, token, root, root, quote))
    targets.sort(key=lambda t: t.root != "NIFTY")
    return targets, skipped


def index_spots(params: dict) -> dict[str, IndexTarget]:
    """Root name -> index target. An index card is named by its F&O root ("NIFTY"); its bars live under the target's spot
    name and token ("NIFTY 50"), which the instrument catalogue does not hold (T-3148, T-3160)."""
    spots = {NIFTY.root: NIFTY}
    try:
        spots.update({t.root: t for t in index_targets(params.get("option_levels"))[0]})
    except Exception:  # noqa: BLE001 - instruments.yaml unreadable: NIFTY 50 only
        _log.warning("index_targets_unreadable", exc_info=True)
    return spots
