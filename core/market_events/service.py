"""The market event calendar's business rules (T-012; T-4131: the service layer).

What it does for the user: downloads the scheduled market events (NSE results and board meetings, corporate actions,
the F&O ban list, RBI MPC dates, Kite-listed expiries, the NIFTY 50 constituents, scheduled macro releases), keeps
the last good copy when a source fails, pushes the ban list to the decisions service, and answers as-of queries
(``events_between``) without look-ahead. Context only: nothing here approves trades.

Layers: the controller (market_events.cli) parses the command line and prints; this module decides; the repository
(market_events.repository) reads and writes the files; the adapters (market_events.sources, market_events.releases)
talk to NSE and the release calendars; the shapes are market_events.dto. Logging goes through shared.observability
(the process configures it); every event line names the source and, on a failure, the reason and what stays in use.
"""
from __future__ import annotations

import json
import logging
import os
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable

import httpx

import index_constituents
from market_events import releases as rel
from market_events import sources as src
from market_events.dto import (IST, Event, SourceFile, SourceResult, SourceStatus, event_identity, event_key,
                               sort_key, to_date, to_datetime, validate)
from market_events.repository import EventStore, cache_dir, data_dir, read_catalogue, resolve
from shared.observability.service_token import service_headers   # T-1190

log = logging.getLogger("market_events")
SOURCE_ORDER = ("nse_fo_ban", "nse_board_meetings", "nse_event_calendar", "nse_corporate_actions", "rbi_mpc",
                "kite_expiries", "nifty50_constituents", *rel.RELEASE_SOURCES)
NSE_JSON_PARSERS = {"nse_event_calendar": src.parse_event_calendar, "nse_board_meetings": src.parse_board_meetings,
                    "nse_corporate_actions": src.parse_corporate_actions}   # T-3552: the cookie-handshake JSON sources
ADVISORY_SOURCES = ("nse_fo_ban", "nse_board_meetings", "nse_event_calendar", "nse_corporate_actions",
                    "nifty50_constituents",   # the NSE downloads that stall (T-216)
                    *rel.RELEASE_SOURCES)     # T-3611: context only; the AI service may be off
# T-216: an UNAVAILABLE source or a failed ban-list push is a WARNING in the Operations collector.
WARNING_EVENTS = {"market_events_source_unavailable", "market_events_ban_push_failed"}
PUSH_RETRY_GAPS_SECONDS = (3.0, 10.0)   # T-1465: a decisions container that is restarting answers within ~1-2 s


def log_event(name: str, **fields) -> None:
    """One structured market_events log line (shared.observability renders it); WARNING for WARNING_EVENTS."""
    level = logging.WARNING if name in WARNING_EVENTS else logging.INFO
    log.log(level, name, extra={"log_event": name, "log_fields": fields})


# ---- the store's rules: merge, revisions, retention ------------------------------------------------------------

def _apply_revisions(merged: dict[tuple, Event], new: list[Event], today: date) -> None:
    """T-3552: an upcoming stored event of a REVISED type that a re-download lists on another date is replaced by the
    new one (version + 1, the old date kept in ``revisions``), never kept twice."""
    from shared.contracts.forward_events import revise
    upcoming: dict[tuple, tuple] = {}
    for key, old in merged.items():
        ident = event_identity(old)
        if ident is not None and to_date(old["date"]) >= today:
            upcoming.setdefault(ident, key)
    for event in new:
        ident = event_identity(event)
        old_key = upcoming.get(ident) if ident is not None else None
        if old_key is None or old_key == event_key(event) or old_key not in merged:
            continue
        old = merged.pop(old_key)
        event.update({k: v for k, v in revise(old, event).items() if k in ("version", "revisions")})


