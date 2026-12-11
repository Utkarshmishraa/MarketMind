"""The news collector (T-1159): moved from core's server `market_feed.py`, the same fetch, cluster and tag rules.

Fetches publisher RSS/Atom feeds in bounded rotating batches, clusters reports of the same story by title, counts
independent publishers and tags symbols, topics and India transmission channels. It writes nothing itself: the job
(`aiad.news.job`) stores the stories under their dedup key. News is information, never a trading recommendation.
"""
from __future__ import annotations

import gzip
import logging
import re
import socket
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

from aiad.news import sanitize as clean
from aiad.news import sources as cfg
from aiad.news.contracts import dedup_key

Fetch = Callable[[dict, int], bytes]

# T-4051 (owner 17 Nov 2026: "check all such scrapers and fix them so we can always have news flowing in without any
# blocker"): a feed's failure is a FeedError in plain words. A passing failure (the site busy: HTTP 429 / 5xx, no answer
# in time, the connection dropped) is asked ONCE more after a short pause, or after the site's own Retry-After when that
# is short; a longer Retry-After (or a 429 without one) puts the whole host on hold until then, so later runs do not ask
# it at all meanwhile. A refusal (401 / 403 / 451), a gone address (404 / 410) or a page that is not a feed is never
# retried and never worked around (the same honest client name, no other user agent, no proxy).
RETRY_ATTEMPTS = 2              # asks per feed per run: the first, and one more on a passing failure
RETRY_PAUSE_SECONDS = 2.0       # the pause before the second ask when the site names no Retry-After
RETRY_WAIT_MAX_SECONDS = 10.0   # a Retry-After longer than this is not waited out in the run: the host is held instead
HOST_HOLD_SECONDS = 900         # a 429 without Retry-After holds its host for one news cadence (job.DEFAULT_INTERVAL)
MAX_PER_HOST = 2                # feeds of one host read at the same time (Google News serves most of the queries)
TRANSIENT_STATUSES = frozenset({429, 500, 502, 503, 504})
BAD_ANSWER_HEAD_BYTES = 200     # of an answer that is no feed, kept in the debug log (T-4068)
log = logging.getLogger(__name__)
_IST = timezone(timedelta(hours=5, minutes=30), "IST")   # how a hold time is shown; no session rule reads it


class FeedError(Exception):
    """One feed's failure: ``kind`` (BUSY, RATE_LIMITED, REFUSED, GONE, HTTP, TIMEOUT, CONNECTION, ON_HOLD), the HTTP
    ``status`` when there was one, the site's ``retry_after`` seconds, and the owner's words as the message."""

    def __init__(self, kind: str, words: str, *, status: int | None = None, retry_after: float | None = None) -> None:
        super().__init__(words)
        self.kind, self.status, self.retry_after = kind, status, retry_after

    @property
    def transient(self) -> bool:
        return self.kind in ("BUSY", "RATE_LIMITED", "TIMEOUT", "CONNECTION")


def retry_after_seconds(value: str | None, now: datetime) -> float | None:
    """The Retry-After header as seconds from ``now`` (RFC 9110 section 10.2.3: delta-seconds or an HTTP date); None
    when absent or unreadable."""
    text = str(value or "").strip()
    if not text:
        return None
    if text.isdigit():
        return float(text)
    try:
        when = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(0.0, (when - now).total_seconds())


def http_error(status: int, retry_after: float | None = None) -> FeedError:
    """An HTTP answer that is not a feed, in plain words."""
    if status == 429:
        return FeedError("RATE_LIMITED", "the site asked us to slow down (HTTP 429)", status=status, retry_after=retry_after)
    if status in TRANSIENT_STATUSES:
        return FeedError("BUSY", f"the site was busy (HTTP {status})", status=status, retry_after=retry_after)
    if status in (401, 403, 451):
        return FeedError("REFUSED", f"the site refused the reader (HTTP {status})", status=status)
    if status in (404, 410):
        return FeedError("GONE", f"the feed address is gone (HTTP {status})", status=status)
    return FeedError("HTTP", f"the site answered HTTP {status}", status=status)


class NotModified(Exception):
    """T-4067: the site answered 304 to a conditional GET: nothing changed since the last good read (not a failure)."""


MAX_ANSWER_BYTES = 12 * 1024 * 1024   # T-4067: a feed answer is read up to this size (BSE's day list is 3 MB unpacked)
_VALIDATORS: dict[str, dict[str, str]] = {}   # source id -> the ETag / Last-Modified its last good answer carried


