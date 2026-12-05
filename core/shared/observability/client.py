"""Bounded asynchronous telemetry. No network call runs on a request thread."""
import hashlib
import asyncio
import atexit
import json
import logging
import math
import os
import queue
import re
import sys
import threading
import time
import traceback
import uuid
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from shared.observability.levels import owner_level   # T-3807: the one INFO / WARN / ALERT map
from shared.observability.redact import redact_text
from shared.observability.request_context import correlation_id, request_id   # T-3502: forwarded by service_headers
from shared.observability.service_token import telemetry_headers   # T-1190; T-3415: or the telemetry token
from shared.observability.step_timing import parse_server_timing   # T-1928
from shared.observability.settings import get as get_setting

SENSITIVE = re.compile(r'token|secret|password|authorization|cookie|credential|api.?key|account|email|phone|chat.?id', re.I)


def sanitize(value, depth=0, flags=None):
    """Redact and bound a value. M-001: NaN/Infinity become None (never reach json.dumps(allow_nan=False)); `flags`
    (a list) receives 'non_finite' when that happened."""
    if depth > 5:
        return '[DEPTH LIMIT]'
    if isinstance(value, dict):
        return {str(k): '[REDACTED]' if SENSITIVE.search(str(k)) and k != 'instrument_token' else sanitize(v, depth+1, flags)
                for k, v in list(value.items())[:40]}
    if isinstance(value, (list, tuple)):
        return [sanitize(v, depth+1, flags) for v in value[:20]]
    if isinstance(value, str):
        value = re.sub(r'(?i)(bearer|token)\s+\S+', r'\1 [REDACTED]', value)
        value = re.sub(r'(?i)(/bot)[^/\s]+', r'\1[REDACTED]', value)
        value = re.sub(r'(?i)((?:access_token|request_token|refresh_token|enctoken|api_key|secret|password)=)[^&\s]+', r'\1[REDACTED]', value)
        return value[:500]
    if isinstance(value, float) and not math.isfinite(value):
        if flags is not None:
            flags.append('non_finite')
        return None
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return type(value).__name__


