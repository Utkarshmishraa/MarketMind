"""Daily archive of the Kite-built training data (T-183).

The Kite subscription ends around 4 Nov 2026 and every recorded session before then is irreplaceable. After the
close, each completed session's option-chain snapshots (T-164, `snapshots.db`) and that day's 1-minute bars
(`backtest.tools.fetch_minute_history` output) are exported to one folder per day:

    <MIA_ARCHIVE_DIR>/YYYY-MM-DD/
        chain_snapshots.jsonl.gz   one line per (symbol, minute); original id kept as `snapshot_id`
        chain_rows.jsonl.gz        one line per strike/side, keyed by snapshot_id + symbol + captured_at
        index_snapshots.jsonl.gz   one line per index per minute
        minute_bars.jsonl.gz       one line per symbol: that day's candles only (originals are never modified)
        manifest.json              row counts per table/symbol, sha256 + size per file, created_at, source commit

gzip JSON lines: plain, streamable, readable without this code, and ~10x smaller than the SQLite pages.
gzip headers carry no timestamp, so re-exporting identical rows gives identical checksums.

Re-running a day verifies the checksums and skips it. `snapshots.SnapshotStore.prune` refuses to delete a day
without a verified archive while INSIGHT_ARCHIVE_REQUIRED is on (default).

    python -m market_data.archive --pending            every completed session not yet archived
    python -m market_data.archive --date 2026-10-05    one day
    python -m market_data.archive --verify [--date D]  re-check every (or one) archive's checksums
    python -m market_data.archive --list               archived days, sizes, estimate until MIA_ARCHIVE_UNTIL
    python -m market_data.archive --restore 2026-10-05 --db /tmp/restored.db

Configuration (environment, documented in docs/OPERATIONS.md):
    MIA_ARCHIVE_DIR          default <INSIGHT_DATA_CACHE>/archive (deployed, T-1640: /var/lib/mia/jobs/archive, the
                             jobs-owned volume; market-data reads it read-only for the prune check)
    INSIGHT_DATA_CACHE       the service's data directory (holds snapshots.db), as for mia-insight-data
    MIA_MINUTE_HISTORY_DIR   default <repo>/replay_lab/data/minute_history (where fetch_minute_history writes)
    INSIGHT_ARCHIVE_REQUIRED default on: pruning keeps any day without a verified archive
    MIA_ARCHIVE_UNTIL        default 2026-11-04 (Kite subscription end) for the size estimate
    MIA_ARCHIVE_CLOSE_MARGIN_MIN  default 10: today counts as completed this many minutes after the F&O close of the
                             day's session schedule (config/session_schedule.yaml: 15:40 since 3 Aug 2026, 15:30 before)
Read-only towards trading and towards the source data; writes only under MIA_ARCHIVE_DIR (and --restore's --db).
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import logging
import os
import re
import shutil
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from shared.data_dirs import MARKET_DATA_CACHE_DIR   # T-2508: the cache keeps its folder (mia/insight_data/.cache)
from file_integrity import sha256_file

import shared.session
from market_data.options import IST
from market_data.snapshots import SnapshotStore, day_range

log = logging.getLogger(__name__)
FORMAT = "mia-insight-archive/1"
TABLE_FILES = ("chain_snapshots", "chain_rows", "index_snapshots")
BARS_FILE = "minute_bars"
_MIA_ROOT = Path(__file__).resolve().parents[1]
_HEADER = re.compile(r'"(from|to)"\s*:\s*"(\d{4}-\d{2}-\d{2})"')


# ── configuration ────────────────────────────────────────────────────────────
def _flag(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    return value.strip().lower() not in ("0", "off", "false", "no")


def archive_required() -> bool:
    return _flag("INSIGHT_ARCHIVE_REQUIRED", True)


def data_dir() -> Path:
    return Path(os.getenv("INSIGHT_DATA_CACHE", str(MARKET_DATA_CACHE_DIR)))


def archive_dir() -> Path:
    value = os.getenv("MIA_ARCHIVE_DIR", "").strip()
    return Path(value) if value else data_dir() / "archive"


def minute_history_dir() -> Path:
    value = os.getenv("MIA_MINUTE_HISTORY_DIR", "").strip()
    return Path(value) if value else _MIA_ROOT / "replay_lab" / "data" / "minute_history"


def archive_until() -> date:
    try:
        return date.fromisoformat(os.getenv("MIA_ARCHIVE_UNTIL", "2026-11-04").strip())
    except ValueError:
        return date(2026, 11, 4)


def close_margin() -> timedelta:
    try:
        return timedelta(minutes=max(0, int(os.getenv("MIA_ARCHIVE_CLOSE_MARGIN_MIN", "10"))))
    except ValueError:
        return timedelta(minutes=10)


def default_store() -> SnapshotStore:
    return SnapshotStore(data_dir() / "snapshots.db")


# ── helpers ──────────────────────────────────────────────────────────────────
def is_session(day: date) -> bool:
    """T-1641: the reader's session-count rule (a served special session such as Muhurat Sun 8 Nov 2026 counts; a weekday
    the calendar cannot verify counts, so the size estimate is never under-stated)."""
    return shared.session.load().may_be_session(day)


def is_completed(day: date, now: datetime | None = None) -> bool:
    now = (now or datetime.now(IST)).astimezone(IST)
    fo_close = shared.session.load().close_time(day, "FO")
    if fo_close is None:
        return False                     # no schedule row: never declare a day complete (fail closed)
    close = datetime.combine(day, fo_close, IST) + close_margin()
    return now >= close


def _write_jsonl_gz(path: Path, records) -> dict:
    """Write records as gzip JSON lines with a fixed (zero) gzip mtime; return rows/sha256/bytes."""
    n = 0
    with open(path, "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=9) as gz:
        for rec in records:
            gz.write(json.dumps(rec, separators=(",", ":"), sort_keys=True, allow_nan=False).encode("utf-8") + b"\n")
            n += 1
    return {"file": path.name, "rows": n, "sha256": sha256_file(path), "bytes": path.stat().st_size}


def _read_jsonl_gz(path: Path):
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                yield json.loads(line)


def _source_commit() -> str | None:
    try:
        from shared.observability.version import build_info
        commit = build_info("insight-archive").get("commit")
        return None if commit in (None, "unknown") else commit
    except Exception:  # noqa: BLE001 — provenance is best effort, never blocks archiving
        return None


def _event(event: str, level: int = logging.INFO, **fields) -> None:
    log.log(level, event, extra={"log_event": event, "log_fields": fields})


def day_dir(day: str, root: Path | None = None) -> Path:
    return (root or archive_dir()) / day


def read_manifest(day: str, root: Path | None = None) -> dict | None:
    try:
        return json.loads((day_dir(day, root) / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def verify_day(day: str, root: Path | None = None) -> tuple[bool, list[str]]:
    """True when the manifest exists and every listed file matches its size and sha256."""
    manifest = read_manifest(day, root)
    if not manifest:
        return False, ["no manifest"]
    problems = []
    for name, info in (manifest.get("files") or {}).items():
        path = day_dir(day, root) / info["file"]
        if not path.is_file():
            problems.append(f"{name}: missing")
        elif path.stat().st_size != info["bytes"] or sha256_file(path) != info["sha256"]:
            problems.append(f"{name}: checksum mismatch")
    return not problems, problems


def prune_blocker(store: SnapshotStore, day: str, root: Path | None = None) -> str | None:
    """Why `day` must not be pruned yet, or None when a verified archive covers every stored snapshot."""
    ok, problems = verify_day(day, root)
    if not ok:
        return "no verified archive: " + "; ".join(problems)
    manifest = read_manifest(day, root) or {}
    archived = (manifest.get("counts") or {}).get("chain_snapshots") or {}
    stored = store.day_counts(day)
    for symbol, n in stored["chain_snapshots"].items():
        if n > int(archived.get(symbol, 0)):
            return f"{symbol}: {n} stored snapshots but {archived.get(symbol, 0)} archived"
    if stored["index_snapshots"] > int((manifest.get("counts") or {}).get("index_snapshots", 0)):
        return "more index snapshots stored than archived"
    return None


# ── export ───────────────────────────────────────────────────────────────────
def _export_snapshots(store: SnapshotStore, day: str, out: Path) -> tuple[dict, dict]:
    bounds = day_range(day)   # T-2130: a range on the indexed captured_at, never LIKE 'day%' (a full scan)
    files = {}
    with store.connect() as conn:
        cols = ("id", "captured_at", "quote_time", "symbol", "expiry", "source", "spot", "atm", "pcr", "pcr_atm_5",
                "max_pain", "total_ce_oi", "total_pe_oi")
        cur = conn.execute(f"SELECT {', '.join(cols)} FROM chain_snapshots WHERE captured_at >= ? "
                           "AND captured_at < ? ORDER BY captured_at, symbol", bounds)
        files["chain_snapshots"] = _write_jsonl_gz(
            out / "chain_snapshots.jsonl.gz",
            ({("snapshot_id" if k == "id" else k): v for k, v in zip(cols, row)} for row in cur))
        rcols = ("snapshot_id", "symbol", "captured_at", "strike", "side", "ltp", "bid", "ask", "oi", "oi_change",
                 "volume", "iv", "tradingsymbol", "instrument_token", "quote_time", "iv_source")
        cur = conn.execute("SELECT r.snapshot_id, s.symbol, s.captured_at, r.strike, r.side, r.ltp, r.bid, r.ask, "
                           "r.oi, r.oi_change, r.volume, r.iv, r.tradingsymbol, r.instrument_token, "
                           "r.quote_time, r.iv_source FROM chain_rows r JOIN chain_snapshots s "
                           "ON s.id = r.snapshot_id WHERE s.captured_at >= ? AND s.captured_at < ? "
                           "ORDER BY s.captured_at, s.symbol, r.strike, r.side", bounds)
        files["chain_rows"] = _write_jsonl_gz(out / "chain_rows.jsonl.gz", (dict(zip(rcols, row)) for row in cur))
        icols = ("captured_at", "symbol", "last", "change", "percent_change", "source")
        cur = conn.execute(f"SELECT {', '.join(icols)} FROM index_snapshots WHERE captured_at >= ? "
                           "AND captured_at < ? ORDER BY captured_at, symbol", bounds)
        files["index_snapshots"] = _write_jsonl_gz(out / "index_snapshots.jsonl.gz", (dict(zip(icols, row)) for row in cur))
    return files, store.day_counts(day)


def _bar_files_covering(day: str, folder: Path) -> list[Path]:
    """minute/*.json files whose header range includes `day` (header read only, the candles are not parsed)."""
    minute = folder / "minute"
    if not minute.is_dir():
        return []
    hits = []
    for path in sorted(minute.glob("*.json")):
        try:
            with open(path, "rb") as fh:
                head = dict(_HEADER.findall(fh.read(1024).decode("utf-8", "replace")))
        except OSError:
            continue
        if head.get("from", "9999") <= day <= head.get("to", "0000"):
            hits.append(path)
    return hits


def _export_bars(day: str, out: Path, folder: Path) -> tuple[dict | None, dict]:
    sources, counts = {}, {}

    def records():
        for path in _bar_files_covering(day, folder):
            try:
                raw = path.read_bytes()
                doc = json.loads(raw)
            except (OSError, ValueError) as exc:
                _event("insight_archive_bar_file_unreadable", logging.WARNING, file=path.name, error=type(exc).__name__)
                continue
            candles = [c for c in doc.get("candles") or [] if str(c[0])[:10] == day]
            if not candles:
                continue
            symbol = doc.get("symbol") or path.stem
            counts[symbol] = len(candles)
            sources[path.name] = {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
                                  "from": doc.get("from"), "to": doc.get("to")}
            yield {"symbol": symbol, "kind": doc.get("kind"), "instrument_token": doc.get("instrument_token"),
                   "interval": doc.get("interval", "minute"), "source": doc.get("source"), "source_file": path.name,
                   "candles": candles}

    tmp = out / f"{BARS_FILE}.jsonl.gz"
    info = _write_jsonl_gz(tmp, records())
    if not info["rows"]:
        tmp.unlink()
        return None, {}
    return info, {"symbols": counts, "candles": sum(counts.values()), "source_files": sources}


def _write_manifest(folder: Path, manifest: dict) -> None:
    tmp = folder / "manifest.json.tmp"
    tmp.write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(folder / "manifest.json")


def archive_day(day: str, store: SnapshotStore | None = None, root: Path | None = None, bars: Path | None = None,
                now: datetime | None = None) -> dict:
    """Archive one completed session. Returns {"date", "status": archived|skipped|updated|empty|refused, ...}."""
    store, root, bars = store or default_store(), root or archive_dir(), bars or minute_history_dir()
    if not is_completed(date.fromisoformat(day), now):
        return {"date": day, "status": "refused", "reason": "session not completed yet"}
    folder = day_dir(day, root)
    manifest = read_manifest(day, root)
    if manifest:
        ok, problems = verify_day(day, root)
        if not ok:
            # Never overwrite an archive that fails verification: someone must look at it.
            _event("insight_archive_verify_failed", logging.ERROR, date=day, problems=problems)
            return {"date": day, "status": "failed", "problems": problems}
        if "minute_bars" in manifest["files"] or not _bar_files_covering(day, bars):
            return {"date": day, "status": "skipped", "reason": "verified"}
        # Bars were fetched after the snapshot archive was written: add them, leave the rest untouched.
        tmpdir = folder / ".bars.tmp"
        shutil.rmtree(tmpdir, ignore_errors=True)
        tmpdir.mkdir()
        info, bar_counts = _export_bars(day, tmpdir, bars)
        if info:
            (tmpdir / info["file"]).replace(folder / info["file"])
            manifest["files"]["minute_bars"] = info
            manifest["counts"]["minute_bars"] = bar_counts
            manifest["updated_at"] = datetime.now(IST).isoformat()
            _write_manifest(folder, manifest)
        shutil.rmtree(tmpdir, ignore_errors=True)
        _event("insight_archive_bars_added", date=day, candles=bar_counts.get("candles", 0))
        return {"date": day, "status": "updated" if info else "skipped", "bars": bar_counts.get("candles", 0)}

    root.mkdir(parents=True, exist_ok=True)
    tmpdir = root / f".{day}.tmp-{os.getpid()}"
    shutil.rmtree(tmpdir, ignore_errors=True)
    tmpdir.mkdir()
    try:
        files, counts = _export_snapshots(store, day, tmpdir)
        bar_info, bar_counts = _export_bars(day, tmpdir, bars)
        if bar_info:
            files["minute_bars"] = bar_info
        if not any(info["rows"] for info in files.values()):
            return {"date": day, "status": "empty", "reason": "no snapshots or minute bars for this day"}
        manifest = {"format": FORMAT, "date": day, "created_at": datetime.now(IST).isoformat(),
                    "source_commit": _source_commit(), "source_db": str(store.path), "minute_history": str(bars),
                    "files": files, "counts": {**counts, "minute_bars": bar_counts},
                    "total_bytes": sum(i["bytes"] for i in files.values())}
        _write_manifest(tmpdir, manifest)
        if folder.exists():          # leftover without a manifest (interrupted run): keep it aside, never delete
            folder.rename(root / f".{day}.incomplete-{datetime.now(IST):%Y%m%d%H%M%S}")
        tmpdir.rename(folder)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    ok, problems = verify_day(day, root)
    _event("insight_archive_written", logging.INFO if ok else logging.ERROR, date=day, verified=ok,
           total_bytes=manifest["total_bytes"], snapshots=counts["chain_snapshots"], candles=bar_counts.get("candles", 0))
    return {"date": day, "status": "archived" if ok else "failed", "bytes": manifest["total_bytes"],
            "snapshots": counts["chain_snapshots"], "bars": bar_counts.get("candles", 0), "problems": problems}


def stored_days(store: SnapshotStore) -> list[str]:
    if not store.path.exists():
        return []
    with store.connect() as conn:
        return [d for (d,) in conn.execute("SELECT DISTINCT substr(captured_at, 1, 10) FROM chain_snapshots UNION "
                                           "SELECT DISTINCT substr(captured_at, 1, 10) FROM index_snapshots ORDER BY 1")]


def archived_days(root: Path | None = None) -> list[str]:
    root = root or archive_dir()
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.name)
                  and (p / "manifest.json").is_file())


def pending_days(store: SnapshotStore | None = None, root: Path | None = None, bars: Path | None = None,
                 now: datetime | None = None) -> list[str]:
    """Completed days with snapshots and no archive, plus archived days whose minute bars arrived later."""
    store, root, bars = store or default_store(), root or archive_dir(), bars or minute_history_dir()
    done = set(archived_days(root))
    out = [d for d in stored_days(store) if d not in done and is_completed(date.fromisoformat(d), now)]
    for d in sorted(done):
        manifest = read_manifest(d, root) or {}
        if "minute_bars" not in (manifest.get("files") or {}) and _bar_files_covering(d, bars):
            out.append(d)
    return sorted(set(out))


def restore_day(day: str, target: SnapshotStore, root: Path | None = None) -> dict:
    """Load an archived day into a snapshot database (INSERT OR IGNORE: existing minutes are left as they are)."""
    ok, problems = verify_day(day, root)
    if not ok:
        raise SystemExit(f"{day}: archive does not verify ({'; '.join(problems)}); not restoring")
    folder = day_dir(day, root)
    ids, added = {}, {"chain_snapshots": 0, "chain_rows": 0, "index_snapshots": 0}
    with target.connect() as conn:
        for rec in _read_jsonl_gz(folder / "chain_snapshots.jsonl.gz"):
            cur = conn.execute(
                "INSERT OR IGNORE INTO chain_snapshots (captured_at, quote_time, symbol, expiry, source, spot, atm, pcr, "
                "pcr_atm_5, max_pain, total_ce_oi, total_pe_oi) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                tuple(rec[k] for k in ("captured_at", "quote_time", "symbol", "expiry", "source", "spot", "atm", "pcr",
                                       "pcr_atm_5", "max_pain", "total_ce_oi", "total_pe_oi")))
            if cur.rowcount:
                ids[rec["snapshot_id"]] = cur.lastrowid
                added["chain_snapshots"] += 1
        for rec in _read_jsonl_gz(folder / "chain_rows.jsonl.gz"):
            sid = ids.get(rec["snapshot_id"])
            if sid is None:
                continue                     # that minute already existed in the target: keep its rows
            conn.execute("INSERT OR IGNORE INTO chain_rows (snapshot_id,strike,side,ltp,bid,ask,oi,oi_change,volume,iv,"
                         "tradingsymbol,instrument_token,quote_time,iv_source) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (sid, rec["strike"], rec["side"], rec["ltp"], rec["bid"], rec["ask"], rec["oi"],
                          rec["oi_change"], rec["volume"], rec["iv"], rec.get("tradingsymbol"),
                          rec.get("instrument_token"), rec.get("quote_time"), rec.get("iv_source")))
            added["chain_rows"] += 1
        for rec in _read_jsonl_gz(folder / "index_snapshots.jsonl.gz"):
            cur = conn.execute("INSERT OR IGNORE INTO index_snapshots VALUES (?,?,?,?,?,?)",
                               tuple(rec[k] for k in ("captured_at", "symbol", "last", "change", "percent_change", "source")))
            added["index_snapshots"] += cur.rowcount
    _event("insight_archive_restored", date=day, target=str(target.path), **added)
    return {"date": day, "target": str(target.path), "added": added}


# ── listing and size estimate ────────────────────────────────────────────────
def remaining_sessions(start: date, until: date) -> int:
    n, d = 0, start
    while d <= until:
        n += is_session(d)
        d += timedelta(days=1)
    return n


def listing(root: Path | None = None, now: datetime | None = None) -> dict:
    root = root or archive_dir()
    now = (now or datetime.now(IST)).astimezone(IST)
    days = []
    for d in archived_days(root):
        m = read_manifest(d, root) or {}
        size = sum(p.stat().st_size for p in (root / d).iterdir() if p.is_file())
        snaps = sum((m.get("counts") or {}).get("chain_snapshots", {}).values())
        days.append({"date": d, "bytes": size, "snapshots": snaps,
                     "bars": ((m.get("counts") or {}).get("minute_bars") or {}).get("candles", 0),
                     "snapshot_bytes": sum(i["bytes"] for k, i in (m.get("files") or {}).items() if k != BARS_FILE)})
    total = sum(d["bytes"] for d in days)
    full = [d for d in days if d["snapshots"]]
    per_day = (sum(d["bytes"] for d in full) / len(full)) if full else None
    until = archive_until()
    start = now.date() + timedelta(days=0 if not is_completed(now.date(), now) else 1)
    left = remaining_sessions(start, until)
    usage = shutil.disk_usage(root if root.exists() else root.parent if root.parent.exists() else Path("/"))
    return {"archive_dir": str(root), "days": days, "total_bytes": total, "avg_bytes_per_session": per_day,
            "until": until.isoformat(), "sessions_left": left,
            "estimated_more_bytes": int(per_day * left) if per_day else None, "disk_free_bytes": usage.free}


def _mb(n) -> str:
    return "n/a" if n is None else f"{n / 1e6:.2f} MB"


# ── CLI ──────────────────────────────────────────────────────────────────────
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Archive Kite-built Insight snapshots and 1-minute bars (T-183).")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--pending", action="store_true", help="archive every completed, not yet archived session")
    mode.add_argument("--list", action="store_true", help="archived days, sizes and the estimate until MIA_ARCHIVE_UNTIL")
    mode.add_argument("--verify", action="store_true", help="verify checksums (all days, or --date)")
    mode.add_argument("--restore", metavar="YYYY-MM-DD", help="load an archived day into --db")
    parser.add_argument("--date", type=date.fromisoformat, help="archive (or with --verify, verify) this session")
    parser.add_argument("--db", help="target SQLite file for --restore (default: the live snapshots.db)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)
    if not (args.pending or args.list or args.verify or args.restore or args.date):
        parser.error("one of --pending, --date, --list, --verify, --restore is required")
    if args.pending and args.date:
        parser.error("--pending and --date are exclusive")
    day = args.date.isoformat() if args.date else None

    from shared.observability.client import configure
    telemetry = configure("INSIGHT_ARCHIVE")
    code = 0
    try:
        if args.list:
            info = listing()
            if args.json:
                print(json.dumps(info, indent=1))
            else:
                print(f"Archive: {info['archive_dir']}")
                for d in info["days"]:
                    print(f"  {d['date']}  {_mb(d['bytes']):>10}  snapshots {d['snapshots']:>5}  bars {d['bars']:>7}")
                print(f"Total: {len(info['days'])} day(s), {_mb(info['total_bytes'])}; disk free {_mb(info['disk_free_bytes'])}")
                print(f"Estimate: {info['sessions_left']} session(s) left until {info['until']} x "
                      f"{_mb(info['avg_bytes_per_session'])}/session = {_mb(info['estimated_more_bytes'])}")
        elif args.verify:
            days = [day] if day else archived_days()
            bad = 0
            for d in days:
                ok, problems = verify_day(d)
                bad += not ok
                print(f"{d}: {'OK' if ok else 'FAILED ' + '; '.join(problems)}")
                if not ok:
                    _event("insight_archive_verify_failed", logging.ERROR, date=d, problems=problems)
            print(f"{len(days) - bad}/{len(days)} verified")
            code = 1 if bad else 0
        elif args.restore:
            target = SnapshotStore(Path(args.db)) if args.db else default_store()
            print(json.dumps(restore_day(args.restore, target)))
        else:
            days = [day] if day else pending_days()
            if not days:
                print("nothing pending")
            results = [archive_day(d) for d in days]
            for r in results:
                print(json.dumps(r) if args.json else f"{r['date']}: {r['status']} "
                      f"{', '.join(f'{k}={v}' for k, v in r.items() if k not in ('date', 'status'))}")
            code = 1 if any(r["status"] == "failed" for r in results) else 0
            _event("insight_archive_run", logging.ERROR if code else logging.INFO,
                   results=[{k: r.get(k) for k in ("date", "status", "bytes")} for r in results])
    finally:
        telemetry.close()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
