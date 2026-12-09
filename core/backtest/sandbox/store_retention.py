"""DB audit 17 Nov 2026: retention RULES (not one-off deletes) for two stores that only ever grew, run by the after-close
job run_retention (backtest.sandbox.run_retention night), only behind a verified external-drive copy.

* Old gate-store config versions (replay-data ``backtest/gate.sqlite3``): 50 versions x ~29.5k cells, ~350 MB of the
  380 MB file on the 16 Nov copy, ~10 MB more per new version, never removed. Kept always: the newest
  ``gate_versions.keep_newest`` versions (by their newest run), the version the code computes now, a version with a run
  still RUNNING, and every version a certification, an approval action or a go-live press names (the live families'
  and certified results' evidence). Only the cells and example trades of the other versions go; every run row stays.
  After rows were removed, shared.observability.compaction gives the space back (VACUUM, then incremental).
* Migration backups (the ``VACUUM INTO`` copy each database upgrade takes, ``<db folder>/backups/*.bak``,
  shared.observability.sqlite_migrations): 2.3 GB on 16 Nov with no rule. Kept always: the newest
  ``migration_backups.keep_newest`` copies of each database and every copy younger than ``keep_days``. Reached: only
  the folders the jobs container may write (jobs-state, replay-data, insight-data-state).

* One-off folders (owner 9 Dec 2026: "clean up and remove what is not used or required"): a folder nothing reads, named
  in ``one_off_folders.folders`` (the 8 Nov replay investigation ``replay-check/``, 3.5 GB), is packed whole as
  ``one-off=<folder>/`` and removed on the same terms as a migration copy.

Both are DATA (results and copies of databases), so the owner rule of 6 Nov 2026 applies: the same mechanism as the run
folders (run_retention, shared.contracts.archive_copy): what would go is packed into the archive outbox
(``gate-versions=<version>/``, ``migration-backup=<id>/``: gzip files plus manifest.json with each file's SHA-256 and
the original's), Mirror-Archive.ps1 copies it to E: and writes its receipt, and only a later night with that receipt
verified, and the live rows or file still exactly what was packed, removes it on D:. No receipt, a changed row or file,
or no outbox = nothing is removed (the reason is in the night's output). Settings: core/config/storage_retention.yaml
(settings registry storage.*, owner review pending; both rules off until then). No Kite, no network, never an order.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from shared.contracts import archive_copy

SETTINGS_FILE = Path(__file__).resolve().parents[2] / "config" / "storage_retention.yaml"
PACKAGE_SCHEMA = "mm.store_archive.v1"
GATE_KIND, BACKUP_KIND, ONE_OFF_KIND = "gate-versions", "migration-backup", "one-off"
MAX_WAITING_PACKAGES = 5   # packages of these kinds waiting for the external drive: stop packing (each is more on D:)
GZIP_LEVEL = 6
BACKUP_ROOTS_ENV = ("MIA_JOBS_STATE_DIR", "MIA_BACKTEST_DATA_DIR", "INSIGHT_DATA_CACHE")   # writable in the jobs container
GATE_TABLES = (("cells", "symbol, family, side, regime_key, layer"), ("sample_trades", "family, side, kind, rank"))


def load_settings(path: Path = SETTINGS_FILE) -> dict:
    """The rules' settings; a missing or malformed value raises (no rule runs on a guessed bound)."""
    import yaml
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    gate, backups, compaction = data["gate_versions"], data["migration_backups"], data["compaction"]
    for block, keys in ((gate, ("keep_newest",)), (backups, ("keep_newest", "keep_days"))):
        if not isinstance(block.get("enabled"), bool):
            raise ValueError(f"{path}: enabled must be true or false")
        for key in keys:
            if not isinstance(block.get(key), int) or isinstance(block.get(key), bool) or block[key] < 1:
                raise ValueError(f"{path}: {key} must be a whole number of at least 1")
    if not float(compaction["min_free_mb"]) > 0 or not 0 < float(compaction["min_free_ratio"]) <= 1:
        raise ValueError(f"{path}: compaction thresholds out of range")
    one_off = data["one_off_folders"]
    if not isinstance(one_off.get("enabled"), bool) or not all(isinstance(f, str) and f and "/" not in f and f != ".."
                                                              for f in one_off.get("folders") or []):
        raise ValueError(f"{path}: one_off_folders needs enabled true/false and plain folder names")
    return data


