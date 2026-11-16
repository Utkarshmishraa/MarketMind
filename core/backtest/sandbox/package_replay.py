"""T-3553: multi-leg PACKAGE fills on a recorded day (Test a day). SIMULATED, paper; no Kite, no order.

By default the packages are the day's own (backtest.sandbox.package_sources: the Desk's Strategy ideas and the owner's
held strategies of that session, each leg checked point in time against that day's option master and dated lots),
entered with backtest.research.package_fill and exited at their own rule with backtest.research.package_exit over the
recorded books of every later close the record holds (the expiry settled at the dated rule's value). A packages file
(``--packages-file``) replaces them for a hand-made test: a list of
``{"id", "label"?, "at": ISO time (aware), "units"?: 1, "legs": [{"instrument_id": "NFO:NIFTY26NOV24000CE",
"side": "BUY"|"SELL", "ratio"?: 1, "lot_size", "tick"}]}`` (lot size and tick as in force that day); such a package
states no contract details, so it is filled only (exit NOT_PRICED). Each leg's books are the raw capture day's
full-mode packets of that contract (``<data>/market_minds/raw``, read with backtest.tools.raw_ticks, turned into books
by execution.quotes_from_packets) from ``max_skew_ms`` before the decision time to the window's end.

A leg the capture did not record (``NOT_CAPTURED``: no packet at all), recorded without depth (``NO_DEPTH``: ltp /
quote mode packets only) or that fails the point-in-time check (NOT_LISTED_AT_SESSION, NO_POINT_IN_TIME_MASTER) makes
its package INCOMPLETE_LEG_DATA and is listed under ``data_gaps`` by contract, so the missing record is named, never
filled from a model.
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from backtest.research import package_fill as pf
from backtest.research.execution import quotes_from_packets

LABEL = ("SIMULATED package fills over the recorded order books (raw capture depth); skew limit, window, limit ticks "
         "and leg order UNCALIBRATED (config/package_fill.yaml); paper, no order")
NOT_CAPTURED, NO_DEPTH = "NOT_CAPTURED", "NO_DEPTH"
RAW_ROOT = "market_minds"   # under the replay data folder: <data>/market_minds/raw/date=<day> (collector.raw_capture)
EXIT_NOT_PRICED = {"outcome": "NOT_PRICED", "reason": "the package states no contract details (a packages file): fill only"}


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
        out.append({"id": name, "label": str(row.get("label") or name), "at": at, "units": units, "legs": legs,
                    "source": "FILE"})
    return out


def load(path: Path) -> list[dict]:
    return parse(json.loads(Path(path).read_text(encoding="utf-8")))


def _reader():
    from backtest.tools import raw_ticks
    return raw_ticks.read


def block(data_dir: Path | None, packages: list[dict] | None, cfg: dict | None = None, read=None,
          exit_reads: dict | None = None) -> dict:
    """The day's package block (module docstring). ``read(root, instrument, start, end)``: the raw packet query;
    ``exit_reads``: {"books_at", "settle", "closes", "costs"} replacing the exit's own reads (tests)."""
    if packages is None:
        return {"state": "NOT_GIVEN", "reason": "no multi-leg packages were read for the day", "label": LABEL}
    cfg = cfg or pf.load_config()
    read = read or _reader()
    root = Path(data_dir) / RAW_ROOT if data_dir is not None else None
    skew = timedelta(milliseconds=float(cfg["sync"]["max_skew_ms"]))
    window = timedelta(seconds=float(cfg["sync"]["window_seconds"]))
    reads = {**_exit_reads(root, read, Path(data_dir) if data_dir is not None else None), **(exit_reads or {})}
    rows, gaps = [], {}
    for p in packages:
        base = {"id": p["id"], "label": p["label"], "source": p.get("source", "FILE"),
                "decided_at": p["at"].isoformat(), "units": p["units"]}
        leg_gaps = list(p.get("leg_gaps") or [])
        books = {}
        if not leg_gaps:
            for leg in p["legs"]:
                packets = (list(read(root, leg.key, p["at"] - skew, p["at"] + window + timedelta(microseconds=1)))
                           if root else [])
                books[leg.key] = quotes_from_packets(packets)
                kind = NOT_CAPTURED if not packets else NO_DEPTH if not books[leg.key] else None
                if kind:
                    gap = {"key": leg.key, "kind": kind}
                    # 16 Nov 2026 (P3): a day past the raw keep window says where its ticks went, not "not captured"
                    note = _raw_day_note(root, p["at"]) if kind == NOT_CAPTURED and root else None
                    if note:
                        gap["why"] = note
                    leg_gaps.append(gap)
        if leg_gaps:
            for g in leg_gaps:
                gaps.setdefault(g["key"], {"key": g["key"], "kind": g["kind"], "packages": []})["packages"].append(p["id"])
            rows.append({**base, "state": pf.INCOMPLETE, "reason": "; ".join(_gap_words(g) for g in leg_gaps),
                         "leg_gaps": leg_gaps})
            continue
        row = {**base, **pf.replay(p["legs"], books, p["at"], p["units"], cfg), "leg_info": p.get("leg_info") or []}
        if row["state"] in (pf.FILLED, pf.PARTIAL) and row.get("units_filled"):
            row["exit"] = _exit(p, row, cfg, reads) if p.get("leg_info") else EXIT_NOT_PRICED
        rows.append(row)
    counts = Counter(r["state"] for r in rows)
    complete = [r for r in rows if r["state"] != pf.INCOMPLETE]
    nets = [r["exit"]["net"] for r in rows if isinstance((r.get("exit") or {}).get("net"), (int, float))]
    return {"state": "OK", "label": LABEL,
            "counts": {s: counts.get(s, 0) for s in pf.STATES},
            "fill_rate": None if not complete else round(sum(r["state"] == pf.FILLED for r in complete) / len(complete), 4),
            "fill_rate_basis": f"{len(complete)} packages with a synchronised snapshot; INCOMPLETE_LEG_DATA counted apart",
            "exits": dict(Counter(r["exit"]["outcome"] for r in rows if r.get("exit"))),
            "net_after_costs": round(sum(nets), 2) if nets else None,
            "net_basis": f"{len(nets)} packages exited with every charge priced (SIMULATED, paper)",
            "data_gaps": sorted(gaps.values(), key=lambda g: g["key"]), "packages": rows}


