"""HTTP performance helpers for the Orchestrator (T-250 WS-A; performance review V1, V5, V6).

* `SelectiveGZip` - gzip for JSON / JS / CSS / HTML, never for the decision SSE stream or binary images.
* `JsonETag` - (T-570) an ETag on every 200 JSON GET under /api/ and 304 Not Modified when the request's
  If-None-Match names it, so an unchanged poll sends no body. SelectiveGZip wraps it (hash of the plain body).
* `json_body` / `json_off_loop` - (T-1515) a large JSON body encoded the way FastAPI encodes a returned dict, but
  in a worker thread, so a 1 MB list read does not hold the event loop while every other read waits.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import threading
import time
from collections import OrderedDict
from typing import Any

from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, Response
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.gzip import GZipMiddleware, GZipResponder

GZIP_KEEP_MIN_BYTES = 512_000      # a body this big is worth keeping its compressed bytes
GZIP_KEEP_MAX_BYTES = 4_000_000    # ... unless the compressed result is bigger than this (memory)
GZIP_KEEP_ENTRIES = 4
_GZIP_KEPT: OrderedDict = OrderedDict()   # (blake2b of the plain body, level) -> compressed bytes
_GZIP_LOCK = threading.Lock()


class OffLoopGZipResponder(GZipResponder):
    """T-2677: Starlette's gzip responder, but a whole (single-message) body is compressed in a worker thread.

    Replay of the 4 Nov copy (the real app, the in-session read mix): Starlette compressed every body at level 9 on the
    event loop, and ``gzip.py:write`` was the largest share (25 %) of the loop thread's samples inside its late wake-ups
    (a 0.5-1 MB list or inbox body each time). zlib releases the GIL while it deflates, so in a worker thread the loop
    keeps serving. Same level, same headers (Vary, Content-Encoding, Content-Length), same decoded bytes; streamed
    bodies and small or excluded ones take Starlette's own path unchanged."""

    def _compressed(self, raw: bytes) -> bytes:
        """The gzip of ``raw`` (worker thread). T-4244 (the Research rules tab: a 13 MB body, 0.9 MB gzipped, level 9 took
        ~0.27 s of every read of an unchanged library, 1.3 s with the machine busy): the compressed bytes of a big body are
        kept by the body's own digest, so the same bytes again are compressed once. Same bytes out as compressing them."""
        if len(raw) < GZIP_KEEP_MIN_BYTES:
            return self.apply_compression(raw, more_body=False)
        key = (hashlib.blake2b(raw, digest_size=16).digest(), getattr(self.gzip_file, "compresslevel", None))
        with _GZIP_LOCK:
            hit = _GZIP_KEPT.get(key)
            if hit is not None:
                _GZIP_KEPT.move_to_end(key)
                return hit
        body = self.apply_compression(raw, more_body=False)
        if len(body) <= GZIP_KEEP_MAX_BYTES:
            with _GZIP_LOCK:
                _GZIP_KEPT[key] = body
                while len(_GZIP_KEPT) > GZIP_KEEP_ENTRIES:
                    _GZIP_KEPT.popitem(last=False)
        return body

    async def send_with_compression(self, message) -> None:
        if (message["type"] != "http.response.body" or self.started or self.content_encoding_set
                or self.content_type_is_excluded or message.get("more_body", False)
                or len(message.get("body", b"")) < self.minimum_size):
            await super().send_with_compression(message)
            return
        self.started = True
        body = await asyncio.to_thread(self._compressed, message.get("body", b""))
        headers = MutableHeaders(raw=self.initial_message["headers"])
        headers.add_vary_header("Accept-Encoding")
        if body != message["body"]:
            headers["Content-Encoding"] = self.content_encoding
            headers["Content-Length"] = str(len(body))
            message["body"] = body
        await self.send(self.initial_message)
        await self.send(message)


class OffLoopGZip(GZipMiddleware):
    """GZipMiddleware with ``OffLoopGZipResponder`` for clients that accept gzip (T-2677)."""

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and "gzip" in Headers(scope=scope).get("Accept-Encoding", ""):
            await OffLoopGZipResponder(self.app, self.minimum_size, compresslevel=self.compresslevel)(
                scope, receive, send)
            return
        await super().__call__(scope, receive, send)