def _write_json(path: Path, body: dict) -> None:
    path.write_text(json.dumps(body, indent=2, sort_keys=True), encoding="utf-8")


def _read_json(path: Path) -> dict | None:
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return body if isinstance(body, dict) else None


def _waiting(outbox: Path) -> int:
    return sum(1 for p in outbox.glob("*=*") if p.name.split("=", 1)[0] in (GATE_KIND, BACKUP_KIND, ONE_OFF_KIND)
               and not (p / archive_copy.RECEIPT).is_file())


def _pack(outbox: Path, name: str, kind: str, now: datetime, items: list[tuple[str, bytes | Path]], **about) -> Path:
    """One package: each item (stored name, raw bytes or a file) gzip-compressed, plus manifest.json. Built hidden and
    renamed when complete (the mirror never sees half a package)."""
    final = outbox / name
    tmp = outbox / f".{name}.partial"
    if tmp.exists():
        shutil.rmtree(tmp)
    (tmp / "files").mkdir(parents=True)
    entries = []
    for stored, source in items:
        out = tmp / "files" / f"{stored}.gz"
        out.parent.mkdir(parents=True, exist_ok=True)   # a folder's files keep their sub-folders
        with open(out, "wb") as dst, gzip.GzipFile(filename="", mode="wb", fileobj=dst, compresslevel=GZIP_LEVEL,
                                                   mtime=0) as gz:
            if isinstance(source, bytes):
                gz.write(source)
                raw_sha, raw_bytes = hashlib.sha256(source).hexdigest(), len(source)
            else:
                with open(source, "rb") as fh:
                    shutil.copyfileobj(fh, gz, 1 << 20)
                raw_sha, raw_bytes = archive_copy.sha256_file(source), source.stat().st_size
        entries.append({"file": f"files/{stored}.gz", "path": stored, "sha256": archive_copy.sha256_file(out),
                        "bytes": out.stat().st_size, "raw_sha256": raw_sha, "raw_bytes": raw_bytes})
    _write_json(tmp / "manifest.json", {"schema": PACKAGE_SCHEMA, "kind": kind, "created_at": now.isoformat(),
                                        "files": entries, **about})
    if final.exists():
        shutil.rmtree(final)   # an older package without a receipt (the callers check that first)
    os.replace(tmp, final)
    return final


def _decide(pkg: Path, raw: dict[str, str]) -> tuple[str, str | None]:
    """("pack" | "waiting" | "remove", reason) for a package of what is live now (``raw``: stored name -> SHA-256)."""
    manifest = _read_json(pkg / "manifest.json")
    if manifest is None:
        return "pack", None
    blocker = archive_copy.mirrored_blocker(pkg, manifest)
    packed = {e.get("path"): e.get("raw_sha256") for e in manifest.get("files") or [] if isinstance(e, dict)}
    if packed != raw:
        if blocker is not None:
            return "pack", "changed after it was packed; packed again"
        return "kept", "differs from its external-drive copy; kept"
    if blocker is not None:
        return "waiting", blocker
    return "remove", None


# ── gate-store config versions ────────────────────────────────────────────────────────────────────────────────────────

def gate_plan(conn, keep_newest: int, current: str) -> tuple[list[str], set[str]]:
    """(every version holding cells, newest first; the versions kept)."""
    held = [r[0] for r in conn.execute("SELECT DISTINCT config_version FROM cells")]
    newest = {r[0]: r[1] or "" for r in conn.execute(
        "SELECT config_version, MAX(COALESCE(finished_at, started_at)) FROM runs GROUP BY config_version")}
    order = sorted(held, key=lambda v: (newest.get(v, ""), v), reverse=True)
    keep = set(order[:keep_newest]) | {current}
    keep |= {r[0] for r in conn.execute("SELECT config_version FROM runs WHERE status = 'RUNNING'")}
    for table in ("certifications", "approval_actions", "go_live_presses"):
        keep |= {r[0] for r in conn.execute(f"SELECT DISTINCT config_version FROM {table} WHERE config_version IS NOT NULL")}
    return order, keep