def _raw_day_note(root: Path, at: datetime) -> str | None:
    from backtest.tools.raw_ticks import day_note
    from collector.bars import IST
    return day_note(root, at.astimezone(IST).date())


def _gap_words(g: dict) -> str:
    if g["kind"] == NOT_CAPTURED and g.get("why"):
        return f"{g['key']}: {g['why']}"
    if g["kind"] == NOT_CAPTURED:
        return f"{g['key']} not captured"
    if g["kind"] == NO_DEPTH:
        return f"{g['key']} captured without depth"
    return f"{g['key']} {g.get('why') or g['kind'].replace('_', ' ').lower()}"


def closes_to_expiry(entry_day: date, expiry: date, index: bool, schedule=None) -> list[tuple[date, datetime]]:
    """(session, the contract's close instant) from the entry day to the expiry (shared.session, the one owner)."""
    import shared.session
    sched = schedule or shared.session.load()
    out, day = [], entry_day
    while day <= expiry:
        t = sched.contract_close_time(day, expiry, index=index) if sched.may_be_session(day) else None
        if t is not None:
            out.append((day, sched.at(day, t)))
        day = shared.session.next_session(day, schedule=sched)
    return out


def day_close(data_dir: Path | None, spot: str, day: date) -> float | None:
    """The stored day candle close of ``spot`` ("NSE:NIFTY 50") on ``day`` (<data>/universe/day, RecordedBars.day);
    None when the record holds no day candle of that session."""
    from backtest.sandbox.ports import RecordedBars
    from shared.session import IST
    if data_dir is None:
        return None
    for row in RecordedBars(data_dir, day).day(spot.split(":", 1)[-1]):
        try:
            at = datetime.fromisoformat(str(row[0]).replace("Z", "+00:00"))
            close = float(row[4])
        except (IndexError, TypeError, ValueError):
            continue
        if (at.astimezone(IST).date() if at.tzinfo else at.date()) == day:
            return close
    return None


