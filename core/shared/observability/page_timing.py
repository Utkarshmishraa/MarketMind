"""T-1661 dev perf capture: page, browser-read and service API timings against their budgets (one system, one rule).

Three kinds of item, one answer (GET /api/ideas/operations/slow, contract docs/ARCHITECTURE.md section 11):

* ``page``  the settled time of a page view (from the web app's beacon, core/web/lib/page-timing.ts: one
            ``page_timing`` event per view, service CLIENT, through POST /api/ideas/operations/events):
                data = {page: '/option-chain', view: load | route, settled, settled_ms, reads_total,
                        reads: [{path, duration_ms, size_bytes, count}]}   (slowest first, at most maxReadsPerView)
* ``read``  one /api/* read as the browser saw it (the same events' reads); never a long-lived
            stream (T-2110, ``is_stream_path``: those are the answer's ``streams`` connection health, never judged)
* ``api``   one service route as the service answered it: the existing ``http_request`` rows every service's
            RequestTelemetry records (route template, caller class, status, duration, sampling weight). GET/HEAD only;
            streams (data.streaming), answers the service tagged as an expected unavailable state (Kite logged out,
            market closed: data.unavailable, the counts_as_server_error rule) and /health probes are left out. Sampled
            fast reads weigh 1 / rate (ops_minutes.request_weight).

Per item and window (the last ``windowMinutes`` and ``windowHours``, at most 7 days) the sample count, the weighted
request count, p50 and p95 (shared.observability.percentile.nearest_rank, the one percentile) are compared with the
budgets in core/config/ui/perf-budget.json, the names the live probe (deploy/docker/perf_capture.py, part B) reads too:
pages ``pages[name].settledMs`` / ``defaults.settledMs`` (null = not budgeted), browser reads ``reads[name]`` /
``reads.default`` / ``defaults.readMs``, service routes their ``apiReads`` ``budgetMs`` / ``apiP95Ms[service]``. The minute aggregates (ops_minutes) hold no percentile, page or route, so the raw rows of the operations log
(its existing retention) are read; nothing is stored, the answer is computed on request and cached by the caller.

One rule (``judge``), shared by the API, the operations board's INCIDENT and the System card: over budget = p95 above
the budget with at least minSamples (pages, reads) / apiMinSamples (routes) requests; INCIDENT = over budget over the
last windowMinutes with at least incidentMinSamples / apiIncidentMinSamples. Switch: deploy/ops.conf
PERF_CAPTURE_ENABLED (the containers' environment variable of that name; missing = off). Retire with the
rest of the capture (docs/ARCHITECTURE.md section 11, 'Retire the dev perf capture').
"""
from __future__ import annotations

import bisect
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from shared.observability.ops_minutes import BUDGET_SERVICES, request_weight
from shared.observability.packed_read import packed_rows
from shared.observability.percentile import nearest_rank

BUDGET_FILE = Path(__file__).resolve().parents[2] / "config" / "ui" / "perf-budget.json"
SCHEMA = "mm.operations_slow.v1"
EVENT = "page_timing"
MAX_ROWS = 20000          # page views read per window (one trader: a few hundred a day)
MAX_API_ROWS = 100000     # service request rows read per window (newest first)
MAX_DAYS = 7              # owner 24 Oct: aggregates cover at most 7 days
SERVICE_LABELS = {"ideas": "Ideas and alerts", "market-data": "Market data", "trades": "Trades", "broker": "Broker connection",
                  "SIGNAL_ENGINE": "Live signals", "BATCH_SCHEDULER": "Jobs", "INSIGHT": "Insight"}
_ID = re.compile(r"^(?:\d+|[0-9a-f]{8}-[0-9a-f-]{27,}|[0-9a-f]{16,}|[A-Za-z0-9_-]{32,})$", re.I)
_ACRONYMS = {"atm": "ATM", "oi": "OI", "pcr": "PCR", "vix": "VIX", "iv": "IV", "ai": "AI", "fno": "F&O", "nse": "NSE",
             "api": "API", "ltp": "LTP", "ohlc": "OHLC", "pnl": "P&L", "kite": "Kite"}