def merge_events(old: Iterable[Event], new: Iterable[Event], prune_before: date | None = None,
                 today: date | None = None) -> list[Event]:
    """The stored events after a download: merged by event_key keeping the EARLIEST known_at and first fetch (an as-of
    query never sees an event before it was first public or seen), events before ``prune_before`` dropped.
    ``today`` (the download day, IST): upcoming events of REVISED_TYPES that moved are revised, not doubled.
    ValueError when a new event misses a required field."""
    merged: dict[tuple, Event] = {event_key(e): dict(e) for e in old}
    new = [validate(dict(e)) for e in new]
    if today is not None:
        _apply_revisions(merged, new, today)
    for event in new:
        event.setdefault("last_seen_at", event["fetched_at"])
        previous = merged.get(event_key(event))
        if previous:
            earliest = min(previous["known_at"], event["known_at"], key=lambda v: to_datetime(v))
            first_fetch = min(previous["fetched_at"], event["fetched_at"], key=lambda v: to_datetime(v))
            event = {**previous, **event, "known_at": earliest, "fetched_at": first_fetch,
                     "last_seen_at": event["fetched_at"]}
        merged[event_key(event)] = event
    rows = [e for e in merged.values() if prune_before is None or to_date(e["date"]) >= prune_before]
    return sorted(rows, key=sort_key)


def record_success(store: EventStore, source: str, events: list[Event], *, attempted_at: datetime, source_url: str,
                   retention_days: int | None = None, meta: dict | None = None) -> SourceFile:
    """Store a good download of ``source``: merged into its last events, older than ``retention_days`` pruned.
    Returns the file written."""
    previous = store.read(source) or {}
    day = attempted_at.astimezone(IST).date()
    prune = (day - timedelta(days=retention_days)) if retention_days else None
    merged = merge_events(previous.get("events") or [], events, prune, today=day)
    payload: SourceFile = {"source": source, "status": "OK", "source_url": source_url,
                           "last_attempt_at": attempted_at.isoformat(), "last_success_at": attempted_at.isoformat(),
                           "error": None, "meta": meta or {}, "fetched_count": len(events), "events": merged}
    store.write(source, payload)
    return payload


def record_failure(store: EventStore, source: str, error: str, *, attempted_at: datetime,
                   source_url: str) -> SourceFile:
    """Mark ``source`` UNAVAILABLE with ``error`` (cut to 300 characters); its last good events stay."""
    previous = store.read(source) or {"source": source, "events": [], "last_success_at": None, "meta": {}}
    payload: SourceFile = {**previous, "source": source, "status": "UNAVAILABLE", "source_url": source_url,
                           "last_attempt_at": attempted_at.isoformat(), "error": str(error)[:300]}
    store.write(source, payload)
    return payload


# ---- reads ------------------------------------------------------------------------------------------------------

def events_between(start: date | str, end: date | str, symbols: Iterable[str] | None = None,
                   as_of: datetime | date | str | None = None, *, event_types: Iterable[str] | None = None,
                   include_market_wide: bool = True, dedupe: bool = True,
                   directory: Path | str | None = None) -> list[Event]:
    """Events dated in [start, end] (inclusive) that were known at `as_of` (default: everything stored).

    - `symbols`: keep only these symbols (case-insensitive); market-wide events (symbol null) are kept
      unless `include_market_wide=False`.
    - `as_of`: aware datetime / ISO string / date (a bare date means 00:00 IST that day). Events whose
      `known_at` is later are hidden, which is what back-tests need to avoid look-ahead.
    - `dedupe`: the same (event_type, symbol, date) from several sources is returned once, with the
      earliest `known_at` and a `sources` list.
    """
    first, last = to_date(start), to_date(end)
    wanted = {s.upper().strip() for s in symbols} if symbols is not None else None
    types = set(event_types) if event_types else None
    cutoff = to_datetime(as_of) if as_of is not None else None
    store = EventStore(directory or data_dir())
    found: dict[tuple, Event] = {}
    rows: list[Event] = []
    for source in store.sources():
        for event in (store.read(source) or {}).get("events") or []:
            day = to_date(event["date"])
            if not first <= day <= last or (types and event["event_type"] not in types):
                continue
            symbol = event.get("symbol")
            if wanted is not None and (symbol is None and not include_market_wide
                                       or symbol is not None and symbol.upper() not in wanted):
                continue
            if cutoff is not None and to_datetime(event["known_at"]) > cutoff:
                continue
            event = {**event, "source": event.get("source") or source}
            if not dedupe:
                rows.append(event)
                continue
            current = found.get(event_key(event))
            if current is None:
                found[event_key(event)] = {**event, "sources": [event["source"]]}
            else:
                current["sources"].append(event["source"])
                if to_datetime(event["known_at"]) < to_datetime(current["known_at"]):
                    found[event_key(event)] = {**event, "sources": current["sources"]}
    rows = rows if not dedupe else list(found.values())
    return sorted(rows, key=sort_key)


