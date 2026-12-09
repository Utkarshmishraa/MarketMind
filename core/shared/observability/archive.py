"""Archive-before-prune for operational data (T-251, R-077, ADR-4).

Nothing is deleted from a hot store before its rows/files are written to a compressed file, a sha256 sidecar
exists, and the file has been re-read and matched against what is about to be deleted. Idempotent: re-running
finds nothing new (or only late arrivals, which go to a numbered second file for that day).

Layout (default root /var/lib/core/orchestrator/archive, T-1630, configurable in core/config/logging.yaml):
    <root>/<yyyy>/<mm>/ops-events-<yyyy-mm-dd>[.N].jsonl.gz     (+ .sha256)
    <root>/<yyyy>/<mm>/ops-reports-<yyyy-mm-dd>[.N].jsonl.gz    (+ .sha256)
    <root>/<yyyy>/<mm>/decision-evidence-<yyyy-mm-dd>[.N].jsonl.gz (+ .sha256)
T-489: pruned raw Operations events are folded into one-minute aggregates in the DELETE's own transaction
(shared.observability.ops_minutes).
Pure standard library.
"""
from __future__ import annotations

import base64
import gzip
import json
import os
import re
import time
import zlib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from file_integrity import sha256_file


class ArchiveError(RuntimeError):
    pass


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
                       now: datetime | None = None, delete_connect=None, before_delete=None, batch_commit=False,
                       where: tuple[str, tuple] = ('', ())) -> dict:
    """Archive then delete every complete UTC day older than `keep_days` of `table`.

    T-4247: ``where`` = (SQL condition, params) limits the pass to those rows (the short window of the high-volume event
    kinds); the other rows of the same days wait for their own pass.

    `connect` returns a context-managed sqlite3 connection (Repository.connect); `delete_connect` (default: connect)
    is used for the DELETE only (T-567: the evidence store lifts its no-delete trigger there). Rows are deleted by key and only
    for keys proven present in a verified file. Returns {'days': {...}, 'archived_rows': n, 'pruned_rows': n,
    'errors': [...]}; on any error for a day that day is left untouched and the others continue.

    T-489: `before_delete(conn, keys)` runs on the delete connection, in the same transaction, just before each
    DELETE of exactly those keys (the one-minute fold of Operations events).

    T-4303: ``batch_commit`` commits after every chunk of DELETE_CHUNK keys (the fold and its delete stay one transaction
    per chunk) and pauses DELETE_PAUSE_S between chunks, so the telemetry writer's flush gets the write lock between them.
    A whole day in ONE transaction held it for seconds (live 21 Nov 06:13: 'flush took 4.0 s ... in write yes'). Default off:
    the evidence prune lifts its no-delete trigger inside its one transaction and must stay atomic."""
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=int(keep_days))).date().isoformat()   # days strictly before this are complete
    cond, cond_params = (f' AND ({where[0]})', tuple(where[1])) if where[0] else ('', ())
    out = {'cutoff_day': cutoff, 'days': {}, 'archived_rows': 0, 'pruned_rows': 0, 'errors': []}
    with connect() as conn:
        days = [r[0] for r in conn.execute(
            f'SELECT DISTINCT substr({ts_col},1,10) FROM {table} WHERE {ts_col} < ?{cond} ORDER BY 1',
            (cutoff, *cond_params))]
    for day in days:
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day or ''):
            out['errors'].append(f'{table}: unparseable day {day!r}; rows kept')
            continue
        try:
            result = _archive_one_day(connect, table, ts_col, key_col, day, Path(root), prefix, delete_connect or connect,
                                      before_delete, batch_commit, cond, cond_params)
        except Exception as exc:   # never prune after a failure; report and carry on with the other days
            out['errors'].append(f'{table} {day}: {type(exc).__name__}: {exc}')
            continue
        out['days'][day] = result
        out['archived_rows'] += result['archived']
        out['pruned_rows'] += result['pruned']
    return out


def _portable(value):
    """JSON-safe archive value. T-489: decision evidence is stored zlib-compressed (BLOB); the archive keeps writing
    the plain UTF-8 JSON text it always held, so archived rows read the same before and after compression. Any other
    binary value is written as {'base64': ...} (never Python's b'...' repr)."""
    if isinstance(value, (bytes, bytearray, memoryview)):
        data = bytes(value)
        try:
            return zlib.decompress(data).decode('utf-8')
        except (zlib.error, UnicodeDecodeError):
            return {'base64': base64.b64encode(data).decode('ascii')}
    return value


