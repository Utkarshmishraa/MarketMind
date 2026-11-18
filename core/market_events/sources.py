"""Event sources: a polite HTTP client plus pure parsers (tested with fixtures, no network in tests). T-4131: the
adapter layer of market_events (NSE, RBI reviewed data, the Kite catalogue); the service decides what to do with them.

Etiquette (see docs/BATCHES_AND_CALENDAR.md): clear User-Agent, one request per host every
`min_interval_seconds`, cached bodies re-used within `cache_ttl_minutes`, a home-page cookie handshake
for nseindia.com's public JSON (the same thing a browser does), no logins, no scraping behind auth.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
import time as _time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import urlsplit

import httpx

import shared.session
from market_events.dto import IST


def _expiry_hhmm(day: str, *, index: bool) -> str:
    """Expiry instant shown on the calendar, from config/session_schedule.yaml (T-360): the index or the stock option
    one (T-3597); '' when no era covers it or states it."""
    try:
        t = shared.session.load().option_expiry_instant(date.fromisoformat(day), index=index)
    except ValueError:
        return ""
    return t.strftime("%H:%M") if t else ""

RETRY_STATUS = {401, 403, 429, 500, 502, 503, 504}
MAX_DOWNLOAD_BYTES = 5 * 1024 * 1024

# T-396 follow-up (8 Oct 2026, measured from the live machine's WSL): NSE's archive host (Akamai) never answers a
# request whose User-Agent carries our "MarketMind/1.0 (personal research tool ...)" tokens. Over HTTP/1.1 it
# accepts TCP+TLS and then sends nothing (httpx ReadTimeout); over HTTP/2 it resets the stream. The same request with
# a plain browser User-Agent gets HTTP 200 in ~0.1 s over IPv4 and IPv6. Static archive files therefore send this
# browser User-Agent (overridable with http.static_user_agent); since T-411 the cookie-handshake JSON path too (below).
STATIC_USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                     "Chrome/129.0.0.0 Safari/537.36")
# T-411 (measured 8 Oct 2026 ~17:31 IST from the live machine's WSL, one request each, 3 s apart, curl):
#   https://www.nseindia.com/  identifying UA -> connection reset after TLS (0.10 s, no HTTP status);
#                              browser UA     -> HTTP 403 but sets the cookies the API needs;
#   https://www.nseindia.com/api/event-calendar?index=equities with those cookies:
#                              identifying UA -> connection reset; browser UA -> HTTP 200, 60 KB JSON in 0.21 s;
#   https://archives.nseindia.com/content/indices/ind_nifty50list.csv -> HTTP 200 with either UA.
# So every request to an NSE host (www, archives, nsearchives) sends the browser UA; other hosts (RBI, Kite) keep the
# identifying one. Volume stays as before: one request per host per `min_interval_seconds`, a few per day.
NSE_DOMAIN = "nseindia.com"


def is_nse_host(host: str) -> bool:
    """True for nseindia.com and its subdomains (they need the cookie handshake), port ignored."""
    host = host.split(":", 1)[0].lower()
    return host == NSE_DOMAIN or host.endswith("." + NSE_DOMAIN)


class SourceUnavailable(RuntimeError):
    """The source could not be fetched/parsed; the caller keeps the last good file."""


class _PayloadTooLarge(SourceUnavailable):
    """A source exceeded the per-download memory and cache bound; do not retry it."""


class PoliteHttp:
    """The one HTTP client of the downloads: a spaced request per host, bounded retries, an optional body cache."""

    def __init__(self, http_config: dict, cache_dir: Path | None, cache_ttl_minutes: float = 0, *,
                 transport: httpx.BaseTransport | None = None, sleep: Callable[[float], None] = _time.sleep,
                 monotonic: Callable[[], float] = _time.monotonic,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 rand: Callable[[], float] = random.random):
        """Read the etiquette numbers from ``http_config`` (market_events.yaml ``http``); clock, sleep and transport
        are injectable for tests."""
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.cache_ttl = float(cache_ttl_minutes or 0) * 60
        self.min_interval = float(http_config.get("min_interval_seconds", 3))
        self.retries = int(http_config.get("retries", 2))
        self.sleep, self.monotonic, self.now, self.rand = sleep, monotonic, now, rand
        # T-342: bounded retries: short per-request timeout, exponential backoff with jitter, and a hard cap on the
        # total time spent on one source (so a night run never sits in retries for minutes).
        self.request_timeout = float(http_config.get("request_timeout_seconds", 12))
        self.backoff_base = float(http_config.get("backoff_base_seconds", 2))
        self.backoff_cap = float(http_config.get("backoff_cap_seconds", 20))
        self.max_total = float(http_config.get("max_total_seconds", 90))
        self.static_headers = {"User-Agent": http_config.get("static_user_agent") or STATIC_USER_AGENT,
                               "Accept": "text/csv,text/plain;q=0.9,*/*;q=0.8"}
        self._last: dict[str, float] = {}
        self._handshaken: set[str] = set()
        self.client = httpx.Client(
            headers={"User-Agent": http_config.get("user_agent") or "MarketMind/1.0",
                     "Accept": "application/json,text/csv,text/html;q=0.9,*/*;q=0.8",
                     "Accept-Language": "en-US,en;q=0.9"},
            timeout=float(http_config.get("timeout_seconds", self.request_timeout)), follow_redirects=True, transport=transport)

    def close(self) -> None:
        """Close the underlying HTTP connections."""
        self.client.close()

    def _cache_paths(self, url: str) -> tuple[Path, Path] | None:
        if not self.cache_dir:
            return None
        digest = hashlib.sha256(url.encode()).hexdigest()[:24]
        return self.cache_dir / f"{digest}.body", self.cache_dir / f"{digest}.meta.json"

    def _wait(self, host: str) -> None:
        last = self._last.get(host)
        if last is not None:
            gap = self.min_interval - (self.monotonic() - last)
            if gap > 0:
                self.sleep(gap)
        self._last[host] = self.monotonic()

    def _request(self, url: str, headers: dict | None = None, timeout: float | None = None,
                 max_bytes: int | None = None) -> httpx.Response:
        host = urlsplit(url).netloc
        self._wait(host)
        headers = dict(headers or {})
        if is_nse_host(host):   # T-411: NSE's edge resets requests carrying the identifying UA
            headers.setdefault("User-Agent", self.static_headers["User-Agent"])
        if max_bytes is None:
            if timeout is None:
                return self.client.get(url, headers=headers)
            return self.client.get(url, headers=headers, timeout=timeout)
        body = bytearray()
        with self.client.stream("GET", url, headers=headers,
                                timeout=timeout if timeout is not None else self.request_timeout) as response:
            if response.status_code == 200:
                for chunk in response.iter_bytes(chunk_size=64 * 1024):
                    if len(body) + len(chunk) > max_bytes:
                        raise _PayloadTooLarge(f"download exceeds {max_bytes // (1024 * 1024)} MiB limit")
                    body.extend(chunk)
            # T-848 root cause: iter_bytes() already DECOMPRESSED the body. Rebuilding the response with NSE's own
            # `Content-Encoding: gzip` made httpx gunzip the plain bytes a second time -> httpx.DecodingError on every
            # gzip'd 200 (all four NSE sources since T-450, 9 Oct). The rebuilt response carries plain bytes, so the
            # encoding and the (compressed) length headers are dropped.
            plain = [(k, v) for k, v in response.headers.multi_items()
                     if k.lower() not in ("content-encoding", "content-length")]
            return httpx.Response(response.status_code, headers=plain, content=bytes(body),
                                  request=response.request)

    def _handshake(self, handshake_url: str | None, force: bool = False) -> None:
        """Cookie handshake: GET the site's home page (what a browser does first) so the API accepts us."""
        if not handshake_url or (handshake_url in self._handshaken and not force):
            return
        try:
            self._request(handshake_url, {"Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8"},
                          self.request_timeout)
        except httpx.HTTPError as exc:
            raise SourceUnavailable(f"handshake failed: {type(exc).__name__}") from exc
        self._handshaken.add(handshake_url)

    def backoff_delay(self, attempt: int, response: httpx.Response | None = None) -> float:
        """Exponential backoff with jitter for the pause AFTER failed attempt `attempt` (0-based); a numeric
        Retry-After header is honoured as a floor."""
        delay = min(self.backoff_base * (2 ** attempt), self.backoff_cap) * (1 + 0.5 * self.rand())
        if response is not None:
            try:
                delay = max(delay, float(response.headers.get("retry-after", "")))
            except ValueError:
                pass
        return delay

    def get(self, url: str, *, handshake_url: str | None = None, referer: str | None = None,
            use_cache: bool = True) -> tuple[bytes, datetime]:
        """Body and the time it was fetched (the cached fetch time when served from cache)."""
        paths = self._cache_paths(url)
        if (use_cache and paths and self.cache_ttl > 0 and paths[0].exists() and paths[1].exists()
                and paths[0].stat().st_size <= MAX_DOWNLOAD_BYTES):
            meta = json.loads(paths[1].read_text(encoding="utf-8"))
            fetched = datetime.fromisoformat(meta["fetched_at"])
            if (self.now() - fetched).total_seconds() < self.cache_ttl:
                return paths[0].read_bytes(), fetched
        error = "no attempt"
        started = self.monotonic()
        attempt = 0
        while True:
            response = None
            try:
                self._handshake(handshake_url, force=attempt > 0)
                headers = {"Referer": referer, "Origin": "https://" + urlsplit(url).netloc} if referer else {}
                headers["Sec-Fetch-Site"] = "same-origin"
                response = self._request(url, headers, self.request_timeout, max_bytes=MAX_DOWNLOAD_BYTES)
            except _PayloadTooLarge as exc:
                raise SourceUnavailable(str(exc)) from exc
            except SourceUnavailable as exc:
                error = str(exc)
            except httpx.HTTPError as exc:
                error = type(exc).__name__
            else:
                if response.status_code == 200:
                    fetched = self.now()
                    if paths:
                        paths[0].parent.mkdir(parents=True, exist_ok=True)
                        paths[0].write_bytes(response.content)
                        paths[1].write_text(json.dumps({"url": url, "fetched_at": fetched.isoformat()}), encoding="utf-8")
                    return response.content, fetched
                error = f"HTTP {response.status_code}"
                if response.status_code not in RETRY_STATUS:
                    break
            if attempt >= self.retries:
                break
            delay = self.backoff_delay(attempt, response)
            if (self.monotonic() - started) + delay > self.max_total:
                error += f" (retry budget {int(self.max_total)}s exhausted)"
                break
            self.sleep(delay)
            attempt += 1
        raise SourceUnavailable(f"{error} after {attempt + 1} attempt(s)")

    def get_static(self, url: str, *, attempts: int = 3, retry_gap_seconds: float = 90,
                   timeout_seconds: float = 12) -> tuple[bytes, datetime]:
        """T-216: a static archive file (no cookies needed, e.g. NSE's fo_secban.csv): ONE request per attempt with
        its own timeout, no home-page handshake, and the attempts spread over time (`retry_gap_seconds`) so a slow
        or throttling host is not hit back-to-back. Never cached: the file changes when NSE publishes."""
        error = "no attempt"
        attempts = max(1, int(attempts))
        used = 0
        for attempt in range(attempts):
            if attempt:
                self.sleep(float(retry_gap_seconds))
            used = attempt + 1
            try:
                response = self._request(url, self.static_headers, timeout=float(timeout_seconds),
                                         max_bytes=MAX_DOWNLOAD_BYTES)
            except httpx.HTTPError as exc:
                error = type(exc).__name__
                continue
            if response.status_code == 200:
                return response.content, self.now()
            error = f"HTTP {response.status_code}"
            if response.status_code not in RETRY_STATUS:
                break
        raise SourceUnavailable(f"{error} after {used} attempt(s)")


