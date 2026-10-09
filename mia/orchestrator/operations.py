"""Central operational records and bounded service probes, independent of signals."""
import asyncio
import json
import logging
import math
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException, Query, Request, Response
from starlette.requests import ClientDisconnect

from market_observability.archive import archive_operations
from market_observability.client import sanitize
from market_observability.redact import redact_text
from market_observability.settings import get as get_setting

_log = logging.getLogger('orchestrator.operations')

# Long-running services plus the after-close batch processes (T-216: batch telemetry was rejected as an
# unknown service, so a failed nightly job never reached the collector).
SERVICES = frozenset({'ATHENA', 'ORCHESTRATOR', 'TRACKER', 'NOTIFIER', 'CLIENT', 'INSIGHT', 'INSIGHT_DATA',
                      'BATCH_SCHEDULER', 'MARKET_EVENTS', 'INSIGHT_ARCHIVE', 'BACKTEST', 'SIGNAL_ENGINE'})
# Batch events that surface as incidents (ERROR) or warnings on the Batch page / Operations tab.
BATCH_MAX_BYTES, BATCH_MAX_EVENTS = 262144, 100
BATCH_ALERT_EVENTS = ('batch_job_failed', 'market_events_source_unavailable', 'market_events_ban_push_failed')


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


class Operations:
    def __init__(self, repository, urls, deferred=()):
        # F7-10: `deferred` services are deliberately not deployed (e.g. the Notifier while forwarding is deferred);
        # an unreachable one is reported as NOT_DEPLOYED, not as a failure.
        self.repo, self.urls, self.deferred = repository, urls, frozenset(deferred)
        self.probe_lock = asyncio.Lock()
        self._write_lock = threading.Lock()
        self.previous_cpu = {}
        with self.repo.connect() as conn:
            conn.executescript('''
            CREATE TABLE IF NOT EXISTS operational_events (
                event_id TEXT PRIMARY KEY, timestamp TEXT NOT NULL,
                service TEXT NOT NULL, event TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS operational_timestamp ON operational_events(timestamp);
            CREATE TABLE IF NOT EXISTS operational_reports (
                captured_at TEXT PRIMARY KEY, payload TEXT NOT NULL);
            ''')

    def accept(self, event):
        if event.get('service') not in SERVICES:
            raise ValueError('Unknown telemetry service')
        if not isinstance(event.get('event_id'), str) or not isinstance(event.get('event'), str):
            raise ValueError('Invalid telemetry identity')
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
        with self._write_lock:
            with self.repo.connect() as conn:
                conn.execute('INSERT OR IGNORE INTO operational_events VALUES (?,?,?,?,?)',
                    (clean['event_id'], clean['timestamp'], clean['service'], clean['event'], json.dumps(clean, allow_nan=False)))

    def events(self, names=None, limit=100):
        """Newest records first; `names` limits to those event names (e.g. batch incidents that would
        otherwise be buried under request records)."""
        names = [str(n) for n in (names or [])][:20]
        where = f" WHERE event IN ({','.join('?' * len(names))})" if names else ''
        with self.repo.connect() as conn:
            return [json.loads(row['payload']) for row in conn.execute(
                f'SELECT payload FROM operational_events{where} ORDER BY timestamp DESC LIMIT ?',
                (*names, max(1, min(int(limit), 100))))]

    def summary(self):
        # T-250 V7: no payload is decoded in Python; SQL filters and extracts only service/duration/status, and the
        # result is cached for OPERATIONS_SUMMARY_CACHE_SECONDS (default 10) so several open dashboards share one query.
        try:
            ttl = float(os.getenv('OPERATIONS_SUMMARY_CACHE_SECONDS', '') or 10)
        except ValueError:
            ttl = 10.0
        cached = getattr(self, '_summary_cache', None)
        if cached and time.monotonic() - cached[0] < ttl:
            return cached[1]
        with self.repo.connect() as conn:
            rows = conn.execute("SELECT service, json_extract(payload,'$.data.duration_ms') AS duration_ms,"
                " json_extract(payload,'$.data.status') AS status FROM operational_events"
                " WHERE event='http_request' AND timestamp >= strftime('%Y-%m-%dT%H:%M:%S','now','-1 hour')"
                " AND COALESCE(json_extract(payload,'$.data.streaming'),0)=0 ORDER BY timestamp DESC LIMIT 10000").fetchall()
            latest = conn.execute('SELECT payload FROM operational_reports ORDER BY captured_at DESC LIMIT 1').fetchone()
        groups = {}
        for row in rows:
            groups.setdefault(row['service'], []).append({'duration_ms': row['duration_ms'], 'status': row['status'] if isinstance(row['status'], (int, float)) else 0})
        def percentile(values, p):
            return sorted(values)[max(0, math.ceil(len(values)*p)-1)] if values else None
        metrics = {}
        for name, items in groups.items():
            durations = [i['duration_ms'] for i in items if isinstance(i.get('duration_ms'), (int, float))]
            metrics[name] = {'sample_size': len(items), 'errors': sum(i.get('status', 0) >= 500 for i in items),
                'p50_ms': percentile(durations, .50), 'p95_ms': percentile(durations, .95), 'p99_ms': percentile(durations, .99)}
        result = {'window': 'last hour, at most 10000 events', 'request_metrics': metrics,
                'latest_batch': json.loads(latest['payload']) if latest else None,
                'methodology': 'Observed application HTTP durations and separate reachability probes; neither measures strategy accuracy.'}
        self._summary_cache = (time.monotonic(), result)
        return result

    async def probe(self):
        async with self.probe_lock:
            async with httpx.AsyncClient(timeout=3) as client:
                async def one(name, url):
                    started = time.perf_counter()
                    try:
                        # A deferred service gets a short timeout: it reads UP if it happens to run, and an absent
                        # one no longer holds the 60 s batch for the 3 s default (UI committee finding).
                        response = await client.get(url, timeout=0.5 if name in self.deferred else 3)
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
                        return {'service': name, 'status': 'UP' if response.is_success else 'DEGRADED', **metrics,
                            'http_status': response.status_code, 'probe_ms': round((time.perf_counter()-started)*1000, 2)}
                    except httpx.HTTPError as exc:
                        if name in self.deferred:
                            return {'service': name, 'status': 'NOT_DEPLOYED', 'note': 'deferred: not deployed while forwarding is deferred',
                                'probe_ms': round((time.perf_counter()-started)*1000, 2)}
                        return {'service': name, 'status': 'UNAVAILABLE', 'error_type': type(exc).__name__,
                            'probe_ms': round((time.perf_counter()-started)*1000, 2)}
                results = await asyncio.gather(*(one(name, url) for name, url in self.urls.items()))
            report = {'captured_at': datetime.now(timezone.utc).isoformat(), 'services': results,
                      'interval_seconds': 60, 'probe_is_not_broker_auth_or_data_health': True}
            # 8 Oct: the write runs off the event loop; a writer holding the lock must never freeze /health or the API.
            def _store():
                with self.repo.connect() as conn:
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
        self._last_prune = time.monotonic()
        return self.prune()

    def prune(self, now=None):
        """Archive-before-prune: events/reports older than the windows in config/logging.yaml are exported to
        compressed, checksummed daily files under archive.root, verified, and only then deleted. If the archive
        cannot be written nothing is deleted and a WARNING (Operations incident) is logged."""
        try:
            result = archive_operations(self.repo, Path(get_setting('archive', 'root')),
                                        int(get_setting('retention', 'operations_events_days')),
                                        int(get_setting('retention', 'operations_reports_days')), now)
        except Exception as exc:   # archive root not writable, disk full, ...: keep everything
            _log.warning('operations_prune_skipped: archive unavailable (%s: %s); no rows were deleted',
                         type(exc).__name__, exc)
            return {'errors': [f'{type(exc).__name__}: {exc}']}
        if result['errors']:
            _log.warning('operations_prune_errors: %s', '; '.join(result['errors'])[:1500])
        if result['events']['pruned_rows'] or result['reports']['pruned_rows']:
            _log.info('operations_pruned', extra={'athena_event': 'operations_pruned', 'athena_fields': {
                'events_archived': result['events']['archived_rows'], 'events_pruned': result['events']['pruned_rows'],
                'reports_pruned': result['reports']['pruned_rows']}})
        return result

    async def batch(self):
        while True:
            try:
                await self.probe()
            except (httpx.HTTPError, OSError):
                pass
            await asyncio.sleep(60)

    def router(self):
        router = APIRouter(prefix='/api/operations')
        @router.post('/events')
        async def accept(request: Request):
            if request.client and request.client.host not in {'127.0.0.1', '::1', 'testclient'}:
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
                _log.info('telemetry_client_disconnected', extra={'athena_event': 'telemetry_client_disconnected'})
                return Response(status_code=499)
            if len(body) > BATCH_MAX_BYTES:
                raise HTTPException(413, 'Telemetry record too large')
            try:
                parsed = json.loads(body)
            except ValueError as exc:
                raise HTTPException(422, 'Invalid telemetry record') from exc
            if isinstance(parsed, list):
                if not parsed or len(parsed) > BATCH_MAX_EVENTS:
                    raise HTTPException(422, 'Invalid telemetry batch')
                rejected = 0
                for event in parsed:
                    try:
                        await asyncio.to_thread(self.accept, event)
                    except (ValueError, KeyError, TypeError, AttributeError):
                        rejected += 1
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
            return await asyncio.to_thread(self.summary)
        @router.get('/events')
        async def events(event: list[str] | None = Query(default=None), limit: int = Query(default=100, ge=1, le=100)):
            # FT-34: `limit` used to be ignored (limit=-1 answered 200 with rows); out-of-range now 422.
            return {'items': await asyncio.to_thread(self.events, event, limit)}
        @router.post('/batch')
        async def batch():
            return await self.probe()
        return router
