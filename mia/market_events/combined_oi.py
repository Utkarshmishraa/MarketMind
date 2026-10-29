"""T-2284: the morning job that stores NSE Clearing's MWPL levels (combined OI file) in decisions.

    python -m market_events.combined_oi --previous-session      # batches.yaml loop.combined_oi_slots_ist (mornings)
    python -m market_events.combined_oi --session YYYY-MM-DD    # one session by hand

NSE publishes the file around 18:24-18:58 IST (after the after-close chain and the night rest), so the jobs loop runs
this on a session-day morning, before the pre-open, for the PREVIOUS session: the last verified session before today
(market_schedule). ONE polite request (the ban-list fetch's HTTP client, browser User-Agent and static-file headers,
`timeout_seconds` from market_events.yaml sources.nse_combined_oi) for combineoi_<DDMMYYYY>.zip, the CSV inside it
parsed by market_events.sources.parse_combined_oi (T-991), and the rows pushed to decisions exactly like the F&O ban
list (POST <ban-list push URL>/mwpl, service token, T-1465 retries). The rows are labelled with the file's OWN trade
date (as_of), which must be the session: a missing, unreadable, other-day or empty file writes nothing.

Time-aware (CLAUDE.md): days are asked of market_schedule; today or the session not being a session does nothing
(exit 0); an unverified day on the way writes nothing and exits 2 (fail closed). A file already stored for the target
session is not fetched again (the second morning slot). Decision support only: the levels feed a display line
(orchestrator.ban_list.near_ban_fact); no gate, size or order reads them.

Exit codes: 0 stored, already stored or nothing to do; 1 the file or the push failed (the next slot tries again);
2 configuration missing or a day is unverified.
"""
from __future__ import annotations

import argparse
import io
import logging
import sys
import zipfile
from datetime import date, datetime, timedelta
from typing import Callable

import httpx

import market_schedule
from market_events import cli
from market_events import sources as src
from market_events.store import IST, load_config

log = logging.getLogger("market_events")
SOURCE = "nse_combined_oi"
MAX_CSV_BYTES = 5 * 1024 * 1024   # the real CSV is ~60 KB; a bigger member is not this file (zip bomb guard)
SESSION_SEARCH_DAYS = 15          # longer than any NSE closure run (market_schedule's own previous-session walk)


def file_url(template: str, session: date) -> str:
    return template.replace("{DDMMYYYY}", session.strftime("%d%m%Y"))


def mwpl_push_url(ban_push_url: str) -> str:
    """The MWPL route next to the ban-list route (same service, same token, like ``cli.attempts_url``)."""
    return ban_push_url.rstrip("/") + "/mwpl" if ban_push_url else ""


def csv_from_zip(body: bytes, session: date) -> str:
    """The combineoi_<DDMMYYYY>.csv member of the downloaded zip, as text. SourceUnavailable on anything else."""
    want = f"combineoi_{session:%d%m%Y}.csv"
    try:
        archive = zipfile.ZipFile(io.BytesIO(body))
    except zipfile.BadZipFile as exc:
        raise src.SourceUnavailable("combined OI download is not a zip file") from exc
    with archive:
        member = next((m for m in archive.infolist() if m.filename.rsplit("/", 1)[-1].lower() == want), None)
        if member is None:
            raise src.SourceUnavailable(f"combined OI zip has no {want}")
        if member.file_size > MAX_CSV_BYTES:
            raise src.SourceUnavailable(f"{want} is larger than {MAX_CSV_BYTES // (1024 * 1024)} MiB")
        try:
            return archive.read(member).decode("utf-8-sig")
        except (zipfile.BadZipFile, UnicodeDecodeError, OSError) as exc:
            raise src.SourceUnavailable(f"{want} could not be read") from exc


def _event(name: str, level: int = logging.INFO, **fields) -> None:
    log.log(level, name, extra={"log_event": name, "log_fields": {"source": SOURCE, **fields}})