def _http_fetch(source: dict, timeout: int) -> bytes:
    """One plain GET of a feed. T-4067: a source may name its own client name (``user_agent``), a longer ``timeout_seconds``
    (BSE's 3 MB list), ask for ``gzip`` and, when its last answer carried an ETag or Last-Modified, send it back as a
    conditional GET (a 304 is NotModified)."""
    headers = {"User-Agent": source.get("user_agent") or "MarketMindFeed/1.0",
               "Accept": "application/rss+xml, application/xml, text/xml, */*"}
    if source.get("gzip"):
        headers["Accept-Encoding"] = "gzip"
    held = _VALIDATORS.get(source.get("id", ""), {})
    if held.get("etag"):
        headers["If-None-Match"] = held["etag"]
    if held.get("modified"):
        headers["If-Modified-Since"] = held["modified"]
    request = urllib.request.Request(source["url"], headers=headers)
    timeout = int(source.get("timeout_seconds") or timeout)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - fixed https publisher feeds
            body = response.read(MAX_ANSWER_BYTES + 1)
            if len(body) > MAX_ANSWER_BYTES:
                raise FeedError("HTTP", f"the answer is larger than {MAX_ANSWER_BYTES // (1024 * 1024)} MB")
            if source.get("id") and response.headers is not None:
                tags = {"etag": response.headers.get("ETag"), "modified": response.headers.get("Last-Modified")}
                _VALIDATORS[source["id"]] = {k: v for k, v in tags.items() if v}
            if response.headers is not None and str(response.headers.get("Content-Encoding") or "").lower() == "gzip":
                try:
                    return gzip.decompress(body)
                except (OSError, EOFError) as exc:
                    raise FeedError("HTTP", "the answer was not valid gzip") from exc
            return body
    except urllib.error.HTTPError as exc:
        if exc.code == 304:
            raise NotModified from exc
        raise http_error(exc.code, retry_after_seconds(exc.headers.get("Retry-After") if exc.headers else None,
                                                       datetime.now(UTC))) from exc
    except (TimeoutError, socket.timeout) as exc:
        raise FeedError("TIMEOUT", f"no answer within {timeout} s") from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            raise FeedError("TIMEOUT", f"no answer within {timeout} s") from exc
        raise FeedError("CONNECTION", "could not connect to the site") from exc
    except OSError as exc:   # reset or dropped mid-answer
        raise FeedError("CONNECTION", "the connection dropped") from exc


