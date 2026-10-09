"""Archive-before-prune for operational data (T-251, R-077, ADR-4).

Nothing is deleted from a hot store before its rows/files are written to a compressed file, a sha256 sidecar
exists, and the file has been re-read and matched against what is about to be deleted. Idempotent: re-running
finds nothing new (or only late arrivals, which go to a numbered second file for that day).

Layout (default root /var/lib/mia/archive, configurable in mia/config/logging.yaml):
    <root>/<yyyy>/<mm>/ops-events-<yyyy-mm-dd>[.N].jsonl.gz     (+ .sha256)
    <root>/<yyyy>/<mm>/ops-reports-<yyyy-mm-dd>[.N].jsonl.gz    (+ .sha256)
    <root>/<yyyy>/<mm>/incidents-<yyyy-mm-dd>[.N].tar.gz        (+ .sha256)
Pure standard library; usable from the Orchestrator and from scripts run as root.
"""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import re
import tarfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path


class ArchiveError(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for block in iter(lambda: fh.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def month_dir(root: Path, day: str) -> Path:
    return Path(root) / day[:4] / day[5:7]


def _free_name(folder: Path, stem: str, suffix: str) -> Path:
    candidate, n = folder / f'{stem}{suffix}', 1
    while candidate.exists():
        n += 1
        candidate = folder / f'{stem}.{n}{suffix}'
    return candidate


def _write_sidecar(path: Path) -> str:
    digest = sha256_file(path)
    Path(str(path) + '.sha256').write_text(f'{digest}  {path.name}\n', encoding='utf-8')
    return digest


def verify_file(path: Path) -> bool:
    """True when the sidecar exists and matches the file's content."""
    try:
        recorded = Path(str(path) + '.sha256').read_text(encoding='utf-8').split()[0]
        return recorded == sha256_file(path)
    except (OSError, IndexError):
        return False


def _fsync_rename(tmp: Path, final: Path) -> None:
    with open(tmp, 'rb+') as fh:
        os.fsync(fh.fileno())
    os.replace(tmp, final)


def _read_keys(path: Path, key: str) -> set[str] | None:
    """Keys stored in an archive file, or None when the file does not verify (then it counts as not archived)."""
    if not verify_file(path):
        return None
    keys = set()
    with gzip.open(path, 'rt', encoding='utf-8') as fh:
        for line in fh:
            keys.add(str(json.loads(line)['row'][key]))
    return keys


def archive_table_days(connect, table: str, ts_col: str, key_col: str, keep_days: int, root: Path, prefix: str,
                       now: datetime | None = None, delete_connect=None) -> dict:
    """Archive then delete every complete UTC day older than `keep_days` of `table`.

    `connect` returns a context-managed sqlite3 connection (Repository.connect); `delete_connect` (default: connect)
    is used for the DELETE only (T-567: the evidence store lifts its no-delete trigger there). Rows are deleted by key and only
    for keys proven present in a verified file. Returns {'days': {...}, 'archived_rows': n, 'pruned_rows': n,
    'errors': [...]}; on any error for a day that day is left untouched and the others continue."""
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=int(keep_days))).date().isoformat()   # days strictly before this are complete
    out = {'cutoff_day': cutoff, 'days': {}, 'archived_rows': 0, 'pruned_rows': 0, 'errors': []}
    with connect() as conn:
        days = [r[0] for r in conn.execute(
            f'SELECT DISTINCT substr({ts_col},1,10) FROM {table} WHERE {ts_col} < ? ORDER BY 1', (cutoff,))]
    for day in days:
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day or ''):
            out['errors'].append(f'{table}: unparseable day {day!r}; rows kept')
            continue
        try:
            result = _archive_one_day(connect, table, ts_col, key_col, day, Path(root), prefix, delete_connect or connect)
        except Exception as exc:   # never prune after a failure; report and carry on with the other days
            out['errors'].append(f'{table} {day}: {type(exc).__name__}: {exc}')
            continue
        out['days'][day] = result
        out['archived_rows'] += result['archived']
        out['pruned_rows'] += result['pruned']
    return out


