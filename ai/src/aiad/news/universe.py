"""The news tagger's stock names, built from the traded universe (T-2775).

Before: the tagger knew the fixed STATIC_KEYWORD_MAP only (about 52 stocks, so 27% of ideas could ever get news; the
5 Nov 2026 news-impact study) with stale entries (ZOMATO is now ETERNAL; TATAMOTORS was demerged).

Now one source: Kite's daily instrument list as the market-data service serves it (``/api/market/instruments/NFO`` and
``/NSE``, the list it loads once a day; read-only, no credentials). The traded universe is every stock underlying of
the NFO list (the same Kite F&O list the ideas service reads); each stock's names come from the NSE list's ``name``
column (the company name). Curated aliases of STATIC_KEYWORD_MAP ("maruti", "l&t") stay only for a symbol in that
universe, so a stale symbol drops out by itself; market and asset names (indices, gold, crude) always stay.

The map is written to ``<ai data dir>/news_universe.json`` (or AI_NEWS_UNIVERSE_FILE) in the shape
``aiad.news.sources`` already reads, refreshed at most once a day by the news job. Without the market-data address
(AI_MARKET_DATA_URL), or when it fails, the last good file stays and with none the static list is used: the AI service
never needs core to run.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from aiad.news import sources

log = logging.getLogger(__name__)

SCHEMA = "aiad.news.universe.v1"
URL_ENV = "AI_MARKET_DATA_URL"
REFRESH_AFTER = timedelta(hours=20)
# An index underlying of the NFO list is not a company (its news names are the market names below).
INDEX_UNDERLYINGS = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SENSEX", "BANKEX"}
# Words dropped to get a company's short name ("bata india limited" -> "bata"), as the server builder did (T-1631).
_STOP = {"limited", "ltd", "india", "industries", "corporation", "corp", "company", "enterprises", "holdings", "group",
         "and", "the", "of", "private", "public", "pvt", "co", "inc", "plc"}
# A short name that is one of these words alone names a sector, not a company ("bank" from "Bank of India").
_GENERIC = {"bank", "power", "finance", "financial", "capital", "steel", "energy", "gas", "oil", "life", "insurance",
            "motors", "auto", "pharma", "pharmaceuticals", "labs", "laboratories", "cement", "cements", "chemicals",
            "finserv", "services", "systems", "technologies", "tech", "infra", "electric", "electricals", "housing",
            "realty", "estate", "foods", "metals", "mining", "ports", "global", "national", "indian", "new", "general",
            "united", "international", "hindustan", "bharat", "state"}

Fetch = Callable[[str], list[dict]]


def _asset_names() -> list[tuple[str, str]]:
    """Market and asset names of the static list (indices, global markets, commodities): never a stock."""
    start = next(i for i, (k, _) in enumerate(sources.STATIC_KEYWORD_MAP) if k == "nifty 50")
    return list(sources.STATIC_KEYWORD_MAP[start:])


def stock_symbols() -> list[str]:
    """T-4118: the traded stocks the tagger knows now (the keyword map's symbols without the market and asset names)."""
    assets = {s for _, s in _asset_names()}
    return sorted({s for _, s in sources.keyword_ticker_map() if s and s not in assets})


def company_names(name: str) -> list[str]:
    """The names a story uses for a company: its full name and its name without filler words, never one generic word."""
    full = re.sub(r"\s+", " ", re.sub(r"[.,()]", " ", str(name or "").lower())).strip()
    words = full.split()
    while words and words[-1] in {"limited", "ltd"}:
        words.pop()
    out: list[str] = []
    for candidate in (" ".join(words), " ".join(w for w in words if w not in _STOP)):
        if len(candidate) < 3 or candidate in out:
            continue
        if " " not in candidate and candidate in _GENERIC:
            continue
        out.append(candidate)
    return out


def traded_stocks(nfo_rows: list[dict]) -> set[str]:
    """Every stock underlying of the Kite NFO list (futures and options), indices excluded."""
    names = {str(r.get("name") or "").strip().upper() for r in nfo_rows
             if str(r.get("segment") or "").upper() in {"NFO-FUT", "NFO-OPT"}}
    names.discard("")
    return names - INDEX_UNDERLYINGS


def _owners(nfo_rows: list[dict], nse_rows: list[dict]) -> dict[str, set[str]]:
    """Every company name and curated alias of a traded stock -> the stocks it names (asset names excluded)."""
    stocks = traded_stocks(nfo_rows)
    company = {str(r.get("tradingsymbol") or "").strip().upper(): str(r.get("name") or "")
               for r in nse_rows if str(r.get("instrument_type") or "EQ").upper() == "EQ"
               and str(r.get("segment") or "NSE").upper() == "NSE"}
    owners: dict[str, set[str]] = {}
    for symbol in sorted(stocks):
        for kw in company_names(company.get(symbol, "")):
            owners.setdefault(kw, set()).add(symbol)
    asset_keys = {k for k, _ in _asset_names()}
    for kw, symbol in sources.STATIC_KEYWORD_MAP:
        if kw not in asset_keys and symbol in stocks:
            owners.setdefault(kw, set()).add(symbol)
    return {kw: syms for kw, syms in owners.items() if kw not in asset_keys}


def build_keyword_map(nfo_rows: list[dict], nse_rows: list[dict]) -> list[tuple[str, str]]:
    """(name, symbol) pairs for the tagger: company names of every traded stock, its curated aliases, the asset names.
    A name two traded companies share tags neither (untagged is better than wrong)."""
    pairs = [(kw, next(iter(syms))) for kw, syms in _owners(nfo_rows, nse_rows).items() if len(syms) == 1]
    pairs += _asset_names()
    return sorted(pairs, key=lambda kv: (-len(kv[0]), kv[0]))


def ambiguous_names(nfo_rows: list[dict], nse_rows: list[dict]) -> list[str]:
    """T-3611: the names two or more traded companies share: the entity resolver (aiad.news.entities) leaves a story
    that names only one of them unresolved (AMBIGUOUS), never picks one."""
    return sorted(kw for kw, syms in _owners(nfo_rows, nse_rows).items() if len(syms) > 1)


def other_names(nfo_rows: list[dict], nse_rows: list[dict]) -> list[str]:
    """T-3814 (owner 17 Nov 2026: "Mahindra Logistics shares plunge" and "SML Mahindra Limited: Rights Issue" under M&M):
    the names of every listed NSE company OUTSIDE the traded universe that contain a traded stock's name or alias as
    whole words ("mahindra logistics" holds "mahindra"). The tagger matches them like any name, longest first, and they
    tag nothing, so a shorter name inside them never tags the traded stock."""
    stocks = traded_stocks(nfo_rows)
    keys = set(_owners(nfo_rows, nse_rows))
    out: set[str] = set()
    for row in nse_rows:
        symbol = str(row.get("tradingsymbol") or "").strip().upper()
        if (symbol in stocks or str(row.get("instrument_type") or "EQ").upper() != "EQ"
                or str(row.get("segment") or "NSE").upper() != "NSE"):
            continue
        for name in company_names(str(row.get("name") or "")):
            padded = f" {name} "
            if " " in name and name not in keys and any(f" {k} " in padded for k in keys if len(k) < len(name)):
                out.add(name)
    return sorted(out)


def path() -> Path:
    override = (os.environ.get("AI_NEWS_UNIVERSE_FILE") or os.environ.get("AIAD_NEWS_UNIVERSE_FILE") or "").strip()
    if override:
        return Path(override)
    from aiad.storage.db import default_data_dir
    return default_data_dir() / "news_universe.json"


# T-4238: ai's ONE place that names market-data's list and history routes (tests/ops/architecture/test_t2643_market_data_url_one_rule.py:
# ai is its own image without core/shared). The channel watch builds its two paths here instead of writing them again.
INSTRUMENTS_ROUTE = "/api/market/instruments"
HISTORY_ROUTE = "/api/market/historical"


def instruments_path(exchange: str) -> str:
    """The route of one exchange's Kite instrument list on market-data."""
    return f"{INSTRUMENTS_ROUTE}/{exchange}"


def historical_path(token: int, interval: str) -> str:
    """The route of one contract's held candles of ``interval`` on market-data."""
    return f"{HISTORY_ROUTE}/{int(token)}/{interval}"


_SERVICE_NAME = re.compile(r"[a-z][a-z0-9-]{0,62}")   # a compose service name: one DNS label, no dots


def validate_base_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("market-data URL must be http(s) with a host")
    if parts.username or parts.password or parts.query or parts.fragment or parts.path.strip("/"):
        raise ValueError("market-data URL must be just scheme://host:port, with no credentials or path")
    host = parts.hostname
    # a single-label name is a service on the private compose network, never an internet host; dotted names stay refused
    if host != "localhost" and not _SERVICE_NAME.fullmatch(host):
        try:
            ip = ipaddress.ip_address(host)
        except ValueError as exc:
            raise ValueError("market-data URL host must be localhost or a private IP address") from exc
        if not (ip.is_loopback or ip.is_private):
            raise ValueError("market-data URL must point at this machine or a private network, not the internet")
    return f"{parts.scheme}://{parts.netloc}"


def _http_fetch(base_url: str) -> Fetch:
    base = validate_base_url(base_url)

    def fetch(exchange: str) -> list[dict]:
        with urllib.request.urlopen(f"{base}/api/market/instruments/{exchange}", timeout=30) as resp:  # noqa: S310
            rows = json.loads(resp.read().decode("utf-8")).get("instruments")
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"market-data returned no {exchange} instruments")
        return rows
    return fetch