class SelectiveGZip:
    """Wraps the gzip middleware (OffLoopGZip, T-2677) but passes SSE and image routes straight through (gzip would
    buffer an event stream, and PNG is already compressed)."""

    def __init__(self, app, minimum_size: int = 1024, bypass_paths: tuple[str, ...] = ("/api/ideas/events",),
                 bypass_suffixes: tuple[str, ...] = ("/image", ".png")):
        self.app = app
        self.gzip = OffLoopGZip(JsonETag(app), minimum_size=minimum_size)   # T-570: ETag inside the gzip layer
        self.bypass_paths, self.bypass_suffixes = bypass_paths, bypass_suffixes

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path", "")
            accept = b""
            for key, value in scope.get("headers", []):
                if key == b"accept":
                    accept = value
                    break
            if (path in self.bypass_paths or path.endswith(self.bypass_suffixes) or b"text/event-stream" in accept):
                await self.app(scope, receive, send)
                return
            await self.gzip(scope, receive, send)
            return
        await self.app(scope, receive, send)


def json_body(content: Any) -> Response:
    """``content`` rendered exactly as FastAPI renders a returned dict (jsonable_encoder, then JSONResponse). Call it
    from a sync (threadpool) handler; an async handler awaits ``json_off_loop``.

    T-1515: a body of plain JSON types (the store's rows) is written straight with JSONResponse's own json.dumps
    settings; jsonable_encoder's walk of a 0.8 MB list cost ~25 ms and leaves such a body unchanged. A body holding
    anything json cannot write as is (a datetime, a set, a model) still goes through jsonable_encoder."""
    try:
        raw = json.dumps(content, ensure_ascii=False, allow_nan=False, indent=None, separators=(",", ":"))
    except TypeError:
        return Response(content=JSONResponse(jsonable_encoder(content)).body, media_type="application/json")
    return Response(content=raw.encode("utf-8"), media_type="application/json")


class KeptJson:
    """T-4244 (Research rules tab, live 19 Nov 2026: the one value ``key`` is the 13 MB research library, the rest of the body
    a few KB that change with every read): ``body(content)`` is ``json_body(content)`` byte for byte, but the JSON text of
    ``content[key]`` is kept by the value's IDENTITY (the same object while its source file is unchanged,
    config_cache.memo_by_stat), so a repeat read encodes only the small rest (the full encode held the GIL ~0.12 s a read).
    Call from a worker thread. A value that is not a plain dict or list, or a body json cannot write as is, takes json_body."""

    _MARK_PREFIX = "kept-json-value-"

    def __init__(self, key: str) -> None:
        self.key = key
        self._mark = self._MARK_PREFIX + os.urandom(8).hex()   # no body can hold it by chance
        self.held: tuple[Any, str] | None = None   # (the value, its JSON text)
        self.lock = threading.Lock()

    def body(self, content: Any) -> Response:
        big = content.get(self.key) if isinstance(content, dict) else None
        if not isinstance(big, (dict, list)):
            return json_body(content)
        try:
            with self.lock:
                held = self.held
            if held is None or held[0] is not big:
                held = (big, json.dumps(big, ensure_ascii=False, allow_nan=False, indent=None, separators=(",", ":")))
                with self.lock:
                    self.held = held
            rest = json.dumps({**content, self.key: self._mark}, ensure_ascii=False, allow_nan=False, indent=None,
                              separators=(",", ":"))
        except TypeError:
            return json_body(content)
        raw = rest.replace(json.dumps(self._mark), held[1], 1)
        return Response(content=raw.encode("utf-8"), media_type="application/json")


async def json_off_loop(content: Any) -> Response:
    """T-1515 (owner 23 Oct 2026: every page too slow): FastAPI encodes a returned dict ON the event loop, also for a
    sync handler. The Desk's list reads (inbox 0.8 MB, ideas 0.85 MB, session outcomes 1 MB live) each held the loop
    0.2-0.7 s, so the Desk's ~40 parallel load reads queued behind them (3-6 s each). Same bytes, worker thread."""
    return await asyncio.to_thread(json_body, content)


