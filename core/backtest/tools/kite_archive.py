"""T-1066 (owner 19 Oct: "every Kite fetch stored ... copied to my personal hard disk"): the day's Kite market data as
an archive, one Parquet file per dataset, with a manifest of row counts and SHA-256 checksums.

    python -m backtest.tools.kite_archive --date 2026-10-16      one day (default: the latest trading day)
    python -m backtest.tools.kite_archive --since 2026-10-15     every trading day from then to today

It only READS the live data (the recorders' files, market-data's verified chain archive and the trades account read,
T-3023) and writes to the archive outbox
(``MIA_ARCHIVE_OUTBOX``, default /var/lib/mia/archive-outbox):

    <outbox>/date=YYYY-MM-DD/<dataset>.parquet | <dataset>.csv.gz    + manifest.json

The Windows side (deploy/docker/Mirror-Archive.ps1) copies each finished day to the external drive
(E:\\MarketMind-archive), checks every checksum there, then writes its receipt (mirrored.json) into the day, which
stays in the outbox as the D: compressed copy (T-3028; a day with a receipt is never rewritten). Kite market data and
the trader's own account data only: no news, logs or app settings (owner 19 Oct). A trading day whose core market
data is empty is a FAILURE (exit 1), never a quiet success (the session_options lesson: a month of "SUCCESS" with
nothing saved). Read-only on every source; no Kite call, no order.
"""
from __future__ import annotations

import argparse
import glob
import gzip
import hashlib
import json
import os
import shutil
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from shared.contracts.instrument_dump import INSIGHT_STATE_DIR
from shared.data_dirs import BACKTEST_DATA_DIR, DOCKER_MIA_ROOT, under   # T-2519: the one list of the data folders

DATA = Path(os.getenv("MIA_BACKTEST_DATA_DIR") or under(DOCKER_MIA_ROOT, BACKTEST_DATA_DIR))
INSIGHT = INSIGHT_STATE_DIR
CHAIN_ARCHIVE: Path | None = None   # T-3023: market-data's chain archive folder; None = its one place (MIA_ARCHIVE_DIR)
OUTBOX = Path(os.getenv("MIA_ARCHIVE_OUTBOX") or "/var/lib/mia/archive-outbox")
SCHEMA = "kite_archive/1"
CORE = ("bars_1m", "ticks", "raw_ticks")   # a trading day with none of them is a failed day
# Batch 2 review (24 Oct): an expiring idea contract that no dataset holds is lost for good (Kite keeps no expired
# history), so a re-run cannot recover it. Its own exit code lets the batch runner record the INCIDENT without the
# pointless retries a transient failure (exit 1) gets: batches.yaml kite_archive config_error_exit_codes: [3].
EXIT_UNRECOVERABLE = 3


def _candles_of_day(folder: Path, day: str) -> list[dict]:
    """Rows of one day from Kite candle JSON files ({"symbol", "candles": [[ts, o, h, l, c, v, (oi)]]})."""
    rows = []
    for path in sorted(folder.glob("*.json")):
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        symbol = body.get("symbol") or path.stem
        for c in body.get("candles") or []:
            ts = str(c[0])
            if not ts.startswith(day):
                continue
            rows.append({"symbol": symbol, "ts": ts, "open": c[1], "high": c[2], "low": c[3], "close": c[4],
                         "volume": c[5] if len(c) > 5 else None, "oi": c[6] if len(c) > 6 else None})
    return rows


def _partitions(root: Path, day: str):
    import pandas as pd
    frames = []
    for path in sorted(glob.glob(str(root / "symbol=*" / f"date={day}" / "*.parquet"))):
        frame = pd.read_parquet(path)
        frame.insert(0, "symbol", Path(path).parent.parent.name.split("=", 1)[1])
        frames.append(frame)
    return pd.concat(frames, ignore_index=True) if frames else None


def _chain_archive(day: str, table: str):
    """T-3023: the day's archived option-chain ``table`` (shared.contracts.snapshot_archive, checksum verified) as a
    DataFrame; None for a verified table without rows; the reason string (UNAVAILABLE in the manifest) when the day's
    chain archive does not verify, so a missing chain is never written as an empty one."""
    import pandas as pd
    from shared.contracts.snapshot_archive import SnapshotArchiveUnavailable, verified_file
    try:
        path = verified_file(day, table, CHAIN_ARCHIVE)
    except SnapshotArchiveUnavailable as exc:
        return str(exc)
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        if not handle.readline().strip():
            return None
    return pd.read_json(path, lines=True, compression="gzip", dtype=False, convert_dates=False)


