"""Market event calendar CLI (T-012).

    python -m market_events.cli download [--source nse_fo_ban ...] [--no-push] [--no-cache]
    python -m market_events.cli status
    python -m market_events.cli list --from 2026-10-05 --to 2026-10-20 [--symbol RELIANCE] [--as-of ISO]

Exit codes: 0 every enabled source OK; 2 one or more sources UNAVAILABLE (last good file kept) or the ban
list could not be pushed to the Orchestrator; 1 configuration error.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from typing import Callable

import httpx
from shared.observability.service_token import service_headers   # T-1190

import index_constituents
from market_events import releases as rel
from market_events import sources as src
from market_events.store import EventStore, cache_dir, data_dir, events_between, load_config, resolve

log = logging.getLogger("market_events")
SOURCE_ORDER = ("nse_fo_ban", "nse_board_meetings", "nse_event_calendar", "nse_corporate_actions", "rbi_mpc",
                "kite_expiries", "nifty50_constituents", *rel.RELEASE_SOURCES)
NSE_JSON_PARSERS = {"nse_event_calendar": src.parse_event_calendar, "nse_board_meetings": src.parse_board_meetings,
                    "nse_corporate_actions": src.parse_corporate_actions}   # T-3552: the cookie-handshake JSON sources


# T-216: an UNAVAILABLE source or a failed ban-list push is a WARNING in the Operations collector.
WARNING_EVENTS = {"market_events_source_unavailable", "market_events_ban_push_failed"}


def _event(name: str, **fields) -> None:
    level = logging.WARNING if name in WARNING_EVENTS else logging.INFO
    log.log(level, name, extra={"log_event": name, "log_fields": fields})


def _manual_ban_action(cfg: dict) -> str:
    """How to load the ban list by hand: the Batch-page panel (it posts to the configured Orchestrator route)."""
    return ('F&O ban list not refreshed; paste it into the "Load F&O ban list" panel on the Batch page '
            "(source MANUAL); the jobs container retries at the next ban-list slot")


PUSH_RETRY_GAPS_SECONDS = (3.0, 10.0)   # T-1465: a decisions container that is restarting answers within ~1-2 s


class BanPushFailed(Exception):
    """The ban-list push failed after every attempt: ``error`` is the last error class, ``attempts`` how many ran."""

    def __init__(self, error: str, attempts: int):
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
            _event("market_events_ban_push_retry", source=source, error=type(exc).__name__, attempt=attempts,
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
        _event("market_events_ban_attempt_not_recorded", source="nse_fo_ban", error=type(exc).__name__)
        return False


def download(config: dict, *, only: list[str] | None = None, http: src.PoliteHttp | None = None,
             now: Callable[[], datetime] = lambda: datetime.now(timezone.utc), push: bool = True,
             push_transport: httpx.BaseTransport | None = None, use_cache: bool = True,
             ban_slot: bool = False, trigger: str = "BATCH",
             push_sleep: Callable[[float], None] = time.sleep, store_events: bool = True) -> dict[str, dict]:
    """`ban_slot`: a timer slot or a manual retry: ONE request for the ban file with `slot_timeout_seconds` (T-396,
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
    results: dict[str, dict] = {}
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
                    # T-216: static archive file, no handshake; own timeout and spaced attempts from config.
                    if ban_slot:   # T-396: one request per timer slot / manual retry
                        attempts, timeout = int(cfg.get("slot_attempts", 1)), float(cfg.get("slot_timeout_seconds", 10))
                    else:
                        attempts, timeout = int(cfg.get("attempts", 3)), float(cfg.get("timeout_seconds", 12))
                    body, fetched = http.get_static(url, attempts=attempts,
                                                    retry_gap_seconds=float(cfg.get("retry_gap_seconds", 90)),
                                                    timeout_seconds=timeout)
                    trade_date, symbols, events = src.parse_fo_ban(body.decode("utf-8", "replace"),
                                                                   fetched_at=fetched, source_url=url)
                    meta = {"trade_date": trade_date.isoformat(), "symbols": symbols, "pushed": False,
                            "fetched_at": fetched.isoformat()}
                    push_url = ban_push_url(config)
                    if push and push_url:
                        try:
                            meta["push_attempts"] = push_ban_list(push_url, trade_date, symbols, push_transport,
                                                                  sleep=push_sleep)
                            meta["pushed"] = True
                        except BanPushFailed as exc:
                            meta["push_error"], meta["push_attempts"] = exc.error, exc.attempts
                            # T-1465: what failed first (the console line shows only the first fields), then the
                            # retry state and the manual route
                            _event("market_events_ban_push_failed", error=exc.error, attempts=exc.attempts,
                                   trade_date=trade_date.isoformat(), action=_manual_ban_action(cfg),
                                   severity="WARNING", source=name)
                elif name == "nifty50_constituents":
                    # T-377 (audit RV-002): official index constituent CSV -> dated runtime file (fetched_on = today,
                    # source_url, official NSE industry). A short/blocked/HTML body is rejected and the last good file stays.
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
                    events = []
                    meta = {"constituents": len(rows), "fetched_on": fetched.date().isoformat(), "changed_symbols": changed}
                elif name == "rbi_mpc":
                    events = src.rbi_mpc_events(cfg, fetched_at=attempted)
                    meta = {"reviewed_on": str(cfg.get("reviewed_on") or ""), "kind": "REVIEWED_DATA"}
                elif name == "kite_expiries":
                    path = resolve(config.get("kite_catalogue_file") or "")
                    try:
                        catalogue = json.loads(path.read_text(encoding="utf-8"))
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
                    stored = len(store.record_success(name, events, attempted_at=attempted, source_url=url,
                                                      retention_days=retention, meta=meta)["events"])
                results[name] = {"status": "OK", "fetched": len(events), "stored": stored, **meta}
                _event("market_events_source_ok", source=name, fetched=len(events), stored=stored)
            except src.SourceUnavailable as exc:
                prior = store.read(name) or {}
                last_good = prior.get("last_success_at")
                age = age_days(last_good, attempted)
                kept = (f"last good copy as of {last_good[:10]} ({age} day(s) old) stays in use" if last_good
                        else "no earlier good copy")
                reason = f"{exc}; {kept}"
                if store_events:
                    store.record_failure(name, reason, attempted_at=attempted, source_url=url)
                results[name] = {"status": "UNAVAILABLE", "error": reason, "reason": str(exc),
                                 "last_success_at": last_good, "age_days": age}
                fields = {"severity": "WARNING", "source": name, "error": reason, "reason": str(exc),
                          "last_success_at": last_good, "age_days": age}
                if name == "nse_fo_ban":
                    fields["action"] = _manual_ban_action(cfg)
                _event("market_events_source_unavailable", **fields)
            if name == "nse_fo_ban":
                ban_push = ban_push_url(config)
                if push and ban_push and name in results:
                    r = results[name]
                    ok = r["status"] == "OK"
                    report_ban_attempt(ban_push, {
                        "attempted_at": attempted.isoformat(), "trigger": trigger, "status": "OK" if ok else "FAILED",
                        "error": None if ok else r.get("reason") or r.get("error"), "source_url": url,
                        "file_trade_date": r.get("trade_date") if ok else None,
                        "symbols": r.get("symbols") if ok else None, "fetched_at": r.get("fetched_at") if ok else None,
                    }, push_transport)
    finally:
        if owns_http:
            http.close()
    return results


def age_days(last_success_at: str | None, now: datetime) -> int | None:
    """Whole days since the last good download (None when there never was one)."""
    if not last_success_at:
        return None
    try:
        return max(0, (now - datetime.fromisoformat(last_success_at)).days)
    except (ValueError, TypeError):
        return None


ADVISORY_SOURCES = ("nse_fo_ban", "nse_board_meetings", "nse_event_calendar", "nse_corporate_actions",
                    "nifty50_constituents",   # the NSE downloads that stall (T-216)
                    *rel.RELEASE_SOURCES)     # T-3611: context only; the AI service may be off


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
    try:
        from jobs.runner import advisory_jobs
        return "market_events" in advisory_jobs()
    except Exception:  # scheduler package unavailable: behave as a normal (non-advisory) job
        return False


def exit_code(results: dict[str, dict], advisory: bool = False) -> int:
    """2 when a source failed. For an ADVISORY job only the NSE sources are advisory: their failure (last good copy
    kept, WARNING raised) exits 0 so the nightly chain is not marked FAILED; rbi_mpc / kite_expiries still exit 2."""
    def bad(name: str, r: dict) -> bool:
        return (r["status"] != "OK" or bool(r.get("push_error"))) and not (advisory and name in ADVISORY_SOURCES)
    return 2 if any(bad(n, r) for n, r in results.items()) else 0


def summary_line(name: str, result: dict) -> str:
    """One CLI line per source. T-893: the constituents source stores a list, not events, so it reports its row
    count (\"50 constituents\") instead of a misleading \"0 fetched, 0 stored\"."""
    if result.get("error"):
        detail = result["error"]
    elif "constituents" in result:
        detail = f"{result['constituents']} constituents, fetched {result.get('fetched_on') or '?'}"
    else:
        detail = f"{result['fetched']} fetched, {result['stored']} stored"
    return f"{name}: {result['status']} ({detail})" + (f" push_error={result['push_error']}" if result.get("push_error") else "")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scheduled market event calendar (T-012)")
    sub = parser.add_subparsers(dest="command", required=True)
    dl = sub.add_parser("download", help="download every enabled source")
    dl.add_argument("--source", action="append", choices=SOURCE_ORDER, help="limit to these sources")
    dl.add_argument("--no-push", action="store_true", help="do not push the ban list to the ideas service")
    dl.add_argument("--no-cache", action="store_true", help="ignore cached HTTP bodies")
    dl.add_argument("--scheduled-retry", action="store_true",
                    help="scheduled mode (batches.yaml loop.ban_list_slots_ist): skip non-trading days and an already loaded list; exit 0 even "
                         "when NSE is unreachable (the incident is raised by batch health)")
    sub.add_parser("status", help="per-source status of the stored files")
    ls = sub.add_parser("list", help="events between two dates")
    ls.add_argument("--from", dest="start", required=True)
    ls.add_argument("--to", dest="end", required=True)
    ls.add_argument("--symbol", action="append")
    ls.add_argument("--as-of", dest="as_of")
    args = parser.parse_args(argv)
    try:
        config = load_config()
    except (OSError, ValueError) as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 1
    if args.command == "status":
        print(json.dumps(EventStore(data_dir(config)).status(), indent=1))
        return 0
    if args.command == "list":
        rows = events_between(args.start, args.end, args.symbol, args.as_of, directory=data_dir(config))
        print(json.dumps(rows, indent=1, ensure_ascii=False))
        return 0
    from shared.observability.client import configure
    telemetry = configure("MARKET_EVENTS")
    try:
        if args.scheduled_retry:
            from market_events import ban_retry
            skip = ban_retry.skip_reason(config)
            if skip:
                print(f"nse_fo_ban: SKIPPED ({skip})")
                return 0
        results = download(config, only=args.source, push=not args.no_push, use_cache=not args.no_cache,
                           ban_slot=args.scheduled_retry, trigger="TIMER" if args.scheduled_retry else "BATCH")
    finally:
        telemetry.close()
    for name, result in results.items():
        print(summary_line(name, result))
    advisory = is_advisory()
    if advisory and any(r["status"] != "OK" for r in results.values()):
        print("WARNING (advisory job): " + "; ".join(f"{n}: {r['error']}" for n, r in results.items()
                                                      if r["status"] != "OK"))
    return 0 if args.scheduled_retry else exit_code(results, advisory)


if __name__ == "__main__":
    sys.exit(main())