def _exit_reads(root: Path | None, read, data_dir: Path | None = None) -> dict:
    """The exit's reads over the raw capture: ``books_at`` (None for a day with no capture at all) and ``settle``
    (package_exit.settlement_value: the index's official close from its stored day candle; else the underlying's last
    recorded value before the expiry instant, labelled a stand-in for the official closing value)."""
    def books_at(day: date, start: datetime, end: datetime, keys: list[str]) -> dict | None:
        from backtest.tools.raw_ticks import day_files
        if root is None or not day_files(root, day):
            return None
        return {k: quotes_from_packets(list(read(root, k, start, end))) for k in keys}

    def settle(underlying: str, day: date, exchange: str) -> tuple[float, str] | None:
        import shared.session
        from backtest.research.package_exit import settlement_of, settlement_value
        how = settlement_of(underlying, day, exchange)
        at = shared.session.option_expiry_at(day, index=how["index"])
        packets = list(read(root, how["spot"], at - timedelta(minutes=30), at)) if root is not None else []
        prices = [p.get("last_price") for p in packets if isinstance(p, dict) and p.get("last_price")]
        stand_in = (float(prices[-1]), f"the last recorded {how['spot']} value before {at:%H:%M} IST") if prices else None
        return settlement_value(how, day_close(data_dir, how["spot"], day), stand_in)
    return {"books_at": books_at, "settle": settle, "closes": closes_to_expiry, "costs": _costs()}


def _costs():
    from option_charges import load_costs
    try:
        return load_costs()
    except Exception:   # noqa: BLE001 - a broken cost file never fakes a rupee figure (net null, CHARGES_UNAVAILABLE)
        return None


def _exit(p: dict, row: dict, cfg: dict, reads: dict) -> dict:
    from backtest.research import package_exit
    from shared.session import IST
    info = p["leg_info"]
    underlying = str(info[0].get("underlying") or p.get("underlying") or "")
    exchange = "BSE" if p["legs"][0].key.startswith(("BFO:", "BSE:")) else "NSE"
    expiry = min(date.fromisoformat(i["expiry"]) for i in info)
    index = package_exit.settlement_of(underlying, expiry, exchange)["index"]
    entry_at = datetime.fromisoformat(row["at"])
    entry_day = entry_at.astimezone(IST).date()
    keys = [leg.key for leg in p["legs"]]
    return package_exit.exit_package(
        row, p["legs"], info, p.get("exits"), entry_day=entry_day, entry_at=entry_at,
        closes=reads["closes"](entry_day, expiry, index),
        books_at=lambda day, start, end: reads["books_at"](day, start, end, keys),
        settle=lambda day: reads["settle"](underlying, day, exchange), costs=reads["costs"], cfg=cfg)


def _exit_words(e: dict | None) -> str:
    if not e:
        return ""
    if isinstance(e.get("net"), (int, float)):
        return (f"; exit {e['outcome']} {e.get('exit_day')}, net after costs {e['net']:+,.2f} Rs "
                f"(gross {e['gross']:+,.2f}, charges {e['charges']:,.2f})")
    return f"; exit {e['outcome']}: {e.get('reason') or e.get('net_reason') or ''}".rstrip(": ")


def lines(out: dict) -> list[str]:
    """REPORT.md lines of the block."""
    head = ["## Multi-leg package fills (SIMULATED)", ""]
    if out.get("state") != "OK":
        return [*head, f"- {out.get('reason') or out.get('state')}", ""]
    c = out["counts"]
    net = out.get("net_after_costs")
    rows = [*head, f"- {out['label']}",
            f"- filled {c[pf.FILLED]} · partly filled {c[pf.PARTIAL]} · no fill {c[pf.NO_FILL]} · "
            f"incomplete leg data {c[pf.INCOMPLETE]} (counted apart)",
            f"- net after costs {'not priced' if net is None else f'{net:+,.2f} Rs'} ({out.get('net_basis', '')})"]
    for g in out["data_gaps"]:
        rows.append(f"- data gap: {_gap_words(g)} ({len(g['packages'])} packages)")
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
                    f"{p['at'][11:19]} (skew {p['skew_ms']:g} ms){net}; {legs}{tail}{_exit_words(p.get('exit'))}")
    return [*rows, ""]
