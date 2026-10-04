"""Bounded asynchronous telemetry. No network call runs on a request thread."""
import contextvars
import asyncio
import json
import logging
import os
import queue
import re
import threading
import time
import uuid
from datetime import datetime, timezone
from urllib.request import Request, urlopen

request_id = contextvars.ContextVar('telemetry_request_id', default=None)
SENSITIVE = re.compile(r'token|secret|password|authorization|cookie|credential|api.?key|account|email|phone|chat.?id', re.I)


def sanitize(value, depth=0):
    if depth > 5:
        return '[DEPTH LIMIT]'
    if isinstance(value, dict):
        return {str(k): '[REDACTED]' if SENSITIVE.search(str(k)) and k != 'instrument_token' else sanitize(v, depth+1)
                for k, v in list(value.items())[:40]}
    if isinstance(value, (list, tuple)):
        return [sanitize(v, depth+1) for v in value[:20]]
    if isinstance(value, str):
        value = re.sub(r'(?i)(bearer|token)\s+\S+', r'\1 [REDACTED]', value)
        value = re.sub(r'(?i)(/bot)[^/\s]+', r'\1[REDACTED]', value)
        value = re.sub(r'(?i)((?:access_token|api_key|secret|password)=)[^&\s]+', r'\1[REDACTED]', value)
        return value[:500]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return type(value).__name__


class TelemetryClient:
    def __init__(self, service, sink=None):
        self.service, self.sink = service, sink
        self.queue = queue.Queue(maxsize=1000)
        self.dropped = 0
        self.closed = False
        self.started = time.monotonic()
        self.url = os.getenv('MARKET_TELEMETRY_URL', 'http://127.0.0.1:8001/api/operations/events')
        self.thread = threading.Thread(target=self._work, name=f'{service}-telemetry', daemon=True)
        self.thread.start()

    def close(self):
        self.closed = True
        try:
            self.queue.put_nowait(False)
        except queue.Full:
            pass
        self.thread.join(timeout=3)

    def emit(self, event, **data):
        if self.closed:
            return
        record = {'event_id': uuid.uuid4().hex, 'timestamp': datetime.now(timezone.utc).isoformat(),
                  'service': self.service, 'event': event, 'request_id': request_id.get(),
                  'data': sanitize(data)}
        try:
            self.queue.put_nowait(record)
        except queue.Full:
            self.dropped += 1

    def _work(self):
        pending = None
        while True:
            pending = pending or self.queue.get()
            if pending is False:
                return
            try:
                if self.sink:
                    self.sink(pending)
                else:
                    body = json.dumps(pending, allow_nan=False).encode()
                    with urlopen(Request(self.url, body, {'Content-Type': 'application/json'}), timeout=2) as response:
                        response.read(512)
                pending = None
                if self.closed and self.queue.empty():
                    return
            except Exception:
                if self.closed:
                    return
                time.sleep(2)


class CentralHandler(logging.Handler):
    def __init__(self, client):
        super().__init__()
        self.client = client

    def emit(self, record):
        # Free-form format arguments/exceptions can contain broker credentials.
        # Capture templates and structured sanitized fields instead of raw payloads.
        self.client.emit(getattr(record, 'athena_event', 'application_log'),
            level=record.levelname, logger=record.name,
            fields=getattr(record, 'athena_fields', {}),
            error_type=record.exc_info[0].__name__ if record.exc_info else None)


def configure(service, sink=None):
    root = logging.getLogger()
    for handler in root.handlers:
        if isinstance(handler, CentralHandler) and handler.client.service == service and not handler.client.closed:
            if sink is not None:
                handler.client.sink = sink
            return handler.client
    client = TelemetryClient(service, sink)
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    root.addHandler(CentralHandler(client))
    root.setLevel(logging.INFO)
    for name in ('uvicorn.access', 'httpx', 'httpcore'):
        logging.getLogger(name).setLevel(logging.WARNING)
    return client