def _ndjson(paths: list[Path]):
    import pandas as pd
    rows = []
    for path in paths:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                rows.append({"file": path.stem, **json.loads(line)})
            except ValueError:
                continue
    return pd.DataFrame(rows) if rows else None


def collect(day: str) -> dict:
    """{dataset: DataFrame | Path (a raw file copied as is) | None}; every source read-only."""
    import pandas as pd
    frame = lambda rows: pd.DataFrame(rows) if rows else None   # noqa: E731
    bars = lambda folder, intraday=True: sanitize(frame(_candles_of_day(folder, day)), intraday)   # noqa: E731
    out: dict = {
        "bars_1m": bars(DATA / "minute_history" / "minute"),
        "bars_5m": bars(DATA / "universe" / "5minute"),
        "bars_15m": bars(DATA / "universe" / "15minute"),
        "bars_day": bars(DATA / "universe" / "day", False),
        "options_1m": bars(DATA / "universe" / "options_minute"),
        "ticks": _partitions(DATA / "market_minds" / "ticks", day),
        "bars_1m_live": _partitions(DATA / "market_minds" / "bars_1m", day),
        "quotes_tape": _ndjson(sorted((DATA / "live_sessions" / day).glob("*_quotes.ndjson"))),
        # MVP-007 (owner 11 Nov 2026): the raw capture day (every Kite WebSocket packet, collector/raw_capture.py),
        # copied file by file as written (already Parquet zstd), and the day's subscribed-vs-intended coverage record
        "raw_ticks": sorted((DATA / "market_minds" / "raw" / f"date={day}").glob("raw-*.parquet")) or None,
        "capture_coverage": [p for p in [DATA / "market_minds" / "capture" / f"coverage-{day}.json"] if p.is_file()] or None,
        # T-3302: the day's keep ledger (what the collector held for positions, ideas, Desk cards and lane picks)
        "capture_keep": [p for p in [DATA / "market_minds" / "capture" / f"keep-{day}.json"] if p.is_file()] or None,
        **reduced_datasets(DATA / "market_minds", day),
    }
    # T-3023: the day's option chains from market-data's verified nightly archive (insight_archive runs first in the
    # after-close chain), never its live store; a chain_snapshots row keeps its store id as snapshot_id
    out["oi_chain"] = _chain_archive(day, "chain_snapshots")
    out["oi_chain_rows"] = _chain_archive(day, "chain_rows")
    out["index_snapshots"] = _chain_archive(day, "index_snapshots")
    # T-1453 follow-up: the day's list is plain .csv the same evening and .csv.gz once the next day's list arrived
    from shared.contracts.instrument_dump import day_dump
    for exchange in sorted({p.name.split("-")[1] for p in INSIGHT.glob(f"instruments-*-{day}.csv*")}):
        path = day_dump(INSIGHT, exchange, day)
        if path is not None:
            out[f"instruments_{exchange}"] = path
    out.update(_account_rows(day))
    return out


def tracker_day(day: str, client=None) -> dict:
    """T-3023: {dataset: rows | None} of ``day`` from the trades day-archive read (GET; shared.contracts.tracker_day_read
    checks the answer); raises TrackerDayUnavailable when trades cannot answer. Also the raw capture retention's read."""
    import httpx
    from shared.contracts.tracker_day_read import TrackerDayUnavailable, check, day_url
    url = day_url()
    try:
        if client is None:
            with httpx.Client(timeout=60.0) as own:
                response = own.get(url, params={"day": day})
        else:
            response = client.get(url, params={"day": day})
        response.raise_for_status()
        body = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise TrackerDayUnavailable(f"trades read failed ({type(exc).__name__})") from exc
    return check(body, day)