def off_loop_json(endpoint):
    """T-2677: a route that returns a dict has it encoded off the event loop (FastAPI runs ``jsonable_encoder`` and
    ``json.dumps`` of a returned dict on the loop, for a sync handler too). Live 3 Nov 06:58-06:59 IST the loop stopped
    2.0-5.0 s three times inside that encoder while the Desk's Test-a-day slider read 4.8 MB (up to 15 MB) desk bodies;
    the alert history (~120 KB, 1,300 reads a day) and paper-ledger bodies were encoded the same way. A sync handler
    stays sync (its body is encoded in the same threadpool step), an async one awaits ``json_off_loop``. Same bytes as
    before (``json_body``); a handler's own Response passes through. Only for routes answering 200 (the default)."""
    import functools
    import inspect

    if inspect.iscoroutinefunction(endpoint):
        @functools.wraps(endpoint)
        async def run_async(*args, **kwargs):
            body = await endpoint(*args, **kwargs)
            return body if isinstance(body, Response) else await json_off_loop(body)
        return run_async

    @functools.wraps(endpoint)
    def run_sync(*args, **kwargs):
        body = endpoint(*args, **kwargs)
        return body if isinstance(body, Response) else json_body(body)
    return run_sync


def every_route(app, prefix: str = ""):
    """(full path, route) of every route of ``app`` (a FastAPI app or APIRouter), also those of included routers.

    T-3314 (12 Nov 2026): FastAPI 0.137 keeps an included router as ONE ``_IncludedRouter`` entry of ``app.routes``
    (its routes under ``original_router``, its prefix in ``include_context``), so a walk of ``app.routes`` alone missed
    every router-built route: the Desk's other-day read (desk_view_days) never found its source route, and the
    StopIteration of that lookup, raised in a worker thread, cannot be set on an asyncio future, so the read hung for
    ever; the start-up warm of endpoint sources (below) warmed only the app's own routes."""
    for route in getattr(app, "routes", None) or []:
        inner = getattr(route, "original_router", None)
        if inner is not None:
            yield from every_route(inner, prefix + str(getattr(getattr(route, "include_context", None), "prefix", "") or ""))
        else:
            yield prefix + str(getattr(route, "path", "") or ""), route


def route_at(app, path: str):
    """The route of ``app`` (or an APIRouter) serving ``path`` (its template), included routers too; LookupError when
    none does (never StopIteration: raised in a worker thread it cannot reach the awaiting read)."""
    for full, route in every_route(app):
        if full == path:
            return route
    raise LookupError(f"no route serves {path}")


def warm_endpoint_sources(app) -> int:
    """T-2803: FastAPI (0.137, ``fastapi.routing._extract_endpoint_context``) looks up every endpoint's source file and
    line (``inspect.getsourcefile`` + ``inspect.getsourcelines``: the module read through linecache and the function's
    block tokenized) for its error messages, on that route's FIRST request, on the event loop, then keeps it per
    function. Named by the T-2677 replay as a loop cost of the first reads after a start. Called in a worker thread at
    start-up, before the start-up warm reads, so no request pays it. Returns the endpoints looked up; 0 when this
    FastAPI has no such step (nothing to warm). Read only: FastAPI's own cache, the same value it would store."""
    try:
        from fastapi.routing import _extract_endpoint_context
    except ImportError:
        return 0
    done = 0
    for _path, route in every_route(app):
        call = getattr(getattr(route, "dependant", None), "call", None)
        if call is not None:
            _extract_endpoint_context(call)
            done += 1
    return done


def etag_matches(if_none_match: str | None, etag: str | None) -> bool:
    """RFC 9110 13.1.2 weak comparison: any listed entity tag (or ``*``) equal to ``etag`` ignoring the W/ prefix."""
    if not if_none_match or not etag:
        return False
    want = etag.strip().removeprefix("W/")
    for tag in if_none_match.split(","):
        tag = tag.strip()
        if tag == "*" or tag.removeprefix("W/") == want:
            return True
    return False