def _version_rows(conn, version: str) -> dict[str, bytes]:
    """Every row of the version in each table, one JSON object per line in primary-key order (the packed bytes)."""
    out = {}
    for table, order in GATE_TABLES:
        rows = conn.execute(f"SELECT * FROM {table} WHERE config_version = ? ORDER BY {order}", (version,))
        out[f"{table}.jsonl"] = "".join(json.dumps(dict(r), sort_keys=True) + "\n" for r in rows).encode("utf-8")
    return out


def gate_night(store_path: Path, outbox: Path, now: datetime, settings: dict, current: str, *,
               budget: int) -> tuple[list[dict], int]:
    """One pass over the gate store's versions; (rows, packages packed). Removes only behind a verified receipt."""
    from backtest.core.gate_store import GateStore
    store = GateStore(store_path)
    out, packed = [], 0
    with store.connect() as conn:
        order, keep = gate_plan(conn, int(settings["keep_newest"]), current)
    for version in order:
        if version in keep:
            continue
        pkg = outbox / f"{GATE_KIND}={version}"
        with store.connect() as conn:
            rows = _version_rows(conn, version)
        action, reason = _decide(pkg, {k: hashlib.sha256(v).hexdigest() for k, v in rows.items()})
        row = {"version": version}
        if action == "pack":
            if packed >= budget:
                out.append({**row, "action": "kept", "reason": "packages already wait for the external drive copy"})
                continue
            _pack(outbox, pkg.name, GATE_KIND, now, list(rows.items()), config_version=version)
            packed += 1
            out.append({**row, "action": "packed", "reason": reason or "packed into the archive outbox; removed after "
                                                                      "its verified external-drive copy"})
        elif action == "remove":
            with store.connect() as conn:
                removed = sum(conn.execute(f"DELETE FROM {table} WHERE config_version = ?", (version,)).rowcount
                              for table, _ in GATE_TABLES)
            shutil.rmtree(pkg)   # D:'s package: its copy on the external drive is verified
            out.append({**row, "action": "removed", "rows": removed})
        else:
            out.append({**row, "action": action, "reason": reason})
    return out, packed


# ── migration backups ─────────────────────────────────────────────────────────────────────────────────────────────────

def backup_roots() -> list[Path]:
    roots = [Path(v) for v in (os.getenv(name, "").strip() for name in BACKUP_ROOTS_ENV) if v]
    return [r for r in roots if r.is_dir()]


def backup_files(roots: list[Path]) -> dict[tuple[str, str], list[Path]]:
    """(backups folder, database name) -> its copies (``<db>.v<N>.<stamp>.bak``), in each root and one level below."""
    out: dict[tuple[str, str], list[Path]] = {}
    for root in roots:
        for folder in [root / "backups", *(p / "backups" for p in root.iterdir() if p.is_dir())]:
            if not folder.is_dir():
                continue
            for path in folder.glob("*.bak"):
                if path.is_file() and ".v" in path.name:
                    out.setdefault((str(folder), path.name.split(".v", 1)[0]), []).append(path)
    return out