_SKIP = {"api", "ideas", "broker", "trades", "market-data", "insight", "v1"}
# T-3710: routes whose last segment alone says nothing ("Mine", "History"): the page and part they serve, matched on
# the path's end so the browser path (/api/broker/...) and the service route (/zerodha/...) read the same
ROUTE_WORDS = {"/zerodha/chart/view/mine": "Charts: chart view", "/zerodha/chart/view": "Charts: chart view",
               "/zerodha/candles/history": "Charts: candle history"}
# a last segment too vague alone: its parent segment is named with it ('/x/orders/latest' -> 'Orders latest')
_VAGUE = {"mine", "history", "view", "list", "latest"}
# one route has two rows (T-3710): the read as the browser timed it, and the service's own answer
KIND_WORDS = {"read": "page read", "api": "server"}
_STAMP = "%Y-%m-%dT%H:%M:%S"


def switch_on(env=None) -> bool:
    """The one switch: deploy/ops.conf PERF_CAPTURE_ENABLED (missing = off), passed to the decisions and web containers
    as the environment variable of that name by deploy/docker/Run-Docker.ps1."""
    value = (os.environ if env is None else env).get("PERF_CAPTURE_ENABLED", "0")
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def load_capture(path: Path = BUDGET_FILE, env=None) -> dict[str, Any]:
    """The rule numbers (perf-budget.json ``capture``) and the shared budget names beside them (defaults, pages,
    reads, apiReads, apiP95Ms), with ``enabled`` from the switch. Off when the file or its section is missing."""
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"enabled": False, "missing": True}
    if not isinstance(body.get("capture"), dict):
        return {"enabled": False, "missing": True}
    capture = dict(body["capture"])
    for key in ("defaults", "routes", "pages", "reads", "apiReads", "kitePassThrough", "apiP95Ms"):
        capture[key] = body.get(key) or ([] if key in ("apiReads", "kitePassThrough") else {})
    capture["enabled"] = switch_on(env)
    return capture


_CACHE: dict[str, Any] = {}


def capture_settings(ttl: float = 60.0, path: Path = BUDGET_FILE) -> dict[str, Any]:
    """load_capture, the file re-read at most every ``ttl`` seconds (the collector asks on every accepted event); the
    switch is read every time."""
    hit = _CACHE.get(str(path))
    if not hit or time.monotonic() - hit[0] >= ttl:
        hit = (time.monotonic(), load_capture(path))
        _CACHE[str(path)] = hit
    return {**hit[1], "enabled": switch_on() and not hit[1].get("missing")}


def normalise_path(path: Any) -> str | None:
    """A path for grouping: no query or fragment, ids collapsed to ':id', at most 200 characters."""
    if not isinstance(path, str) or not path.startswith("/"):
        return None
    path = path.split("?", 1)[0].split("#", 1)[0]
    return "/".join(":id" if _ID.match(p) else p for p in path.split("/"))[:200]


def route_words(path: str) -> str | None:
    """The plain page-and-part name of a route ROUTE_WORDS names (the browser path or the service route), else None."""
    path = path.split("?", 1)[0].rstrip("/")
    return next((words for end, words in ROUTE_WORDS.items() if path.endswith(end)), None)


def read_label(path: str) -> str:
    """Plain words for a path or route: '/api/market-insight/atm-signals' -> 'ATM signals'; a route ROUTE_WORDS names
    gets its page ('/api/broker/zerodha/chart/view/mine' -> 'Charts: chart view'), never a bare 'Mine'."""
    named = route_words(path)
    if named:
        return named
    parts = [p for p in path.split("/") if p and p[0] not in ":{" and p.lower() not in _SKIP]
    tail = parts[-2:] if len(parts) >= 2 and parts[-1].lower() in _VAGUE else parts[-1:]
    words = (" ".join(tail) if tail else path).replace("-", " ").replace("_", " ").split()
    if not words:
        return path
    out = [_ACRONYMS.get(w.lower(), w.lower()) for w in words]
    if out[0] == out[0].lower():
        out[0] = out[0][:1].upper() + out[0][1:]
    return " ".join(out)