def list_events(config: dict, start: date | str, end: date | str, symbols: Iterable[str] | None = None,
                as_of: datetime | date | str | None = None) -> list[Event]:
    """``events_between`` over the configured store (the ``list`` command)."""
    return events_between(start, end, symbols, as_of, directory=data_dir(config))


def source_status(config: dict) -> list[SourceStatus]:
    """One status row per stored source of the configured store."""
    return EventStore(data_dir(config)).status()


# ---- the ban-list push to decisions -----------------------------------------------------------------------------

def _manual_ban_action(cfg: dict) -> str:
    """How to load the ban list by hand: the Batch-page panel (it posts to the configured Orchestrator route)."""
    return ('F&O ban list not refreshed; paste it into the "Load F&O ban list" panel on the Batch page '
            "(source MANUAL); the jobs container retries at the next ban-list slot")


class BanPushFailed(Exception):
    """The ban-list push failed after every attempt: ``error`` is the last error class, ``attempts`` how many ran."""

    def __init__(self, error: str, attempts: int):
        """Name the last error class and the attempts used."""
        super().__init__(f"{error} after {attempts} attempt(s)")
        self.error, self.attempts = error, attempts


def _transient(exc: httpx.HTTPError) -> bool:
    """A connection problem or a 5xx (the Orchestrator down or starting) may pass; a 4xx (bad token, bad body) will not."""
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code >= 500
    return isinstance(exc, httpx.TransportError)


def post_to_decisions(url: str, body: dict, *, source: str, transport: httpx.BaseTransport | None = None,
                      gaps: tuple[float, ...] = PUSH_RETRY_GAPS_SECONDS,
                      sleep: Callable[[float], None] = time.sleep) -> int:
    """The one push of a market_events result into the decisions service (service token, T-1190). Returns the attempts
    used. T-1465 (live 23 Oct 18:57 and 19:00 IST: the push hit ConnectError 1 s before the restarting decisions
    container accepted connections; one try, so a WARN and a list that waited for the next slot): a transient failure
    is retried after each of ``gaps`` seconds; the last failure raises BanPushFailed (error class, attempts).
    T-2284: the ban list and NSE Clearing's MWPL levels both go through here."""
    attempts = 0
    for gap in (*gaps, None):
        attempts += 1
        try:
            with httpx.Client(timeout=10, transport=transport) as client:
                response = client.post(url, json=body, headers=service_headers())   # T-1190
                response.raise_for_status()
            return attempts
        except httpx.HTTPError as exc:
            if gap is None or not _transient(exc):
                raise BanPushFailed(type(exc).__name__, attempts) from exc
            log_event("market_events_ban_push_retry", source=source, error=type(exc).__name__, attempt=attempts,
                      retry_in_s=gap)
            sleep(gap)
    raise AssertionError("unreachable")   # pragma: no cover


def push_ban_list(url: str, trade_date, symbols: list[str], transport: httpx.BaseTransport | None = None,
                  gaps: tuple[float, ...] = PUSH_RETRY_GAPS_SECONDS, sleep: Callable[[float], None] = time.sleep) -> int:
    """Reuse the Orchestrator ban-list store (ideas/ban_list.py) through its API; no second store."""
    return post_to_decisions(url, {"symbols": symbols, "as_of": trade_date.isoformat(), "source": "NSE"},
                             source="nse_fo_ban", transport=transport, gaps=gaps, sleep=sleep)


def ban_push_url(config: dict) -> str:
    """The decisions ban-list route the jobs push to (env MARKET_EVENTS_BAN_PUSH_URL overrides market_events.yaml)."""
    cfg = (config.get("sources") or {}).get("nse_fo_ban") or {}
    return os.getenv("MARKET_EVENTS_BAN_PUSH_URL", cfg.get("push_url") or "")


def attempts_url(push_url: str) -> str:
    """T-396: the Orchestrator route that records each fetch attempt, next to the list route."""
    return push_url.rstrip("/") + "/attempts"