class TelemetryClient:
    def __init__(self, service, sink=None):
        self.service, self.sink = service, sink
        self.queue = queue.Queue(maxsize=1000)
        self.dropped = 0
        self.poisoned = 0     # M-001: events dropped as undeliverable (serialisation / 4xx / retries exhausted)
        self.closed = False
        self.started = time.monotonic()
        self.requests = {'answered': 0, 'slow': 0, 'failed': 0, 'since': time.monotonic()}   # T-3807: the heartbeat's
        self.url = os.getenv('MARKET_TELEMETRY_URL', 'http://127.0.0.1:8001/api/ideas/operations/events')
        self.thread = threading.Thread(target=self._work, name=f'{service}-telemetry', daemon=True)
        self.thread.start()

    def close(self, wait_s: float = 3.0):
        if self.closed and not self.thread.is_alive():
            return   # closed already (a test, or configure() before the exit hook)
        self.closed = True
        try:
            self.queue.put_nowait(False)
        except queue.Full:
            pass
        self.thread.join(timeout=wait_s)

    def count_request(self, status: int, duration_ms: float) -> None:
        """T-3807: one answered request for the console heartbeat (a 5xx is failed; over request_slow_ms is slow)."""
        counts = self.requests
        counts['answered'] += 1
        counts['failed'] += int(status >= 500)
        counts['slow'] += int(duration_ms >= float(get_setting('logging', 'request_slow_ms')))

    def take_request_counts(self) -> dict:
        """The counts since the last take; they start again (the console heartbeat takes them when it is due)."""
        counts, self.requests = self.requests, {'answered': 0, 'slow': 0, 'failed': 0, 'since': time.monotonic()}
        return counts

    def emit(self, event, **data):
        if self.closed:
            return
        # T-251 (ADR-3): message and traceback are kept (redacted, size-capped), not cut to sanitize()'s 500 chars.
        long_text = {k: data.pop(k) for k in ('message', 'traceback') if data.get(k)}
        flags = []
        clean = sanitize(data, 0, flags)
        if flags:
            clean['non_finite_sanitised'] = True
        for key, text in long_text.items():
            clean[key] = redact_text(text, int(get_setting('logging', 'traceback_max_chars' if key == 'traceback'
                                                           else 'message_max_chars')))
        record = {'event_id': uuid.uuid4().hex, 'timestamp': datetime.now(timezone.utc).isoformat(),
                  'service': self.service, 'event': event, 'request_id': request_id.get(),
                  'data': clean}
        try:
            self.queue.put_nowait(record)
        except queue.Full:
            self.dropped += 1

    MAX_ATTEMPTS = 5

    def _work(self):
        pending, attempts = None, 0
        while True:
            pending = pending or self.queue.get()
            if pending is False:
                return
            try:
                if self.sink:
                    self.sink(pending)
                else:
                    body = json.dumps(pending, allow_nan=False).encode()
                    headers = {'Content-Type': 'application/json', **telemetry_headers()}   # T-1190: the collector is a write route
                    with urlopen(Request(self.url, body, headers), timeout=2) as response:
                        response.read(512)
                pending, attempts = None, 0
                if self.closed and self.queue.empty():
                    return
            except Exception as error:
                if self.closed:
                    return
                attempts += 1
                # M-001: a record that can never succeed (bad value, rejected 4xx) or has failed MAX_ATTEMPTS times
                # is dropped and counted; the head of the queue can never wedge. Only network/5xx errors retry.
                permanent = isinstance(error, (ValueError, TypeError)) or                     (isinstance(error, HTTPError) and 400 <= error.code < 500)
                if permanent or attempts >= self.MAX_ATTEMPTS:
                    self.poisoned += 1
                    pending, attempts = None, 0
                    continue
                time.sleep(2)


class CentralHandler(logging.Handler):
    def __init__(self, client):
        super().__init__()
        self.client = client

    def emit(self, record):
        # The Operations collector is the INDEX (T-251): message and traceback are kept after redaction (the same
        # text goes to journald through JsonLineHandler, the lossless copy). Plain INFO records without an event
        # name or fields stay in journald only (34k empty rows/day, performance report V10).
        if getattr(record, 'mm_console_only', False):
            return   # T-4131: the HTTP chain's console line; RequestTelemetry's http_request row is its central copy
        event = getattr(record, 'log_event', 'application_log')
        fields = getattr(record, 'log_fields', {})
        if event == 'application_log' and not fields and \
                record.levelno < _level(get_setting('logging', 'operations_plain_min_level'), logging.WARNING):
            return
        fields = record_fields(record)   # T-1002: `extra=` fields (error_class, ids) reach the Operations row too
        # T-3807: the owner level and the ref the console line shows, so the Logs page filters by the owner level and a
        # WARN / ALERT line in docker logs is matched to this row (its ids, exception text and stack)
        data = dict(level=record.levelname, logger=record.name, fields=fields, ref=record_ref(record),
                    owner_level=owner_level(record.levelname, event=getattr(record, 'log_event', None), fields=fields),
                    error_type=record.exc_info[0].__name__ if record.exc_info else None,
                    message=_message(record), traceback=_traceback(record))
        self.client.emit(event, **{k: v for k, v in data.items() if v is not None})


# Attributes every LogRecord carries; anything else on a record came from `extra=` (T-1002).
_STANDARD_RECORD_ATTRS = frozenset(logging.LogRecord('', 0, '', 0, '', (), None).__dict__) | {
    'message', 'asctime', 'taskName', 'log_event', 'log_fields', 'mm_ref', 'mm_console_only'}


def record_ref(record) -> str:
    """T-3807: a short reference of one record, the same in its console line and its central row (set once)."""
    ref = getattr(record, 'mm_ref', None)
    if not ref:
        ref = uuid.uuid4().hex[:6]
        record.mm_ref = ref
    return ref


