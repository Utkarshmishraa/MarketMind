"""The one minute-history universe: the F&O underlyings of the NFO option catalogue plus the NSE sector indices.

T-2262 (T-1960 follow-up): the jobs' minute_history fetch archives exactly these symbols and decisions' morning
readiness (orchestrator.batch_health) counts exactly these files, so both read this one list; decisions no longer
imports replay_lab for it. The catalogue file is written by the jobs' catalogue step (replay_lab.tools.catalogue).
"""
from __future__ import annotations

import json
from pathlib import Path

from config_cache import memo_by_stat

CATALOGUE_FILE = Path(__file__).resolve().parents[1] / "replay_lab" / "data" / "catalogue" / "nfo_options.json"
SECTOR_INDICES = ("NIFTY 50", "NIFTY BANK", "NIFTY AUTO", "NIFTY FIN SERVICE", "NIFTY FMCG", "NIFTY IT",
                  "NIFTY MEDIA", "NIFTY METAL", "NIFTY PHARMA", "NIFTY PSU BANK", "NIFTY PVT BANK", "NIFTY REALTY",
                  "NIFTY ENERGY", "NIFTY INFRA", "NIFTY COMMODITIES", "NIFTY CONSUMPTION", "NIFTY HEALTHCARE",
                  "NIFTY OIL AND GAS", "NIFTY CONSR DURBL", "NIFTY CHEMICALS", "NIFTY CAPITAL MKT", "NIFTY IND DEFENCE")


def fno_underlyings(catalogue: Path | None = None) -> frozenset[str]:
    """Underlying names of today's NFO option catalogue (re-read when the file changes). Raises OSError / ValueError
    when the catalogue is missing or unreadable; the caller decides the fallback."""
    path = Path(catalogue or CATALOGUE_FILE)
    return memo_by_stat(("fno_underlyings", str(path)), [path], lambda: _read_underlyings(path))


def _read_underlyings(path: Path) -> frozenset[str]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return frozenset(str(row["name"]) for row in payload["rows"] if row.get("name"))


def minute_history_symbols(catalogue: Path | None = None) -> dict[str, str]:
    """File stem -> kind (STOCK for an F&O underlying, INDEX for a sector index) of the minute_history archive."""
    stems = {name.replace(" ", "_"): "STOCK" for name in fno_underlyings(catalogue)}
    stems.update({name.replace(" ", "_"): "INDEX" for name in SECTOR_INDICES})
    return stems