# T-1564 (data-architecture review 24 Oct: the Desk's 60 s list reads re-sent 0.3-1 MB bodies whose weak body-hash ETag
# changed on every read, because each body carries its read instant): these reads get a strong ETag over the body WITHOUT
# the fields that only restate the read instant, so an unchanged list is a 304. Left out of the hash: the top-level
# `as_of` and, inside a row's display quote, its age (`age_s`, `cache_age_s`: seconds since a timestamp the body also
# carries, which the Desk counts from itself) and the cache-read word (`read`, which only feeds `state`, still hashed).
# Every other byte is hashed, so a changed row, state, price or count is a 200.
VERSIONED_READS = {"/api/ideas/list": "ideas", "/api/ideas/inbox": "inbox",
                   "/api/ideas/alerts/history": "alerts-history"}
READ_INSTANT_KEYS = ("as_of",)
QUOTE_AGE_KEYS = ("age_s", "cache_age_s", "read")
# T-1564: a repeat read naming the last ETag is answered 304 WITHOUT running the handler while the store's write
# version (app.state.read_version: the change-bus sequence plus the SQLite file's size and mtime, so a write by another
# process counts too) is unchanged and the last full answer is younger than this window. Technical window (no trading
# value), the T-570 /monitor idle window: what changes without a write (a Tracker position, a quote) shows at most this
# late, and after it the handler runs again and the body hash decides.
READ_REVALIDATE_SECONDS = 30.0
_READ_MEMO_MAX = 256
# T-1565 (data-architecture review 24 Oct, step 5: a whole 0.8-1 MB list re-read after every idea / inbox change): these
# list reads also answer DELTAS. Every 200 names its cursor (`X-Delta-Cursor`: the body's strong ETag without quotes);
# a read with `since=<cursor>` of one of the last DELTA_KEEP bodies of the same query gets that query's top-level fields
# plus `delta` = {base, cursor, id, changed: the rows that are new or differ (same rule as the ETag: a display-quote age
# alone is no change), removed: the row ids that left, order: every row id in the new order}. An unknown or expired cursor
# is answered with the whole body (the client then reloads in full). The rows are keyed by the field named here.
DELTA_READS = {"/api/ideas/list": "idea_id", "/api/ideas/inbox": "event_id"}
DELTA_ROWS = "items"
DELTA_KEEP = 8          # cursors kept per query (a tab that missed a few changes still gets a delta)
_DELTA_QUERIES_MAX = 64
# T-1680: the ETag / row index of the last body of each versioned query, kept with the body's digest; a handler that
# answers the very same bytes again (a reused list body, an unchanged inbox) skips the 1 MB parse and canonical hash
# (20-70 ms). At most this many queries (each holds one parsed body).
_ANSWER_MEMO_MAX = 8


def split_since(query_string: bytes) -> tuple[bytes, str | None]:
    """T-1565: the query without its `since` cursor (the memo / snapshot key) and the cursor (None without one)."""
    since, keep = None, []
    for part in query_string.split(b"&") if query_string else []:
        if part.startswith(b"since="):
            since = part[6:].decode("latin-1").strip() or None
        elif part:
            keep.append(part)
    return b"&".join(keep), since


def _dumps(clean) -> str:
    return json.dumps(clean, separators=(",", ":"), sort_keys=True, ensure_ascii=False)


def _canonical(value, top: bool = True) -> bytes:
    """The bytes the read ETag and the row hashes are taken over: sorted keys, no read-instant fields."""
    return _dumps(_without_read_instant(value, top)).encode("utf-8")


def _hash(text: str) -> str:
    return hashlib.blake2b(text.encode("utf-8"), digest_size=12).hexdigest()


