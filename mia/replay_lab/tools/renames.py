"""History follows the Kite instrument token across a rename (T-1444).

Kite renames a stock and keeps its instrument_token (ICICIPRULI -> ICICILIFE, 23 Oct 2026). The archive is keyed by
symbol, so the old history stayed in ``ICICIPRULI.json`` while the new name started a one-day file: warm-up and
backtests saw one day. ``fold_renamed_files`` merges every file whose header token now belongs to another symbol into
the current-name file (candles united by timestamp, the current file wins a clash) and deletes the old one.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Optional

_TOKEN = re.compile(rb'"instrument_token"\s*:\s*(\d+)')


def file_token(path: Path) -> Optional[int]:
    """instrument_token from the file header (first bytes, candles not parsed); None when absent."""
    try:
        with open(path, "rb") as fh:
            m = _TOKEN.search(fh.read(600))
    except OSError:
        return None
    return int(m.group(1)) if m else None


def _stem(symbol: str) -> str:
    return symbol.replace(" ", "_")


def fold_renamed_files(directory: Path, current: Dict[int, str]) -> List[str]:
    """Fold files named after an old symbol into the file of the symbol that now owns the token.
    ``current`` is token -> current tradingsymbol from the Kite catalogue. Returns the folded old file stems."""
    directory = Path(directory)
    if not directory.is_dir():
        return []
    by_token: Dict[int, List[Path]] = {}
    for f in directory.glob("*.json"):
        tok = file_token(f)
        if tok in current:
            by_token.setdefault(tok, []).append(f)
    folded: List[str] = []
    for tok, files in by_token.items():
        target = directory / f"{_stem(current[tok])}.json"
        olds = [f for f in files if f != target]
        if not olds:
            continue
        docs = []
        for f in olds:
            try:
                docs.append((f, json.loads(f.read_text(encoding="utf-8"))))
            except (OSError, ValueError):
                continue                      # unreadable: leave it alone, never delete what was not merged
        if not docs:
            continue
        base: dict = {}
        if target.is_file():
            try:
                base = json.loads(target.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
        merged: dict = {}
        for _, d in sorted(docs, key=lambda x: str(x[1].get("to") or "")):
            merged.update({str(c[0]): c for c in d.get("candles") or []})
        merged.update({str(c[0]): c for c in base.get("candles") or []})
        header = dict(base or docs[-1][1])
        header["symbol"] = current[tok]
        header["candles"] = [merged[k] for k in sorted(merged)]
        spans = [d for _, d in docs] + ([base] if base else [])
        froms = [str(d["from"]) for d in spans if d.get("from")]
        tos = [str(d["to"]) for d in spans if d.get("to")]
        if froms:
            header["from"] = min(froms)
        if tos:
            header["to"] = max(tos)
        tmp = target.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(header), encoding="utf-8")
        tmp.replace(target)
        for f, _ in docs:
            f.unlink()
            folded.append(f.stem)
    return folded