def _account_rows(day: str) -> dict:
    """T-3023: the session's account datasets from their owner (trades, shared.contracts.tracker_day_read), never the
    tracker file: each a DataFrame, None (no rows, or a table the store does not have yet), or, when trades cannot
    answer, the reason (UNAVAILABLE in the manifest; never written as an empty account day)."""
    import pandas as pd
    from shared.contracts.tracker_day_read import ARCHIVE_DATASETS, TrackerDayUnavailable
    try:
        rows = tracker_day(day)
    except TrackerDayUnavailable as exc:
        return {name: str(exc) for name in ARCHIVE_DATASETS}
    return {name: pd.DataFrame(rows[name]) if rows[name] else None for name in ARCHIVE_DATASETS}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def expiring_idea_contracts(day: str, db: Path | None = None, lookback_days: int = 45) -> dict[str, dict]:
    """T-1743: {tradingsymbol: contract} of the option contracts that EXPIRE on ``day`` and belong to an idea open on
    it (opened on or before ``day``; still open now, or its last event on or after ``day``). Kite keeps no history of
    an expired contract, so for these the archive's own quotes and ticks may be the only record. Read-only (the live
    idea database's stored rows through shared.contracts.idea_store_read, as the session_options job reads it, T-3022). A missing database raises
    FileNotFoundError: "no idea database" is not "no expiring contract" (expiring_for_day reports it UNAVAILABLE)."""
    from shared.contracts.idea_store_read import IDEA_TERMINAL_STATUS, last_event_at, session_ideas
    from backtest.tools.fetch_session_options import LIVE_DB
    path = Path(db or LIVE_DB)
    if not path.exists():
        raise FileNotFoundError(f"idea database not found: {path}")
    end = date.fromisoformat(day)
    ist = timezone(timedelta(hours=5, minutes=30))
    found: dict[str, dict] = {}
    for back in range(lookback_days + 1):
        opened = (end - timedelta(days=back)).isoformat()
        expiring = [i for i in session_ideas(path, opened) if (i.get("contract") or {}).get("tradingsymbol")
                    and str((i.get("contract") or {}).get("expiry") or "")[:10] == day]
        lasts = last_event_at(path, [i["idea_id"] for i in expiring])
        for idea in expiring:
            contract = idea["contract"]
            last = lasts.get(idea["idea_id"])
            try:
                ended = datetime.fromisoformat(str(last)).astimezone(ist).date().isoformat() if last else None
            except ValueError:
                ended = None
            if idea.get("status") not in IDEA_TERMINAL_STATUS or (ended or day) >= day:
                found.setdefault(contract["tradingsymbol"], contract)
    return found


def expiring_for_day(day: str, db: Path | None = None) -> tuple[dict[str, dict] | None, str | None]:
    """(contracts, None), or (None, reason) when the idea database cannot be read (missing, locked, old schema): the
    day's archive is still written; the manifest says the check was UNAVAILABLE instead of a silent "none expiring"."""
    try:
        return expiring_idea_contracts(day, db), None
    except Exception as exc:   # any failure to read the ideas: reported in the manifest and the job result
        return None, f"{type(exc).__name__}: {exc}"[:300]


def expiring_check(expiring: dict[str, dict], data: dict) -> dict:
    """Which datasets of the day hold each expiring idea contract: Kite 1-minute bars (options_1m), our quote tapes
    (quotes_tape) or ticks. A contract in none of them is MISSING: nothing will ever hold it again."""
    def symbols(name: str, column: str) -> set[str]:
        frame = data.get(name)
        if frame is None or not hasattr(frame, "columns") or column not in frame.columns:
            return set()
        if column == "q":
            return {str(q.get("tradingsymbol")) for q in frame[column] if isinstance(q, dict)}
        return {str(s) for s in frame[column]}
    held = {"options_1m": symbols("options_1m", "symbol"), "quotes_tape": symbols("quotes_tape", "q"),
            "ticks": symbols("ticks", "symbol")}
    present = {name: sorted(ds for ds, have in held.items() if name in have) for name in sorted(expiring)}
    return {"status": "OK", "expected": len(expiring),
            "missing": sorted(n for n, where in present.items() if not where), "present_in": present}