def _redact_values(value):
    """sanitize() output with every string also passed through redact_text (credential patterns in free text)."""
    if isinstance(value, dict):
        return {k: _redact_values(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_values(v) for v in value]
    return redact_text(value) if isinstance(value, str) else value


def record_fields(record):
    """T-1002: the structured fields of a record: `log_fields` plus every `extra=` attribute (for example
    error_class, error, request ids), sanitised (credential-named keys dropped to [REDACTED], sizes capped) and
    redacted. Before this only `log_fields` were rendered, so `log.warning('x_failed', extra={'error_class': ...})`
    lost the reason in journald / container logs."""
    fields = dict(getattr(record, 'log_fields', None) or {})
    for key, value in record.__dict__.items():
        if key not in _STANDARD_RECORD_ATTRS and not key.startswith('_') and key not in fields:
            fields[key] = value
    return _redact_values(sanitize(fields)) if fields else {}


def _level(name, default):
    value = logging.getLevelName(str(name).upper())
    return value if isinstance(value, int) else default


def _message(record):
    try:
        return record.getMessage()
    except Exception:
        return str(record.msg)


def _traceback(record):
    if not record.exc_info:
        return None
    try:
        return ''.join(traceback.format_exception(*record.exc_info))
    except Exception:
        return None


class JsonLineHandler(logging.StreamHandler):
    """One JSON object per log record on stderr (journald): ts, level, service, logger, event, message,
    fields, exc_type, traceback, request_id. Credential-looking values are redacted; sizes are capped."""
    def __init__(self, service, stream=None):
        super().__init__(stream)
        self.service = service
        self.setLevel(_level(get_setting('logging', 'journal_level'), logging.INFO))
        # T-1138: MM_LOG_FORMAT=text (set in Docker) prints one plain-English line per record; json stays the default
        self.text = (os.environ.get('MM_LOG_FORMAT') or os.environ.get('MIA_LOG_FORMAT', 'json')).strip().lower() == 'text'

    def format(self, record):
        line = {'ts': datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec='milliseconds'),
                'level': record.levelname, 'service': self.service, 'logger': record.name,
                'message': redact_text(_message(record), int(get_setting('logging', 'message_max_chars')))}
        if getattr(record, 'log_event', None):
            line['event'] = record.log_event
        fields = record_fields(record)   # T-1002: log_fields and `extra=` fields
        if fields:
            line['fields'] = fields
        rid = request_id.get()
        if rid:
            line['request_id'] = rid
        if record.exc_info:
            line['exc_type'] = record.exc_info[0].__name__
            text = _traceback(record)
            if text:
                line['traceback'] = redact_text(text, int(get_setting('logging', 'traceback_max_chars')))
        if self.text:   # T-1138: readable console text; the structured copy goes to the central collector
            from .console_text import text_line
            line['ref'] = record_ref(record)   # T-3807: matches the central row (WARN / ALERT lines show it)
            return text_line(line)
        return json.dumps(line, ensure_ascii=False, default=str)

    def emit(self, record):
        try:
            self.stream = sys.stderr   # follow stderr redirection (tests, journald pipe re-open)
            for text in self._console(record) if self.text else [self.format(record)]:
                self.stream.write(text + '\n')
            self.flush()
        except Exception:
            self.handleError(record)

    # T-3807: the console says a repeating line once and then counts it (repeats.RepeatGate), and a service that would
    # otherwise stay silent says it is working (heartbeat); `clock` is injectable for tests
    clock = staticmethod(time.monotonic)
    HEARTBEAT_S = 900.0
    gate = None

    def _start(self, now: float) -> None:
        if self.gate is None:
            from .repeats import RepeatGate
            self.gate, self.printed_at, self.beat_at = RepeatGate(), now, now

    def _console_record(self, record) -> dict:
        """The dict the owner line is built from: the record's words, fields and, for an exception, its type, its
        last line and its stack (all redacted; review 17 Nov, B1)."""
        from .console_text import exception_line
        rec = {'level': record.levelname, 'logger': record.name,
               'message': redact_text(_message(record), int(get_setting('logging', 'message_max_chars'))),
               'fields': record_fields(record)}
        if getattr(record, 'log_event', None):
            rec['event'] = record.log_event
        if record.exc_info and record.exc_info[0] is not None:
            rec['exc_type'] = record.exc_info[0].__name__
            rec['exc_message'] = redact_text(exception_line(record.exc_info[1]), 300)
            text = _traceback(record)
            if text:
                rec['traceback'] = redact_text(text, int(get_setting('logging', 'traceback_max_chars')))
        return rec

    def _console(self, record) -> list[str]:
        from .console_text import needs_stack, safe_owner_line, stack_tail
        from .repeats import GROUPED
        try:
            rec = self._console_record(record)
        except Exception:   # noqa: BLE001 - review 17 Nov (S4): the line is never lost to its formatter
            rec = {'level': record.levelname, 'logger': record.name, 'message': redact_text(_message(record), 2000),
                   'fields': {}}
        owned = safe_owner_line(rec)
        if owned is None:
            return []
        level, words = owned
        stack = stack_tail(rec.get('traceback')) if needs_stack(rec, record.levelno) else []
        now = self.clock()
        with self.lock:
            self._start(now)
            event = rec.get('event') or _event_name(rec['message'])
            group = GROUPED.get(event or '')
            value = _number(rec['message'], rec['fields'], group[0]) if group else None
            show, out = self.gate.admit(level, words, now, event=event, value=value)
            if show:
                out.append(f"{level:<5} {words}" + (f" (ref {record_ref(record)})" if level != 'INFO' else ''))
                out += stack
            if out:
                self.printed_at = now
        return out

    def sweep(self, take_counts=None) -> list[str]:
        """The repeat summaries whose window ended, and the heartbeat when it is due; written to stderr.
        ``take_counts`` (TelemetryClient.take_request_counts) is called only when the heartbeat is due, so the line
        shows the requests of exactly that period (review 17 Nov, S2)."""
        if not self.text:
            return []
        now = self.clock()
        with self.lock:
            self._start(now)
            out = self.gate.sweep(now)
            if now - self.beat_at >= self.HEARTBEAT_S:
                requests = take_counts() if take_counts is not None else None
                beat = heartbeat_line(requests or {}, silent=now - self.printed_at >= self.HEARTBEAT_S,
                                      minutes=round((now - self.beat_at) / 60), busy=_busy_words())
                self.beat_at = now
                if beat:
                    out.append(beat)
            if out:
                self.printed_at = now
        self._write(out)
        return out

    def close(self):
        """Review 17 Nov (S3): the counted repeats are said before the handler goes (logging.shutdown at exit, and
        configure() replacing the handlers), so "39 more times" is never lost."""
        if self.text and self.gate is not None:
            with self.lock:
                out = self.gate.flush(self.clock())
            self._write(out)
        super().close()

    @staticmethod
    def _write(lines) -> None:
        if not lines:
            return
        try:
            stream = sys.stderr
            for text in lines:
                stream.write(text + '\n')
            stream.flush()
        except Exception:   # noqa: BLE001 - a closed stderr (container stopping): nothing to say it on
            pass