# ---------------------------------------------------------------- parsers (pure)

def _nse_date(value: str) -> date:
    return datetime.strptime(value.strip(), "%d-%b-%Y").date()


def _nse_timestamp(value: str | None) -> datetime | None:
    try:
        return datetime.strptime((value or "").strip(), "%d-%b-%Y %H:%M:%S").replace(tzinfo=IST)
    except ValueError:
        return None


def _rows(payload) -> list[dict]:
    rows = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise SourceUnavailable("unexpected JSON shape")
    return [r for r in rows if isinstance(r, dict)]


def _kind(*texts: str | None) -> str:
    text = " ".join(t or "" for t in texts)
    return "RESULTS" if re.search(r"financial\s+results?", text, re.I) else "BOARD_MEETING"


def _in_universe(symbol: str, universe: set[str] | None) -> bool:
    return universe is None or symbol in universe


def parse_event_calendar(payload, *, fetched_at: datetime, source_url: str,
                         universe: set[str] | None = None) -> list[dict]:
    """NSE /api/event-calendar rows: {symbol, company, purpose, bm_desc, date: '06-Oct-2026'}.
    No publication time is given, so known_at = first time we saw it (merge keeps the earliest)."""
    events = []
    for row in _rows(payload):
        symbol = str(row.get("symbol") or "").strip().upper()
        if not symbol or not row.get("date") or not _in_universe(symbol, universe):
            continue
        try:
            day = _nse_date(row["date"])
        except ValueError:
            continue
        purpose = str(row.get("purpose") or "").strip()
        events.append({"event_type": _kind(purpose, row.get("bm_desc")), "symbol": symbol, "date": day.isoformat(),
                       "time": None, "title": purpose or "Board meeting", "source_url": source_url,
                       "known_at": fetched_at.isoformat(), "fetched_at": fetched_at.isoformat(),
                       "source": "nse_event_calendar",
                       "details": {"company": str(row.get("company") or "")[:120],
                                   "description": str(row.get("bm_desc") or "")[:300]}})
    return events


