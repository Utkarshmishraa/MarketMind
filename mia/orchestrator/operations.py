"""Central operational records and bounded service probes, independent of signals."""
import asyncio
import json
import math
import threading
import time
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, HTTPException, Query, Request

from market_observability.client import sanitize

# Long-running services plus the after-close batch processes (T-216: batch telemetry was rejected as an
# unknown service, so a failed nightly job never reached the collector).
SERVICES = frozenset({'ATHENA', 'ORCHESTRATOR', 'TRACKER', 'NOTIFIER', 'CLIENT', 'INSIGHT', 'INSIGHT_DATA',
                      'BATCH_SCHEDULER', 'MARKET_EVENTS', 'INSIGHT_ARCHIVE', 'BACKTEST'})
# Batch events that surface as incidents (ERROR) or warnings on the Batch page / Operations tab.
BATCH_ALERT_EVENTS = ('batch_job_failed', 'market_events_source_unavailable', 'market_events_ban_push_failed')


class Operations:
    def __init__(self, repository, urls):
        self.repo, self.urls = repository, urls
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
        with self.repo.connect() as conn:
            rows = conn.execute("SELECT payload FROM operational_events WHERE timestamp >= strftime('%Y-%m-%dT%H:%M:%S','now','-1 hour') ORDER BY timestamp DESC LIMIT 10000").fetchall()
            latest = conn.execute('SELECT payload FROM operational_reports ORDER BY captured_at DESC LIMIT 1').fetchone()
        groups = {}
        for row in rows:
            item = json.loads(row['payload'])
            if item['event'] != 'http_request' or item['data'].get('streaming'):
                continue
            groups.setdefault(item['service'], []).append(item['data'])
        def percentile(values, p):
            return sorted(values)[max(0, math.ceil(len(values)*p)-1)] if values else None
        metrics = {}
        for name, items in groups.items():
            durations = [i['duration_ms'] for i in items if isinstance(i.get('duration_ms'), (int, float))]
            metrics[name] = {'sample_size': len(items), 'errors': sum(i.get('status', 0) >= 500 for i in items),
                'p50_ms': percentile(durations, .50), 'p95_ms': percentile(durations, .95), 'p99_ms': percentile(durations, .99)}
        return {'window': 'last hour, at most 10000 events', 'request_metrics': metrics,
                'latest_batch': json.loads(latest['payload']) if latest else None,
                'methodology': 'Observed application HTTP durations and separate reachability probes; neither measures strategy accuracy.'}

    async def probe(self):
        async with self.probe_lock:
            async with httpx.AsyncClient(timeout=3) as client:
                async def one(name, url):
                    started = time.perf_counter()
                    try:
                        response = await client.get(url)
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
                        return {'service': name, 'status': 'UNAVAILABLE', 'error_type': type(exc).__name__,
                            'probe_ms': round((time.perf_counter()-started)*1000, 2)}
                results = await asyncio.gather(*(one(name, url) for name, url in self.urls.items()))
            report = {'captured_at': datetime.now(timezone.utc).isoformat(), 'services': results,
                      'interval_seconds': 60, 'probe_is_not_broker_auth_or_data_health': True}
            with self.repo.connect() as conn:
                conn.execute('INSERT INTO operational_reports VALUES (?,?)', (report['captured_at'], json.dumps(report)))
                conn.execute("DELETE FROM operational_events WHERE timestamp < strftime('%Y-%m-%dT%H:%M:%S','now','-14 days')")
                conn.execute("DELETE FROM operational_reports WHERE captured_at < strftime('%Y-%m-%dT%H:%M:%S','now','-14 days')")
            return report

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
            if int(request.headers.get('content-length', '0')) > 32768:
                raise HTTPException(413, 'Telemetry record too large')
            body = await request.body()
            if len(body) > 32768:
                raise HTTPException(413, 'Telemetry record too large')
            try:
                event = json.loads(body)
                await asyncio.to_thread(self.accept, event)
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                raise HTTPException(422, 'Invalid telemetry record') from exc
            return {'status': 'accepted'}
        @router.get('/summary')
        async def summary():
            return await asyncio.to_thread(self.summary)
        @router.get('/events')
        async def events(event: list[str] | None = Query(default=None)):
            return {'items': await asyncio.to_thread(self.events, event)}
        @router.post('/batch')
        async def batch():
            return await self.probe()
        return router