_EVENT_HEAD = re.compile(r'^([a-z][a-z0-9_]+)(?:\s|$)')


def _event_name(message: str) -> str | None:
    hit = _EVENT_HEAD.match(message or '')
    return hit.group(1) if hit else None


def _number(message: str, fields: dict, key: str) -> float | None:
    """The number ``key`` of a record (its field, else its message's key=value), for the worst-case summary."""
    raw = fields.get(key)
    if raw is None:
        hit = re.search(rf'(?:^|\s){re.escape(key)}=([0-9.]+)', message or '')
        raw = hit.group(1) if hit else None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


_BUSY: list = []   # T-4071: the process's own "what is running now" (set_busy), read by the heartbeat


def set_busy(describe) -> None:
    """T-4071 (owner 17 Nov 2026: a job ran an hour while the log said 'nothing to report'): a process that runs work
    of its own (the jobs loop) says what runs now; ``describe()`` -> plain words, or None / '' when idle."""
    _BUSY[:] = [describe]


def _busy_words() -> str | None:
    for describe in _BUSY:
        try:
            words = describe()
        except Exception:  # noqa: BLE001 - the heartbeat never fails on its describer
            words = None
        if words:
            return str(words)
    return None


def heartbeat_line(requests: dict, *, silent: bool, minutes: int, busy: str | None = None) -> str | None:
    """T-3807: the periodic 'still working' line: the requests answered when there were any, else a plain 'nothing to
    report' when the service printed nothing in the period; None when neither (it already spoke). T-4071: while work
    runs (``busy``) it says what runs, never 'nothing to report'."""
    answered = int(requests.get('answered') or 0)
    if answered:
        slow, failed = int(requests.get('slow') or 0), int(requests.get('failed') or 0)
        return (f"INFO  Working: answered {answered:,} requests in the last {minutes} min "
                f"({slow} slow, {failed} failed)")
    if silent and busy:
        return f"INFO  Working: {busy}"
    if silent:
        return f"INFO  Working: nothing to report in the last {minutes} min"
    return None