DELETE_CHUNK = 500
# T-4303: the pause between committed chunks (a throttle off the hot path, not a wait for a result): SQLite's busy handler
# polls with a back-off, so a writer waiting for the lock would otherwise lose to the next chunk's immediate re-lock.
DELETE_PAUSE_S = 0.02


def _archive_one_day(connect, table, ts_col, key_col, day, root, prefix, delete_connect=None, before_delete=None,
                     batch_commit=False, cond='', cond_params=()) -> dict:
    nxt = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    folder = month_dir(root, day)
    folder.mkdir(parents=True, exist_ok=True)
    already: set[str] = set()
    for existing in sorted(folder.glob(f'{prefix}-{day}*.jsonl.gz')):
        keys = _read_keys(existing, key_col)
        if keys:
            already |= keys
    with connect() as conn:
        cur = conn.execute(f'SELECT * FROM {table} WHERE {ts_col} >= ? AND {ts_col} < ?{cond} ORDER BY {ts_col}',
                           (day, nxt, *cond_params))
        names = [d[0] for d in cur.description]
        rows = [dict(zip(names, r)) for r in cur.fetchall()]
    fresh = [r for r in rows if str(r[key_col]) not in already]
    written: Path | None = None
    if fresh:
        final = _free_name(folder, f'{prefix}-{day}', '.jsonl.gz')
        tmp = final.with_name(final.name + '.tmp')
        with open(tmp, 'wb') as raw, gzip.GzipFile(fileobj=raw, mode='wb', mtime=0, compresslevel=6) as gz:
            for r in fresh:
                r = {k: _portable(v) for k, v in r.items()}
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
        for i in range(0, len(deletable), DELETE_CHUNK):
            chunk = deletable[i:i + DELETE_CHUNK]
            if before_delete is not None:
                before_delete(conn, chunk)
            cur = conn.execute(f'DELETE FROM {table} WHERE {key_col} IN ({",".join("?" * len(chunk))})', chunk)
            pruned += cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
            if batch_commit:
                conn.commit()
                if i + DELETE_CHUNK < len(deletable) and DELETE_PAUSE_S:
                    time.sleep(DELETE_PAUSE_S)
    return {'archived': len(fresh), 'already_archived': len(rows) - len(fresh), 'pruned': pruned,
            'file': str(written) if written else None}


def archive_operations(repository, root: Path, events_days: int, reports_days: int, now: datetime | None = None,
                      high_volume_events: tuple = (), high_volume_days: int | None = None) -> dict:
    """Archive-before-prune for the Operations collector tables. `repository` is anything with connect(): since T-567
    the Orchestrator passes its observability store (orchestrator-observability.sqlite3), not the trading database.

    T-489: every pruned raw event row is folded into operational_minutes in the DELETE's transaction. T-1204: the
    session-bundle gate is gone with the retired WSL session bundle; a day leaves the hot store only after its
    verified daily ops-events file holds it (the T-251 rule).

    T-4247: the high-volume event kinds (one row per Kite call or read, 560 k rows in 7 days) stay only
    `high_volume_days` in the hot store; every other kind keeps `events_days`. Both passes archive and fold the same way."""
    from shared.observability.ops_minutes import fold_rows
    marks = ','.join('?' * len(high_volume_events))
    passes = [(events_days, (f'event NOT IN ({marks})', tuple(high_volume_events)) if marks else ('', ()))]
    if marks and high_volume_days is not None and int(high_volume_days) < int(events_days):
        passes.insert(0, (high_volume_days, (f'event IN ({marks})', tuple(high_volume_events))))
    ev = None
    for days, where in passes:
        part = archive_table_days(repository.connect, 'operational_events', 'timestamp', 'event_id', days, root,
                                  'ops-events', now, before_delete=fold_rows, batch_commit=True, where=where)
        if ev is None:
            ev = part
            continue
        ev['days'].update({d: r for d, r in part['days'].items() if d not in ev['days']})
        for key in ('archived_rows', 'pruned_rows'):
            ev[key] += part[key]
        ev['errors'] += part['errors']
    rp = archive_table_days(repository.connect, 'operational_reports', 'captured_at', 'captured_at', reports_days,
                            root, 'ops-reports', now, batch_commit=True)
    return {'events': ev, 'reports': rp, 'errors': ev['errors'] + rp['errors']}