def _index(rows: list, row_texts: list[str], id_field: str) -> dict | None:
    """T-1565: {order: [row ids], hashes: {id: row hash}} of a list body (each row's canonical text given), or None
    when a row has no id or an id repeats (then the read never answers a delta)."""
    order, hashes = [], {}
    for row, text in zip(rows, row_texts):
        rid = row.get(id_field) if isinstance(row, dict) else None
        if not isinstance(rid, str) or not rid or rid in hashes:
            return None
        order.append(rid)
        hashes[rid] = _hash(text)
    return {"order": order, "hashes": hashes}


def delta_body(full: dict, base: str, cursor: str, id_field: str, old: dict, new: dict) -> dict:
    """T-1565: the delta of `full` (indexed as `new`) against the body indexed as `old`."""
    rows = full[DELTA_ROWS]
    changed = [r for r in rows if old["hashes"].get(r[id_field]) != new["hashes"][r[id_field]]]
    removed = [rid for rid in old["order"] if rid not in new["hashes"]]
    top = {k: v for k, v in full.items() if k != DELTA_ROWS}
    return {**top, "delta": {"base": base, "cursor": cursor, "id": id_field, "changed": changed, "removed": removed,
                             "order": new["order"]}}


def _read_answer(name: str, body: bytes, id_field: str | None):
    """The strong ETag of a VERSIONED_READS body and, for a DELTA_READS body, its parsed JSON and row index."""
    try:
        parsed = json.loads(body)
    except ValueError:
        return read_etag(name, body), None, None
    rows = parsed.get(DELTA_ROWS) if id_field and isinstance(parsed, dict) else None
    if not isinstance(rows, list):
        return _parsed_etag(name, parsed), None, None
    # T-1515: one canonical pass serves both the ETag and the row hashes (each row was serialised twice before); the
    # whole-body text is spliced from the row texts, byte for byte what json.dumps(sort_keys=True) writes
    clean = _without_read_instant(parsed)
    row_texts = [_dumps(r) for r in clean[DELTA_ROWS]]
    text = "{" + ",".join(_dumps(k) + ":" + ("[" + ",".join(row_texts) + "]" if k == DELTA_ROWS else _dumps(clean[k]))
                          for k in sorted(clean)) + "}"
    etag = f'"{name}-{_hash(text)}"'
    index = _index(rows, row_texts, id_field)
    return etag, (parsed if index is not None else None), index


def _without_read_instant(value, top: bool = True):
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if top and k in READ_INSTANT_KEYS:
                continue
            if k == "quote_display" and isinstance(v, dict):
                out[k] = {qk: qv for qk, qv in v.items() if qk not in QUOTE_AGE_KEYS}
                continue
            out[k] = _without_read_instant(v, False)
        return out
    if isinstance(value, list):
        return [_without_read_instant(v, False) for v in value]
    return value


def read_etag(name: str, body: bytes) -> str:
    """T-1564: the strong ETag of a VERSIONED_READS body (see above); a body that is not JSON hashes as bytes."""
    try:
        return _parsed_etag(name, json.loads(body))
    except ValueError:
        return f'"{name}-{hashlib.blake2b(body, digest_size=12).hexdigest()}"'


def _parsed_etag(name: str, parsed) -> str:
    return f'"{name}-{hashlib.blake2b(_canonical(parsed), digest_size=12).hexdigest()}"'


# The change types each kept list read depends on (read_versions): a hint of one of these is always shown at once.
# Ideas list: the ideas and their events, the inbox status column and the position links (link writes announce
# idea_state_changed). Inbox list: its rows, the ideas their annotation reads, position alerts.
IDEAS_CHANGE_TYPES = ("new_idea", "idea_state_changed", "inbox_changed")
INBOX_CHANGE_TYPES = ("inbox_changed", "new_idea", "idea_state_changed", "position_changed")
# owner 10 Nov 2026: the events view carries no position fact (EVENTS_VIEW keeps the rows' identity and status only),
# so a position change, every few seconds in session, never rebuilds it
INBOX_EVENTS_CHANGE_TYPES = ("inbox_changed", "new_idea", "idea_state_changed")