def page_name(page: str, capture: dict) -> str | None:
    return (capture.get("routes") or {}).get(page)


def page_label(page: str, capture: dict) -> str:
    name = page_name(page, capture)
    return name.replace("-", " ").capitalize() if name else page   # T-3633: option-chain -> Option chain


def read_name(path: str) -> str:
    """A browser read's stable name, the probe's rule (scripts/post-deploy-smoke.cjs readName): the last path segment
    without the /api/ prefix and without id-like segments."""
    segs = [p for p in path.split("/") if p]
    if segs[:1] == ["api"]:
        segs = segs[1:]
    named = [p for p in segs if p != ":id" and not re.fullmatch(r"\d+", p) and not re.fullmatch(r"[0-9a-f-]{12,}", p, re.I)]
    return named[-1] if named else path


def is_stream_path(path: str, capture: dict) -> bool:
    """T-2110, the one stream rule (perf-budget.json capture.streams.pathSuffixes, as core/web/lib/stream-paths.cjs):
    a long-lived stream is never a read and never a page's slowest read (rows logged before the beacon knew it)."""
    suffixes = ((capture.get("streams") or {}).get("pathSuffixes")) or []
    bare = path.split("?", 1)[0].split("#", 1)[0]
    return any(isinstance(s, str) and s and bare.endswith(s) for s in suffixes)


