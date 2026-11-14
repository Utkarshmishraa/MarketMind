"""T-3553: multi-leg PACKAGE fills on a recorded day (Test a day). SIMULATED, paper; no Kite, no order.

Packages come from a JSON file given to the report (``--packages-file``): a list of
``{"id", "label"?, "at": ISO time (aware), "units"?: 1, "legs": [{"instrument_id": "NFO:NIFTY26NOV24000CE",
"side": "BUY"|"SELL", "ratio"?: 1, "lot_size", "tick"}]}`` (lot size and tick as in force that day). Each leg's books are
the raw capture day's full-mode packets of that contract (``<data>/market_minds/raw``, read with
backtest.tools.raw_ticks, turned into books by execution.quotes_from_packets) from ``max_skew_ms`` before the decision
time to the window's end; the fill is backtest.research.package_fill.

A leg the capture did not record (``NOT_CAPTURED``: no packet at all) or recorded without depth (``NO_DEPTH``: ltp /
quote mode packets only) makes its package INCOMPLETE_LEG_DATA and is listed under ``data_gaps`` by contract, so the
missing capture is named, never filled from a model.
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from backtest.research import package_fill as pf
from backtest.research.execution import quotes_from_packets

LABEL = ("SIMULATED package fills over the recorded order books (raw capture depth); skew limit, window, limit ticks "
         "and leg order UNCALIBRATED (config/package_fill.yaml); paper, no order")
NOT_CAPTURED, NO_DEPTH = "NOT_CAPTURED", "NO_DEPTH"
RAW_ROOT = "market_minds"   # under the replay data folder: <data>/market_minds/raw/date=<day> (collector.raw_capture)


class PackageError(ValueError):
    """A package of the packages file is malformed."""


def parse(rows: list) -> list[dict]:
    """The packages file's rows, checked: an aware time, 1-4 legs with a side, a whole ratio >= 1, a lot size and a
    tick. PackageError naming the package otherwise (a malformed package is refused, never repaired)."""
    out = []
    for i, row in enumerate(rows if isinstance(rows, list) else []):
        name = str((row or {}).get("id") or f"#{i}")
        try:
            at = datetime.fromisoformat(str(row["at"]))
            if at.tzinfo is None:
                raise ValueError("time without a zone")
            legs = [pf.PackageLeg(str(leg["instrument_id"]), str(leg["side"]), int(leg.get("ratio", 1)),
                                  float(leg["lot_size"]), float(leg["tick"])) for leg in row["legs"]]
            units = int(row.get("units", 1))
        except (KeyError, TypeError, ValueError) as exc:
            raise PackageError(f"package {name}: {type(exc).__name__}: {exc}") from exc
        if not 1 <= len(legs) <= 4 or units < 1 or any(
                leg.side not in pf.SIGN or leg.ratio < 1 or leg.lot_size <= 0 or leg.tick <= 0 for leg in legs):
            raise PackageError(f"package {name}: 1-4 legs, side BUY/SELL, ratio >= 1, lot size and tick > 0, units >= 1")
        out.append({"id": name, "label": str(row.get("label") or name), "at": at, "units": units, "legs": legs})
    return out


def load(path: Path) -> list[dict]:
    return parse(json.loads(Path(path).read_text(encoding="utf-8")))


def _reader():
    from backtest.tools import raw_ticks
    return raw_ticks.read


def block(data_dir: Path | None, packages: list[dict] | None, cfg: dict | None = None, read=None) -> dict:
    """The day's package block (module docstring). ``read(root, instrument, start, end)``: the raw packet query."""
    if packages is None:
        return {"state": "NOT_GIVEN", "reason": "no multi-leg packages were given (--packages-file)", "label": LABEL}
    cfg = cfg or pf.load_config()
    read = read or _reader()
    root = Path(data_dir) / RAW_ROOT if data_dir is not None else None
    skew = timedelta(milliseconds=float(cfg["sync"]["max_skew_ms"]))
    window = timedelta(seconds=float(cfg["sync"]["window_seconds"]))
    rows, gaps = [], {}
    for p in packages:
        books, leg_gaps = {}, []
        for leg in p["legs"]:
            packets = list(read(root, leg.key, p["at"] - skew, p["at"] + window + timedelta(microseconds=1))) if root else []
            books[leg.key] = quotes_from_packets(packets)
            kind = NOT_CAPTURED if not packets else NO_DEPTH if not books[leg.key] else None
            if kind:
                leg_gaps.append({"key": leg.key, "kind": kind})
                gaps.setdefault(leg.key, {"key": leg.key, "kind": kind, "packages": []})["packages"].append(p["id"])
        base = {"id": p["id"], "label": p["label"], "decided_at": p["at"].isoformat(), "units": p["units"]}
        if leg_gaps:
            words = "; ".join(f"{g['key']} {'not captured' if g['kind'] == NOT_CAPTURED else 'captured without depth'}"
                              for g in leg_gaps)
            rows.append({**base, "state": pf.INCOMPLETE, "reason": words, "leg_gaps": leg_gaps})
            continue
        rows.append({**base, **pf.replay(p["legs"], books, p["at"], p["units"], cfg)})
    counts = Counter(r["state"] for r in rows)
    complete = [r for r in rows if r["state"] != pf.INCOMPLETE]
    return {"state": "OK", "label": LABEL,
            "counts": {s: counts.get(s, 0) for s in pf.STATES},
            "fill_rate": None if not complete else round(sum(r["state"] == pf.FILLED for r in complete) / len(complete), 4),
            "fill_rate_basis": f"{len(complete)} packages with a synchronised snapshot; INCOMPLETE_LEG_DATA counted apart",
            "data_gaps": sorted(gaps.values(), key=lambda g: g["key"]), "packages": rows}


def lines(out: dict) -> list[str]:
    """REPORT.md lines of the block."""
    head = ["## Multi-leg package fills (SIMULATED)", ""]
    if out.get("state") != "OK":
        return [*head, f"- {out.get('reason') or out.get('state')}", ""]
    c = out["counts"]
    rows = [*head, f"- {out['label']}",
            f"- filled {c[pf.FILLED]} · partly filled {c[pf.PARTIAL]} · no fill {c[pf.NO_FILL]} · "
            f"incomplete leg data {c[pf.INCOMPLETE]} (counted apart)"]
    for g in out["data_gaps"]:
        rows.append(f"- data gap: {g['key']} {'not captured' if g['kind'] == NOT_CAPTURED else 'captured without depth'}"
                    f" ({len(g['packages'])} packages)")
    for p in out["packages"][:40]:
        if p["state"] == pf.INCOMPLETE:
            rows.append(f"- {p['label']}: INCOMPLETE_LEG_DATA, {p['reason']}")
            continue
        legs = "; ".join(f"{r['side']} {r['key']} {r['filled_lots']}/{r['wanted_lots']} lots"
                         + (f" at {r['avg_price']:g}" if r["avg_price"] is not None else "") for r in p["legs"])
        open_lots = ", ".join(f"{u['side']} {u['key']} {u['lots']} lots" for u in p["unhedged"])
        tail = f", unhedged {open_lots}" if open_lots else ""
        net = "" if p["net_per_unit"] is None else f", net {p['net_per_unit']:+,.2f} Rs a unit"
        rows.append(f"- {p['label']}: {p['state']} {p['units_filled']}/{p['units_wanted']} units at "
                    f"{p['at'][11:19]} (skew {p['skew_ms']:g} ms){net}; {legs}{tail}")
    return [*rows, ""]