def run(config: dict, session: date, *, http: src.PoliteHttp | None = None,
        trading_day: Callable[[date], bool | None] | None = None, push_transport: httpx.BaseTransport | None = None,
        push_sleep: Callable[[float], None] | None = None) -> tuple[int, dict]:
    """(exit code, result) for ``session``. Nothing is written unless the whole file was read and pushed."""
    cfg = (config.get("sources") or {}).get(SOURCE) or {}
    if not cfg.get("enabled"):
        return 2, {"status": "DISABLED", "reason": f"{SOURCE} is disabled in market_events.yaml"}
    trading_day = trading_day or market_schedule.load().is_trading_day
    answer = trading_day(session)
    if answer is None:
        return 2, {"status": "UNVERIFIED", "reason": f"{session.isoformat()} is not a verified day; nothing written"}
    if answer is False:
        return 0, {"status": "NO_SESSION", "reason": f"{session.isoformat()} is not a trading session"}
    push_url = mwpl_push_url(cli.ban_push_url(config))
    if not push_url:
        return 2, {"status": "PUSH_NOT_CONFIGURED", "reason": "no ban-list push URL configured; nowhere to store the levels"}
    url = file_url(str(cfg.get("url_template") or ""), session)
    owns_http = http is None
    http = http or src.PoliteHttp(config.get("http") or {}, None, 0)
    try:
        # ONE request with its own timeout (polite, T-396 slot style); never cached (get_static)
        body, fetched = http.get_static(url, attempts=1, timeout_seconds=float(cfg.get("timeout_seconds", 12)))
        as_of, rows = src.parse_combined_oi(csv_from_zip(body, session))
        if as_of != session:
            raise src.SourceUnavailable(f"the file is for {as_of.isoformat()}, not the session {session.isoformat()}")
        if not rows:
            raise src.SourceUnavailable("combined OI file has no stock rows")
    except src.SourceUnavailable as exc:
        _event("market_events_source_unavailable", logging.WARNING, severity="WARNING", error=str(exc),
               session=session.isoformat(), url=url)
        return 1, {"status": "UNAVAILABLE", "reason": str(exc), "url": url}
    finally:
        if owns_http:
            http.close()
    payload = {"as_of": as_of.isoformat(), "source_url": url, "fetched_at": fetched.isoformat(),
               "rows": [{k: r[k] for k in ("symbol", "mwpl", "futeq_oi", "no_fresh_positions")} for r in rows]}
    kwargs = {"sleep": push_sleep} if push_sleep is not None else {}
    try:
        attempts = cli.post_to_decisions(push_url, payload, source=SOURCE, transport=push_transport, **kwargs)
    except cli.BanPushFailed as exc:
        _event("market_events_mwpl_push_failed", logging.WARNING, severity="WARNING", error=exc.error,
               attempts=exc.attempts, as_of=as_of.isoformat())
        return 1, {"status": "PUSH_FAILED", "reason": f"push to decisions failed: {exc}", "url": url}
    _event("market_events_source_ok", fetched=len(rows), as_of=as_of.isoformat(), push_attempts=attempts)
    return 0, {"status": "OK", "as_of": as_of.isoformat(), "rows": len(rows), "url": url, "push_attempts": attempts}


def previous_session(today: date, trading_day: Callable[[date], bool | None]) -> date | None:
    """The last VERIFIED session before ``today``; None when a day on the way is unverified (fail closed: never a
    guessed date) or none is found."""
    day = today
    for _ in range(SESSION_SEARCH_DAYS):
        day -= timedelta(days=1)
        answer = trading_day(day)
        if answer is None:
            return None
        if answer:
            return day
    return None


def stored_as_of(push_url: str, transport: httpx.BaseTransport | None = None) -> str | None:
    """The newest trade date decisions holds (GET <push_url>); None when it cannot be asked (then fetch, never miss)."""
    try:
        with httpx.Client(timeout=10, transport=transport) as client:
            response = client.get(push_url)
            response.raise_for_status()
            return response.json().get("as_of")
    except (httpx.HTTPError, ValueError, AttributeError):
        return None


def morning(config: dict, today: date, *, http: src.PoliteHttp | None = None,
            trading_day: Callable[[date], bool | None] | None = None, push_transport: httpx.BaseTransport | None = None,
            push_sleep: Callable[[float], None] | None = None) -> tuple[int, dict]:
    """The loop's morning run: the previous session's file, once."""
    trading_day = trading_day or market_schedule.load().is_trading_day
    answer = trading_day(today)
    if answer is None:
        return 2, {"status": "UNVERIFIED", "reason": f"{today.isoformat()} is not a verified day; nothing written"}
    if answer is False:
        return 0, {"status": "NO_SESSION", "reason": f"{today.isoformat()} is not a trading session"}
    session = previous_session(today, trading_day)
    if session is None:
        return 2, {"status": "UNVERIFIED", "reason": f"no verified previous session before {today.isoformat()}"}
    push_url = mwpl_push_url(cli.ban_push_url(config))
    if push_url and stored_as_of(push_url, push_transport) == session.isoformat():
        return 0, {"status": "ALREADY_STORED", "reason": f"levels as of {session.isoformat()} already stored",
                   "as_of": session.isoformat()}
    return run(config, session, http=http, trading_day=trading_day, push_transport=push_transport,
               push_sleep=push_sleep)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Store NSE Clearing's MWPL levels (T-2284)")
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--previous-session", action="store_true", help="the last verified session before today (IST)")
    which.add_argument("--session", type=date.fromisoformat, help="one session date YYYY-MM-DD")
    args = parser.parse_args(argv)
    try:
        config = load_config()
    except (OSError, ValueError) as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    from market_observability.client import configure
    telemetry = configure("MARKET_EVENTS")
    try:
        if args.previous_session:
            code, outcome = morning(config, datetime.now(IST).date())
        else:
            code, outcome = run(config, args.session)
    finally:
        telemetry.close()
    print(f"{SOURCE}: {outcome['status']} ({outcome.get('reason') or outcome.get('rows')})")
    return code


if __name__ == "__main__":
    sys.exit(main())
