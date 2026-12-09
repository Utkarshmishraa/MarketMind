"""Central operational records and bounded service probes, independent of signals."""
import asyncio
import atexit
import collections
import ipaddress
import ipaddress
import json
import logging
import sqlite3
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException, Query, Request, Response
from starlette.requests import ClientDisconnect

from shared.observability.archive import archive_operations, archive_table_days
from shared.observability import page_timing
from shared.observability.client import sanitize
from shared.observability.incidents import IncidentLog
from shared.observability.ops_minutes import counts_as_server_error, request_weight
from shared.observability.packed_read import packed_rows
from shared.observability.percentile import nearest_rank
from shared.observability.redact import redact_text
from shared.observability.settings import get as get_setting
from shared.contracts import trades_client   # T-2838: the one trades URL rule
from ideas.server_address import broker_base_url, service_url   # the one internal-address rule for the sibling services

_log = logging.getLogger('ideas.operations')

# Long-running services plus the after-close batch processes (T-216: batch telemetry was rejected as an
# unknown service, so a failed nightly job never reached the collector).
SERVICES = frozenset({'SERVER', 'ORCHESTRATOR', 'TRACKER', 'CLIENT', 'INSIGHT', 'INSIGHT_DATA',
                      'BATCH_SCHEDULER', 'MARKET_EVENTS', 'INSIGHT_ARCHIVE', 'BACKTEST', 'SIGNAL_ENGINE', 'AI',
                      'WEB_SERVER'})   # T-3416: the Next.js server's own errors (core/web/instrumentation.js)
# T-3415: a writer holding only the telemetry token (shared.observability.service_token TELEMETRY_ENV: the ai service)
# may post rows of these services and no other, so it can never write as a MarketMind service
TELEMETRY_ONLY_SERVICES = frozenset({'AI'})
# Batch events that surface as incidents (ERROR) or warnings on the Batch page / Operations tab.
BATCH_MAX_BYTES, BATCH_MAX_EVENTS = 262144, 100
SLOW_CACHE_SECONDS = 30.0   # T-1661: GET /api/ideas/operations/slow and the board share one computation per 30 s
# DB audit 17 Nov 2026 (the slow list's first read after a start read 100,000 request rows, 525 ms of JSON work in
# SQLite): the settled request rows are also kept in a file beside the observability store, written at most once per
# SLOW_SETTLED_SAVE_SECONDS, so the first read after a restart fetches only the rows since the file's cut, like every
# later read. A missing, unreadable or differently shaped file (other window, row cap or left-out callers): the full
# read of before. The file is a re-creatable cache of rows the store keeps, never a source of its own.
SLOW_SETTLED_FILE = 'slow-list-settled.bin'
SLOW_SETTLED_SAVE_SECONDS = 1800.0
SLOW_SETTLED_VERSION = 1
BATCH_ALERT_EVENTS = ('batch_job_failed', 'market_events_source_unavailable', 'market_events_ban_push_failed')


def telemetry_peer_allowed(host: str | None, *, docker_network: bool | None = None) -> bool:
    """T-770: who may post telemetry. Loopback always (WSL services and the client proxy). In Docker mode
    (MARKETMIND_DOCKER_NETWORK=1) the services and the client proxy reach the Orchestrator over the internal backend
    network, so private addresses are accepted there too; public and tailnet (100.64.0.0/10) peers never are."""
    if host in {'127.0.0.1', '::1', 'testclient'}:
        return True
    if docker_network is None:
        docker_network = os.getenv('MARKETMIND_DOCKER_NETWORK', '').strip() == '1'
    if not docker_network or not host:
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_private and not address.is_loopback


def _kite_usage(insight_base: str | None = None):
    """T-1143: Kite REST use per endpoint family from the shared limiter, the one place every service's Kite call passes
    through (the old summary counted only Insight data's ``kite_market_request`` events). Metadata only: no symbol, path
    or account. T-1554: with MM_KITE_GATEWAY_READS on, the same usage is read from market-data's /health (the gateway
    owns the limiter) instead of loading the limiter here."""
    from shared.contracts import gateway_reads
    if gateway_reads.on() and insight_base:
        try:
            usage = httpx.get(f"{insight_base.rstrip('/')}/health", timeout=3).json().get("kite_limiter_usage")
        except (httpx.HTTPError, ValueError, AttributeError) as exc:
            return {'status': 'UNREADABLE', 'reason': type(exc).__name__, 'families': {}}
        return usage if isinstance(usage, dict) else {'status': 'UNREADABLE', 'reason': 'NoUsage', 'families': {}}
    import kite_limiter
    try:
        return kite_limiter.usage_by_key()   # T-3408: every account key's own use, moved reads and 429s
    except Exception as exc:   # the System card shows the reason instead of a number
        return {'status': 'UNREADABLE', 'reason': type(exc).__name__, 'families': {}}


class KiteTransitions:
    """T-446 (01 F1): one ``kite_state_changed {from, to, host}`` event per Kite session state transition, never one
    per health read. The first state seen after a start is the baseline (no event)."""

    def __init__(self, host: str | None = None):
        import socket
        self.host = host or socket.gethostname()
        self.state: str | None = None
        self._lock = threading.Lock()

    def observe(self, state: str | None) -> dict | None:
        if not state:
            return None
        with self._lock:
            previous, self.state = self.state, state
        if previous is None or previous == state:
            return None
        return {'from': previous, 'to': state, 'host': self.host}