def report_ban_attempt(push_url: str, body: dict, transport: httpx.BaseTransport | None = None) -> bool:
    """T-396: record this attempt (OK or FAILED with its error) in the Orchestrator so the Session page lists it.
    Best effort: an Orchestrator that is down is already an incident of its own; the events store keeps the last try."""
    try:
        with httpx.Client(timeout=10, transport=transport) as client:
            client.post(attempts_url(push_url), json=body, headers=service_headers()).raise_for_status()   # T-1190
        return True
    except httpx.HTTPError as exc:
        log_event("market_events_ban_attempt_not_recorded", source="nse_fo_ban", error=type(exc).__name__)
        return False


# ---- the download -----------------------------------------------------------------------------------------------

def download(config: dict, *, only: list[str] | None = None, http: src.PoliteHttp | None = None,
             now: Callable[[], datetime] = lambda: datetime.now(timezone.utc), push: bool = True,
             push_transport: httpx.BaseTransport | None = None, use_cache: bool = True,
             ban_slot: bool = False, trigger: str = "BATCH",
             push_sleep: Callable[[float], None] = time.sleep, store_events: bool = True) -> dict[str, SourceResult]:
    """Download every enabled source (or ``only`` these) in SOURCE_ORDER; one source's failure never stops the others.
    `ban_slot`: a timer slot or a manual retry: ONE request for the ban file with `slot_timeout_seconds` (T-396,
    polite), instead of the nightly batch's spaced attempts. `trigger` labels the recorded ban-list attempt.
    `store_events` False (T-1640: the decisions "Retry NSE fetch" path): download and parse only, never write the event
    store, which belongs to the jobs service (decisions mounts it read-only); the caller keeps the result itself."""
    store = EventStore(data_dir(config))
    cfg_sources = config.get("sources") or {}
    owns_http = http is None
    http = http or src.PoliteHttp(config.get("http") or {}, cache_dir(config),
                                  config.get("cache_ttl_minutes", 0), now=now)
    retention = config.get("retention_days")
    universe = None
    if config.get("fo_universe_only", True):
        universe = src.load_universe(resolve(config.get("kite_catalogue_file") or ""))
    results: dict[str, SourceResult] = {}
    try:
        for name in SOURCE_ORDER:
            cfg = cfg_sources.get(name) or {}
            if not cfg.get("enabled") or (only and name not in only):
                continue
            attempted = now()
            url = cfg.get("url") or cfg.get("source_url") or ""
            meta: dict = {}
            try:
                if name in NSE_JSON_PARSERS:
                    body, fetched = http.get(url, handshake_url=cfg.get("handshake_url"), referer=cfg.get("referer"),
                                             use_cache=use_cache)
                    try:
                        payload = json.loads(body)
                    except ValueError as exc:
                        raise src.SourceUnavailable("response is not JSON (likely blocked)") from exc
                    parser = NSE_JSON_PARSERS[name]
                    events = parser(payload, fetched_at=fetched, source_url=cfg.get("page_url") or url,
                                    universe=universe)
                    meta = {"universe": "FO" if universe else "UNFILTERED", "rows": len(src._rows(payload))}
                elif name == "nse_fo_ban":
                    events, meta = _ban_list(config, cfg, http, url, ban_slot=ban_slot, push=push,
                                             push_transport=push_transport, push_sleep=push_sleep)
                elif name == "nifty50_constituents":
                    events, meta = _constituents(config, cfg, http, url, store_events=store_events)
                elif name == "rbi_mpc":
                    events = src.rbi_mpc_events(cfg, fetched_at=attempted)
                    meta = {"reviewed_on": str(cfg.get("reviewed_on") or ""), "kind": "REVIEWED_DATA"}
                elif name == "kite_expiries":
                    path = resolve(config.get("kite_catalogue_file") or "")
                    try:
                        catalogue = read_catalogue(path)
                    except (OSError, ValueError) as exc:
                        raise src.SourceUnavailable("Kite NFO catalogue not cached (run backtest.tools.catalogue)") from exc
                    events = src.kite_expiry_events(catalogue, cfg.get("underlyings") or [], fetched_at=attempted,
                                                    source_url=cfg.get("source_url") or "",
                                                    stocks=bool(cfg.get("stock_expiries")))
                    meta = {"catalogue_fetched_at": catalogue.get("fetched_at")}
                elif name in rel.RELEASE_SOURCES:   # T-3611: scheduled macro releases and their actual times
                    events, url = _release_events(name, cfg, http, attempted, use_cache)
                    meta = {"kind": "REVIEWED_DATA" if name == "eia_wpsr" else "DOWNLOAD"}
                else:  # pragma: no cover - SOURCE_ORDER is closed
                    continue
                stored = None
                if store_events:
                    stored = len(record_success(store, name, events, attempted_at=attempted, source_url=url,
                                                retention_days=retention, meta=meta)["events"])
                results[name] = {"status": "OK", "fetched": len(events), "stored": stored, **meta}
                log_event("market_events_source_ok", source=name, fetched=len(events), stored=stored)
            except src.SourceUnavailable as exc:
                results[name] = _unavailable(store, name, cfg, exc, attempted, url, store_events=store_events)
            if name == "nse_fo_ban":
                ban_push = ban_push_url(config)
                if push and ban_push and name in results:
                    report_ban_attempt(ban_push, _ban_attempt(results[name], attempted, trigger, url), push_transport)
    finally:
        if owns_http:
            http.close()
    return results