def parse_board_meetings(payload, *, fetched_at: datetime, source_url: str,
                         universe: set[str] | None = None) -> list[dict]:
    """NSE /api/corporate-board-meetings rows: {bm_symbol, bm_date, bm_purpose, bm_desc, bm_timestamp, ...}.
    `bm_timestamp` (when the company informed NSE, IST) is the known_at."""
    events = []
    for row in _rows(payload):
        symbol = str(row.get("bm_symbol") or "").strip().upper()
        if not symbol or not row.get("bm_date") or not _in_universe(symbol, universe):
            continue
        try:
            day = _nse_date(row["bm_date"])
        except ValueError:
            continue
        known = _nse_timestamp(row.get("bm_timestamp")) or fetched_at
        purpose = str(row.get("bm_purpose") or "").strip()
        events.append({"event_type": _kind(purpose, row.get("bm_desc")), "symbol": symbol, "date": day.isoformat(),
                       "time": None, "title": purpose or "Board meeting", "source_url": source_url,
                       "known_at": min(known, fetched_at).isoformat(), "fetched_at": fetched_at.isoformat(),
                       "source": "nse_board_meetings",
                       "details": {"company": str(row.get("sm_name") or "")[:120],
                                   "description": str(row.get("bm_desc") or "")[:300],
                                   "attachment": str(row.get("attachment") or "")[:300] or None}})
    return events


