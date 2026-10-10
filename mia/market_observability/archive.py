"""Archive-before-prune for operational data (T-251, R-077, ADR-4).

Nothing is deleted from a hot store before its rows/files are written to a compressed file, a sha256 sidecar
exists, and the file has been re-read and matched against what is about to be deleted. Idempotent: re-running
finds nothing new (or only late arrivals, which go to a numbered second file for that day).

Layout (default root /var/lib/mia/archive, configurable in mia/config/logging.yaml):
    <root>/<yyyy>/<mm>/ops-events-<yyyy-mm-dd>[.N].jsonl.gz     (+ .sha256)
    <root>/<yyyy>/<mm>/ops-reports-<yyyy-mm-dd>[.N].jsonl.gz    (+ .sha256)
    <root>/<yyyy>/<mm>/incidents-<yyyy-mm-dd>[.N].tar.gz        (+ .sha256)
T-489: raw Operations events are pruned only after the session bundles that hold them verify (bundle_prune_gate),
and they are folded into one-minute aggregates in the DELETE's own transaction (market_observability.ops_minutes).
Pure standard library; usable from the Orchestrator and from scripts run as root.
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import io
import json
import logging
import os
import re
import tarfile
import time
import zlib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

_log = logging.getLogger('market_observability.archive')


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
                       now: datetime | None = None, delete_connect=None, day_gate=None, before_delete=None) -> dict:
    """Archive then delete every complete UTC day older than `keep_days` of `table`.

    `connect` returns a context-managed sqlite3 connection (Repository.connect); `delete_connect` (default: connect)
    is used for the DELETE only (T-567: the evidence store lifts its no-delete trigger there). Rows are deleted by key and only
    for keys proven present in a verified file. Returns {'days': {...}, 'archived_rows': n, 'pruned_rows': n,
    'held': {day: reason}, 'errors': [...]}; on any error for a day that day is left untouched and the others continue.

    T-489: `day_gate(day) -> None | reason` may hold a day (nothing archived, nothing deleted; a gate that raises
    holds too). `before_delete(conn, keys)` runs on the delete connection, in the same transaction, just before each
    DELETE of exactly those keys (the one-minute fold of Operations events)."""
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=int(keep_days))).date().isoformat()   # days strictly before this are complete
    out = {'cutoff_day': cutoff, 'days': {}, 'archived_rows': 0, 'pruned_rows': 0, 'held': {}, 'errors': []}
    with connect() as conn:
        days = [r[0] for r in conn.execute(
            f'SELECT DISTINCT substr({ts_col},1,10) FROM {table} WHERE {ts_col} < ? ORDER BY 1', (cutoff,))]
    for day in days:
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day or ''):
            out['errors'].append(f'{table}: unparseable day {day!r}; rows kept')
            continue
        if day_gate is not None:
            try:
                reason = day_gate(day)
            except Exception as exc:   # a gate that cannot decide holds the day (keep more)
                reason = f'prune gate failed ({type(exc).__name__}: {exc})'
            if reason:
                out['held'][day] = reason
                continue
        try:
            result = _archive_one_day(connect, table, ts_col, key_col, day, Path(root), prefix, delete_connect or connect,
                                      before_delete)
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


def _archive_one_day(connect, table, ts_col, key_col, day, root, prefix, delete_connect=None, before_delete=None) -> dict:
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
        for i in range(0, len(deletable), 500):
            chunk = deletable[i:i + 500]
            if before_delete is not None:
                before_delete(conn, chunk)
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


BUNDLE_GATE = 'bundle'
CALENDAR_PATH = Path(__file__).resolve().parents[1] / 'config' / 'market_calendar.json'
_BUNDLE_PASSED: dict = {}          # (folder, manifest mtime_ns, size) of bundles that verified in this process
_last_held: dict = {}


def archive_operations(repository, root: Path, events_days: int, reports_days: int, now: datetime | None = None,
                       events_gate=BUNDLE_GATE) -> dict:
    """Archive-before-prune for the Operations collector tables. `repository` is anything with connect(): since T-567
    the Orchestrator passes its observability store (orchestrator-observability.sqlite3), not the trading database.

    T-489: raw events of a UTC day are pruned only when the session bundles holding them verify (default gate:
    bundle_prune_gate(root); `events_gate=None` turns the gate off, a callable replaces it), and every pruned row is
    folded into operational_minutes in the DELETE's transaction. Operational reports are not part of a bundle and
    keep the plain archive-before-prune rule."""
    from market_observability.ops_minutes import fold_rows
    gate = bundle_prune_gate(root) if events_gate == BUNDLE_GATE else events_gate
    ev = archive_table_days(repository.connect, 'operational_events', 'timestamp', 'event_id', events_days, root,
                            'ops-events', now, day_gate=gate, before_delete=fold_rows)
    rp = archive_table_days(repository.connect, 'operational_reports', 'captured_at', 'captured_at', reports_days,
                            root, 'ops-reports', now)
    _report_held(ev['held'])
    return {'events': ev, 'reports': rp, 'held': ev['held'], 'errors': ev['errors'] + rp['errors']}


def _report_held(held: dict) -> None:
    """One WARNING whenever the set of held days (or a reason) changes, not one per prune run."""
    global _last_held
    if held and held != _last_held:
        _log.warning('operations_prune_held: raw Operations events kept for %d day(s): %s', len(held),
                     '; '.join(f'{d}: {r}' for d, r in sorted(held.items()))[:1500],
                     extra={'athena_event': 'operations_prune_held', 'athena_fields': {
                         'days': sorted(held)[:20], 'first_reason': next(iter(sorted(held.items())))[1][:300]}})
    _last_held = dict(held)


# ── T-489: session-bundle gate for raw Operations events ─────────────────────
def bundle_folder(root: Path, day: str) -> Path:
    """<root>/<yyyy>/<mm>/bundle-<day> (scripts/session_bundle.py writes it)."""
    return month_dir(root, day) / f'bundle-{day}'


def verify_bundle_folder(folder: Path) -> list[str]:
    """Problems of a session bundle folder against its manifest (missing / unlisted files, size or sha256
    mismatch); [] when it verifies. scripts/session_bundle.py uses the same check."""
    folder = Path(folder)
    try:
        manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return ['manifest.json missing or unreadable']
    bad = []
    listed = {f['path']: f for f in manifest.get('files', [])}
    present = {p.relative_to(folder).as_posix() for p in folder.rglob('*') if p.is_file()}
    present -= {'manifest.json', 'mirror-status.json'}
    bad += [f'missing {p}' for p in sorted(listed.keys() - present)]
    bad += [f'unlisted {p}' for p in sorted(present - listed.keys())]
    for rel, f in listed.items():
        p = folder / rel
        if p.is_file() and (p.stat().st_size != f['bytes'] or sha256_file(p) != f['sha256']):
            bad.append(f'checksum mismatch {rel}')
    return bad


def nse_holidays(path: Path | None = None) -> set[str] | None:
    """NSE trading holidays from mia/config/market_calendar.json (primary-source list, see its `sources`); None when
    the file cannot be read."""
    try:
        raw = json.loads(Path(path or CALENDAR_PATH).read_text(encoding='utf-8'))
        return {str(d) for d in raw.get('holidays') or [] if re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(d))}
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def _bundle_reason(folder: Path, day: str) -> str | None:
    try:
        st = (folder / 'manifest.json').stat()
    except OSError:
        return f'bundle-{day} has no manifest.json'
    key = (str(folder), st.st_mtime_ns, st.st_size)
    if key in _BUNDLE_PASSED:
        return None
    bad = verify_bundle_folder(folder)
    if bad:
        return f'bundle-{day} does not verify ({"; ".join(bad[:3])})'
    try:
        manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return f'bundle-{day} manifest.json unreadable'
    status = (manifest.get('operations_events') or {}).get('status')
    if status not in ('ok', 'empty'):
        return f'bundle-{day} does not hold the Operations events (status {status!r})'
    if len(_BUNDLE_PASSED) > 512:
        _BUNDLE_PASSED.clear()
    _BUNDLE_PASSED[key] = True          # only passes are cached: a failing bundle is re-checked on the next run
    return None


def bundle_prune_gate(root: Path, is_trading_day=None):
    """day_gate for operational_events: UTC day D may be pruned only when every IST session it overlaps (D and D+1;
    UTC midnight is 05:30 IST) is safe: its bundle folder exists, verifies against its manifest and holds the
    Operations events. A day without a bundle is safe only when it is not an NSE session (weekend / holiday from
    market_calendar.json; an unreadable calendar counts every weekday as a session) or lies before the first bundle on
    this machine (history from before bundles existed; it is still in the verified daily ops-events archive). With no
    bundle at all nothing is pruned. Returns gate(day) -> None (may prune) or the reason it is held."""
    root = Path(root)
    note = ''
    if is_trading_day is None:
        holidays = nse_holidays()
        if holidays is None:
            note, holidays = ' (market_calendar.json unreadable: every weekday counts as a session)', set()
        is_trading_day = lambda d: d.weekday() < 5 and d.isoformat() not in holidays   # noqa: E731
    days = sorted(m.group(1) for p in root.glob('*/*/bundle-*')
                  if (m := re.fullmatch(r'bundle-(\d{4}-\d{2}-\d{2})', p.name)) and p.is_dir())
    first = days[0] if days else None

    def session(d: str) -> str | None:
        folder = bundle_folder(root, d)
        if folder.is_dir():
            return _bundle_reason(folder, d)
        if not is_trading_day(date.fromisoformat(d)):
            return None
        if first is None:
            return f'no session bundle exists yet under {root}{note}'
        if d < first:
            return None
        return f'no session bundle for session {d}{note}'

    def gate(day: str) -> str | None:
        for d in (day, (date.fromisoformat(day) + timedelta(days=1)).isoformat()):
            reason = session(d)
            if reason:
                return reason
        return None
    return gate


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