class TelemetryWriter:
    """T-567: bounded in-memory queue of telemetry rows, written in batches by one background thread.

    put() never blocks and never touches SQLite: a full queue drops the row and counts it (a rate-limited
    `telemetry_queue_overflow` WARNING reports the count). The thread flushes every `flush_seconds`, or as soon as
    `flush_rows` rows wait, in ONE transaction (executemany) on the observability database. flush() runs the same
    write synchronously (readers, shutdown, tests). A failed write puts the rows back at the head (bounded by
    queue_max; the excess is dropped and counted) and the next flush retries."""

    WARN_EVERY_S = 60.0

    def __init__(self, store, flush_seconds=None, flush_rows=None, queue_max=None):
        self.store = store
        self.flush_seconds = float(get_setting('telemetry_writer', 'flush_seconds') if flush_seconds is None else flush_seconds)
        self.flush_rows = max(1, int(get_setting('telemetry_writer', 'flush_rows') if flush_rows is None else flush_rows))
        self.queue_max = max(1, int(get_setting('telemetry_writer', 'queue_max') if queue_max is None else queue_max))
        self._rows = collections.deque()
        self._cond = threading.Condition()
        self._flush_lock = threading.Lock()
        self._thread = None
        self._closed = False
        self.dropped = self.commits = self.written = self.write_errors = 0
        self._unreported_drops, self._last_warn = 0, -self.WARN_EVERY_S

    def put(self, row) -> bool:
        with self._cond:
            if len(self._rows) >= self.queue_max:
                self.dropped += 1
                self._unreported_drops += 1
                return False
            self._rows.append(row)
            if len(self._rows) >= self.flush_rows:
                self._cond.notify()
            if self._thread is None and not self._closed:
                self._thread = threading.Thread(target=self._run, name='operations-telemetry-writer', daemon=True)
                self._thread.start()
                # Service stop: the TelemetryClient drains into put() on close; this flushes the rest at exit
                # (registered after the connection pool's close_all, so it runs before it).
                atexit.register(self.close)
        return True

    def pending(self) -> int:
        with self._cond:
            return len(self._rows)

    def stats(self) -> dict:
        return {'queued': self.pending(), 'queue_max': self.queue_max, 'dropped': self.dropped,
                'commits': self.commits, 'written': self.written, 'write_errors': self.write_errors}

    def flush(self) -> int:
        with self._flush_lock:
            with self._cond:
                batch = list(self._rows)
                self._rows.clear()
            if batch:
                try:
                    with self.store.connect() as conn:
                        conn.executemany('INSERT OR IGNORE INTO operational_events VALUES (?,?,?,?,?)', batch)
                    self.commits += 1
                    self.written += len(batch)
                except Exception as exc:   # file busy / disk full: keep what fits and retry on the next flush
                    self.write_errors += 1
                    with self._cond:
                        room = max(0, self.queue_max - len(self._rows))
                        keep = batch[:room]
                        lost = len(batch) - len(keep)
                        self._rows.extendleft(reversed(keep))
                        self.dropped += lost
                        self._unreported_drops += lost
                    _log.warning('telemetry_write_failed: %s: %s (%d rows kept for retry, %d dropped)',
                                 type(exc).__name__, exc, len(keep), lost)
                    batch = []
            self._report_drops()
            return len(batch)

    def _report_drops(self):
        if not self._unreported_drops or time.monotonic() - self._last_warn < self.WARN_EVERY_S:
            return
        count, self._unreported_drops, self._last_warn = self._unreported_drops, 0, time.monotonic()
        _log.warning('telemetry_queue_overflow: %d telemetry events dropped (queue_max %d)', count, self.queue_max,
                     extra={'log_event': 'telemetry_queue_overflow', 'log_fields': {
                         'dropped': count, 'dropped_total': self.dropped, 'queue_max': self.queue_max}})

    def _run(self):
        while True:
            with self._cond:
                self._cond.wait_for(lambda: self._closed or len(self._rows) >= self.flush_rows,
                                    timeout=self.flush_seconds)
                closed = self._closed
            try:
                self.flush()
            except Exception:   # the writer thread never dies; flush() already logged
                pass
            if closed:
                return

    def close(self, timeout=3.0):
        with self._cond:
            self._closed = True
            self._cond.notify_all()
            thread = self._thread
        if thread is not None:
            thread.join(timeout=timeout)
        self.flush()


def probe_targets(insight_data_url: str, port: int, tracker_url: str | None, env=None, in_docker: bool | None = None):
    """T-1285 (live 22 Oct): the 60 s probe's targets. SERVER and CLIENT were fixed WSL loopback ports, which inside
    the decisions container reach nothing, so Server and Web always read UNAVAILABLE (FAULT on the ops board). In
    Docker they use the compose service addresses; the web host guard accepts only its own loopback Host, so the CLIENT
    probe names it. SIGNAL_ENGINE has a /health route (no /api/runtime) and is probed for liveness only."""
    env = os.environ if env is None else env
    server = broker_base_url(env, in_docker)
    web = service_url('WEB_INTERNAL_URL', 'http://web:3000', 'http://127.0.0.1:3000', env, in_docker)
    targets = {
        'SERVER': f'{server}/api/runtime',
        # T-3337: the web serves no /api/runtime (no pid), so its build stamp (GET /api/shell/machine 'build', the
        # container's MARKETMIND_BUILD_SHA) is read beside the liveness page: a new build is a web restart
        'CLIENT': (f'{web}/home', {'Host': '127.0.0.1:3000'}, f'{web}/api/shell/machine'),
        'INSIGHT': f'{insight_data_url}/api/runtime',   # core's Kite-built Insight data service (:8004)
        'ORCHESTRATOR': f'http://127.0.0.1:{port}/api/runtime',
        'TRACKER': f"{tracker_url or trades_client.DEFAULT_URL}/api/runtime",
    }
    collector = service_url('SIGNAL_ENGINE_URL', 'http://collector:8005', '', env, in_docker)
    if collector:
        targets['SIGNAL_ENGINE'] = f'{collector}/health'
    return targets