def _archive_one_day(connect, table, ts_col, key_col, day, root, prefix, delete_connect=None) -> dict:
    nxt = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    folder = month_dir(root, day)
    folder.mkdir(parents=True, exist_ok=True)
    already: set[str] = set()
    for existing in sorted(folder.glob(f'{prefix}-{day}*.jsonl.gz')):
        keys = _read_keys(existing, key_col)
        if keys:
            already |= keys
    with connect() as conn:
        cur = conn.execute(f'SELECT * FROM {table} WHERE {ts_col} >= ? AND {ts_col} < ? ORDER BY {ts_col}', (day, nxt))
        names = [d[0] for d in cur.description]
        rows = [dict(zip(names, r)) for r in cur.fetchall()]
    fresh = [r for r in rows if str(r[key_col]) not in already]
    written: Path | None = None
    if fresh:
        final = _free_name(folder, f'{prefix}-{day}', '.jsonl.gz')
        tmp = final.with_name(final.name + '.tmp')
        with open(tmp, 'wb') as raw, gzip.GzipFile(fileobj=raw, mode='wb', mtime=0, compresslevel=6) as gz:
            for r in fresh:
                gz.write((json.dumps({'row': r}, ensure_ascii=False, default=str, separators=(',', ':')) + '\n').encode())
        _fsync_rename(tmp, final)
        _write_sidecar(final)
        # Verification: re-read the file and require every key we are about to delete.
        keys = _read_keys(final, key_col)
        if keys is None or not {str(r[key_col]) for r in fresh} <= keys or len(keys) != len(fresh):
            final.unlink(missing_ok=True)
            Path(str(final) + '.sha256').unlink(missing_ok=True)
            raise ArchiveError('verification of the written file failed; nothing pruned')
        written = final
    deletable = [str(r[key_col]) for r in rows]
    pruned = 0
    with (delete_connect or connect)() as conn:
        for i in range(0, len(deletable), 500):
            chunk = deletable[i:i + 500]
            cur = conn.execute(f'DELETE FROM {table} WHERE {key_col} IN ({",".join("?" * len(chunk))})', chunk)
            pruned += cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
    return {'archived': len(fresh), 'already_archived': len(rows) - len(fresh), 'pruned': pruned,
            'file': str(written) if written else None}


# ── incident (and other small) files ─────────────────────────────────────────
_NAME_DAY = re.compile(r'^(\d{4})(\d{2})(\d{2})-')


def _file_day(path: Path) -> str:
    m = _NAME_DAY.match(path.name)
    if m:
        return '-'.join(m.groups())
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).date().isoformat()


def archive_files(folder: Path, pattern: str, keep_days: int, root: Path, prefix: str,
                  now: datetime | None = None) -> dict:
    """Archive then delete files older than keep_days, one tar.gz per day. Originals are removed only after the
    tarball verifies (sidecar sha256 + every member re-read and compared with the original's sha256)."""
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=int(keep_days))).date().isoformat()
    out = {'cutoff_day': cutoff, 'days': {}, 'archived_files': 0, 'pruned_files': 0, 'errors': []}
    by_day: dict[str, list[Path]] = {}
    for p in sorted(Path(folder).glob(pattern)):
        if p.is_file() and not p.is_symlink() and _file_day(p) < cutoff:
            by_day.setdefault(_file_day(p), []).append(p)
    for day, files in sorted(by_day.items()):
        try:
            target_dir = month_dir(Path(root), day)
            target_dir.mkdir(parents=True, exist_ok=True)
            final = _free_name(target_dir, f'{prefix}-{day}', '.tar.gz')
            tmp = final.with_name(final.name + '.tmp')
            expected = {p.name: sha256_file(p) for p in files}
            with tarfile.open(tmp, 'w:gz') as tar:
                for p in files:
                    info = tar.gettarinfo(str(p), arcname=p.name)
                    info.uid = info.gid = 0
                    info.uname = info.gname = ''
                    with open(p, 'rb') as fh:
                        tar.addfile(info, fh)
            _fsync_rename(tmp, final)
            _write_sidecar(final)
            with tarfile.open(final, 'r:gz') as tar:
                seen = {m.name: hashlib.sha256(tar.extractfile(m).read()).hexdigest() for m in tar.getmembers() if m.isfile()}
            if seen != expected or not verify_file(final):
                final.unlink(missing_ok=True)
                Path(str(final) + '.sha256').unlink(missing_ok=True)
                raise ArchiveError('verification failed; originals kept')
            for p in files:
                p.unlink()
            out['days'][day] = {'file': str(final), 'files': len(files)}
            out['archived_files'] += len(files)
            out['pruned_files'] += len(files)
        except Exception as exc:
            out['errors'].append(f'{prefix} {day}: {type(exc).__name__}: {exc}')
    return out


def archive_operations(repository, root: Path, events_days: int, reports_days: int, now: datetime | None = None) -> dict:
    """Archive-before-prune for the Operations collector tables. `repository` is anything with connect(): since T-567
    the Orchestrator passes its observability store (orchestrator-observability.sqlite3), not the trading database."""
    ev = archive_table_days(repository.connect, 'operational_events', 'timestamp', 'event_id', events_days, root,
                            'ops-events', now)
    rp = archive_table_days(repository.connect, 'operational_reports', 'captured_at', 'captured_at', reports_days,
                            root, 'ops-reports', now)
    return {'events': ev, 'reports': rp, 'errors': ev['errors'] + rp['errors']}


def disk_free_gb(path: Path) -> float | None:
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        st = os.statvfs(p)
        return st.f_bavail * st.f_frsize / 1e9
    except (OSError, AttributeError):
        try:
            import shutil
            return shutil.disk_usage(p).free / 1e9
        except OSError:
            return None