def parse_corporate_actions(payload, *, fetched_at: datetime, source_url: str,
                            universe: set[str] | None = None) -> list[dict]:
    """T-3552: NSE /api/corporates-corporateActions?index=equities rows (read 14 Nov 2026 in a browser: a JSON list of
    {symbol, comp, series, subject, exDate '16-Nov-2026', recDate, bcStartDate, bcEndDate, faceVal, isin,
    caBroadcastDate}). One CORP_ACTION event per equity row on its ex-date (the day NSE's F&O adjustment takes effect);
    no publication time is given (caBroadcastDate is null), so known_at = first seen (merge keeps the earliest).
    Rows of other series (bonds, InvITs) and rows without a readable ex-date are skipped."""
    events = []
    for row in _rows(payload):
        symbol = str(row.get("symbol") or "").strip().upper()
        if not symbol or str(row.get("series") or "").strip().upper() != "EQ" or not _in_universe(symbol, universe):
            continue
        try:
            day = _nse_date(str(row.get("exDate") or ""))
        except ValueError:
            continue
        try:
            record_day = _nse_date(str(row.get("recDate") or "")).isoformat()
        except ValueError:
            record_day = None
        subject = re.sub(r"\s+", " ", str(row.get("subject") or "")).strip()[:300]
        broadcast = _nse_timestamp(row.get("caBroadcastDate"))
        events.append({"event_type": "CORP_ACTION", "symbol": symbol, "date": day.isoformat(), "time": None,
                       "title": subject or "Corporate action", "source_url": source_url,
                       "known_at": min(broadcast or fetched_at, fetched_at).isoformat(),
                       "fetched_at": fetched_at.isoformat(), "source": "nse_corporate_actions",
                       "details": {"company": str(row.get("comp") or "")[:120], "subject": subject,
                                   "record_date": record_day, "face_value": str(row.get("faceVal") or "")[:12] or None}})
    return events