def _sweeper(handler: 'JsonLineHandler', client: 'TelemetryClient', every_s: float = 30.0) -> None:
    """Daemon loop: every ``every_s`` the console's ended repeat windows and the heartbeat (T-3807)."""
    while not client.closed:
        time.sleep(every_s)
        handler.sweep(client.take_request_counts)


def configure(service, sink=None):
    from shared.observability.container_stream import mirror_to_container
    mirror_to_container()   # T-3417: a process started by hand (docker exec) also shows in `docker logs`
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
    console = JsonLineHandler(service)
    root.addHandler(console)
    root.setLevel(logging.INFO)
    for name in ('uvicorn.access', 'httpx', 'httpcore'):
        logging.getLogger(name).setLevel(logging.WARNING)
    # T-3807: uvicorn's own start / stop lines ("Started server process [1]") go through the same console words
    uvicorn = logging.getLogger('uvicorn')
    for handler in list(uvicorn.handlers):
        uvicorn.removeHandler(handler)
    uvicorn.propagate = True
    if console.text:
        threading.Thread(target=_sweeper, args=(console, client), name=f'{service}-log-summary', daemon=True).start()
    # review 17 Nov (B1): the queued central rows are sent at exit (close() hands the worker its end mark and waits)
    atexit.register(client.close)
    return client


def linux_rss_bytes(statm: str = '/proc/self/statm') -> int | None:
    """Resident set size of this process from /proc/self/statm (second field, in pages); None when unreadable."""
    try:
        with open(statm, encoding='ascii') as handle:
            pages = int(handle.read().split()[1])
        return pages * os.sysconf('SC_PAGE_SIZE') if pages > 0 else None
    except (OSError, ValueError, IndexError, AttributeError):
        return None


# A service answers an EXPECTED unavailable state (market-data while Kite is logged out: market_data.api
# KITE_LOGIN_TAG) with this response header. The http_request row records it as data.unavailable, and the Operations
# 5xx figures (ops_minutes.counts_as_server_error) count such answers apart from server faults.
UNAVAILABLE_HEADER_BYTES = b'x-marketmind-unavailable'
_UNAVAILABLE_RE = re.compile(r'[a-z0-9][a-z0-9-]{0,39}')