def _ban_list(config: dict, cfg: dict, http: src.PoliteHttp, url: str, *, ban_slot: bool, push: bool,
              push_transport: httpx.BaseTransport | None,
              push_sleep: Callable[[float], None]) -> tuple[list[Event], dict]:
    """The F&O ban file: downloaded, parsed and pushed to decisions. A failed push is in the meta (push_error), never
    a failed source: the events are good."""
    # T-216: static archive file, no handshake; own timeout and spaced attempts from config.
    if ban_slot:   # T-396: one request per timer slot / manual retry
        attempts, timeout = int(cfg.get("slot_attempts", 1)), float(cfg.get("slot_timeout_seconds", 10))
    else:
        attempts, timeout = int(cfg.get("attempts", 3)), float(cfg.get("timeout_seconds", 12))
    body, fetched = http.get_static(url, attempts=attempts, retry_gap_seconds=float(cfg.get("retry_gap_seconds", 90)),
                                    timeout_seconds=timeout)
    trade_date, symbols, events = src.parse_fo_ban(body.decode("utf-8", "replace"), fetched_at=fetched,
                                                   source_url=url)
    meta = {"trade_date": trade_date.isoformat(), "symbols": symbols, "pushed": False,
            "fetched_at": fetched.isoformat()}
    push_url = ban_push_url(config)
    if push and push_url:
        try:
            meta["push_attempts"] = push_ban_list(push_url, trade_date, symbols, push_transport, sleep=push_sleep)
            meta["pushed"] = True
        except BanPushFailed as exc:
            meta["push_error"], meta["push_attempts"] = exc.error, exc.attempts
            # T-1465: what failed first (the console line shows only the first fields), then the
            # retry state and the manual route
            log_event("market_events_ban_push_failed", error=exc.error, attempts=exc.attempts,
                      trade_date=trade_date.isoformat(), action=_manual_ban_action(cfg),
                      severity="WARNING", source="nse_fo_ban")
    return events, meta


def _constituents(config: dict, cfg: dict, http: src.PoliteHttp, url: str, *,
                  store_events: bool) -> tuple[list[Event], dict]:
    """T-377 (audit RV-002): official index constituent CSV -> dated runtime file (fetched_on = today, source_url,
    official NSE industry). A short/blocked/HTML body is rejected and the last good file stays."""
    body, fetched = http.get_static(url, attempts=int(cfg.get("attempts", 3)),
                                    retry_gap_seconds=float(cfg.get("retry_gap_seconds", 90)),
                                    timeout_seconds=float(cfg.get("timeout_seconds", 12)))
    try:
        rows = index_constituents.parse_nifty50_csv(body.decode("utf-8-sig", "replace"))
    except index_constituents.ConstituentsError as exc:
        raise src.SourceUnavailable(f"constituent file rejected: {exc}") from exc
    target = data_dir(config) / index_constituents.RUNTIME_FILE_NAME
    before = index_constituents.load_nifty50(target, today=fetched.date())
    if store_events:
        index_constituents.write_nifty50(target, rows, fetched_on=fetched.date(), source_url=url)
    changed = sorted(set(r["symbol"] for r in rows) ^ set(before.symbols)) if before.rows else []
    return [], {"constituents": len(rows), "fetched_on": fetched.date().isoformat(), "changed_symbols": changed}