PRUNE_RECORD_NAME = 'prune.json'
PRUNE_RECORD_SCHEMA = 'mm.ops_prune.v1'


def write_prune_record(root: Path, result: dict, now=None) -> dict | None:
    """T-1630: the record of the last archive-before-prune run, ``<archive.root>/prune.json`` (not a dated file, so it is
    never taken for an archive day). The storage survey reads it read-only for System > Storage (storage_stores.json
    ``cleanup`` of the Operations archive). removed = the UTC days whose raw rows left the hot stores after their
    verified daily file; failed = the errors of this run (those rows were kept). Written atomically; a failure to write
    it is logged and never undoes the prune."""
    parts = [result.get(k) or {} for k in ('events', 'reports', 'evidence')]
    removed = sorted({day for part in parts for day, d in (part.get('days') or {}).items() if (d or {}).get('pruned')})
    failed = [{'day': (m.group(0) if (m := re.search(r'\d{4}-\d{2}-\d{2}', e)) else '-'),
               'error': str(e)[:160]} for e in (result.get('errors') or [])]
    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    record = {'schema': PRUNE_RECORD_SCHEMA, 'at': stamp, 'ok': not failed, 'removed': removed, 'failed': failed[:20],
              'events_archived': parts[0].get('archived_rows', 0), 'events_pruned': parts[0].get('pruned_rows', 0),
              'reports_pruned': parts[1].get('pruned_rows', 0),
              'evidence_archived': parts[2].get('archived_rows', 0), 'evidence_pruned': parts[2].get('pruned_rows', 0)}
    try:
        Path(root).mkdir(parents=True, exist_ok=True)
        tmp = Path(root) / (PRUNE_RECORD_NAME + '.tmp')
        tmp.write_text(json.dumps(record, separators=(',', ':')), encoding='utf-8')
        os.replace(tmp, Path(root) / PRUNE_RECORD_NAME)
    except OSError as exc:
        _log.warning('operations_prune_record_failed: %s: %s', type(exc).__name__, exc)
        return None
    return record