def backup_candidates(copies: list[Path], keep_newest: int, keep_days: int, now: datetime) -> list[Path]:
    """The copies the rule may remove: never the newest keep_newest, never one younger than keep_days."""
    newest_first = sorted(copies, key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
    cutoff = (now - timedelta(days=keep_days)).timestamp()
    return [p for p in newest_first[keep_newest:] if p.stat().st_mtime < cutoff]


def backups_night(roots: list[Path], outbox: Path, now: datetime, settings: dict, *, budget: int) -> tuple[list[dict], int]:
    out, packed = [], 0
    for (folder, _db), copies in sorted(backup_files(roots).items()):
        for path in backup_candidates(copies, int(settings["keep_newest"]), int(settings["keep_days"]), now):
            ident = f"{hashlib.sha256(folder.encode()).hexdigest()[:10]}-{path.name}"
            pkg = outbox / f"{BACKUP_KIND}={ident}"
            row = {"file": str(path)}
            action, reason = _decide(pkg, {path.name: archive_copy.sha256_file(path)})
            if action == "pack":
                if packed >= budget:
                    out.append({**row, "action": "kept", "reason": "packages already wait for the external drive copy"})
                    continue
                _pack(outbox, pkg.name, BACKUP_KIND, now, [(path.name, path)], source=str(path))
                packed += 1
                out.append({**row, "action": "packed", "reason": reason or "packed into the archive outbox; removed "
                                                                          "after its verified external-drive copy"})
            elif action == "remove":
                path.unlink()
                shutil.rmtree(pkg)
                out.append({**row, "action": "removed"})
            else:
                out.append({**row, "action": action, "reason": reason})
    return out, packed


def one_off_night(roots: list[Path], outbox: Path, now: datetime, settings: dict, *, budget: int) -> list[dict]:
    """The named one-off folders found in a root: packed whole, removed only behind the verified external copy."""
    out, packed = [], 0
    for name in settings["folders"]:
        for folder in (r / name for r in roots if (r / name).is_dir()):
            files = sorted(p for p in folder.rglob("*") if p.is_file())
            pkg = outbox / f"{ONE_OFF_KIND}={name}"
            row = {"folder": str(folder)}
            action, reason = _decide(pkg, {p.relative_to(folder).as_posix(): archive_copy.sha256_file(p) for p in files})
            if action == "pack":
                if packed >= budget:
                    out.append({**row, "action": "kept", "reason": "packages already wait for the external drive copy"})
                    continue
                _pack(outbox, pkg.name, ONE_OFF_KIND, now, [(p.relative_to(folder).as_posix(), p) for p in files],
                      source=str(folder))
                packed += 1
                out.append({**row, "action": "packed", "reason": reason or "packed into the archive outbox; removed "
                                                                          "after its verified external-drive copy"})
            elif action == "remove":
                shutil.rmtree(folder)
                shutil.rmtree(pkg)
                out.append({**row, "action": "removed", "files": len(files)})
            else:
                out.append({**row, "action": action, "reason": reason})
    return out


# ── the night ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _gate_store_path() -> Path | None:
    from backtest.core import data_root, gate_store, load_config
    config = load_config()
    root = data_root(config)
    return gate_store.store_path(root, config) if root is not None else None


def night(now: datetime | None = None, *, outbox: Path, settings: dict | None = None, store_path: Path | None = None,
          current: str | None = None, roots: list[Path] | None = None) -> dict:
    """{gate_versions: [...], migration_backups: [...], one_off_folders: [...], compaction: {...} | None, notes: [...]}."""
    now = now or datetime.now(timezone.utc)
    settings = settings or load_settings()
    result: dict = {"gate_versions": [], "migration_backups": [], "one_off_folders": [], "compaction": None, "notes": []}
    budget = MAX_WAITING_PACKAGES - _waiting(outbox)
    gate = settings["gate_versions"]
    if not gate["enabled"]:
        result["notes"].append("gate_versions is off (core/config/storage_retention.yaml): no gate version touched")
    else:
        path = store_path or _gate_store_path()
        try:
            if current is None:
                from backtest.core.gate_store import current_version
                current = current_version()
        except Exception as exc:  # noqa: BLE001 - no current version known: nothing is touched (fail safe)
            current = None
            result["notes"].append(f"the current gate version could not be computed ({type(exc).__name__}): "
                                   "no gate version touched")
        if current is not None and (path is None or not path.is_file()):
            result["notes"].append("no gate store file: no gate version touched")
        elif current is not None:
            rows, packed = gate_night(path, outbox, now, gate, current, budget=budget)
            budget -= packed
            result["gate_versions"] = rows
            if any(r["action"] == "removed" for r in rows):
                from shared.observability.compaction import compact
                limits = settings["compaction"]
                result["compaction"] = compact(path, path.parent / ".compact-tmp", float(limits["min_free_mb"]),
                                               float(limits["min_free_ratio"]))
    backups = settings["migration_backups"]
    if not backups["enabled"]:
        result["notes"].append("migration_backups is off (core/config/storage_retention.yaml): no copy touched")
    else:
        rows, packed = backups_night(roots if roots is not None else backup_roots(), outbox, now, backups,
                                     budget=budget)
        budget -= packed
        result["migration_backups"] = rows
    one_off = settings.get("one_off_folders") or {"enabled": False}
    if not one_off["enabled"]:
        result["notes"].append("one_off_folders is off (core/config/storage_retention.yaml): no folder touched")
    else:
        result["one_off_folders"] = one_off_night(roots if roots is not None else backup_roots(), outbox, now, one_off,
                                                  budget=budget)
    return result