def parse_fo_ban(text: str, *, fetched_at: datetime, source_url: str) -> tuple[date, list[str], list[dict]]:
    """fo_secban.csv: 'Securities in Ban For Trade Date 05-OCT-2026:' then '1,SYMBOL' lines.
    An empty list (no securities in ban) is valid and returned as zero events for that date."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    match = re.search(r"trade\s+date\s+(\d{1,2}-[A-Za-z]{3}-\d{4})", lines[0] if lines else "", re.I)
    if not match:
        raise SourceUnavailable("ban list header not recognised")
    trade_date = datetime.strptime(match.group(1).title(), "%d-%b-%Y").date()
    symbols = []
    for line in lines[1:]:
        parts = [p.strip() for p in line.split(",")]
        # Fail closed: a row we cannot read would silently under-report the ban list.
        if len(parts) < 2 or not parts[0].isdigit() or not re.fullmatch(r"[A-Z0-9&\-]{1,32}", parts[1].upper()):
            raise SourceUnavailable("ban list row not recognised")
        symbols.append(parts[1].upper())
    events = [{"event_type": "FO_BAN", "symbol": s, "date": trade_date.isoformat(), "time": None,
               "title": "In F&O ban period (no new positions)", "source_url": source_url,
               "known_at": fetched_at.isoformat(), "fetched_at": fetched_at.isoformat(), "source": "nse_fo_ban"}
              for s in symbols]
    return trade_date, symbols, events


# T-991: NSE Clearing's "combined open interest across exchanges" file (combineoi_DDMMYYYY.zip holds
# combineoi_DDMMYYYY.csv / .xml), e.g. https://nsearchives.nseindia.com/archives/nsccl/mwpl/combineoi_28102026.zip
# (read 29 Oct 2026). One row per stock with F&O: MWPL, open interest, Future Equivalent (delta-adjusted) OI and the
# "Limit for Next Day" (a number, or "No Fresh Positions" when the stock is in the ban period next day). SEBI
# SEBI/HO/MRD/TPD-1/P/CIR/2025/79 para 5.1.3: clearing corporations disseminate FutEq OI on their websites.
COMBINED_OI_COLUMNS = ("Date", "ISIN", "Scrip Name", "NSE Symbol", "MWPL", "Open Interest",
                       "Future Equivalent Open Interest", "Limit for Next Day")
NO_FRESH_POSITIONS = "No Fresh Positions"


def parse_combined_oi(text: str) -> tuple[date, list[dict]]:
    """combineoi_DDMMYYYY.csv -> (trade date, [{symbol, mwpl, oi, futeq_oi, no_fresh_positions, next_day_limit}]).
    Fails closed (SourceUnavailable) on an unknown header, a row it cannot read or more than one trade date: a
    half-read file would understate how close a stock is to the ban. Rows without an NSE symbol are skipped."""
    import csv
    import io
    reader = csv.reader(io.StringIO(text.lstrip("﻿")))
    header = [h.strip() for h in next(reader, [])]
    if tuple(header[:len(COMBINED_OI_COLUMNS)]) != COMBINED_OI_COLUMNS:
        raise SourceUnavailable("combined OI header not recognised")
    days: set[date] = set()
    rows: list[dict] = []
    for raw in reader:
        cells = [c.strip() for c in raw]
        if not any(cells):
            continue
        if len(cells) < len(COMBINED_OI_COLUMNS):
            raise SourceUnavailable("combined OI row not recognised")
        day_text, _isin, _name, symbol, mwpl, oi, futeq, limit = cells[:len(COMBINED_OI_COLUMNS)]
        symbol = symbol.upper()
        if not symbol:
            continue
        try:
            day = _nse_date(day_text.title())
            mwpl_v, oi_v, futeq_v = float(mwpl), float(oi), float(futeq)
        except ValueError as exc:
            raise SourceUnavailable(f"combined OI row for {symbol[:32]!r} not recognised") from exc
        if not re.fullmatch(r"[A-Z0-9&\-]{1,32}", symbol) or mwpl_v <= 0 or oi_v < 0 or futeq_v < 0:
            raise SourceUnavailable(f"combined OI row for {symbol[:32]!r} not recognised")
        no_fresh = limit.lower() == NO_FRESH_POSITIONS.lower()
        try:
            next_limit = None if no_fresh else float(limit)
        except ValueError as exc:
            raise SourceUnavailable(f"combined OI limit for {symbol} not recognised") from exc
        days.add(day)
        rows.append({"symbol": symbol, "mwpl": mwpl_v, "oi": oi_v, "futeq_oi": futeq_v,
                     "no_fresh_positions": no_fresh, "next_day_limit": next_limit})
    if len(days) != 1:
        raise SourceUnavailable(f"combined OI file has {len(days)} trade dates (expected 1)")
    return days.pop(), rows


def rbi_mpc_events(config: dict, *, fetched_at: datetime) -> list[dict]:
    """Reviewed RBI MPC schedule from config (source_url + published_on). One MEETING event on the first day
    and one DECISION event on the last day of each meeting."""
    url = config["source_url"]
    published = datetime.combine(date.fromisoformat(str(config["published_on"])), datetime.min.time(), IST)
    decision_time = str(config.get("decision_time_ist") or "") or None
    events = []
    for days in config.get("meetings") or []:
        days = sorted(date.fromisoformat(str(d)) for d in days)
        common = {"symbol": None, "source_url": url, "known_at": published.isoformat(),
                  "fetched_at": fetched_at.isoformat(), "source": "rbi_mpc"}
        events.append({**common, "event_type": "RBI_MPC_MEETING", "date": days[0].isoformat(), "time": None,
                       "title": "RBI MPC meeting begins",
                       "details": {"meeting_days": [d.isoformat() for d in days],
                                   "reviewed_on": str(config.get("reviewed_on") or "")}})
        events.append({**common, "event_type": "RBI_MPC_DECISION", "date": days[-1].isoformat(),
                       "time": decision_time, "title": "RBI MPC policy decision",
                       "details": {"time_assumed": bool(decision_time),
                                   "meeting_days": [d.isoformat() for d in days]}})
    return events


def kite_expiry_events(catalogue: dict, underlyings: Iterable[str], *, source_url: str,
                       fetched_at: datetime, stocks: bool = False) -> list[dict]:
    """Distinct option expiries per underlying straight from Kite's NFO catalogue rows (never inferred).
    T-2684 ``stocks``: also one market-wide event per distinct expiry of the stock options in the same catalogue
    (every row whose name is not an index), so the Events card can show the stock F&O expiry day."""
    from shared.contracts.kite_names import INDEX_ALIASES, is_index
    wanted = {u.upper() for u in underlyings}
    try:
        known = datetime.fromisoformat(catalogue["fetched_at"])
    except (KeyError, TypeError, ValueError) as exc:
        raise SourceUnavailable("catalogue has no fetched_at") from exc
    seen: set[tuple[str, str]] = set()
    stock_days: set[str] = set()
    for row in catalogue.get("rows") or []:
        name = str(row.get("name") or "").upper()
        if not name or not row.get("expiry"):
            continue
        if name in wanted:
            seen.add((name, str(row["expiry"])[:10]))
        elif stocks and name not in INDEX_ALIASES:
            stock_days.add(str(row["expiry"])[:10])
    common = {"event_type": "EXPIRY", "source_url": source_url, "known_at": known.isoformat(),
              "fetched_at": fetched_at.isoformat(), "source": "kite_expiries"}
    out = [{**common, "symbol": name, "date": day, "time": _expiry_hhmm(day, index=is_index(name)), "title": f"{name} options expiry",
            "details": {"segment": "NFO-OPT"}}
           for name, day in sorted(seen, key=lambda item: (item[1], item[0]))]
    out += [{**common, "symbol": None, "date": day, "time": None, "title": "Stock options expiry (F&O stocks)",
             "details": {"segment": "NFO-OPT", "scope": "STOCKS"}} for day in sorted(stock_days)]
    return sorted(out, key=lambda e: (e["date"], e["symbol"] or ""))


def load_universe(catalogue_path: Path) -> set[str] | None:
    """The F&O underlyings named in the cached Kite NFO catalogue; None when it is missing, unreadable or empty (then
    the NSE sources are not filtered)."""
    try:
        payload = json.loads(Path(catalogue_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    names = {str(r.get("name") or "").upper() for r in payload.get("rows") or []}
    names.discard("")
    return names or None
