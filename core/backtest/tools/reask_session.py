"""T-3434: ask Kite again for one session that the backtest's own 1-minute store recorded as asked but holds short.

The 13 Nov audit found the stock and index 1-minute bars of Wed 21 Oct 2026 (a regular session: not Muhurat, which was
Sun 8 Nov 2026, and not a holiday, config/session_schedule.yaml) holding only 16 bars, from 15:14. The night fetch never
asks a session again once it is in ``meta.json`` "asked" (T-2797, ``data.own_coverage``), so a short answer stays short.
This tool lists every store under ``<data root>/backtest/minute/`` whose asked session holds fewer than the session's
minutes (shared.session, CM_NONCAS window) and, with ``--apply``, takes that session out of "asked" (nothing else is
touched; candles are never deleted). The next fetch then asks it, and only it, again and merges the answer:

    python -m backtest.tools.reask_session --session 2026-10-21                  (dry run: the short stores)
    python -m backtest.tools.reask_session --session 2026-10-21 --apply
    python -m backtest.core.cli fetch --only minute --from 2026-10-21            (off-market, Kite login; resumable)

Reads only the session's year partition of each store. No Kite call, no network.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

from backtest.core import data_root, load_config
from backtest.core.data import _partition_rows, _write
from backtest.tools.fetch_minute_history import NON_FNO, expected_minutes   # NON_FNO: the CM_NONCAS session (stocks, indices)


def unask(ranges: list[list[str]], session: date) -> list[list[str]]:
    """``ranges`` ([first, last] ISO days) without ``session``. Pure."""
    s, out = session.isoformat(), []
    for a, b in ranges:
        if not a <= s <= b:
            out.append([a, b])
            continue
        before, after = (session - timedelta(days=1)).isoformat(), (session + timedelta(days=1)).isoformat()
        out += ([[a, before]] if a <= before else []) + ([[after, b]] if after <= b else [])
    return out


def short_stores(minute_dir: Path, session: date, expected: int) -> list[dict]:
    """Stores whose "asked" holds ``session`` but whose bars that day are fewer than ``expected``."""
    s, out = session.isoformat(), []
    for meta_path in sorted(minute_dir.glob("*/meta.json")):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if not any(a <= s <= b for a, b in meta.get("asked") or []):
            continue
        held = sum(1 for r in _partition_rows(meta_path.parent, {str(session.year)}) if str(r[0])[:10] == s)
        if held < expected:
            out.append({"store": meta_path.parent.name, "held": held, "expected": expected, "meta": meta_path})
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--session", required=True, help="the session to ask again (YYYY-MM-DD)")
    p.add_argument("--apply", action="store_true", help="take it out of each short store's asked ranges")
    p.add_argument("--data", help="data root (default: the backtest's)")
    a = p.parse_args(argv)
    session = date.fromisoformat(a.session)
    config = load_config()
    root = Path(a.data) if a.data else data_root(config)
    if root is None or not root.is_dir():
        print("no backtest data root", file=sys.stderr)
        return 2
    expected = expected_minutes(session.isoformat(), NON_FNO)
    if not expected:
        print(f"{session}: the session schedule has no trading window; nothing asked again", file=sys.stderr)
        return 2
    minute_dir = root / ((config.get("data") or {}).get("cache_dir") or "backtest") / "minute"
    short = short_stores(minute_dir, session, expected)
    for row in short:
        print(f"{row['store']}: {row['held']} of {row['expected']} minutes")
        if a.apply:
            meta = json.loads(row["meta"].read_text(encoding="utf-8"))
            _write(row["meta"], {**meta, "asked": unask(meta.get("asked") or [], session)})
    print(f"{len(short)} stores short on {session}" + ("; taken out of asked, run the fetch" if a.apply and short else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