class RequestTelemetry:
    """ASGI middleware records full response duration without buffering streams."""
    def __init__(self, app, client):
        self.app, self.client = app, client

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'http' and scope['path'] == '/api/runtime':
            from starlette.responses import JSONResponse
            memory = None
            if os.name == 'nt':
                import ctypes
                from ctypes import wintypes
                class MemoryCounters(ctypes.Structure):
                    _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD)] + [
                        (name, ctypes.c_size_t) for name in ('PeakWorkingSetSize', 'WorkingSetSize',
                        'QuotaPeakPagedPoolUsage', 'QuotaPagedPoolUsage', 'QuotaPeakNonPagedPoolUsage',
                        'QuotaNonPagedPoolUsage', 'PagefileUsage', 'PeakPagefileUsage')]
                counters = MemoryCounters();counters.cb = ctypes.sizeof(counters)
                kernel = ctypes.WinDLL('kernel32');kernel.GetCurrentProcess.restype = wintypes.HANDLE
                psapi = ctypes.WinDLL('psapi')
                psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(MemoryCounters), wintypes.DWORD]
                if psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
                    memory = counters.WorkingSetSize
            response = JSONResponse({'service': self.client.service, 'pid': os.getpid(),
                'cpu_seconds': time.process_time(), 'working_set_bytes': memory,
                'telemetry_queue_depth': self.client.queue.qsize(), 'telemetry_dropped': self.client.dropped})
            return await response(scope, receive, send)
        if scope['type'] != 'http' or scope['path'].startswith('/api/operations'):
            return await self.app(scope, receive, send)
        started, status, received, sent = time.perf_counter(), 500, 0, 0
        response_started = False
        streaming = False
        headers = dict(scope.get('headers', []))
        supplied = headers.get(b'x-request-id', b'').decode('ascii', errors='ignore')
        identifier = supplied if re.fullmatch(r'[A-Za-z0-9_-]{1,80}', supplied) else uuid.uuid4().hex
        supplied_correlation = headers.get(b'x-correlation-id', b'').decode('ascii', errors='ignore')
        correlation = supplied_correlation if re.fullmatch(r'[A-Za-z0-9_-]{1,80}', supplied_correlation) else identifier
        token = request_id.set(identifier)
        sample = bytearray()
        response_sample = bytearray()
        capture = scope['path'].startswith(('/api/trades', '/api/telegram/alert', '/api/notifications'))
        async def observed_receive():
            nonlocal received
            message = await receive()
            body = message.get('body', b'')
            received += len(body)
            if capture and len(sample) + len(body) <= 4096:
                sample.extend(body)
            return message
        async def observed_send(message):
            nonlocal status, sent, response_started, streaming
            if message['type'] == 'http.response.start':
                response_started = True
                streaming = b'text/event-stream' in dict(message.get('headers', [])).get(b'content-type', b'')
                status = message['status']
                message = {**message, 'headers': [*message.get('headers', []),
                    (b'x-request-id', identifier.encode()), (b'x-correlation-id', correlation.encode())]}
            body = message.get('body', b'')
            sent += len(body)
            if capture and len(response_sample) + len(body) <= 4096:
                response_sample.extend(body)
            await send(message)
        try:
            await self.app(scope, observed_receive, observed_send)
        except asyncio.CancelledError:
            if response_started:
                raise
            from starlette.responses import JSONResponse
            response = JSONResponse({'detail': 'request_cancelled', 'reason': 'server_shutting_down'}, status_code=503)
            await response(scope, receive, observed_send)
        finally:
            def decoded(sample, count):
                if not capture or count > 4096:
                    return {'capture': 'METADATA_ONLY'}
                try:
                    return sanitize(json.loads(sample))
                except (ValueError, UnicodeError):
                    return {'capture': 'NON_JSON'}
            self.client.emit('http_request', method=scope['method'], path=scope['path'], correlation_id=correlation,
                status=status, duration_ms=round((time.perf_counter()-started)*1000, 3),
                request_bytes=received, response_bytes=sent,
                streaming=streaming,
                request=decoded(sample, received), response=decoded(response_sample, sent),
                dropped_events=self.client.dropped)
            request_id.reset(token)