class Operations:
    def __init__(self, repository, urls, store=None, writer=None, insight_base: str | None = None):
        self.repo, self.urls, self.insight_base = repository, urls, insight_base
        self.probe_lock = asyncio.Lock()
        self.previous_cpu = {}
        # T-567: operational_events / operational_reports live in <stem>-observability.sqlite3, never in the trading
        # database, and telemetry rows are written in batches (TelemetryWriter).
        from ideas.side_stores import observability_store
        self.store = store or observability_store(self.repo.database_path)
        self.store.initialize()
        self.writer = writer or TelemetryWriter(self.store)
        self.evidence = getattr(self.repo, 'evidence', None)
        from ideas import operations_logs
        self.log_rows = operations_logs.LogRowCache()   # the Logs page's prepared rows, kept between its 15 s polls
        self._summary_refresh = threading.Lock()      # one background summary refresh at a time (summary stale_ok)
        self.migration = None          # None = not finished (or not started); dict = the migration report
        self._migration_thread = None

    def collector_resting(self) -> bool:
        """T-3475: the collector rests for the night (shared.collector_state); tests replace it."""
        from shared import collector_state
        return collector_state.resting(datetime.now(timezone.utc), reader='ideas.operations_probe')

    def accept(self, event):
        if event.get('service') not in SERVICES:
            raise ValueError('Unknown telemetry service')
        if not isinstance(event.get('event_id'), str) or not isinstance(event.get('event'), str):
            raise ValueError('Invalid telemetry identity')
        if event['event'] == page_timing.EVENT and not page_timing.capture_settings().get('enabled'):
            return   # T-1661: the dev perf capture is off: its rows are not kept

        timestamp = datetime.fromisoformat(event['timestamp'].replace('Z', '+00:00'))
        if timestamp.tzinfo is None:
            raise ValueError('Timezone required')
        clean = sanitize(event)
        # SQL order is canonical UTC, regardless of sender timezone.
        clean['timestamp'] = timestamp.astimezone(timezone.utc).isoformat()
        # sanitize() cuts strings to 500 chars; keep the message/traceback of application logs (T-251, ADR-3).
        raw = event.get('data') if isinstance(event.get('data'), dict) else {}
        for key, limit in (('message', 'message_max_chars'), ('traceback', 'traceback_max_chars')):
            if isinstance(raw.get(key), str) and isinstance(clean.get('data'), dict):
                clean['data'][key] = redact_text(raw[key], int(get_setting('logging', limit)))
        # T-567: queued, never written on the caller's thread (a full queue drops and counts; see TelemetryWriter).
        self.writer.put((clean['event_id'], clean['timestamp'], clean['service'], clean['event'],
                         json.dumps(clean, allow_nan=False)))

    def accept_batch(self, events) -> int:
        """T-3970: ``accept`` for every event of a batch on the caller's one thread; the rows that were refused (an unknown
        service, no identity, no time zone, a bad shape) are counted, never raised: one bad row never drops the others."""
        rejected = 0
        for event in events:
            try:
                self.accept(event)
            except (ValueError, KeyError, TypeError, AttributeError):
                rejected += 1
        return rejected

    def close(self):
        """Flush queued telemetry (service shutdown)."""
        self.writer.close()

    # ── T-567: one-time move of legacy rows out of the trading database ─────────
    def start_legacy_migration(self):
        """Run side_stores.migrate_legacy in a daemon thread (off the event loop). Pruning waits until it finished."""
        from ideas import side_stores
        if self._migration_thread is not None:
            return self._migration_thread

        def run():
            try:
                if self.evidence is None:
                    self.migration = {'complete': False, 'errors': ['no evidence store'], 'tables': {}}
                    return
                self.migration = side_stores.migrate_legacy(
                    self.repo.connect, {side_stores.OBSERVABILITY: self.store, side_stores.EVIDENCE: self.evidence})
            except Exception as exc:   # e.g. a locked file: nothing is lost, the next start continues
                _log.warning('side_store_migration_failed: %s: %s (rows are kept; the next start continues)',
                             type(exc).__name__, exc)
                self.migration = {'complete': False, 'errors': [f'{type(exc).__name__}: {exc}'], 'tables': {}}
        self._migration_thread = threading.Thread(target=run, name='side-store-migration', daemon=True)
        self._migration_thread.start()
        return self._migration_thread

    def events(self, names=None, limit=100, flush=True):
        """Newest records first; `names` limits to those event names (e.g. batch incidents that would
        otherwise be buried under request records). T-3135: ``flush=False`` reads only (never writes the queued rows,
        never waits on the writer's lock or the SQLite write lock); a caller on the event loop must pass it."""
        names = [str(n) for n in (names or [])][:20]
        where = f" WHERE event IN ({','.join('?' * len(names))})" if names else ''
        if flush:
            self.writer.flush()   # T-567: accepted rows are readable at once (writes the observability file only)
        args = (*names, max(1, min(int(limit), 100)))
        # T-1026: rare names, newest first. SQLite preferred the timestamp index and walked every log row backwards
        # (~18 s live, 18 Oct); INDEXED BY uses (event, timestamp) and sorts only the matches. A database without that
        # index (it is created with the schema) falls back to the plain query, never an error.
        indexed = ' INDEXED BY operational_event_time' if names else ''
        with self.store.connect() as conn:
            try:
                rows = conn.execute(f'SELECT payload FROM operational_events{indexed}{where} '
                                    'ORDER BY timestamp DESC LIMIT ?', args).fetchall()
            except sqlite3.OperationalError as exc:
                if 'no such index' not in str(exc):
                    raise
                rows = conn.execute(f'SELECT payload FROM operational_events{where} ORDER BY timestamp DESC LIMIT ?',
                                    args).fetchall()
            return [json.loads(row['payload']) for row in rows]

    def summary(self, flush: bool = True, stale_ok: bool = False):
        """``stale_ok`` (the system-status 5xx source, 19 Nov 2026: 'source http_5xx, timeout 2 s' at 18:48 and 18:57): an
        expired answer is returned at once while ONE background thread computes the next, so a status read never waits
        for the query or for the Kite usage read (the limiter files / market-data /health) behind it. The first read
        after a start still computes."""
        if stale_ok:
            cached = getattr(self, '_summary_cache', None)
            if cached and time.monotonic() - cached[0] >= self._summary_ttl() and self._summary_refresh.acquire(blocking=False):
                def refresh():
                    try:
                        self._summary(flush)
                    except Exception as exc:   # noqa: BLE001 - the stale answer stays; the next read tries again
                        _log.warning('operations_summary_refresh_failed: %s', type(exc).__name__)
                    finally:
                        self._summary_refresh.release()
                threading.Thread(target=refresh, name='operations-summary-refresh', daemon=True).start()
            if cached:
                return cached[1]
        return self._summary(flush)

    @staticmethod
    def _summary_ttl() -> float:
        try:
            return float(os.getenv('OPERATIONS_SUMMARY_CACHE_SECONDS', '') or 10)
        except ValueError:
            return 10.0

    def _summary(self, flush: bool = True):
        # T-250 V7: no payload is decoded in Python; SQL filters and extracts only service/duration/status, and the
        # result is cached for OPERATIONS_SUMMARY_CACHE_SECONDS (default 10) so several open dashboards share one query.
        # T-1466: flush=False (the system-status 5xx source) skips the queued-telemetry WRITE before the read: that write
        # waits on the writer's lock and the SQLite write lock, which is what can outlast a 2 s status budget under
        # market-hour load (the read itself takes ~15 ms on a full hour); its hour window misses at most one flush.
        ttl = self._summary_ttl()
        cached = getattr(self, '_summary_cache', None)
        if cached and time.monotonic() - cached[0] < ttl:
            return cached[1]
        if flush:
            self.writer.flush()
        with self.store.connect() as conn:
            # T-4303: ONE packed row per read, not one per event (shared.observability.packed_read: every fetched row waits for
            # a turn of the interpreter, 72 s beside three busy threads on a copy of the live store, 0.24 s packed)
            rows = packed_rows(conn, "SELECT service, json_extract(payload,'$.data.duration_ms'),"
                " json_extract(payload,'$.data.status'), json_extract(payload,'$.data.sampled'),"
                " json_extract(payload,'$.data.unavailable'),"
                # T-3046: which route answered a 5xx (read for those rows only; every other row stays as cheap as before)
                " CASE WHEN json_extract(payload,'$.data.status') >= 500 THEN COALESCE("
                "json_extract(payload,'$.data.route'), json_extract(payload,'$.data.path')) END"
                " FROM operational_events"
                " WHERE event='http_request' AND timestamp >= strftime('%Y-%m-%dT%H:%M:%S','now','-1 hour')"
                " AND COALESCE(json_extract(payload,'$.data.streaming'),0)=0 ORDER BY timestamp DESC LIMIT 10000", (), 6)
            latest = conn.execute('SELECT payload FROM operational_reports ORDER BY captured_at DESC LIMIT 1').fetchone()
        groups = {}
        for service, duration_ms, status, sampled, unavailable, failed_route in rows:
            groups.setdefault(service, []).append({'duration_ms': duration_ms, 'status': status if isinstance(status, (int, float)) else 0,
                                                   'sampled': sampled, 'unavailable': unavailable,
                                                   'failed_route': failed_route})
        metrics = {}
        for name, items in groups.items():
            timed = [i for i in items if isinstance(i.get('duration_ms'), (int, float))]
            durations = [i['duration_ms'] for i in timed]
            weights = [request_weight(i.get('sampled')) for i in timed]
            # errors: server faults only (an answer tagged unavailable, e.g. market-data while Kite is logged out, is
            # counted apart); requests: the recorded rows weighted by their sampling (ops_minutes.request_weight)
            metrics[name] = {'sample_size': len(items),
                'requests': round(sum(request_weight(i.get('sampled')) for i in items), 1),
                'errors': sum(counts_as_server_error(i.get('status'), i.get('unavailable')) for i in items),
                'unavailable': sum(bool(i.get('unavailable')) for i in items),
                'failed_routes': dict(collections.Counter(i['failed_route'] for i in items if i.get('failed_route')
                                              and counts_as_server_error(i.get('status'), i.get('unavailable')))),
                # T-3019: every slow read is kept, a fast one only at the sampling rate: unweighted, the tail reads as p95
                'p50_ms': nearest_rank(durations, .50, weights), 'p95_ms': nearest_rank(durations, .95, weights),
                'p99_ms': nearest_rank(durations, .99, weights)}
        market_data_requests = _kite_usage(self.insight_base)
        result = {'window': 'last hour, at most 10000 events', 'request_metrics': metrics,
                'market_data_requests': market_data_requests,
                'latest_batch': json.loads(latest['payload']) if latest else None,
                'telemetry_writer': self.writer.stats(),
                'methodology': 'Observed application HTTP durations and separate reachability probes; neither measures strategy accuracy.'}
        self._summary_cache = (time.monotonic(), result)
        return result

    def slow(self, now=None):
        """T-1661: pages and data reads over their budget (GET /api/ideas/operations/slow; contract docs/ARCHITECTURE.md section 11).
        Cached SLOW_CACHE_SECONDS; reads the raw page_timing rows without flushing the writer (at most one flush late).
        An item that becomes an INCIDENT logs one warning; one info line when it is back within budget."""
        now = now or datetime.now(timezone.utc)
        capture = page_timing.capture_settings()
        if not capture.get('enabled'):
            return page_timing.disabled_model(now)
        cached = getattr(self, '_slow_cache', None)
        if cached and time.monotonic() - cached[0] < SLOW_CACHE_SECONDS:
            return cached[1]
        hours = max(1, min(int(capture.get('windowHours', 24)), page_timing.MAX_DAYS * 24))
        short_from = now - timedelta(minutes=max(1, int(capture.get('windowMinutes', 15))))
        with self.store.connect() as conn:
            rows = page_timing.rows_since(conn, now - timedelta(hours=hours))
            api_rows = self._slow_api_rows(conn, now, hours, short_from)
            start = self._slow_start(conn, now, hours)
        self._slow_over_since = getattr(self, '_slow_over_since', None) or {}
        model = page_timing.slow_model(rows, capture, now, api_rows, self._slow_over_since, start)
        log = getattr(self, '_slow_incidents', None) or IncidentLog(_log, 'slow_page_or_read')
        self._slow_incidents = log
        open_now = {f"{i['kind']}:{i['id']}": i for i in model['items'] if i['incident']}
        for key, item in open_now.items():
            log.failed(key, item['text'][:200])
        for key in [k for k in log.open if k not in open_now]:
            log.recovered(key)
        self._slow_cache = (time.monotonic(), model)
        return model

    def _slow_start(self, conn, now, hours):
        """The slow list's start windows (ops_board.start_windows: the probe reports' restarts and this process's newest
        restart signal, each + operations.startup_grace_seconds) as page_timing.slow_model's ``start``. Kept until a new
        probe report or a new restart signal arrives (the reports are their only input). An unreadable grace: no
        window, and the answer says why (every row is judged as before)."""
        from ideas import ops_board
        stamp = lambda moment: moment.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')  # noqa: E731
        try:
            grace = ops_board.startup_grace_seconds()
        except (KeyError, ValueError) as exc:
            return {'windows': [], 'grace_seconds': None,
                    'error': f'operations.startup_grace_seconds not readable ({type(exc).__name__}: {exc})'}
        signal = self.start_signal(now)
        newest = conn.execute('SELECT MAX(captured_at) FROM operational_reports').fetchone()[0]
        key = (newest, signal['at'] if signal else None, grace, hours)
        kept = getattr(self, '_slow_start_kept', None)
        if kept is None or kept[0] != key:
            windows = ops_board.start_windows(conn, now - timedelta(hours=hours), now, grace, signal)
            kept = (key, [(stamp(a), stamp(b)) for a, b in windows])
            self._slow_start_kept = kept
        return {'windows': kept[1], 'grace_seconds': grace}

    def start_signal(self, now):
        """The newest restart signal (ops_board.restart_signal: this process's start, a deploy mark); tests replace it."""
        from ideas import ops_board
        return ops_board.restart_signal(now)

    def _slow_api_rows(self, conn, now, hours, short_from):
        """T-1696 (live 24 Oct: the first read took 3.4 s): the services' timed GET rows of the long window, kept
        INCREMENTALLY. Rows older than the short window's start at the last read are settled and kept in memory; each
        read fetches only the rows from that cut on (the short window plus the time since the last read), drops the rows
        that left the long window and keeps at most page_timing.MAX_API_ROWS newest, like the full read. The short
        window, which decides an INCIDENT, is still fresh on every read (a row that arrives later than the short
        window is not counted; the telemetry writer flushes within seconds). Only the first read after a start reads
        the whole window, and the operations worker does that at start-up (warm_slow), off the request path."""
        stamp = lambda moment: moment.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')  # noqa: E731
        long_from, cut = stamp(now - timedelta(hours=hours)), stamp(short_from)
        kept = getattr(self, '_slow_api_settled', None)
        if kept is None:
            kept = self._slow_settled_load(hours, now)
            if kept is not None:   # the file is current: the next save is due a full period from now
                self._slow_settled_saved = time.monotonic()
        if kept is None:
            fetched, settled = page_timing.api_rows_since(conn, now - timedelta(hours=hours)), []
        else:
            fetched, settled = page_timing.api_rows_since(conn, kept[0]), kept[1]
        settled = [r for r in fetched if r[0] < cut] + settled          # both newest first
        settled = [r for r in settled[:page_timing.MAX_API_ROWS] if r[0] >= long_from]
        self._slow_api_settled = (short_from, settled)
        saved = getattr(self, '_slow_settled_saved', None)
        if saved is None or time.monotonic() - saved >= SLOW_SETTLED_SAVE_SECONDS:
            self._slow_settled_save(hours, short_from, settled)
        return settled + [r for r in fetched if r[0] >= cut]

    def _slow_settled_shape(self, hours) -> list:
        from shared.observability.client import unjudged_callers
        return [SLOW_SETTLED_VERSION, int(hours), page_timing.MAX_API_ROWS, sorted(unjudged_callers())]

    def _slow_settled_path(self) -> Path:
        return Path(self.store.database_path).parent / SLOW_SETTLED_FILE

    def _slow_settled_load(self, hours, now):
        """(cut, settled rows) from the file, or None (no file, unreadable, another shape, or a cut older than the
        long window: the full read then)."""
        import marshal
        import zlib
        try:
            body = marshal.loads(zlib.decompress(self._slow_settled_path().read_bytes()))
            if not isinstance(body, dict) or body.get('shape') != self._slow_settled_shape(hours):
                return None
            cut = datetime.fromisoformat(body['cut'])
            rows = [tuple(r) for r in body['rows']]
        except (OSError, ValueError, EOFError, TypeError, KeyError, zlib.error):
            return None
        if cut.tzinfo is None or cut < now - timedelta(hours=hours) or cut > now \
                or any(len(r) != 5 or not isinstance(r[0], str) for r in rows):
            return None
        return cut, rows

    def _slow_settled_save(self, hours, cut, settled) -> None:
        import marshal
        import zlib
        path = self._slow_settled_path()
        tmp = path.with_name(path.name + '.tmp')
        try:
            body = {'shape': self._slow_settled_shape(hours), 'cut': cut.isoformat(), 'rows': [list(r) for r in settled]}
            tmp.write_bytes(zlib.compress(marshal.dumps(body), 1))
            os.replace(tmp, path)
            self._slow_settled_saved = time.monotonic()
        except (OSError, ValueError) as exc:   # the slow list is unchanged; the next start reads the whole window
            _log.warning('operations_slow_settled_save_failed: %s', type(exc).__name__)

    def warm_slow(self):
        """T-1696: compute the slow list once at start-up so the first System open never reads a day of rows."""
        try:
            self.slow()
        except Exception as exc:   # the read then computes it; never stops the worker
            _log.warning('operations_slow_warm_failed: %s', type(exc).__name__)

    async def probe(self):
        async with self.probe_lock:
            from ideas.loopback_url import service_client, within
            async with service_client(3) as client:   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline per probe
                async def build_stamp(url, headers):
                    """T-3337: the build a pid-less service runs (its 'build' field), None when unreadable (no restart rule
                    then; the liveness status stays the main page's)."""
                    try:
                        response = await within(client.get(url, timeout=3, headers=headers), 3)
                        build = response.json().get('build') if response.is_success else None
                    except (httpx.HTTPError, asyncio.TimeoutError, ValueError, AttributeError):
                        return None
                    return build if isinstance(build, str) and build else None
                async def one(name, target):
                    url, headers, build_url = (target, None, None) if isinstance(target, str) else (*target, None)[:3]
                    if name == 'SIGNAL_ENGINE' and self.collector_resting():
                        # T-3475: the collector rests for the night (shared.collector_state): recorded, not asked
                        return {'service': name, 'status': 'UNAVAILABLE', 'error_type': 'CollectorResting',
                                'resting': True, 'probe_ms': 0.0}
                    started = time.perf_counter()
                    try:
                        response = await within(client.get(url, timeout=3, headers=headers), 3)
                        metrics = {}
                        if response.is_success and url.endswith('/api/runtime'):
                            runtime = response.json()
                            measured_at = time.monotonic()
                            previous = self.previous_cpu.get(name)
                            cpu = None
                            if previous and previous[0] == runtime['pid']:
                                cpu = round(100 * (runtime['cpu_seconds'] - previous[1]) / (measured_at - previous[2]), 2)
                            self.previous_cpu[name] = (runtime['pid'], runtime['cpu_seconds'], measured_at)
                            metrics = {'runtime': runtime, 'cpu_percent_one_core': cpu}
                        if response.is_success and build_url:
                            metrics = {'build': await build_stamp(build_url, headers)}
                        return {'service': name, 'status': 'UP' if response.is_success else 'DEGRADED', **metrics,
                            'http_status': response.status_code, 'probe_ms': round((time.perf_counter()-started)*1000, 2)}
                    except (httpx.HTTPError, asyncio.TimeoutError) as exc:
                        return {'service': name, 'status': 'UNAVAILABLE', 'error_type': type(exc).__name__,
                            'probe_ms': round((time.perf_counter()-started)*1000, 2)}
                results = await asyncio.gather(*(one(name, url) for name, url in self.urls.items()))
            report = {'captured_at': datetime.now(timezone.utc).isoformat(), 'services': results,
                      'interval_seconds': 60, 'probe_is_not_broker_auth_or_data_health': True}
            # 8 Oct: the write runs off the event loop; a writer holding the lock must never freeze /health or the API.
            def _store():
                with self.store.connect() as conn:
                    conn.execute('INSERT INTO operational_reports VALUES (?,?)', (report['captured_at'], json.dumps(report)))
            await asyncio.to_thread(_store)
            # T-251 (R-077): never a bare DELETE: rows older than the hot window are archived first (see prune()).
            await asyncio.to_thread(self.prune_due)
            return report

    def prune_due(self):
        """At most once per retention.prune_interval_seconds (the 60 s probe calls this every time)."""
        interval = float(get_setting('retention', 'prune_interval_seconds'))
        if time.monotonic() - getattr(self, '_last_prune', -interval - 1) < interval:
            return None
        if self._migration_thread is not None and self.migration is None:
            return None     # T-567: the one-time migration is still moving rows; prune after it finished
        self._last_prune = time.monotonic()
        return self.prune()

    def prune(self, now=None):
        """Archive-before-prune: events/reports older than the windows in config/logging.yaml are exported to
        compressed, checksummed daily files under archive.root, verified, and only then deleted. If the archive
        cannot be written nothing is deleted and a WARNING (Operations incident) is logged."""
        root = Path(get_setting('archive', 'root'))
        try:
            result = archive_operations(self.store, root,
                                        int(get_setting('retention', 'operations_events_days')),
                                        int(get_setting('retention', 'operations_reports_days')), now,
                                        tuple(get_setting('retention', 'high_volume_events')),
                                        int(get_setting('retention', 'high_volume_events_days')))
        except Exception as exc:   # archive root not writable, disk full, ...: keep everything
            _log.warning('operations_prune_skipped: archive unavailable (%s: %s); no rows were deleted',
                         type(exc).__name__, exc)
            failed = {'errors': [f'{type(exc).__name__}: {exc}']}
            write_prune_record(root, failed, now)
            return failed
        # T-567: decision evidence retention follows the same archive-before-prune rule (verified daily files, kept
        # indefinitely under archive.root); only this path may delete evidence (side_stores.evidence_prune_connect).
        result['evidence'] = {'archived_rows': 0, 'pruned_rows': 0, 'errors': []}
        if self.evidence is not None:
            from ideas.side_stores import evidence_prune_connect
            try:
                result['evidence'] = archive_table_days(
                    self.evidence.connect, 'decision_evidence', 'created_at', 'decision_id',
                    int(get_setting('retention', 'decision_evidence_days')), root, 'decision-evidence', now,
                    delete_connect=lambda: evidence_prune_connect(self.evidence))
            except Exception as exc:
                result['evidence'] = {'archived_rows': 0, 'pruned_rows': 0, 'errors': [f'{type(exc).__name__}: {exc}']}
            result['errors'] = result['errors'] + result['evidence']['errors']
        if result['errors']:
            _log.warning('operations_prune_errors: %s', '; '.join(result['errors'])[:1500])
        write_prune_record(root, result, now)
        if result['events']['pruned_rows'] or result['reports']['pruned_rows'] or result['evidence']['pruned_rows']:
            _log.info('operations_pruned', extra={'log_event': 'operations_pruned', 'log_fields': {
                'events_archived': result['events']['archived_rows'], 'events_pruned': result['events']['pruned_rows'],
                'reports_pruned': result['reports']['pruned_rows'],
                'evidence_archived': result['evidence']['archived_rows'],
                'evidence_pruned': result['evidence']['pruned_rows']}})
        return result

    async def batch(self):
        # T-567: the supervised operations worker starts the one-time legacy move at service start (own daemon
        # thread, idempotent; pruning waits until it finished).
        self.start_legacy_migration()
        # T-2521: the slow list's first full read (a day of rows) runs beside the probe loop: the first probe of a new
        # process never waits for it, so the board does not keep judging services by the report taken before the restart
        self._warm_slow_task = asyncio.create_task(asyncio.to_thread(self.warm_slow))
        while True:
            try:
                await self.probe()
            except (httpx.HTTPError, OSError):
                pass
            await asyncio.sleep(60)

    def router(self):
        router = APIRouter(prefix='/api/ideas/operations')
        @router.post('/events')
        async def accept(request: Request):
            if request.client and not telemetry_peer_allowed(request.client.host):
                raise HTTPException(403, 'Local telemetry only')
            # F6-09: the browser client sends one JSON array per few seconds instead of one POST per request.
            # A single object is still accepted (services and older clients).
            if int(request.headers.get('content-length', '0')) > BATCH_MAX_BYTES:
                raise HTTPException(413, 'Telemetry record too large')
            try:
                body = await request.body()
            except ClientDisconnect:
                # T-439 (03 V10): the sender went away mid-body (page closed, service restart). One line, no
                # traceback, nothing recorded; 499 is what the access log shows (the client never reads it).
                _log.info('telemetry_client_disconnected', extra={'log_event': 'telemetry_client_disconnected'})
                return Response(status_code=499)
            if len(body) > BATCH_MAX_BYTES:
                raise HTTPException(413, 'Telemetry record too large')
            try:
                parsed = json.loads(body)
            except ValueError as exc:
                raise HTTPException(422, 'Invalid telemetry record') from exc
            if getattr(request.state, 'telemetry_only', False):
                rows = parsed if isinstance(parsed, list) else [parsed]
                if any(not isinstance(r, dict) or r.get('service') not in TELEMETRY_ONLY_SERVICES for r in rows):
                    raise HTTPException(403, 'This writer posts its own rows only')
            if isinstance(parsed, list):
                if not parsed or len(parsed) > BATCH_MAX_EVENTS:
                    raise HTTPException(422, 'Invalid telemetry batch')
                # T-3970: the whole batch in ONE worker-thread hop (was one hop per event, up to 100 waits for a free thread
                # of the busiest service's pool on every page load: the page's own timing post then answered 503 / late)
                rejected = await asyncio.to_thread(self.accept_batch, parsed)
                if rejected == len(parsed):
                    raise HTTPException(422, 'Invalid telemetry record')
                return {'status': 'accepted', 'accepted': len(parsed) - rejected, 'rejected': rejected}
            if len(body) > 32768:
                raise HTTPException(413, 'Telemetry record too large')
            try:
                await asyncio.to_thread(self.accept, parsed)
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                raise HTTPException(422, 'Invalid telemetry record') from exc
            return {'status': 'accepted'}
        @router.get('/summary')
        async def summary():
            # T-4303: an expired answer is served at once while one background read renews it (never waits on the writer)
            return await asyncio.to_thread(self.summary, True, True)
        @router.get('/events')
        async def events(event: list[str] | None = Query(default=None), limit: int = Query(default=100, ge=1, le=100)):
            # FT-34: `limit` used to be ignored (limit=-1 answered 200 with rows); out-of-range now 422.
            return {'items': await asyncio.to_thread(self.events, event, limit)}
        @router.get('/logs')
        async def logs(service: str | None = Query(default=None, max_length=200),
                       level: str | None = Query(default=None, max_length=10),
                       since: str | None = Query(default=None, max_length=40),
                       until: str | None = Query(default=None, max_length=40),
                       q: str | None = Query(default=None, max_length=200),
                       limit: int = Query(default=200, ge=1, le=500)):
            """T-3414: every service's logs in one read (ideas.operations_logs; owner-only at the front door). Reads
            only: the queued rows are not flushed (at most one writer flush late)."""
            from ideas import operations_logs
            from shared.collector_state import watchdog_dir   # T-3475: the one reader of the watchdog folder
            try:
                return await asyncio.to_thread(operations_logs.read, self.store.connect, watchdog_dir(), service=service,
                                               level=level, since=since, until=until, q=q, limit=limit,
                                               cache=self.log_rows)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        @router.get('/logs/day')
        async def logs_day(day: str | None = Query(default=None, max_length=10),
                           service: str | None = Query(default=None, max_length=40),
                           hour: str | None = Query(default=None, max_length=2),
                           before: int | None = Query(default=None, ge=0),
                           q: str | None = Query(default=None, max_length=200),
                           limit: int = Query(default=500, ge=1, le=2000)):
            """T-3477: one service's whole-day docker log, one hour part a page at a time (ideas.operations_logs
            day_read over the watchdog's read-only copy; owner-only at the front door like /logs)."""
            from ideas import operations_logs
            try:
                return await asyncio.to_thread(operations_logs.day_read, operations_logs.day_logs_dir(), day=day,
                                               service=service, hour=hour, before=before, q=q, limit=limit)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        @router.get('/slow')
        async def slow():
            """T-1661: pages and data reads over budget, worst first (contract: docs/ARCHITECTURE.md section 11). Read-only."""
            return await asyncio.to_thread(self.slow)
        # T-491: the cached platform-health read model lives beside the collector it reads; it is mounted here because
        # this router is already included by the Orchestrator app (no new include point in api.py).
        outer = APIRouter()
        outer.include_router(router)

        def status_model(request: Request):
            from ideas import system_status as status_module
            state = request.app.state
            model = getattr(state, 'system_status', None)
            if model is None:
                manager = state.market
                model = status_module.wire(supervisor=state.supervisor, repo=state.repository, manager=manager,
                                           operations=self, config=manager.settings)
                state.system_status = model
            return model

        @outer.get('/api/ideas/system/status')
        async def system_status(request: Request):
            """Cached platform health for the shell strip (contract: docs/ARCHITECTURE.md section 11)."""
            return await status_model(request).get()

        # T-1216: the AI admin board's one read model (cached, single flight), built on the same status model.
        from ideas import ops_board

        def board(request: Request):
            state = request.app.state
            if getattr(state, 'ops_board', None) is None:
                view = getattr(state, 'data_collection_view', None)   # T-2509: header.readiness / header.data inputs
                state.ops_board = ops_board.wire(status_model=status_model(request), operations=self,
                                                 collection=view.get if view is not None else None,
                                                 ban=getattr(state, 'ban_state', None))
            return state.ops_board
        outer.include_router(ops_board.build_router(board))
        return outer