def _built_at(target: Path) -> datetime | None:
    try:
        return datetime.fromisoformat(json.loads(target.read_text(encoding="utf-8"))["built_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _has_other_names(target: Path) -> bool:
    """T-3814: a file written before other_names existed is rebuilt on the next run, not after a day."""
    try:
        return "other_names" in json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return False


# T-3837: the last rebuild attempt of this process (the news job and the API share it): the News page says when the list
# is due and the last try failed, so a wrong-company tag is never unexplained.
_last_failure: dict = {}


def last_rebuild_failed() -> bool:
    """T-4080: the last rebuild attempt of this process failed (the news clock then asks again sooner)."""
    return bool(_last_failure)


def _due(target: Path, built: datetime | None, now: datetime) -> bool:
    return built is None or now - built >= REFRESH_AFTER or not _has_other_names(target)


def _failure_reason(exc: Exception) -> str:
    """The cause in a word the log phrases know: a URLError wraps the real one (connection refused, a timeout)."""
    inner = getattr(exc, "reason", None)
    if isinstance(exc, urllib.error.URLError) and isinstance(inner, BaseException):
        return type(inner).__name__
    return type(exc).__name__


def _age_words(built: datetime | None, now: datetime) -> str:
    if built is None:
        return "no earlier list (the built-in names are used)"
    minutes = max(0, int((now - built).total_seconds() // 60))
    return f"the list built {minutes} min ago" if minutes < 120 else f"the list built {minutes // 60} h ago"


def freshness(now: datetime | None = None) -> dict:
    """T-3837: whether the tagger's company names are current, for the News page. FRESH (built within REFRESH_AFTER),
    DUE (older, rebuilt by the next news run), STALE (due and the last rebuild failed) or BUILT_IN (no file: the
    built-in list of about 50 stocks). ``note`` is a plain sentence when the page should say something, else None."""
    now = now or datetime.now(UTC)
    target = path()
    built = _built_at(target)
    failed = dict(_last_failure)
    out = {"built_at": built.isoformat() if built else None,
           "age_hours": round((now - built).total_seconds() / 3600, 1) if built else None,
           "last_failure_at": failed.get("at"), "status": "FRESH", "note": None}
    if not _due(target, built, now):
        return out
    if built is None:
        out.update(status="BUILT_IN", note="Stories are matched to stocks with the built-in list of about 50 company"
                                           " names: the full list from the instrument list has not been built yet.")
    elif failed:
        out.update(status="STALE", note=f"Company names for matching stories are {out['age_hours']:g} h old: the"
                                        " rebuild failed at the last news run and is tried again at the next one.")
    else:
        out["status"] = "DUE"
    return out


def refresh(now: datetime | None = None, *, fetch: Fetch | None = None, force: bool = False) -> dict:
    """Rebuild the file when it is missing or older than REFRESH_AFTER. Never raises: a failure keeps the last file and
    is tried again at the next news run (T-3837: on 17 Nov the first run after a deploy asked market-data 0.3 s before it
    answered; one plain line says so, and one says when the list is rebuilt)."""
    now = now or datetime.now(UTC)
    target = path()
    built = _built_at(target)
    if not force and not _due(target, built, now):
        return {"status": "FRESH", "built_at": built.isoformat()}
    base = os.environ.get(URL_ENV, "").strip()
    if fetch is None and not base:
        return {"status": "SKIPPED", "reason": f"{URL_ENV} is not set; the tagger keeps its current list"}
    try:
        get = fetch or _http_fetch(base)
        nfo, nse = get("NFO"), get("NSE")
        stocks = traded_stocks(nfo)
        if not stocks:
            raise ValueError("the NFO list names no stock underlying")
        keyword_map = build_keyword_map(nfo, nse)
        payload = {"schema": SCHEMA, "built_at": now.isoformat(), "source": "Kite instrument list via market-data",
                   "traded_stocks": len(stocks), "keyword_ticker_map": [list(p) for p in keyword_map],
                   "ambiguous_names": ambiguous_names(nfo, nse), "other_names": other_names(nfo, nse),
                   "india_feed_queries": list(sources.DEFAULT_INDIA_QUERIES)}
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, target)
    except Exception as exc:  # noqa: BLE001 - the last good list stays; reported, never a crash of the news run
        _last_failure.update(at=now.isoformat(), error=type(exc).__name__)
        log.warning("news_names_not_rebuilt error=%s held=%s", _failure_reason(exc), _age_words(built, now))
        return {"status": "ERROR", "error": f"{type(exc).__name__}: {str(exc)[:160]}"}
    _last_failure.clear()
    log.info("news_names_rebuilt stocks=%s names=%s", len(stocks), len(keyword_map))
    return {"status": "OK", "built_at": payload["built_at"], "traded_stocks": len(stocks),
            "keywords": len(keyword_map)}