def _number(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def settled_budget(page: str, capture: dict) -> float | None:
    """pages[name].settledMs (null = not budgeted: None), else defaults.settledMs, else 3000 (the probe's fallback)."""
    own = (capture.get("pages") or {}).get(page_name(page, capture) or "") or {}
    if "settledMs" in own:
        return _number(own["settledMs"])
    return _number((capture.get("defaults") or {}).get("settledMs")) or 3000.0


def read_budget(path: str, capture: dict) -> float:
    """reads[name], reads.default, defaults.readMs, else 500 (the probe's chain)."""
    reads = capture.get("reads") or {}
    for value in (reads.get(read_name(path)), reads.get("default"), (capture.get("defaults") or {}).get("readMs")):
        if _number(value) is not None:
            return _number(value)
    return 500.0


def api_budget(service: str, route: str, capture: dict) -> float:
    """The apiReads entry of this service and route (its budgetMs), else its kitePassThrough entry (T-4146: a route that
    only passes a question on to Kite has its own measured budget), else apiP95Ms[service], else defaults.readMs."""
    name = BUDGET_SERVICES.get(service, service.lower())
    for section in ("apiReads", "kitePassThrough"):
        for entry in capture.get(section) or []:
            if (isinstance(entry, dict) and entry.get("service") == name and entry.get("route") == route
                    and _number(entry.get("budgetMs")) is not None):
                return _number(entry["budgetMs"])
    own = _number((capture.get("apiP95Ms") or {}).get(name))
    return own if own is not None else read_budget(route, {"defaults": capture.get("defaults")})


def _stats(samples: list[tuple]) -> dict[str, Any]:
    values, weights = [s[1] for s in samples], [s[2] for s in samples]
    return {"n": len(samples), "requests": round(sum(weights), 1),
            "p50_ms": nearest_rank(values, 0.50, weights), "p95_ms": nearest_rank(values, 0.95, weights)}


def judge(stats: dict[str, Any], budget: float, min_samples: float) -> bool:
    """The one over-budget rule: p95 above the budget with at least ``min_samples`` (weighted) requests."""
    return bool(stats["requests"] >= min_samples and stats["p95_ms"] is not None and stats["p95_ms"] > budget)


def _seconds(ms: float | None) -> str:
    if ms is None:
        return "-"
    return f"{ms / 1000:.1f} s" if ms >= 1000 else f"{round(ms)} ms"


def _num(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0


def _select(conn, sql: str, args: tuple, width: int) -> list:
    """The rows of ``sql`` ({idx} = the (event, timestamp) index), ``width`` columns, in one step (T-4303: packed_read)."""
    try:
        return packed_rows(conn, sql.format(idx=" INDEXED BY operational_event_time"), args, width)
    except Exception as exc:  # noqa: BLE001 - a store without the (event, timestamp) index falls back to the plain query
        if "no such index" not in str(exc):
            raise
        return packed_rows(conn, sql.format(idx=""), args, width)


def rows_since(conn, since: datetime) -> list[dict[str, Any]]:
    """The page_timing rows since ``since`` (UTC), their data decoded."""
    raw = _select(conn, "SELECT timestamp, json_extract(payload,'$.data') FROM operational_events{idx} "
                        "WHERE event=? AND timestamp >= ? ORDER BY timestamp DESC LIMIT ?",
                  (EVENT, since.astimezone(timezone.utc).strftime(_STAMP), MAX_ROWS), 2)
    out = []
    for ts, data in raw:
        try:
            body = json.loads(data) if isinstance(data, str) else data   # packed rows may carry the JSON object itself
        except ValueError:
            continue
        if isinstance(body, dict) and isinstance(body.get("page"), str):
            out.append({"timestamp": ts, **body})
    return out


def api_samples(raw) -> list[tuple]:
    """(timestamp, 'SERVICE route', ms, weight, caller) from (timestamp, service, route, path, duration_ms, sampled,
    caller) rows: the route template, else the path with ids collapsed; /health probes and untimed rows left out."""
    out = []
    for ts, service, route, path, ms, sampled, caller in raw:
        key = route if isinstance(route, str) and route.startswith("/") else normalise_path(path)
        if key and not key.startswith("/health") and _num(ms):
            out.append((str(ts), f"{service} {key}", float(ms), request_weight(sampled), str(caller or "unknown")[:32]))
    return out


def api_rows_since(conn, since: datetime) -> list[tuple]:
    """The services' timed GET/HEAD answers since ``since`` (UTC) as api_samples: no stream, no answer tagged as an
    expected unavailable state, no probe, no start-up warm read (T-2985: a service's own cache build, no user's wait)
    and no bulk-lane read (T-3289: a background candle refresh or replay queued behind Kite's limit; unjudged_callers)."""
    from shared.observability.client import unjudged_callers
    skip = unjudged_callers()
    raw = _select(conn, "SELECT timestamp, service, json_extract(payload,'$.data.route'), json_extract(payload,'$.data.path'),"
                        " json_extract(payload,'$.data.duration_ms'), json_extract(payload,'$.data.sampled'),"
                        " json_extract(payload,'$.data.caller') FROM operational_events{idx}"
                        " WHERE event='http_request' AND timestamp >= ? AND service != 'CLIENT'"
                        " AND json_extract(payload,'$.data.method') IN ('GET','HEAD')"
                        " AND COALESCE(json_extract(payload,'$.data.streaming'),0) IN (0,'false')"
                        " AND json_extract(payload,'$.data.unavailable') IS NULL"
                        f" AND COALESCE(json_extract(payload,'$.data.caller'),'') NOT IN ({','.join('?' * len(skip))})"
                        " ORDER BY timestamp DESC LIMIT ?",
                  (since.astimezone(timezone.utc).strftime(_STAMP), *skip, MAX_API_ROWS), 7)
    return api_samples(tuple(r) for r in raw)


def _samples(rows: list[dict], api_rows: list[tuple], capture: dict | None = None):
    """(kind, key) -> [(timestamp, ms, weight, caller)]; page -> {read path: [...]} for the slowest read of a page;
    stream path -> [(timestamp, first_event_ms or None, errors)] (the beacon's connection health, never a read)."""
    groups: dict[tuple[str, str], list[tuple]] = {}
    page_reads: dict[str, dict[str, list[tuple]]] = {}
    streams: dict[str, list[tuple]] = {}
    capture = capture or {}
    for row in rows:
        page, ts = normalise_path(row.get("page")), str(row.get("timestamp", ""))
        if not page:
            continue
        if _num(row.get("settled_ms")):
            groups.setdefault(("page", page), []).append((ts, float(row["settled_ms"]), 1.0, "browser"))
        for stream in row.get("streams") or []:
            path = normalise_path(stream.get("path")) if isinstance(stream, dict) else None
            if not path:
                continue
            first = float(stream["first_event_ms"]) if _num(stream.get("first_event_ms")) else None
            errors = int(stream["errors"]) if _num(stream.get("errors")) else 0
            streams.setdefault(path, []).append((ts, first, errors))
        for read in row.get("reads") or []:
            if not isinstance(read, dict):
                continue
            path, ms = normalise_path(read.get("path")), read.get("duration_ms")
            if path and is_stream_path(path, capture):
                continue
            if path and _num(ms):
                sample = (ts, float(ms), 1.0, "browser")
                groups.setdefault(("read", path), []).append(sample)
                page_reads.setdefault(page, {}).setdefault(path, []).append(sample)
    for ts, key, ms, weight, caller in api_rows:
        groups.setdefault(("api", key), []).append((ts, ms, weight, caller))
    return groups, page_reads, streams


def slow_model(rows: list[dict[str, Any]], capture: dict, now: datetime,
               api_rows: list[tuple] | None = None, over_since: dict[str, str] | None = None,
               start: dict[str, Any] | None = None) -> dict[str, Any]:
    """GET /api/ideas/operations/slow: every page, browser read and service route over budget in either window, INCIDENTs
    first, then by p95 / budget (contract: docs/ARCHITECTURE.md section 11). ``over_since`` (kept by the caller between calls,
    updated here): when each INCIDENT began, the start of the short window in which it was first seen, so ``over_s`` grows
    while it lasts; an item that is no longer an INCIDENT is dropped from it.

    ``start`` (the caller's start windows: {windows: [(since, until)] as UTC '%Y-%m-%dT%H:%M:%S', grace_seconds}): a row
    inside a start window (a service restart or deploy plus config/logging.yaml operations.startup_grace_seconds, the
    operations board's one start window) is a cold start, not the steady read. Live 31 Oct (eight deploys in a day) the
    start-up warm's own reads (caller 'service', 5-13 s) and the first browser reads after each start made desk/watch
    read 9.8 s while its browser p95 was 234 ms. Those rows are never judged against a budget; the answer's ``startup``
    block shows them apart (how many were left out, and each item over budget inside a start window), never hidden."""
    memory = over_since if over_since is not None else {}
    start = start or {}
    starts, ends = merge_windows([tuple(w) for w in start.get("windows") or []])
    left_out: list[dict[str, Any]] = []
    left_out_requests = 0.0
    minutes = max(1, int(capture.get("windowMinutes", 15)))
    hours = max(1, min(int(capture.get("windowHours", 24)), MAX_DAYS * 24))
    need = {"page": float(capture.get("minSamples", 3)), "read": float(capture.get("minSamples", 3)),
            "api": float(capture.get("apiMinSamples", 20))}
    incident_need = {"page": float(capture.get("incidentMinSamples", 5)), "read": float(capture.get("incidentMinSamples", 5)),
                     "api": float(capture.get("apiIncidentMinSamples", 20))}
    short_from = (now - timedelta(minutes=minutes)).astimezone(timezone.utc).strftime(_STAMP)
    short_from_iso = (now - timedelta(minutes=minutes)).astimezone(timezone.utc).isoformat()
    long_from = (now - timedelta(hours=hours)).astimezone(timezone.utc).strftime(_STAMP)
    words = (f"last {minutes} min", f"last {hours} h")
    groups, page_reads, streams = _samples(rows, api_rows or [], capture)
    items: list[dict[str, Any]] = []
    for (kind, key), samples in sorted(groups.items()):
        day = [s for s in samples if s[0] >= long_from]
        cold = [s for s in day if in_start_window(s[0], starts, ends)]
        if cold:
            day = [s for s in day if not in_start_window(s[0], starts, ends)]
        recent = [s for s in day if s[0] >= short_from]
        if kind == "api":
            service, route = key.split(" ", 1)
            budget = api_budget(service, route, capture)
        else:
            budget = settled_budget(key, capture) if kind == "page" else read_budget(key, capture)
        if budget is None:          # pages[name].settledMs null: not budgeted
            continue
        if cold:
            left_out_requests += sum(s[2] for s in cold)
            cold_stats = _stats(cold)
            if cold_stats["p95_ms"] is not None and cold_stats["p95_ms"] > budget:
                left_out.append({"kind": kind, "id": key, "budget_ms": budget, **cold_stats})
        short, long = _stats(recent), _stats(day)
        over_short, over_long = judge(short, budget, need[kind]), judge(long, budget, need[kind])
        if not (over_short or over_long):
            continue
        chosen = recent if over_short else day
        worst = short if over_short else long
        name = key if kind == "page" else read_name(key) if kind == "read" else             f"{BUDGET_SERVICES.get(service, service.lower())} {route}"
        incident = over_short and short["requests"] >= incident_need[kind]
        if incident:
            memory.setdefault(f"{kind}:{name}", short_from_iso)
        since = memory.get(f"{kind}:{name}") if incident else None
        item = {"kind": kind, "id": key, "name": name, "ms": worst["p95_ms"], "p95_ms": worst["p95_ms"],
                "budget_ms": budget, "recent": short, "day": long, "over_recent": over_short, "over_day": over_long,
                "incident": incident, "over_since": since,
                "over_s": round((now - datetime.fromisoformat(since)).total_seconds()) if since else 0,
                "ratio": round(worst["p95_ms"] / budget, 2) if budget else None}
        if kind == "page":
            item["label"] = page_label(key, capture)
            mine = [(p, _stats([s for s in v if s[0] >= (short_from if over_short else long_from)
                                and not in_start_window(s[0], starts, ends)]))
                    for p, v in page_reads.get(key, {}).items()]
            mine = [m for m in mine if m[1]["n"]]
            if mine:
                path, st = max(mine, key=lambda m: m[1]["p95_ms"] or 0)
                item["slowest_read"] = {"id": path, "label": read_label(path), "p95_ms": st["p95_ms"], "n": st["n"]}
        elif kind == "read":
            item["label"] = read_label(key)
        else:
            # a route ROUTE_WORDS names says its page; any other says the service it belongs to
            plain = route_words(route) or (f"{SERVICE_LABELS.get(BUDGET_SERVICES.get(service, service), service.title())}: "
                                           f"{read_label(route)}")
            item.update({"service": BUDGET_SERVICES.get(service, service.lower()), "route": route, "label": plain})
            callers: dict[str, list[tuple]] = {}
            for s in chosen:
                callers.setdefault(s[3], []).append(s)
            item["callers"] = {c: {"requests": st["requests"], "p95_ms": st["p95_ms"]}
                               for c, st in sorted(((c, _stats(v)) for c, v in callers.items()),
                                                   key=lambda cs: -(cs[1]["p95_ms"] or 0))}
        item["text"] = describe(item, words)
        if kind in KIND_WORDS:   # the browser read and the service answer of one route: two rows, told apart
            item["label"] = f"{item['label']} ({KIND_WORDS[kind]})"
        items.append(item)
    items.sort(key=lambda i: (not i["incident"], -(i["ratio"] or 0)))
    for gone in [k for k in memory if k not in {f"{i['kind']}:{i['name']}" for i in items if i["incident"]}]:
        memory.pop(gone)
    day_views = [s for s in groups_of(groups, "page") if s[0] >= long_from]
    return {"schema": SCHEMA, "enabled": True, "computed_at": now.astimezone(timezone.utc).isoformat(),
            "windows": {"short_minutes": minutes, "long_hours": hours},
            "rule": {"over_budget": f"p95 above the budget with at least {need['page']:g} samples "
                                    f"({need['api']:g} requests for a service route)",
                     "incident": f"over budget over the {words[0]} with at least {incident_need['page']:g} samples "
                                 f"({incident_need['api']:g} requests for a service route)"},
            "samples": {"page_views_recent": sum(1 for s in day_views if s[0] >= short_from),
                        "page_views_day": len(day_views),
                        "api_requests_day": round(sum(s[2] for s in groups_of(groups, "api") if s[0] >= long_from), 1)},
            "incidents": sum(1 for i in items if i["incident"]), "items": items,
            "streams": stream_health(streams, long_from),
            "startup": {"rule": "rows inside a start window (a service restart or deploy, plus "
                                "operations.startup_grace_seconds) are cold starts: shown here, never judged",
                        "grace_seconds": start.get("grace_seconds"),
                        "windows": [{"since": a, "until": b} for a, b in zip(starts, ends) if b >= long_from],
                        "requests_left_out": round(left_out_requests, 1),
                        "over_budget_in_start": sorted(left_out, key=lambda i: -(i["p95_ms"] or 0) / i["budget_ms"]),
                        **({"error": start["error"]} if start.get("error") else {})}}


def merge_windows(windows: list[tuple[str, str]]) -> tuple[list[str], list[str]]:
    """Start windows (since, until) as sorted, non-overlapping (starts, ends) for in_start_window."""
    starts: list[str] = []
    ends: list[str] = []
    for since, until in sorted(windows):
        if starts and since <= ends[-1]:
            ends[-1] = max(ends[-1], until)
        else:
            starts.append(since)
            ends.append(until)
    return starts, ends


def in_start_window(stamp: str, starts: list[str], ends: list[str]) -> bool:
    """True when the row timestamp ``stamp`` (UTC) falls inside one of the merged start windows."""
    if not starts:
        return False
    at = str(stamp)[:19]
    i = bisect.bisect_right(starts, at) - 1
    return i >= 0 and at <= ends[i]


def stream_health(streams: dict[str, list[tuple]], since: str) -> list[dict[str, Any]]:
    """T-2110: the streams' connection health over the long window, by path: how often one was opened, how many never
    sent an event, their errors and the p50 / p95 time to first event. Information only: never judged against a read
    budget, never an item or INCIDENT."""
    out = []
    for path, rows in sorted(streams.items()):
        mine = [r for r in rows if r[0] >= since]
        if not mine:
            continue
        firsts = [r[1] for r in mine if r[1] is not None]
        out.append({"id": path, "label": read_label(path), "opened": len(mine),
                    "no_event": sum(1 for r in mine if r[1] is None), "errors": sum(r[2] for r in mine),
                    "first_event_p50_ms": nearest_rank(firsts, 0.50) if firsts else None,
                    "first_event_p95_ms": nearest_rank(firsts, 0.95) if firsts else None})
    return out


def groups_of(groups: dict, kind: str):
    return (s for (k, _), samples in groups.items() if k == kind for s in samples)


def describe(item: dict[str, Any], words: tuple[str, str] = ("last 15 min", "last 24 h")) -> str:
    """Plain words, e.g. 'Options takes 6.5 s to finish (budget 2.0 s); slowest read: ATM signals 1.5 s'."""
    win = item["recent"] if item["over_recent"] else item["day"]
    when = words[0] if item["over_recent"] else words[1]
    budget = _seconds(item["budget_ms"])
    if item["kind"] == "page":
        text = f"{item['label']} takes {_seconds(win['p95_ms'])} to finish (budget {budget})"
        slow = item.get("slowest_read")
        if slow:
            text += f"; slowest read: {slow['label']} {_seconds(slow['p95_ms'])}"
        return f"{text} · {when}, {win['n']} page views"
    if item["kind"] == "read":
        return f"{item['label']} read takes {_seconds(win['p95_ms'])} (budget {budget}) · {when}, {win['n']} reads"
    callers = ", ".join(f"{c} {round(v['requests'])}" for c, v in (item.get("callers") or {}).items())
    return (f"{item['label']} answers in {_seconds(win['p95_ms'])} (budget {budget}) · {when}, "
            f"{round(win['requests'])} requests" + (f" ({callers})" if callers else ""))


def disabled_model(now: datetime) -> dict[str, Any]:
    return {"schema": SCHEMA, "enabled": False, "computed_at": now.astimezone(timezone.utc).isoformat(),
            "incidents": 0, "items": [], "reason": "the dev perf capture is off (deploy/ops.conf PERF_CAPTURE_ENABLED)"}