class Politeness:
    """Per-host manners shared by every run of this process: at most MAX_PER_HOST reads of one host at a time, and the
    hosts on hold (a long Retry-After or a 429) with the time they may be asked again. ``now`` / ``sleep`` are injected
    so a test runs on a fixed clock with no real pause."""

    def __init__(self, *, now: Callable[[], datetime] = lambda: datetime.now(UTC),
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.now, self.sleep = now, sleep
        self._lock = threading.Lock()
        self._gates: dict[str, threading.Semaphore] = {}
        self.held: dict[str, datetime] = {}

    def gate(self, host: str) -> threading.Semaphore:
        with self._lock:
            return self._gates.setdefault(host, threading.Semaphore(MAX_PER_HOST))

    def held_until(self, host: str) -> datetime | None:
        with self._lock:
            until = self.held.get(host)
            if until is not None and until <= self.now():
                self.held.pop(host, None)
                until = None
            return until

    def hold(self, host: str, seconds: float) -> datetime:
        until = self.now() + timedelta(seconds=seconds)
        with self._lock:
            self.held[host] = max(until, self.held.get(host, until))
            return self.held[host]


POLITENESS = Politeness()   # the process's one set of manners (the news clock's runs share it)


def _host(source: dict) -> str:
    return urlparse(str(source.get("url") or "")).netloc.lower()


def _held(exc: FeedError, until: datetime) -> FeedError:
    return FeedError(exc.kind, f"{exc}; not asked again until {until.astimezone(_IST):%H:%M} IST", status=exc.status,
                     retry_after=exc.retry_after)


def fetch_politely(fetch: Fetch, source: dict, timeout: int, manners: Politeness) -> bytes:
    """One feed's body: on a passing FeedError one more ask after RETRY_PAUSE_SECONDS or the site's short Retry-After;
    a long Retry-After, or a 429 without a short one, holds the host (Politeness.hold) and fails now. A host on hold is
    not asked. Anything that is not a FeedError (an injected fetch's own exception) is not retried."""
    host = _host(source)
    until = manners.held_until(host)
    if until is not None:
        raise FeedError("ON_HOLD", f"not asked: the site asked us to wait until {until.astimezone(_IST):%H:%M} IST")
    attempts = 1 if source.get("ask_once") else RETRY_ATTEMPTS   # T-4067: BSE's heavy list is asked once per cadence
    with manners.gate(host):
        # Many query feeds share one host. A request may have passed the first check and waited
        # for this gate while another feed received a 429 and put the host on hold. Recheck after
        # acquiring the slot so queued Google searches do not keep asking during that hold.
        until = manners.held_until(host)
        if until is not None:
            raise FeedError("ON_HOLD", f"not asked: the site asked us to wait until {until.astimezone(_IST):%H:%M} IST")
        for asks in range(1, attempts + 1):   # bounded asks inside one read, not a schedule
            try:
                return fetch(source, timeout)
            except FeedError as exc:
                wait = exc.retry_after
                # T-4067 (BSE: "backoff on 403/429"): a source names how long a refusal or a rate limit holds its host,
                # longer than the site's own short Retry-After; the next ask is then hours away, not one cadence
                hold = {"REFUSED": source.get("refused_hold_seconds"),
                        "RATE_LIMITED": source.get("rate_limited_hold_seconds")}.get(exc.kind)
                if hold:
                    raise _held(exc, manners.hold(host, max(float(hold), wait or 0.0))) from exc
                if wait is not None and wait > RETRY_WAIT_MAX_SECONDS:
                    raise _held(exc, manners.hold(host, wait)) from exc
                if exc.kind == "RATE_LIMITED" and wait is None:
                    raise _held(exc, manners.hold(host, HOST_HOLD_SECONDS)) from exc
                if not exc.transient or asks >= attempts:
                    if asks > 1:
                        raise FeedError(exc.kind, f"{exc}, also when asked again", status=exc.status,
                                        retry_after=exc.retry_after) from exc
                    raise
                manners.sleep(RETRY_PAUSE_SECONDS if wait is None else wait)


class EmptyFeed(ValueError):
    """A well-formed RSS / Atom feed that lists no items right now (SEBI's feed all of 17 Nov 2026; NSE board meetings
    before the day's first one): the site answered, so the feed is not failing; its health says EMPTY."""


def is_feed_root(root: ET.Element) -> bool:
    return root.tag.rsplit("}", 1)[-1].lower() in ("rss", "feed", "rdf")


def _normalize(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def _split_google_headline(title: str) -> tuple[str, str]:
    parts = str(title or "").split(" - ")
    if len(parts) < 2:
        return str(title or ""), ""
    return " - ".join(parts[:-1]).strip(), parts[-1].strip()


# T-3947 (News > World, 17 and 19 Nov: "SBI trades firm in down market ..." of Business Standard and "TCS share price
# down 26% ..." of Mint under "United States"): the region words were searched as letters anywhere, so "dow" in "down"
# (and "fed" in "offered", "nse" in "expenses") decided the region. They are whole words now, and a story about an NSE
# company is India's whatever else it names.
_IN_WORDS = re.compile(r"(?<![a-z0-9])(nifty|bank nifty|sensex|nse|bse|rbi|sebi|india|indian|indians|rupees?|fiis?|diis?)"
                       r"(?![a-z0-9])")
_US_WORDS = re.compile(r"(?<![a-z0-9])(nasdaq|s&p|federal reserve|fed|wall street|dow)(?![a-z0-9])")


def _infer_region(source_region: str, body: str, company: bool = False) -> str:
    """IN, US or the feed's own region. `company`: the story is about an NSE company (the resolver's answer)."""
    n = _normalize(body)
    if company or _IN_WORDS.search(n):
        return "IN"
    if _US_WORDS.search(n):
        return "US"
    return source_region or "GLOBAL"


def region_now(story: dict) -> tuple[str, str]:
    """(region, market_cap_bucket) of a stored story on a read. T-3947: a story stored as US by the old letter search
    is judged again by the rule above (its feed's own region from its source id); every other stored value stands, so
    history is not re-labelled in place."""
    region, bucket = story.get("region") or "GLOBAL", story.get("market_cap_bucket") or "LARGE"
    source_id = str(story.get("source_id") or "")
    home = ("GLOBAL" if source_id.startswith("google-global") else
            "IN" if source_id.startswith("google-in") or source_id in _INDIAN_FEED_IDS else None)
    if region != "US" or home is None:
        return region, bucket
    from aiad.news import entities
    symbols = list(story.get("symbols") or [])
    body = f"{story.get('title') or ''} {story.get('summary') or ''}"
    checked = _infer_region(home, body, company=any(s not in entities._asset_symbols() for s in symbols))
    return checked, bucket if checked == "US" else _infer_market_cap_bucket(checked, symbols, body)


_INDIAN_FEED_IDS = frozenset(s["id"] for s in cfg.INDIAN_DIRECT_RSS)


def _infer_market_cap_bucket(region: str, tickers: list[str], body: str) -> str:
    n = _normalize(body)
    if region == "US" and re.search(r"fed|inflation|treasury|yield|tariff|macro", n):
        return "MACRO"
    if any(t in {"RELIANCE", "HDFCBANK", "ICICIBANK", "INFY", "TCS", "SBIN"} for t in tickers):
        return "LARGE"
    if region == "US":
        return "MACRO"
    return "LARGE"


# T-1882 (live 29 Oct: "Broker's Call: Lumax Auto Tech" with the summary "SBI Securities" tagged SBIN): a short company
# name followed by one of these words names a different company (a broker, insurer, fund house or group company), so
# it tags nothing. A full name that already took those words ("adani power") is matched first and is not affected.
# T-2493 (Desk 29 Oct: ITC got "ITC Hotels" stories): "ITC Hotels" is the demerged hotel company, not ITC.
# T-3571 (live 14 Nov: "SBI Holdings Chairman Says He Still Trusts XRP" tagged SBIN): SBI Holdings is a Japanese
# group, a different company that starts with the same short name; "holdings", "ventures" and "investments" name one.
_OTHER_ENTITY = re.compile(r"\s+(securities|life|cards?|mutual funds?|mf|amc|general insurance|capital|power|"
                           r"infrastructure|infra|home finance|asset management|caps|foundation|funds?|hotels?|"
                           r"holdings?|ventures?|investments?|"
                           # T-3814: a fund product named after the company or index ("SBI Defence FOF NFO", "BSE Top 10
                           # Banks ETF"): the fund, never the company's share. The words between are a product name
                           # (no "shares", verb or linking word: "SBI shares rise as ETF inflows" stays SBI's story)
                           r"(?:(?!(?:shares?|stocks?|as|on|in|at|after|and|or|to|of|for|by|with|rises?|falls?|gains?|"
                           r"jumps?|drops?|sees?|gets?|says?|is|are|was|has|have)\s)[a-z0-9&]+\s+){0,3}"
                           r"(?:etfs?|fof|nfo|index funds?|fund of funds?))"
                           r"(?![a-z0-9])")

# T-3571 (live 14 Nov: "ICICI Bank Share Price Today ... Live NSE/BSE Updates" tagged BSE): "BSE" is both a listed
# company (BSE Ltd) and the exchange every Indian stock trades on. Written beside NSE, after "on/at/from" ("listed on
# BSE"), or before an index, "-listed", a filing or a data word, it names the exchange, not the company, and tags
# nothing. "BSE shares jump", "BSE Q2 profit" and "BSE Ltd" still name the company.
# T-3946 (a Sensex close report under BSE Ltd): "the 30-share BSE benchmark", "BSE barometer" and "BSE gauge" are the
# Sensex, the exchange's index, like "BSE Sensex".
_EXCHANGE_BEFORE = re.compile(r"(?<![a-z0-9])(nse\s*(/|&|,|-)\s*|nse (and|or) |(on|at|from|via)( the)? |30[- ]share )$")
_EXCHANGE_AFTER = re.compile(r"('s)?(\s*(/|&|,|-)\s*nse|\s+(and|or)\s+nse|\s+sensex|\s*-?\s*listed|\s+(filings?|"
                             r"500|100|200|largemid|largemidcap|midcap|smallcap|largecap|small ?cap|mid ?cap|index|indices|data|website|"
                             r"portal|notice|circular|platform|sme|star mf|bulk deal|block deal|closing|benchmark|"
                             r"barometer|gauge)"
                             r")(?![a-z0-9])")


def mask_exchange_mentions(text: str) -> str:
    """`text` with every "BSE" that names the exchange (not BSE Ltd) blanked out, case and length kept: the one rule
    the tagger and the headline-word "about" search (aiad.news.store) both use."""
    text = str(text or "")
    low = text.lower()
    out = text
    for m in re.finditer(r"(?<![a-z0-9])bse(?![a-z0-9])", low):
        if _EXCHANGE_BEFORE.search(low[:m.start()]) or _EXCHANGE_AFTER.match(low, m.end()):
            out = out[:m.start()] + " " * (m.end() - m.start()) + out[m.end():]
    return out


def _named_elsewhere(needle: str, text: str) -> bool:
    """T-3814 reopened: `needle` is a short name another body elsewhere also goes by (sources.NAME_ELSEWHERE) and
    `text` (normalised) says the story is about that body."""
    return any(re.search(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])", text)
               for word in cfg.NAME_ELSEWHERE.get(needle, ()))


def _scan(body: str, keyword_map: list[tuple[str, str]]) -> tuple[list[tuple[int, str, str]], list[str]]:
    """The one pass of the name rule over `body`: the (position, symbol, matched name) of every company or asset name
    in reading order, and the names of the OTHER entities it names (T-3814: a name of the map with no symbol)."""
    n = _normalize(mask_exchange_mentions(body))
    taken: list[tuple[int, int]] = []
    found: list[tuple[int, str, str]] = []
    others: list[str] = []
    # T-4067 (BSE's list is 3,000 items a read): a name that is not a substring of the text cannot match it as a whole word,
    # so only the names the text contains are sorted and searched (same answer; with 2,000 names and a 3,000-item read the
    # per-name regexes, compiled over and over past the re module's 512-pattern cache, took minutes)
    for needle, ticker in sorted([kv for kv in keyword_map if kv[0] in n], key=lambda kv: len(kv[0]), reverse=True):
        for m in re.finditer(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", n):
            if any(m.start() < end and start < m.end() for start, end in taken):
                continue
            taken.append((m.start(), m.end()))
            if not ticker or _named_elsewhere(needle, n):       # T-3814: another entity's name tags nothing
                others.append(needle)
            elif not _OTHER_ENTITY.match(n, m.end()):
                found.append((m.start(), ticker, needle))
    return sorted(found), others


def _matches(body: str, keyword_map: list[tuple[str, str]]) -> list[tuple[int, str, str]]:
    """(position, symbol, matched name) of every company or asset name in `body`, in reading order."""
    return _scan(body, keyword_map)[0]


def _infer_tickers(body: str, keyword_map: list[tuple[str, str]]) -> list[str]:
    """NSE symbols named in a story, in the order they appear.

    Aliases such as "LT" and asset names such as "gold" must be whole tokens or phrases. T-1485 (design review 23 Oct:
    "Tech Mahindra" also tagged M&M, "Bank Nifty" also NIFTY50): the longest name wins its words, so a shorter keyword
    inside an already matched name ("mahindra" in "tech mahindra") tags nothing more. T-1882: "SBI Securities" is a
    broker, not State Bank of India (_OTHER_ENTITY)."""
    return symbols_named(body, keyword_map)[:8]


def symbols_named(text: str, keyword_map: list[tuple[str, str]]) -> list[str]:
    """Every NSE symbol whose company or asset name `text` names, in reading order: the one name-matching rule (whole
    words, longest name first, another company's name excluded). The news tagger and the knowledge library's
    "is this story about the company" check (T-2493) both use it."""
    return list(dict.fromkeys(t for _, t, _ in _matches(text, keyword_map)))


def is_google_item(source_id: str, url: str = "") -> bool:
    """A Google News feed item (its description is Google's related-coverage list, not the article)."""
    return "google" in str(source_id or "") or "news.google.com" in str(url or "")


# Owner 16 Nov 2026 (News and Home: "PNB among 4 stocks ..." showed under FEDERALBNK and KOTAKBANK): the tagger's
# version. 1 = every company named in the headline and lede was a tag; 2 = the story's main subject only, every other
# company a mention; 3 (T-3738) = the one resolver's answer (aiad.news.entities), with the story's ``entity``. A stored
# row keeps the version it was tagged with; a read re-tags it (store.verified_tags).
TAG_VERSION = 3
# A list or roundup headline ("X among 4 stocks to buy", "Stocks to watch", "Top gainers", "5 bank stocks"): it is about
# several stocks, so a company it names is its subject only when the headline starts with that one company.
_LIST_HEADLINE = re.compile(r"(?<![a-z0-9])(among|stocks? to (watch|buy|sell|track|bet on)|top (gainers?|losers?|picks?)|"
                            r"buzzing stocks|stocks in (news|focus)|stocks? (picks?|ideas)|shares? to (watch|buy)|"
                            r"\d+ (\w+ )?(stocks|shares|picks)|trade setup|market wrap|stocks? recommendations?|"
                            # T-3814: a market-wide live blog or close report ("Sensex today | Stock Market Live Updates:
                            # Stock to buy today: CAMS", "... SBI most active"): about the market, not a share it lists
                            r"live updates?|(stock|share) market (live|today|highlights?|close|updates?)|sensex today|"
                            r"nifty today|market (live|highlights?|close)|most active|taking stock)(?![a-z0-9])")
SUBJECT_AT_MAX = 2   # a headline's subject begins it (characters allowed before the name: a quote or a dash)


def story_tags(google: bool, headline: str, summary: str, keyword_map: list[tuple[str, str]], *, filing: bool = False,
               ambiguous: list[str] | None = None) -> dict:
    """The stocks a story is about: {symbols, symbol_evidence, mentions, list_article, entity}.

    T-3738 (one symbol rule): the answer of the one resolver (aiad.news.entities.resolve), never a rule of its own.
    T-1882 (live 29 Oct: "3 Defense Stocks to Watch..." tagged INFY/SUNPHARMA/TITAN/TATAMOTORS): a Google News item's
    description is not the article but Google's list of OTHER outlets' headlines, so a Google item is resolved from its
    own headline only. Owner 16 Nov 2026: a story's ``symbols`` holds its main stock only (RESOLVED) and its index or
    asset tags; every other company named is a ``mention`` ("also mentioned in"), never a tag. High confidence: named in
    the headline; medium: only in the lede. ``entity`` is the resolver's answer as served (entities.served): a story
    with no main stock says why in words on screen (a list of N, a shared name, nothing named), never a guessed symbol.
    Untagged is better than wrong."""
    from aiad.news import entities

    answer = entities.resolve(headline, summary, keyword_map, ambiguous=ambiguous, filing=filing, google=google)
    main = ([{"symbol": answer["symbol"], "name": _name_of(answer, headline, summary, keyword_map),
              "where": answer["where"], "confidence": answer["confidence"]}] if answer["status"] == "RESOLVED" else [])
    rows = sorted(main + answer["markets"], key=lambda r: r["where"] != "headline")[:8]
    return {"symbols": [r["symbol"] for r in rows], "symbol_evidence": rows, "mentions": answer["mentions"],
            "list_article": answer["list_article"], "entity": entities.served(answer)}


def _name_of(answer: dict, headline: str, summary: str, keyword_map: list[tuple[str, str]]) -> str:
    """The name the article used for its resolved company (the evidence a chip shows)."""
    text = headline if answer["where"] == "headline" else summary
    return next((name for _, t, name in _matches(text, keyword_map) if t == answer["symbol"]), answer["symbol"])


def _infer_factors(body: str) -> list[str]:
    n = _normalize(body)
    return list(dict.fromkeys(factor for factor, words in cfg.FACTOR_RULES if any(word in n for word in words)))


def _similarity(a: str, b: str) -> float:
    ta, tb = set(_normalize(a).split()), set(_normalize(b).split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / max(len(ta), len(tb))


_STOP = {"the", "and", "for", "with", "from", "today", "plan", "fund", "funds", "index", "launches", "launch", "opens",
         "open", "details", "explained", "overview", "performance", "portfolio"}


def _canonical_tokens(title: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", _normalize(title)) if len(w) >= 4 and w not in _STOP}


_GENERIC_CAPS = {"results", "result", "highlights", "highlight", "quarter", "earnings", "profit", "net", "stock", "stocks",
                 "shares", "share", "market", "markets", "india", "indian", "global", "world", "update", "updates", "news",
                 "live", "today", "report", "reports", "what", "why", "how", "this", "that", "the", "and", "for", "with",
                 "from", "after", "year", "annual", "fiscal", "full", "check", "key", "top", "big", "new", "sensex",
                 "nifty", "here", "all", "your", "its", "will", "may", "says", "ltd", "limited", "nse", "bse", "call",
                 "calls", "price", "prices"}


def _named_entities(title: str) -> set[str]:
    """Capitalised words that name a company or person (not template words, quarter labels or years)."""
    return {w.lower() for w in re.findall(r"\b[A-Z][A-Za-z&]{2,}\b", title or "")
            if w.lower() not in _GENERIC_CAPS and not re.fullmatch(r"[Qq][1-4]|fy\d*", w.lower())}


def title_match(a: dict, b: dict) -> bool:
    """Two reports of one story. T-1882 (live 25 Oct: "JPMorgan raises ICICI Bank target to INR 1,800 for ICICI Bank
    stock" carried INFY): headlines with the same wording about different companies looked alike, so they joined one
    story and build_story merged their stocks. Reports that each name stocks, with none in common, are never joined."""
    ka, kb = set(a.get("tickers") or []), set(b.get("tickers") or [])
    if ka and kb and not ka & kb:
        return False
    # T-2242: when the reports do not share a tagged stock, a shared template phrase ("Q2 Results 2026 Highlights: ...")
    # is not enough; they must also share a named company or person.
    if not (ka & kb) and not _named_entities(a.get("title", "")) & _named_entities(b.get("title", "")):
        return False
    if _similarity(a.get("title", ""), b.get("title", "")) >= 0.66:
        return True
    ta, tb = _canonical_tokens(a.get("title", "")), _canonical_tokens(b.get("title", ""))
    if not ta or not tb:
        return False
    inter = len(ta & tb)
    return inter >= 3 and inter / min(len(ta), len(tb)) >= 0.6


def compute_rank(source_count: int, published_at_iso: str | None, now: float | None = None) -> float:
    now = time.time() if now is None else now
    try:
        published_ts = datetime.fromisoformat(str(published_at_iso).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        published_ts = now
    age_hours = max(0.0, (now - published_ts) / 3600.0)
    return round(min(24, source_count * 6) + max(0.0, 16 - min(16, age_hours * 1.2)), 2)


# SEBI's sebirss.xml (read 10 Dec 2026, https://www.sebi.gov.in/sebirss.xml) dates an article "09 Dec, 2026 +0530" (no
# time of day) and writes its link with the site's address twice: unread, every SEBI item was undated and its link dead.
_DATE_ONLY_FORMAT = "%d %b, %Y %z"
_DOUBLED_SITE = re.compile(r"^https?://[^/]+/(?=https?://)")


def published_iso(pub: str) -> str:
    """The article's publication time in UTC ISO form; "" when the feed's text is no date (it must not look fresh)."""
    text = pub.strip()
    try:
        if "," not in text:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC).isoformat()
        try:
            return parsedate_to_datetime(text).astimezone(UTC).isoformat()
        except (TypeError, ValueError):
            return datetime.strptime(text, _DATE_ONLY_FORMAT).astimezone(UTC).isoformat()
    except (TypeError, ValueError):
        return ""


def parse_feed(source: dict, content: bytes, keyword_map: list[tuple[str, str]], dropped: dict | None = None) -> list[dict]:
    """One feed's articles as raw stories (at most 40). T-3220: every article goes through the one sanitiser
    (aiad.knowledge.sanitize) first; one it drops (an instruction to an AI as its headline, nothing left) is counted in
    `dropped` by reason and never stored."""
    try:
        root = ET.fromstring(content)  # noqa: S314 - publisher RSS, no entity expansion in ElementTree
    except ET.ParseError as exc:
        raise ValueError("Publisher returned invalid RSS/Atom XML (possibly HTML)") from exc
    for element in root.iter():   # Atom publishers often namespace all their tags
        element.tag = element.tag.rsplit("}", 1)[-1]
    entries = root.findall(".//item") + root.findall(".//entry")
    if not entries:
        if is_feed_root(root):
            raise EmptyFeed("the feed answered with no articles")
        raise ValueError("Publisher returned XML with no RSS/Atom articles")
    raw = []
    for entry in entries[:40]:
        link_node = entry.find("link")
        link = (entry.findtext("link", default="") or (link_node.get("href", "") if link_node is not None else "")
                or entry.findtext("id", default="")).strip()
        link = _DOUBLED_SITE.sub("", link)
        item = clean.sanitize("".join(entry.findtext("title", default="")),
                              entry.findtext("description", default="") or entry.findtext("summary", default=""),
                              link, max_title=260, max_body=500, keep_urls=False)
        if item.dropped:
            if dropped is not None:
                dropped[item.dropped] = dropped.get(item.dropped, 0) + 1
            continue
        title, description, link = item.title, item.body, item.url
        pub = entry.findtext("pubDate", default="") or entry.findtext("published", default="") or entry.findtext("updated", default="") or ""
        pub_iso = published_iso(pub)
        headline, publisher = title, ""
        google = is_google_item(source["id"], source["url"])
        if google:
            headline, publisher = _split_google_headline(title)
        body = f"{headline} {description}"
        tags = story_tags(google, headline or title, description, keyword_map)
        tickers, symbol_evidence = tags["symbols"], tags["symbol_evidence"]
        region = _infer_region(source["region"], body, company=tags["entity"]["status"] == "RESOLVED")
        raw.append({
            "title": headline or title,
            "description": description or "No summary provided by source.",
            "link": link,   # http(s) only, tracking parameters removed (sanitize.clean_url)
            "source": source["name"],
            "publisher": publisher or source["name"],
            "supportingSources": [source["name"]] + ([publisher] if publisher else []),
            "sourceEvidence": [publisher.strip()] if publisher else [source["name"]],   # independent origin evidence
            "sourceId": source["id"],
            "publishedAt": pub_iso,
            "region": region,
            "tickers": tickers,
            "symbolEvidence": symbol_evidence,
            "mentions": tags["mentions"],
            "entity": tags["entity"],
            "macroFactors": _infer_factors(body),
            "marketCapBucket": _infer_market_cap_bucket(region, tickers, body),
        })
    return raw


def build_clusters(raw_items: list[dict]) -> list[list[dict]]:
    used = [False] * len(raw_items)
    clusters = []
    for i, anchor in enumerate(raw_items):
        if used[i]:
            continue
        group, used[i] = [anchor], True
        for j in range(i + 1, len(raw_items)):
            if not used[j] and title_match(anchor, raw_items[j]):
                used[j] = True
                group.append(raw_items[j])
        clusters.append(group)
    return clusters


def article_key(report: dict) -> str:
    """T-3609: a report's own (article) key: an official item's (aiad.news.official), else its dedup key."""
    return report.get("articleKey") or dedup_key(report.get("link"), report.get("title", ""), report.get("publisher", ""))


def member_keys(cluster: list[dict]) -> list[str]:
    """The article key of every report in a cluster (the store maps them all to one story)."""
    return list(dict.fromkeys(article_key(s) for s in cluster))


def build_story(cluster: list[dict]) -> dict:
    """A cluster as one story (contract fields except dedup_key / ingested_at / last_seen_at, set by the store)."""
    rep = cluster[0]
    counted = list(dict.fromkeys(s for story in cluster for s in story.get("sourceEvidence", [story.get("source", "")]) if s))
    shown = list(dict.fromkeys(s for story in cluster for s in story.get("supportingSources", []) if s))
    factors = list(dict.fromkeys(f for story in cluster for f in story.get("macroFactors", [])))
    return {
        "source_id": rep["sourceId"],
        "url": rep.get("link") or None,
        "title": rep["title"],
        "publisher": rep.get("publisher", ""),
        "published_at": rep.get("publishedAt") or None,
        "region": rep.get("region", "GLOBAL"),
        # T-1882 (live 29 Oct: "Meesho's net loss narrows" carried ADANIENT/ADANIPOWER/COPPER from other companies'
        # "Q2 Results 2026 Highlights: ..." reports that joined its cluster by wording): the story is tagged with the
        # stocks its OWN headline and lede name, never the union of every joined report's stocks.
        "symbols": list(rep.get("tickers") or []),
        "symbol_evidence": list(rep.get("symbolEvidence") or []),
        "mentions": list(rep.get("mentions") or []),
        "entity": dict(rep["entity"]) if isinstance(rep.get("entity"), dict) else None,   # T-3738: the resolver's answer
        "tag_version": TAG_VERSION,
        "summary": rep.get("description", ""),
        "provenance": {"feed_ids": list(dict.fromkeys(s["sourceId"] for s in cluster)), "sources": counted,
                       "display_sources": shown, "source_count": len(counted), "cluster_size": len(cluster)},
        "macro_factors": factors,
        "market_cap_bucket": rep.get("marketCapBucket", "LARGE"),
        "india_impact": cfg.india_channels(rep["title"], rep.get("description", "")),
        "rank_score": compute_rank(len(counted), rep.get("publishedAt")),
        "topic": (rep.get("topic") or {}).get("topic"),   # T-3609: an official item's filing topic (aiad.news.taxonomy)
        "provider_sentiment": rep.get("providerSentiment"),   # T-4118: a provider's own label, as given
        "provider_category": rep.get("providerCategory"),   # T-4119: the provider's own story category, as given
    }


def market_mood(stories: list[dict]) -> dict:
    counts: dict[str, int] = {}
    for story in stories:
        for factor in story.get("macro_factors", []):
            counts[factor] = counts.get(factor, 0) + 1
    top = sorted(counts.items(), key=lambda x: x[1], reverse=True)[:6]
    risk_on = sum(v for k, v in top if "relaxation" in k)
    risk_off = sum(v for k, v in top if k in {"risk-aversion", "market-swing", "fed-path"})
    bias = "risk-on" if risk_on > risk_off else "risk-off" if risk_off > risk_on else "balanced"
    return {"bias": bias, "top_factors": [{"factor": k, "count": v} for k, v in top]}


class Rotation:
    """Bounded rotating batches: hundreds of company queries must not delay the first snapshot (server rule)."""

    def __init__(self, active: int = 24) -> None:
        self.active, self.cursor = active, 0

    def select(self, all_sources: list[dict]) -> list[dict]:
        total = len(all_sources)
        if total == 0:
            return []
        active, cursor = max(1, min(48, self.active, total)), self.cursor % total
        glob = [s for s in all_sources if s["region"] == "GLOBAL"]
        india = [s for s in all_sources if s["region"] != "GLOBAL"]
        gcount = min(len(glob), max(1, active // 3)) if glob else 0
        chosen = [glob[(cursor + i) % len(glob)] for i in range(gcount)]
        chosen += [india[(cursor + i) % len(india)] for i in range(min(len(india), active - gcount))]
        self.cursor = (cursor + active) % total
        return chosen


def collect(active_sources: list[dict], *, fetch: Fetch = _http_fetch, workers: int = 6, timeout: int = 4,
            manners: Politeness | None = None) -> dict:
    """Fetch the batch and return {clusters, reports, stats, errors, raw_count}. A failing feed is an error row (and its
    own health row, aiad.news.health), never a crash. T-3609: official feeds (tier OFFICIAL) are read by
    aiad.news.official, and each of their items is a story of its own (a filing never joins another report).
    T-4051: every read goes through fetch_politely (one more ask on a passing failure, a host on hold not asked, at most
    MAX_PER_HOST reads of a host at once); a well-formed feed with no items answered (ok, ``empty``), it did not fail."""
    from aiad.news import official

    manners = manners or POLITENESS
    keyword_map = cfg.keyword_ticker_map()
    raw: list[dict] = []
    dropped: dict[str, int] = {}
    stats: list[dict] = []
    errors: list[dict] = []
    slowest = max([timeout] + [int(s.get("timeout_seconds") or 0) for s in active_sources])   # T-4067: BSE's 3 MB list
    per_feed = slowest * RETRY_ATTEMPTS + RETRY_WAIT_MAX_SECONDS
    busiest_host = max((sum(1 for s in active_sources if _host(s) == h) for h in {_host(s) for s in active_sources}),
                       default=0)
    rounds = max(2, len(active_sources) // max(1, workers) + 1, -(-busiest_host // MAX_PER_HOST) + 1)
    overall = per_feed * rounds + 10
    executor = ThreadPoolExecutor(max_workers=max(2, min(32, workers)))
    try:
        futures = {executor.submit(fetch_politely, fetch, source, timeout, manners): source for source in active_sources}
        try:
            for future in as_completed(futures, timeout=overall):
                source = futures[future]
                reader = official.reader_for(source) if source.get("tier") in ("OFFICIAL", "AGGREGATOR") else parse_feed
                content = None
                try:
                    content = future.result()
                    items = reader(source, content, keyword_map, dropped)
                    raw.extend(items)
                    newest = max((i["publishedAt"] for i in items if i.get("publishedAt")), default=None)
                    stats.append({"source_id": source["id"], "name": source["name"], "ok": True, "fetched": len(items),
                                  "last_item_at": newest,
                                  # T-4067: an incremental source (BSE) with nothing new in a good answer is up to date
                                  "unchanged": bool(source.get("incremental")) and not items})
                except EmptyFeed:
                    stats.append({"source_id": source["id"], "name": source["name"], "ok": True, "fetched": 0,
                                  "last_item_at": None, "empty": True})
                except NotModified:   # T-4067: a good answer ("nothing new"): the last read's items stay its health's
                    stats.append({"source_id": source["id"], "name": source["name"], "ok": True, "fetched": 0,
                                  "last_item_at": None, "unchanged": True})
                except Exception as exc:  # noqa: BLE001 - one bad feed is recorded, the run continues
                    kind = exc.kind if isinstance(exc, FeedError) else "BAD_FEED"
                    if content is not None:
                        # T-4068 (NSE announcements answered "invalid RSS XML (possibly HTML)" three times on 17 Nov
                        # and nothing kept what came back): the site answered and the answer is no feed; its size and
                        # first bytes go to the debug log, so the page it sent can be told (a block page, an error page)
                        log.debug("news_feed_answer_not_a_feed source=%s bytes=%s head=%r", source["id"], len(content),
                                  bytes(content[:BAD_ANSWER_HEAD_BYTES]))
                    stats.append({"source_id": source["id"], "name": source["name"], "ok": False, "fetched": 0,
                                  "error": str(exc)[:220], "kind": kind})
                    errors.append({"source": source["name"], "error": str(exc)[:220]})
        except TimeoutError:
            for future, source in futures.items():
                if not future.done():
                    future.cancel()
                    words = f"no answer before the run's limit of {round(overall)} s"
                    stats.append({"source_id": source["id"], "name": source["name"], "ok": False, "fetched": 0,
                                  "error": words, "kind": "TIMEOUT"})
                    errors.append({"source": source["name"], "error": words})
    finally:
        executor.shutdown(wait=False, cancel_futures=True)
    unique = _first_sight(raw)
    if len(unique) < len(raw):
        dropped["duplicate"] = len(raw) - len(unique)
    clusters = build_clusters([r for r in unique if not r.get("official")]) + [[r] for r in unique if r.get("official")]
    return {"clusters": clusters, "reports": unique, "stats": stats, "errors": errors, "raw_count": len(raw),
            "dropped": dropped}


def _first_sight(raw: list[dict]) -> list[dict]:
    """T-3220: one report per link in a batch (two Google queries often carry the same article). Reports of one story
    from different outlets keep their own links: they are the independent sources the cluster counts."""
    seen: set[str] = set()
    out = []
    for story in raw:
        link = story.get("articleKey") or str(story.get("link") or "").lower().rstrip("/")
        if link in seen:
            continue
        if link:
            seen.add(link)
        out.append(story)
    return out