def write_day(day: str, outbox: Path = OUTBOX, data: dict | None = None, expiring: dict | None = None,
              expiring_unavailable: str | None = None) -> dict:
    """Write one day's datasets and its manifest; returns the manifest. A day written before is rewritten whole.
    ``expiring`` (T-1743): the expiring idea contracts of the day, checked against what the day's datasets hold;
    ``expiring_unavailable``: why they could not be read (the check is then UNAVAILABLE, the day still written)."""
    target = outbox / f"date={day}"
    tmp = outbox / f".tmp-{day}"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    data = collect(day) if data is None else data
    files = []
    for name, value in sorted(data.items()):
        if isinstance(value, str):   # T-3023: the source could not be read as verified: the reason, never "no rows"
            files.append({"dataset": name, "rows": 0, "missing": True, "unavailable": value})
            continue
        if value is None or (hasattr(value, "empty") and value.empty):
            files.append({"dataset": name, "rows": 0, "missing": True})
            continue
        if isinstance(value, list):
            # MVP-007: a dataset of files copied as they are, one manifest entry each (``<dataset>/<file>``)
            (tmp / name).mkdir(parents=True, exist_ok=True)
            for src in value:
                path = tmp / name / src.name
                shutil.copyfile(src, path)
                files.append({"dataset": name, "file": f"{name}/{src.name}", "rows": _file_rows(path),
                              "bytes": path.stat().st_size, "sha256": _sha256(path)})
            continue
        if isinstance(value, Path):
            # T-1453 follow-up: a raw instrument list is stored gzip whatever it arrived as (judged by its content)
            from shared.contracts.instrument_dump import GZIP_MAGIC, open_dump
            path = tmp / f"{name}.csv.gz"
            with value.open("rb") as src:
                compressed = src.read(2) == GZIP_MAGIC
            if compressed:
                shutil.copyfile(value, path)
            else:
                with value.open("rb") as src, open(path, "wb") as raw:
                    with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as dst:
                        shutil.copyfileobj(src, dst)
            with open_dump(path) as handle:
                rows = max(sum(1 for _ in handle) - 1, 0)
        else:
            path = tmp / f"{name}.parquet"
            value.to_parquet(path, compression="zstd", index=False)
            rows = int(len(value))
        files.append({"dataset": name, "file": path.name, "rows": rows, "bytes": path.stat().st_size,
                      "sha256": _sha256(path)})
    manifest = {"schema": SCHEMA, "date": day, "generated_at": datetime.now(timezone.utc).isoformat(),
                "files": files, "core_ok": any(f["dataset"] in CORE and f.get("rows") for f in files),
                "expiring_contracts": ({"status": "UNAVAILABLE", "reason": expiring_unavailable, "expected": None,
                                        "missing": [], "present_in": {}} if expiring_unavailable
                                       else expiring_check(expiring or {}, data)),
                "basis": "Kite market data and the trader's account data of one IST session; read-only copies of the "
                         "recorders' files, the chain archive and the trades account read; Parquet (zstd) unless noted"}
    (tmp / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    kept = _receipted_and_fuller(target, manifest)
    if kept is not None:
        shutil.rmtree(tmp, ignore_errors=True)
        return kept
    shutil.rmtree(target, ignore_errors=True)   # a receipted day rewritten whole: no receipt until Mirror copies it again
    tmp.rename(target)
    return manifest


def _receipted_and_fuller(target: Path, new: dict) -> dict | None:
    """T-3028: a day with Mirror-Archive.ps1's receipt may be the only copy once the live stores dropped its raw data
    (5 trading days). It is replaced only when the new write holds at least as many rows in EVERY dataset the archived
    day holds (a catch-up after a short or seeded day); then the receipt goes with the old folder and Mirror makes a new
    verified copy. Otherwise the archived manifest is returned and the day kept as it is."""
    from shared.contracts.archive_copy import RECEIPT
    if not ((target / RECEIPT).is_file() and (target / "manifest.json").is_file()):
        return None
    try:
        old = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None   # an unreadable archived manifest is no verified copy: the new write replaces it
    rows, before = _dataset_rows(new), _dataset_rows(old)
    shorter = [name for name, n in before.items() if n > rows.get(name, 0)]
    return old if shorter else None


def _dataset_rows(manifest: dict) -> dict:
    """{dataset: rows} summed over its files (a raw day is several files of one dataset)."""
    out: dict = {}
    for f in manifest.get("files") or []:
        out[f["dataset"]] = out.get(f["dataset"], 0) + int(f.get("rows") or 0)
    return out


def _file_rows(path: Path) -> int:
    """Rows of a copied file: a Parquet file's footer count; a JSON record counts as 1."""
    if path.suffix == ".parquet":
        import pyarrow.parquet as pq
        return int(pq.ParquetFile(path).metadata.num_rows)
    return 1


def _in_regular_session(local, minutes):
    """T-4121: per row, is the bar inside its date's regular session [open, close] (shared.session, CM_NONCAS, the
    era of the date; a date no era covers keeps no bar: fail closed)."""
    import shared.session
    sched = shared.session.load()
    days = local.dt.date
    bounds = {}
    for day in days.dropna().unique():
        w = sched.window(day, "CM_NONCAS", any_day=True)
        bounds[day] = (w[0].hour * 60 + w[0].minute, w[1].hour * 60 + w[1].minute) if w else (1, 0)
    lo = days.map({d: b[0] for d, b in bounds.items()}).fillna(1)
    hi = days.map({d: b[1] for d, b in bounds.items()}).fillna(0)
    return (minutes >= lo) & (minutes <= hi)


def sanitize(frame, intraday: bool = True):
    """Owner 19 Oct ("sanitize the market data we have as per our need"): one layout for every bar file. Prices are
    never changed: duplicates (same symbol and time) are dropped, rows are sorted, bars outside the day's regular
    session (T-4121: shared.session, the CM_NONCAS continuous window of the bar's own date, open and close bar
    included: 09:15-15:30 IST in every era so far) are dropped, and a flat bar with zero volume is FLAGGED
    (suspect=True), not removed."""
    import pandas as pd
    if frame is None or frame.empty:
        return frame
    out = frame.drop_duplicates(subset=["symbol", "ts"], keep="last").copy()
    stamp = pd.to_datetime(out["ts"], utc=True, errors="coerce")
    local = stamp.dt.tz_convert("Asia/Kolkata")
    minutes = local.dt.hour * 60 + local.dt.minute
    keep = stamp.notna() & (_in_regular_session(local, minutes) if intraday else True)
    out = out[keep]
    out["suspect"] = (out["open"] == out["high"]) & (out["high"] == out["low"]) & (out["low"] == out["close"])         & (out["volume"].fillna(0) == 0)
    return out.sort_values(["symbol", "ts"]).reset_index(drop=True)


def _write(frame, path: Path) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, compression="zstd", index=False)
    return {"file": str(path.relative_to(path.parents[1])), "rows": int(len(frame)), "bytes": path.stat().st_size,
            "suspect_rows": int(frame["suspect"].sum()) if "suspect" in frame else 0, "sha256": _sha256(path)}