def unavailable_tag(raw) -> str | None:
    tag = (raw or b'').decode('latin-1').strip().lower() if isinstance(raw, (bytes, bytearray)) else str(raw or '').strip().lower()
    return tag if _UNAVAILABLE_RE.fullmatch(tag) else None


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
            else:
                memory = linux_rss_bytes()   # T-439 (03 V15): resident memory on the live (Linux) services
            response = JSONResponse({'service': self.client.service, 'pid': os.getpid(),
                'cpu_seconds': time.process_time(), 'working_set_bytes': memory,
                'telemetry_queue_depth': self.client.queue.qsize(), 'telemetry_dropped': self.client.dropped,
                'telemetry_poisoned': getattr(self.client, 'poisoned', 0)})
            return await response(scope, receive, send)
        if scope['type'] != 'http' or scope['path'].startswith('/api/ideas/operations'):
            return await self.app(scope, receive, send)
        started, status, received, sent = time.perf_counter(), 500, 0, 0
        response_started = False
        streaming = False
        unavailable = None   # the service's own UNAVAILABLE_HEADER tag on a 5xx (an expected state, not a fault)
        steps: dict[str, float] = {}
        headers = dict(scope.get('headers', []))
        supplied = headers.get(b'x-request-id', b'').decode('ascii', errors='ignore')
        identifier = supplied if re.fullmatch(r'[A-Za-z0-9_-]{1,80}', supplied) else uuid.uuid4().hex
        supplied_correlation = headers.get(b'x-correlation-id', b'').decode('ascii', errors='ignore')
        correlation = supplied_correlation if re.fullmatch(r'[A-Za-z0-9_-]{1,80}', supplied_correlation) else identifier
        token = request_id.set(identifier)
        correlation_token = correlation_id.set(correlation)   # T-3502: service_headers() forwards it downstream
        sample = bytearray()
        response_sample = bytearray()
        # T-2508 R2: trades' tracked-setup routes only (/api/trades, /active, /<id>/observations), as before the rename; the
        # former /api/tracker/* routes (personal trades, journal, analytics) now share the /api/trades prefix and stay out
        capture = bool(_CAPTURED_PATH.match(scope['path']))
        async def observed_receive():
            nonlocal received
            message = await receive()
            body = message.get('body', b'')
            received += len(body)
            if capture and len(sample) + len(body) <= 4096:
                sample.extend(body)
            return message
        async def observed_send(message):
            nonlocal status, sent, response_started, streaming, unavailable, steps
            if message['type'] == 'http.response.start':
                response_started = True
                sent_headers = dict(message.get('headers', []))
                streaming = b'text/event-stream' in sent_headers.get(b'content-type', b'')
                status = message['status']
                unavailable = unavailable_tag(sent_headers.get(UNAVAILABLE_HEADER_BYTES))
                steps = parse_server_timing(sent_headers.get(b'server-timing'))   # T-1928: the handler's own steps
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
            from shared.observability.errors import CANCELLED_DETAIL, CANCELLED_REASON
            response = JSONResponse({'detail': CANCELLED_DETAIL, 'reason': CANCELLED_REASON}, status_code=503)
            await response(scope, receive, observed_send)
        finally:
            def decoded(sample, count):
                if not capture or count > 4096:
                    return {'capture': 'METADATA_ONLY'}
                try:
                    return sanitize(json.loads(sample))
                except (ValueError, UnicodeError):
                    return {'capture': 'NON_JSON'}
            duration_ms = round((time.perf_counter()-started)*1000, 3)
            count = getattr(self.client, 'count_request', None)   # T-3807: the console heartbeat's counts
            if count is not None:
                count(status, duration_ms)
            keep_rate = _request_sample(scope['method'], status, duration_ms, identifier)
            if keep_rate is not None:
                self.client.emit('http_request', method=scope['method'], path=scope['path'], correlation_id=correlation,
                    status=status, duration_ms=duration_ms, **({"sampled": keep_rate} if keep_rate < 1 else {}),
                    **({"unavailable": unavailable} if unavailable and status >= 500 else {}),
                    **({"steps_ms": steps} if steps else {}),
                    request_bytes=received, response_bytes=sent,
                    streaming=streaming, **_route_and_caller(scope, headers),
                    request=decoded(sample, received), response=decoded(response_sample, sent),
                    dropped_events=self.client.dropped)
            correlation_id.reset(correlation_token)
            request_id.reset(token)