def _unavailable(store: EventStore, name: str, cfg: dict, exc: src.SourceUnavailable, attempted: datetime, url: str,
                 *, store_events: bool) -> SourceResult:
    """A failed source: recorded (its last good copy stays in use) and logged as a WARNING with the reason and the
    age of that copy; for the ban list also the manual route."""
    prior = store.read(name) or {}
    last_good = prior.get("last_success_at")
    age = age_days(last_good, attempted)
    kept = (f"last good copy as of {last_good[:10]} ({age} day(s) old) stays in use" if last_good
            else "no earlier good copy")
    reason = f"{exc}; {kept}"
    if store_events:
        record_failure(store, name, reason, attempted_at=attempted, source_url=url)
    fields = {"severity": "WARNING", "source": name, "error": reason, "reason": str(exc),
              "last_success_at": last_good, "age_days": age}
    if name == "nse_fo_ban":
        fields["action"] = _manual_ban_action(cfg)
    log_event("market_events_source_unavailable", **fields)
    return {"status": "UNAVAILABLE", "error": reason, "reason": str(exc), "last_success_at": last_good,
            "age_days": age}


def _ban_attempt(result: SourceResult, attempted: datetime, trigger: str, url: str) -> dict:
    """T-396: the body of the recorded ban-list attempt (decisions' Session page lists it)."""
    ok = result["status"] == "OK"
    return {"attempted_at": attempted.isoformat(), "trigger": trigger, "status": "OK" if ok else "FAILED",
            "error": None if ok else result.get("reason") or result.get("error"), "source_url": url,
            "file_trade_date": result.get("trade_date") if ok else None,
            "symbols": result.get("symbols") if ok else None, "fetched_at": result.get("fetched_at") if ok else None}


def age_days(last_success_at: str | None, now: datetime) -> int | None:
    """Whole days since the last good download (None when there never was one)."""
    if not last_success_at:
        return None
    try:
        return max(0, (now - datetime.fromisoformat(last_success_at)).days)
    except (ValueError, TypeError):
        return None


def _release_events(name: str, cfg: dict, http: src.PoliteHttp, now: datetime, use_cache: bool) -> tuple[list[dict], str]:
    """T-3611: one release source's events (market_events.releases); its errors become SourceUnavailable (last good
    events kept, one source never stops the others)."""
    try:
        if name == "eia_wpsr":
            return rel.wpsr_events(cfg, fetched_at=now), cfg["source_url"]
        if name == "release_actuals":
            payload, url = rel.fetch_actuals(cfg, now=now)
            return rel.actual_events(payload, fetched_at=now, source_url=url), url
        body, fetched = http.get(cfg["url"], use_cache=use_cache)
        return rel.parse_ics(body.decode("utf-8", "replace"), cfg, source=name, fetched_at=fetched), cfg["url"]
    except rel.ReleaseSourceError as exc:
        raise src.SourceUnavailable(str(exc)) from exc


def is_advisory() -> bool:
    """Whether the jobs runner lists market_events as an advisory job (its NSE failures then exit 0)."""
    try:
        from jobs.runner import advisory_jobs
        return "market_events" in advisory_jobs()
    except Exception:  # scheduler package unavailable: behave as a normal (non-advisory) job
        return False


def exit_code(results: dict[str, SourceResult], advisory: bool = False) -> int:
    """2 when a source failed. For an ADVISORY job only the NSE sources are advisory: their failure (last good copy
    kept, WARNING raised) exits 0 so the nightly chain is not marked FAILED; rbi_mpc / kite_expiries still exit 2."""
    def bad(name: str, r: SourceResult) -> bool:
        return (r["status"] != "OK" or bool(r.get("push_error"))) and not (advisory and name in ADVISORY_SOURCES)
    return 2 if any(bad(n, r) for n, r in results.items()) else 0