def inbox_change_types(view: str | None) -> tuple[str, ...]:
    return INBOX_EVENTS_CHANGE_TYPES if view == "events" else INBOX_CHANGE_TYPES


def read_versions(request, bus, types) -> tuple | None:
    """(hard, soft) for read_flights.KeptAnswers, or None when the app has no store version (nothing is kept).
    hard: the change-bus sequence of the ``types`` this read depends on (DecisionEvents.seq_for); soft: the whole store
    version (app.state.read_version: every announced change plus the SQLite file's size and mtime, so an unannounced
    write and a write by another process count). Without a bus the whole version is hard (nothing is served stale)."""
    version_fn = getattr(request.app.state, "read_version", None)
    if not callable(version_fn):
        return None
    version = version_fn()
    seq_for = getattr(bus, "seq_for", None)
    return (seq_for(types) if callable(seq_for) else version), version


def sqlite_version(path) -> tuple:
    """T-1564: (size, mtime_ns) of a SQLite file and its WAL; any commit by any process changes one of them."""
    out = []
    for p in (str(path), f"{path}-wal"):
        try:
            st = os.stat(p)
            out.append((st.st_size, st.st_mtime_ns))
        except OSError:
            out.append(None)
    return tuple(out)


class JsonETag:
    """T-570 (desk polling load): a weak ETag on every 200 ``application/json`` GET under ``/api/`` and a 304 with no
    body when If-None-Match names it. The handler still runs (this saves bytes and browser JSON parsing, not server
    work; GET /monitor has its own cheaper path and sets its own ETag, which is left alone). Event streams, other
    media types, non-GET methods and responses that already carry an ETag pass through untouched.
    T-1564: the VERSIONED_READS paths get the strong read ETag instead, and a repeat inside READ_REVALIDATE_SECONDS
    with an unchanged store version is a 304 before the handler runs."""

    def __init__(self, app, prefix: str = "/api/", versioned: dict | None = None, deltas: dict | None = None):
        self.app, self.prefix = app, prefix
        self.versioned = VERSIONED_READS if versioned is None else versioned
        self.deltas = DELTA_READS if deltas is None else deltas
        self.memo: OrderedDict = OrderedDict()   # (path, query) -> (etag, version, monotonic at)
        self.snapshots: OrderedDict = OrderedDict()   # T-1565: (path, query) -> OrderedDict(cursor -> row index)
        self.answers: OrderedDict = OrderedDict()   # T-1680: (path, query) -> (body digest, (etag, parsed, index))
        self.stats = {"read_304_fast": 0, "read_304_hash": 0, "read_200": 0, "delta_200": 0, "delta_miss": 0,
                      "answer_reused": 0}

    async def _answer(self, key, name: str, body: bytes, id_field: str | None):
        """_read_answer of ``body``, reused when this query's last body had the same bytes (T-1680)."""
        digest = hashlib.blake2b(body, digest_size=16).digest()
        hit = self.answers.get(key)
        if hit is not None and hit[0] == digest:
            self.stats["answer_reused"] += 1
            self.answers.move_to_end(key)
            return hit[1]
        answer = await asyncio.to_thread(_read_answer, name, body, id_field)
        self.answers[key] = (digest, answer)
        self.answers.move_to_end(key)
        while len(self.answers) > _ANSWER_MEMO_MAX:
            self.answers.popitem(last=False)
        return answer

    def _remember(self, key, cursor: str, index: dict) -> None:
        kept = self.snapshots.setdefault(key, OrderedDict())
        kept[cursor] = index
        kept.move_to_end(cursor)
        while len(kept) > DELTA_KEEP:
            kept.popitem(last=False)
        self.snapshots.move_to_end(key)
        while len(self.snapshots) > _DELTA_QUERIES_MAX:
            self.snapshots.popitem(last=False)

    @staticmethod
    def _version(scope):
        app = scope.get("app")
        fn = getattr(getattr(app, "state", None), "read_version", None)
        if not callable(fn):
            return None
        try:
            return fn()
        except Exception:   # an unreadable version never answers 304 from memory
            return None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") != "GET" or not scope.get("path", "").startswith(self.prefix):
            await self.app(scope, receive, send)
            return
        inm = None
        for key, value in scope.get("headers", []):
            if key == b"if-none-match":
                inm = value.decode("latin-1")
                break
        name = self.versioned.get(scope.get("path", ""))
        id_field = self.deltas.get(scope.get("path", "")) if name else None
        query, since = split_since(scope.get("query_string", b"")) if id_field else (scope.get("query_string", b""), None)
        memo_key = (scope.get("path", ""), query)
        # the replay store is another SQLite file (test mode): its reads always run the handler; the hash still 304s
        replay = b"mode=replay" in memo_key[1]
        version = self._version(scope) if name and not replay else None
        if name and inm and version is not None:
            hit = self.memo.get(memo_key)
            if (hit is not None and hit[1] == version and time.monotonic() - hit[2] < READ_REVALIDATE_SECONDS
                    and etag_matches(inm, hit[0])):
                self.stats["read_304_fast"] += 1
                await send({"type": "http.response.start", "status": 304,
                            "headers": [(b"etag", hit[0].encode("latin-1")), (b"cache-control", b"no-cache")]})
                await send({"type": "http.response.body", "body": b""})
                return
        start: dict | None = None
        chunks: list[bytes] = []
        passthrough = False

        async def wrapped(message):
            nonlocal start, passthrough
            if passthrough:
                await send(message)
                return
            if message["type"] == "http.response.start":
                headers = {k.lower(): v for k, v in message.get("headers", [])}
                ctype = headers.get(b"content-type", b"")
                if (message.get("status") != 200 or b"etag" in headers or not ctype.startswith(b"application/json")):
                    passthrough = True
                    await send(message)
                    return
                start = message
                return
            if message["type"] == "http.response.body" and start is not None:
                chunks.append(message.get("body", b""))
                if message.get("more_body", False):
                    return
                body = b"".join(chunks)
                parsed = index = None
                if name:
                    # 1 MB parse + hash off the event loop (T-1565: the same parse indexes the rows of a delta read)
                    etag, parsed, index = await self._answer(memo_key, name, body, id_field)
                    if version is not None:
                        self.memo[memo_key] = (etag, version, time.monotonic())
                        self.memo.move_to_end(memo_key)
                        while len(self.memo) > _READ_MEMO_MAX:
                            self.memo.popitem(last=False)
                else:
                    etag = 'W/"' + hashlib.blake2b(body, digest_size=12).hexdigest() + '"'
                headers = [(k, v) for k, v in start.get("headers", []) if k.lower() != b"content-length"]
                headers.append((b"etag", etag.encode("latin-1")))
                if name:
                    headers = [(k, v) for k, v in headers if k.lower() != b"cache-control"] + [(b"cache-control", b"no-cache")]
                    self.stats["read_304_hash" if etag_matches(inm, etag) else "read_200"] += 1
                if etag_matches(inm, etag):
                    keep = [(k, v) for k, v in headers if k.lower() != b"content-type"]
                    await send({"type": "http.response.start", "status": 304, "headers": keep})
                    await send({"type": "http.response.body", "body": b""})
                    return
                if index is not None:   # T-1565: this body's cursor; a read naming a kept cursor gets the delta
                    cursor = etag.strip('"')
                    old = self.snapshots.get(memo_key, {}).get(since) if since else None
                    self._remember(memo_key, cursor, index)
                    headers.append((b"x-delta-cursor", cursor.encode("latin-1")))
                    if since and old is None:
                        self.stats["delta_miss"] += 1
                    if old is not None:
                        self.stats["delta_200"] += 1
                        body = await asyncio.to_thread(
                            lambda: JSONResponse(delta_body(parsed, since, cursor, id_field, old, index)).body)
                headers.append((b"content-length", str(len(body)).encode("latin-1")))
                await send({**start, "headers": headers})
                await send({"type": "http.response.body", "body": body})
                return
            await send(message)

        await self.app(scope, receive, wrapped)


# Minutes per bar; "day" handled separately.
_BAR_MINUTES = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "60m": 60}