_CALLER = re.compile(r'[a-z0-9-]{1,32}')
# T-2985: the caller tag of a service's own start-up warm reads (ideas.startup_warm): they build the caches before any
# user read and are no user's wait, so the read-time judgements (page_timing, the reliability restart measure) leave
# them out. Before, the ~13 warm builds (3.5-12.9 s each, run together) were ~20 % of the reads in the 5 minutes after
# an ideas restart and were most of its restart p95 of 4.7 s.
STARTUP_WARM_CALLER = 'startup-warm'


def unjudged_callers() -> tuple[str, ...]:
    """T-3289: the caller tags whose reads are no user's wait, so the read-time budgets and the slow list
    (page_timing.api_rows_since) leave them out: the start-up warm (T-2985) and every bulk-lane caller of
    core/config/kite_limits.yaml ``lanes`` (candle refreshes, replay-lab, backtest, jobs: kite_history.lane_for, the one
    lane rule). Live 10 Nov: market-data's history read p95 796 ms over its 500 ms budget, 13,000 of its 13,545 reads
    from bulk callers queued behind Kite's history limit while its median was 65 ms. A page's read (server-chart,
    desk-watch-chart, browser, ...) is still judged. The reliability restart measure keeps the bulk reads in its own
    batch split (T-3025) and leaves out the start-up warm only."""
    from shared.contracts.kite_history import CALLER_LANES
    return (STARTUP_WARM_CALLER, *sorted(tag for tag, lane in CALLER_LANES.items() if lane == "bulk"))


def _route_and_caller(scope, headers) -> dict:
    """T-1661: the matched route template (e.g. '/api/market-insight/{symbol}', never a value; known only once the app
    routed the request) and who called, as a class: an explicit X-MarketMind-Caller tag ('[a-z0-9-]', e.g. 'jobs'), else
    'browser' / 'web-server' (the Next.js server) / 'service' (a Python HTTP client) / 'other' from the user agent. The
    user agent itself is never recorded."""
    out = {}
    template = getattr(scope.get('route'), 'path', None)
    if isinstance(template, str) and template.startswith('/'):
        out['route'] = (scope.get('root_path') or '') + template
    out['caller'] = caller_class(headers.get(b'x-marketmind-caller', b'').decode('ascii', errors='ignore'),
                                 headers.get(b'user-agent', b'').decode('ascii', errors='ignore'))
    return out


def caller_class(tag: str | None, agent: str | None) -> str:
    """The one caller rule (T-1661; T-2258: also the Tracker's shared positions build for other services): the explicit
    X-MarketMind-Caller tag when valid, else 'browser' / 'service' (a Python HTTP client) / 'web-server' / 'other' from
    the user agent."""
    tag = (tag or '').strip().lower()
    if _CALLER.fullmatch(tag):
        return tag
    agent = (agent or '').lower()
    return ('browser' if agent.startswith('mozilla') else
            'service' if agent.startswith(('python-httpx', 'python-requests', 'python-urllib', 'aiohttp')) else
            'web-server' if agent.startswith(('node', 'undici', 'next.js')) else 'other')


_CAPTURED_PATH = re.compile(r'^(?:/api/trades(?:/active|/[^/]+/observations)?|/api/notifications.*)$')


def _request_sample(method, status, duration_ms, identifier):
    """Rate at which this request row is kept: 1 (always) for errors, writes and slow requests; otherwise the
    configured success-GET fraction, chosen deterministically from the request id. None = drop this row."""
    rate = float(get_setting('logging', 'request_success_get_sample'))
    if rate >= 1 or method != 'GET' or status >= 400 or duration_ms >= float(get_setting('logging', 'request_slow_ms')):
        return 1.0
    bucket = int(hashlib.sha1(identifier.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return rate if bucket < rate else None