def write_base(outbox: Path = OUTBOX) -> dict:
    """The history we already hold, once, sanitized: 5-minute bars by year (the backtest's 10-year Kite download),
    daily bars, and 1-minute bars by month. Written to <outbox>/base/ with its own manifest."""
    import gzip as gz
    import pandas as pd
    base = outbox / "base"
    tmp = outbox / ".tmp-base"
    shutil.rmtree(tmp, ignore_errors=True)
    files = []
    years = sorted({p.stem.split(".")[0] for p in (DATA / "backtest" / "5minute").glob("*/*.json.gz")})
    for year in years:
        rows = []
        for path in sorted((DATA / "backtest" / "5minute").glob(f"*/{year}.json.gz")):
            try:
                body = json.loads(gz.open(path, "rt", encoding="utf-8").read())
            except (OSError, ValueError):
                continue
            symbol = path.parent.name
            rows += [{"symbol": symbol, "ts": str(c[0]), "open": c[1], "high": c[2], "low": c[3], "close": c[4],
                      "volume": c[5] if len(c) > 5 else None, "oi": c[6] if len(c) > 6 else None}
                     for c in body.get("candles") or []]
        if rows:
            files.append({"dataset": "bars_5m", "year": year, **_write(sanitize(pd.DataFrame(rows)), tmp / "bars_5m" / f"year={year}.parquet")})
    day_rows = []
    for folder in (DATA / "universe" / "day",):
        for path in sorted(folder.glob("*.json")):
            body = json.loads(path.read_text(encoding="utf-8"))
            day_rows += [{"symbol": body.get("symbol") or path.stem, "ts": str(c[0]), "open": c[1], "high": c[2], "low": c[3],
                          "close": c[4], "volume": c[5] if len(c) > 5 else None, "oi": c[6] if len(c) > 6 else None}
                         for c in body.get("candles") or []]
    if day_rows:
        files.append({"dataset": "bars_day", **_write(sanitize(pd.DataFrame(day_rows), intraday=False), tmp / "bars_day" / "all.parquet")})
    by_month: dict[str, list] = {}
    for path in sorted((DATA / "minute_history" / "minute").glob("*.json")):
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        symbol = body.get("symbol") or path.stem
        for c in body.get("candles") or []:
            by_month.setdefault(str(c[0])[:7], []).append({"symbol": symbol, "ts": str(c[0]), "open": c[1], "high": c[2],
                                                           "low": c[3], "close": c[4], "volume": c[5] if len(c) > 5 else None,
                                                           "oi": c[6] if len(c) > 6 else None})
    for month, rows in sorted(by_month.items()):
        files.append({"dataset": "bars_1m", "month": month, **_write(sanitize(pd.DataFrame(rows)), tmp / "bars_1m" / f"month={month}.parquet")})
    manifest = {"schema": SCHEMA, "base": True, "generated_at": datetime.now(timezone.utc).isoformat(), "files": files,
                "basis": "History already downloaded from Kite (backtest 5-minute bars by year, daily bars, 1-minute bars by "
                         "month); sanitized: duplicates dropped, sorted, outside 09:15-15:30 dropped, flat zero-volume bars "
                         "flagged suspect; prices unchanged"}
    tmp.mkdir(parents=True, exist_ok=True)
    (tmp / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    shutil.rmtree(base, ignore_errors=True)
    tmp.rename(base)
    return manifest


# --- T-3302: the reduced raw day and the D: copy of the original raw files ----------------------------------------------
def reduced_datasets(market_minds: Path, day: str) -> dict:
    """{archive dataset: [file]} of the live raw day's verified reduced copy (collector.raw_retention), or {}."""
    from collector.raw_retention import ARCHIVE_DATASETS, FILES, REDUCED_DIR, read_reduced
    if not read_reduced(market_minds, date.fromisoformat(day)):
        return {}
    folder = market_minds / "raw" / f"date={day}" / REDUCED_DIR
    return {ARCHIVE_DATASETS[name]: [folder / FILES[name]] for name in FILES if (folder / FILES[name]).is_file()}


def _write_manifest(folder: Path, manifest: dict) -> None:
    """A changed manifest: written atomically, and the receipt goes (it named the old manifest); Mirror-Archive.ps1
    copies the day again (robocopy /E adds files, never deletes one on the external drive) and writes a new receipt."""
    from shared.contracts.archive_copy import RECEIPT
    tmp = folder / "manifest.json.tmp"
    tmp.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    (folder / RECEIPT).unlink(missing_ok=True)
    os.replace(tmp, folder / "manifest.json")


def add_reduced(day: str, outbox: Path = OUTBOX, market_minds: Path | None = None) -> list[str]:
    """Add the live raw day's reduced copy to an archived day (its other datasets untouched): each reduced file is
    copied, re-hashed against the reduced record and listed in the manifest. Returns the datasets added."""
    from collector.raw_retention import REDUCED_DIR, read_reduced
    market_minds = market_minds or DATA / "market_minds"
    folder = outbox / f"date={day}"
    record = read_reduced(market_minds, date.fromisoformat(day))
    if not record or not (folder / "manifest.json").is_file():
        return []
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    held = {f.get("dataset"): f for f in manifest.get("files") or [] if isinstance(f, dict)}
    added = []
    for name, entry in sorted((record.get("files") or {}).items()):
        dataset = entry["dataset"]
        if (held.get(dataset) or {}).get("sha256") == entry["sha256"]:
            continue
        src = market_minds / "raw" / f"date={day}" / REDUCED_DIR / entry["file"]
        target = folder / dataset / entry["file"]
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        shutil.copyfile(src, tmp)
        if _sha256(tmp) != entry["sha256"]:
            tmp.unlink()
            raise ValueError(f"{day}: the reduced {name} file does not match its checksum")
        os.replace(tmp, target)
        manifest["files"] = [f for f in manifest.get("files") or [] if f.get("dataset") != dataset]
        manifest["files"].append({"dataset": dataset, "file": f"{dataset}/{entry['file']}", "rows": entry["rows"],
                                  "bytes": target.stat().st_size, "sha256": entry["sha256"]})
        added.append(dataset)
    if added:
        _write_manifest(folder, manifest)
    return added


def retire_raw(day: str, outbox: Path = OUTBOX, market_minds: Path | None = None) -> int:
    """T-3302: the D: copy of a day's ORIGINAL raw files goes once its external-drive receipt verifies the manifest that
    lists them, so the external drive holds the originals checked against their SHA-256. Their entries move to
    ``external_only`` (kept with rows and SHA-256, read by the live retention check); the files stay on the external
    drive. Returns the files removed. Storage audit 16 Nov 2026 (P4, lead): it no longer waits for the reduced copy, but
    (review 17 Nov, A1) still waits until the day's live originals are gone (keep_raw_sessions, 3 sessions)."""
    from shared.contracts.archive_copy import RECEIPT, mirrored_blocker
    market_minds = market_minds or DATA / "market_minds"
    folder = outbox / f"date={day}"
    # review 17 Nov 2026 (A1): never while the live originals of that day exist: retiring rewrites the manifest and the
    # next receipt is then the only proof the external copy holds them, so D: keeps one copy until the live ones go
    if list((market_minds / "raw" / f"date={day}").glob("raw-*.parquet")):
        return 0
    try:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    files = [f for f in manifest.get("files") or [] if isinstance(f, dict)]
    raw = [f for f in files if f.get("dataset") == "raw_ticks"]
    if not raw or mirrored_blocker(folder, manifest):
        return 0
    receipt = json.loads((folder / RECEIPT).read_text(encoding="utf-8-sig"))
    at = datetime.now(timezone.utc).isoformat()
    manifest["files"] = [f for f in files if f.get("dataset") != "raw_ticks"]
    manifest["external_only"] = [*(manifest.get("external_only") or []),
                                 *({**f, "retired_at": at, "verified_by_receipt": receipt.get("manifest_sha256")}
                                   for f in raw)]
    _write_manifest(folder, manifest)
    for f in raw:
        (folder / f["file"]).unlink(missing_ok=True)
    return len(raw)


def reduced_pass(outbox: Path = OUTBOX, market_minds: Path | None = None) -> dict:
    """Every live raw day with a reduced copy: add it to its archive day, then retire the D: originals when allowed."""
    from collector.raw_retention import REDUCED_DIR, raw_days
    market_minds = market_minds or DATA / "market_minds"
    out: dict = {"added": {}, "retired": {}, "errors": []}
    for day in raw_days(market_minds):
        iso = day.isoformat()
        if not (market_minds / "raw" / f"date={iso}" / REDUCED_DIR).is_dir():
            continue
        try:
            added = add_reduced(iso, outbox, market_minds)
            if added:
                out["added"][iso] = added
            gone = retire_raw(iso, outbox, market_minds)
            if gone:
                out["retired"][iso] = gone
        except Exception as exc:
            out["errors"].append(f"{iso}: {type(exc).__name__}: {str(exc)[:160]}")
    # P4 (16 Nov 2026): every archive day whose originals have their verified external copy, reduced or not
    for folder in sorted(outbox.glob("date=*")) if outbox.is_dir() else []:
        iso = folder.name.split("=", 1)[1]
        if iso in out["retired"]:
            continue
        try:
            gone = retire_raw(iso, outbox, market_minds)
            if gone:
                out["retired"][iso] = gone
        except Exception as exc:
            out["errors"].append(f"{iso}: {type(exc).__name__}: {str(exc)[:160]}")
    return out


def trading_days(since: date, until: date) -> list[str]:
    import shared.session
    out, d = [], since
    while d <= until:
        try:   # the one session owner; an unreadable or unverified day counts as trading (fail closed)
            answer = shared.session.load().is_trading_day(d)
        except Exception:   # noqa: BLE001 - unreadable calendar: None, as ideas.ideas.ban_gate.trading_day answers
            answer = None
        if answer is not False:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def off_session_tick_days(market_minds: Path, outbox: Path, until: date) -> list[str]:
    """Days up to ``until`` that are not a session (shared.session.may_be_session: a weekend or a holiday) yet hold
    recorded ticks in the live store and have no archive day. Owner log Sat 14 Nov 2026: Sat 17 Oct and the 20 Oct
    holiday held ticks from before the stream kept to market time (stream_due, 24 Oct: Kite sends a snapshot tick on
    subscribe, filed under the calendar day), and the trading-day walk never archived them, so the collector's tick
    prune kept them for good (no archive, no E: copy). Archived the normal way, Mirror-Archive.ps1 copies them to E:
    and the prune may then remove them; nothing is deleted here."""
    import shared.session
    base = market_minds / "ticks"
    held = sorted({p.name.split("=", 1)[1] for p in base.glob("symbol=*/date=*") if p.is_dir()}) if base.is_dir() else []
    out = []
    for iso in held:
        try:
            day = date.fromisoformat(iso)
        except ValueError:
            continue
        if day > until or (outbox / f"date={iso}" / "manifest.json").is_file():
            continue
        if not shared.session.may_be_session(day):
            out.append(iso)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--date", help="one IST session YYYY-MM-DD (default: the latest trading day up to today)")
    parser.add_argument("--since", help="every trading day from this date to today")
    parser.add_argument("--outbox", type=Path, default=OUTBOX)
    parser.add_argument("--base", action="store_true", help="the history already held, once (sanitized)")
    args = parser.parse_args(argv)
    if args.base:
        manifest = write_base(args.outbox)
        print(f"base: {len(manifest['files'])} files, {sum(f['rows'] for f in manifest['files']):,} rows")
        return 0
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    if args.since:
        days = trading_days(date.fromisoformat(args.since), today)
    elif args.date:
        days = [date.fromisoformat(args.date).isoformat()]
    else:
        days = trading_days(today - timedelta(days=10), today)[-1:]
    # the off-session tick days the trading-day walk never reaches (each once: then it has a manifest). T-3824: also on
    # the nightly batch's --date {session} run (the only production path), up to that day, never a later one
    until = min(date.fromisoformat(args.date), today) if args.date else today
    days = sorted(set(days) | set(off_session_tick_days(DATA / "market_minds", args.outbox, until)))
    failed, lost, unavailable = [], [], []
    for day in days:
        # Batch 2 review: an unreadable idea database never stops the day's archive from being written
        expiring, why = expiring_for_day(day)
        manifest = write_day(day, args.outbox, expiring=expiring, expiring_unavailable=why)
        kept = [f"{f['dataset']} {f['rows']}" for f in manifest["files"] if f.get("rows")]
        print(f"{day}: {len(kept)} datasets ({', '.join(kept)}); core {'OK' if manifest['core_ok'] else 'EMPTY'}")
        if not manifest["core_ok"]:
            failed.append(day)
        if why:
            unavailable.append(f"{day}: {why}")
        missing = manifest["expiring_contracts"]["missing"]
        if missing:   # T-1743: Kite keeps no history of an expired contract: these sessions are lost for good
            lost.append(f"{day}: {', '.join(missing[:10])}{' ...' if len(missing) > 10 else ''}")
    # T-3302: the reduced raw days go into their archive days; the D: originals retire behind the receipt
    passed = reduced_pass(args.outbox)
    if passed["added"] or passed["retired"]:
        print(f"reduced raw days: added {passed['added']}, D: originals retired {passed['retired']}")
    # T-1066 (live 19 Oct 05:46: the scheduler logged "exited 0 but reported no result"): the batch runner's
    # require_output needs the job's own result record; one archived day with core data counts as produced
    from shared.contracts.batch_result import report
    produced = len(days) - len(failed)
    reduced_errors = passed["errors"]
    if failed or lost or unavailable or reduced_errors:
        detail = "; ".join(
            ([f"FAILED: no core market data recorded for {', '.join(failed)} (bars_1m and ticks both empty)"]
             if failed else [])
            + ([f"FAILED: expiring contracts of open ideas could not be checked (idea database unreadable; the day "
                f"was archived) - {'; '.join(unavailable)}"] if unavailable else [])
            + ([f"FAILED: expiring contracts of open ideas not archived (no Kite bars, quotes or ticks; Kite keeps no "
                f"expired history) - {'; '.join(lost)}"] if lost else [])
            + ([f"FAILED: reduced raw days not added to the archive - {'; '.join(reduced_errors)}"]
               if reduced_errors else []))
        report(produced, produced, len(days), detail=detail)
        print(detail, file=sys.stderr)
        # a retry can help an empty core or a locked idea database; a lost expired contract it cannot bring back
        return 1 if failed or unavailable or reduced_errors else EXIT_UNRECOVERABLE
    report(produced, produced, len(days), detail=f"archived {produced} session(s) to {args.outbox}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
