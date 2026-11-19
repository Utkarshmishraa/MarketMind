"""Filing intake: list a company's filings and announcements, fetch each document politely, record its provenance and
read its text in memory (PDF or page). Nothing of the body is written to disk: the store keeps the URL, publisher,
published time, retrieved time, content hash, size and page count; the facts read from it and short quotes go to
their own tables.

Sources (config/fundamentals.yaml ``sources``; each has its own switch and a hard daily request cap):
  ai_filings          the exchange announcements the ai news writer already stored (its NSE feed rows: link = the
                      filing PDF), read from ai (GET /v1/news/filings): no second reader of the exchange feed
  bse_announcements   BSE's announcement list for one scrip code (JSON) and its attachment PDFs
  company_ir          the PDF links on a company's own investor-relations page (one page per company)

Politeness (owner 16 Nov 2026: "scraping allowed", politely): official feeds and company disclosures first; a plain,
honest User-Agent with no personal details; robots.txt read and obeyed per host before any page or PDF; one request at
a time with a pause per host; a hard daily cap per source counted in the store (so a re-run cannot exceed it);
conditional GETs (ETag / Last-Modified) and a URL / content-hash dedupe so a known document is not fetched again. A
login page, a captcha, HTTP 401 / 403 / 429 / 451 means the source refused us: the source is DISABLED in the store
and stays so until the owner re-enables it (``python -m fundamentals.job --enable-source <id>``). Never worked around.
"""
from __future__ import annotations

import hashlib
import io
import re
import time
import urllib.robotparser
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from typing import Callable
from urllib.parse import urljoin, urlparse

import httpx

from fundamentals.records import DocKind, FilingDocument
from fundamentals.store import Store

USER_AGENT = "MarketMind-research/1.0 (personal decision-support filing reader; low request rate; honours robots.txt)"
BLOCK_STATUSES = frozenset({401, 403, 429, 451})
# T-4067 (a 503 used to read as "no filings", silently): the site's own error is asked ONE more time after a pause, and
# when it answers 5xx again the read is a named problem (FetchRefused SERVER_ERROR: counted per run in the job's
# "refused" line, never "nothing listed"). Unlike a block it does not disable the source: the next run asks again.
SERVER_ERROR_STATUSES = frozenset({500, 502, 503, 504})
SERVER_RETRY_PAUSE_SECONDS = 5.0
_CHALLENGE = re.compile(rb"captcha|cf-challenge|are you a robot|access denied|<input[^>]+type=[\"']?password",
                        re.IGNORECASE)
MAX_BYTES = 25 * 1024 * 1024      # a filing PDF above this is skipped (recorded as too large), never streamed to disk


class FetchRefused(Exception):
    """The fetch did not happen: ``reason`` is DISABLED, SWITCHED_OFF, CAP_REACHED, ROBOTS_DISALLOW, BLOCKED,
    SERVER_ERROR (the site answered 5xx twice) or TOO_LARGE."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason, self.detail = reason, detail


@dataclass
class SourceConfig:
    source_id: str
    enabled: bool
    daily_request_cap: int
    pause_seconds: float
    publisher: str


@dataclass
class Fetched:
    url: str
    status: int
    body: bytes
    content_type: str
    retrieved_at: datetime
    not_modified: bool = False


@dataclass
class ListedFiling:
    """One filing named by a listing: where it is, who published it, when (None if the listing gives no time)."""
    url: str
    title: str
    source_id: str
    publisher: str
    published_at: datetime | None
    kind: DocKind = DocKind.ANNOUNCEMENT
    topic: str | None = None
    notes: list[str] = field(default_factory=list)


class PoliteFetcher:
    def __init__(self, store: Store, sources: dict[str, SourceConfig], *, transport: httpx.BaseTransport | None = None,
                 now: Callable[[], datetime] = lambda: datetime.now(UTC), sleep: Callable[[float], None] = time.sleep,
                 timeout: float = 30.0) -> None:
        self.store, self.sources, self.now, self.sleep = store, sources, now, sleep
        self.client = httpx.Client(transport=transport, timeout=timeout, follow_redirects=True,
                                   headers={"User-Agent": USER_AGENT, "Accept-Language": "en"})
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._last: dict[str, float] = {}
        self.requests = 0

    def close(self) -> None:
        self.client.close()

    def _day(self) -> str:
        from shared.session import IST
        return self.now().astimezone(IST).date().isoformat()

    def _admit(self, source_id: str) -> SourceConfig:
        cfg = self.sources.get(source_id)
        if cfg is None or not cfg.enabled:
            raise FetchRefused("SWITCHED_OFF", source_id)
        state = self.store.source_state(source_id)
        if state and state["state"] == "DISABLED":
            raise FetchRefused("DISABLED", f"{source_id}: {state['reason']}")
        if self.store.requests_today(source_id, self._day()) >= cfg.daily_request_cap:
            raise FetchRefused("CAP_REACHED", f"{source_id}: {cfg.daily_request_cap} requests today")
        return cfg

    def _pace(self, host: str, cfg: SourceConfig) -> None:
        last = self._last.get(host)
        if last is not None:
            wait = cfg.pause_seconds - (time.monotonic() - last)
            if wait > 0:
                self.sleep(wait)
        self._last[host] = time.monotonic()

    def _send(self, source_id: str, cfg: SourceConfig, url: str, headers: dict | None = None) -> httpx.Response:
        self._pace(urlparse(url).netloc, cfg)
        self.store.count_request(source_id, self._day())
        self.requests += 1
        return self.client.get(url, headers=headers or {})

    def _send_retrying(self, source_id: str, cfg: SourceConfig, url: str, headers: dict | None = None) -> httpx.Response:
        """One request; a 5xx answer is asked once more after a pause (counted against the daily cap like any request),
        and a second 5xx is a named failure, never an empty result."""
        resp = self._send(source_id, cfg, url, headers)
        if resp.status_code in SERVER_ERROR_STATUSES:
            self._admit(source_id)
            self.sleep(max(cfg.pause_seconds, SERVER_RETRY_PAUSE_SECONDS))
            resp = self._send(source_id, cfg, url, headers)
            if resp.status_code in SERVER_ERROR_STATUSES:
                raise FetchRefused("SERVER_ERROR", f"{source_id}: HTTP {resp.status_code} on {url}, also when asked again")
        return resp

    def _refused(self, source_id: str, why: str) -> FetchRefused:
        self.store.disable_source(source_id, why, self.now())
        return FetchRefused("BLOCKED", f"{source_id}: {why}")

    def _allowed(self, source_id: str, cfg: SourceConfig, url: str) -> bool:
        parts = urlparse(url)
        host = f"{parts.scheme}://{parts.netloc}"
        if host not in self._robots:
            parser = urllib.robotparser.RobotFileParser()
            resp = self._send_retrying(source_id, cfg, f"{host}/robots.txt")   # RFC 9309: unreachable robots = do not crawl
            if resp.status_code in BLOCK_STATUSES:
                raise self._refused(source_id, f"robots.txt answered HTTP {resp.status_code}")
            if resp.status_code >= 400:
                parser.parse([])       # no robots file: everything allowed (RFC 9309)
            else:
                parser.parse(resp.text.splitlines())
            self._robots[host] = parser
        return self._robots[host].can_fetch(USER_AGENT, url)

    def get(self, source_id: str, url: str, *, conditional: bool = True) -> Fetched:
        cfg = self._admit(source_id)
        if not self._allowed(source_id, cfg, url):
            raise FetchRefused("ROBOTS_DISALLOW", url)
        self._admit(source_id)                     # the robots read counted too
        cached = self.store.cache_entry(url) if conditional else None
        headers = {}
        if cached and cached["status"] == 200:
            if cached["etag"]:
                headers["If-None-Match"] = cached["etag"]
            if cached["last_modified"]:
                headers["If-Modified-Since"] = cached["last_modified"]
        resp = self._send_retrying(source_id, cfg, url, headers)
        at = self.now()
        if resp.status_code in BLOCK_STATUSES:
            raise self._refused(source_id, f"HTTP {resp.status_code} on {url}")
        body = resp.content
        ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
        if resp.status_code == 200 and "pdf" not in ctype and _CHALLENGE.search(body[:20000]):
            raise self._refused(source_id, f"login or challenge page on {url}")
        if len(body) > MAX_BYTES:
            raise FetchRefused("TOO_LARGE", f"{url}: {len(body)} bytes")
        if resp.status_code == 304:
            return Fetched(url, 304, b"", ctype, at, not_modified=True)
        if resp.status_code == 200:
            self.store.put_cache(url, etag=resp.headers.get("etag"), last_modified=resp.headers.get("last-modified"),
                                 sha256=hashlib.sha256(body).hexdigest(), status=200, now=at)
        return Fetched(url, resp.status_code, body, ctype, at)


# ---- text ----
def pdf_text(data: bytes, max_pages: int = 60) -> tuple[str, int]:
    """(text, pages) of a PDF, in memory: pypdf first; pdfplumber when pypdf finds almost no text (layout-heavy
    tables). A scanned PDF with no text layer gives ''; there is no OCR."""
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    pages = len(reader.pages)
    text = "\n".join((reader.pages[i].extract_text() or "") for i in range(min(pages, max_pages)))
    if len(text.strip()) < 40 * min(pages, max_pages):
        import pdfplumber
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            alt = "\n".join((p.extract_text() or "") for p in pdf.pages[:max_pages])
        if len(alt.strip()) > len(text.strip()):
            text = alt
    return text, pages


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "template"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.links: list[tuple[str, str]] = []
        self._skip = 0
        self._href: str | None = None
        self._anchor: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        elif tag == "a":
            self._href, self._anchor = dict(attrs).get("href"), []

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        elif tag == "a" and self._href:
            self.links.append((self._href, " ".join("".join(self._anchor).split())))
            self._href = None

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)
            if self._href is not None:
                self._anchor.append(data)


def html_text(data: bytes) -> tuple[str, list[tuple[str, str]]]:
    parser = _Text()
    parser.feed(data.decode("utf-8", errors="replace"))
    return " ".join(" ".join(parser.parts).split()), parser.links


def document_text(fetched: Fetched) -> tuple[str, int | None]:
    if fetched.content_type == "application/pdf" or fetched.body[:5] == b"%PDF-":
        return pdf_text(fetched.body)
    return html_text(fetched.body)[0], None


# ---- listings ----
def _ist_naive(text: str | None) -> tuple[datetime | None, bool]:
    """A listing time: with a zone as given; without one read as IST (Indian exchanges and companies) and flagged."""
    if not text:
        return None, False
    from shared.session import IST
    raw = str(text).strip().replace("Z", "+00:00")
    for parse in (datetime.fromisoformat, lambda s: datetime.strptime(s, "%d-%b-%Y %H:%M:%S"),
                  lambda s: datetime.strptime(s, "%d %b %Y %H:%M:%S")):
        try:
            at = parse(raw)
        except ValueError:
            continue
        return (at, False) if at.tzinfo else (at.replace(tzinfo=IST), True)
    return None, False


def list_ai_filings(symbol: str, *, days: int, transport: httpx.BaseTransport | None = None,
                    timeout: float = 20.0) -> list[ListedFiling]:
    """The stored exchange filings ai's news writer holds for ``symbol`` (GET /v1/news/filings, capability news/read).
    Raises httpx errors to the caller, which isolates them (AI off = this source gives nothing tonight)."""
    import os

    from shared.contracts.ai_client import client_token
    base = os.getenv("AIAD_URL", "http://127.0.0.1:8766").strip().rstrip("/")
    token = client_token("SCHEDULER_AIAD_TOKEN_FILE")
    if not token:
        raise RuntimeError("no AI client token")
    with httpx.Client(transport=transport, timeout=httpx.Timeout(timeout, connect=5.0)) as client:
        resp = client.get(f"{base}/v1/news/filings", params={"symbol": symbol, "days": days},
                          headers={"Authorization": f"Bearer {token}"})
    resp.raise_for_status()
    out = []
    for item in resp.json().get("items", []):
        at, naive = _ist_naive(item.get("published_at"))
        topic = item.get("topic")
        out.append(ListedFiling(item["url"], item.get("title") or "", item.get("source_id") or "ai_filings",
                                item.get("publisher") or "NSE", at, _kind_for(topic, item.get("title")), topic,
                                ["publish time had no zone: read as IST"] if naive else []))
    return out


BSE_LIST = ("https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w?pageno=1&strCat=-1&strPrevDate={start}"
            "&strScrip={code}&strSearch=P&strToDate={end}&strType=C&subcategory=-1")
BSE_ATTACH = "https://www.bseindia.com/xml-data/corpfiling/AttachLive/{name}"


def list_bse(fetcher: PoliteFetcher, bse_code: str, *, days: int) -> list[ListedFiling]:
    """BSE's announcement list for one scrip code (JSON ``Table`` rows: NEWSSUB / HEADLINE, NEWS_DT, ATTACHMENTNAME,
    CATEGORYNAME). Field names UNVERIFIED against a live read (the audit's one check got HTTP 403, which disables the
    source); the parser is tested on a fixture."""
    from shared.session import IST
    today = fetcher.now().astimezone(IST).date()
    url = BSE_LIST.format(code=bse_code, start=(today - timedelta(days=days)).strftime("%Y%m%d"),
                          end=today.strftime("%Y%m%d"))
    got = fetcher.get("bse_announcements", url)
    return parse_bse(got.body) if got.status == 200 else []


def parse_bse(body: bytes) -> list[ListedFiling]:
    import json
    try:
        rows = json.loads(body.decode("utf-8", errors="replace")).get("Table") or []
    except (ValueError, AttributeError):
        return []
    out = []
    for row in rows:
        name = (row.get("ATTACHMENTNAME") or "").strip()
        if not name or "/" in name or ".." in name:
            continue
        title = (row.get("NEWSSUB") or row.get("HEADLINE") or "").strip()
        at, naive = _ist_naive(row.get("NEWS_DT") or row.get("DT_TM"))
        out.append(ListedFiling(BSE_ATTACH.format(name=name), title, "bse_announcements", "BSE", at,
                                _kind_for(row.get("CATEGORYNAME"), title), row.get("CATEGORYNAME"),
                                ["publish time had no zone: read as IST"] if naive else []))
    return out


def list_company_ir(fetcher: PoliteFetcher, page_url: str, publisher: str, *, max_links: int = 20) -> list[ListedFiling]:
    """PDF links on a company's investor-relations page; the page gives no publish time, so published_at is None
    (unknown, never the retrieval time)."""
    got = fetcher.get("company_ir", page_url)
    if got.status != 200:
        return []
    _, links = html_text(got.body)
    out, seen = [], set()
    for href, anchor in links:
        url = urljoin(page_url, href)
        if urlparse(url).scheme not in ("http", "https") or not urlparse(url).path.lower().endswith(".pdf") or url in seen:
            continue
        seen.add(url)
        out.append(ListedFiling(url, anchor[:300], "company_ir", publisher, None, _kind_for(None, anchor),
                                notes=["the page states no publish time"]))
        if len(out) >= max_links:
            break
    return out


def _kind_for(topic: str | None, title: str | None) -> DocKind:
    text = f"{topic or ''} {title or ''}".lower()
    if re.search(r"order|contract|bagging|award|letter of intent|\bloi\b", text):
        return DocKind.ORDER_ANNOUNCEMENT
    if re.search(r"result", text):
        return DocKind.RESULT
    if re.search(r"presentation|investor meet", text):
        return DocKind.PRESENTATION
    if re.search(r"transcript|earnings call|conference call", text):
        return DocKind.TRANSCRIPT
    if re.search(r"annual report", text):
        return DocKind.ANNUAL_REPORT
    return DocKind.ANNOUNCEMENT


# ---- one document ----
@dataclass
class Intaken:
    doc_id: int | None
    created: bool
    text: str | None          # in memory only; None when nothing new was read
    status: str               # NEW | ALREADY_STORED | DUPLICATE_CONTENT | NOT_MODIFIED | HTTP_<n> | REFUSED_<reason>


def intake(fetcher: PoliteFetcher, store: Store, company_id: int | None, item: ListedFiling,
           source_id: str | None = None) -> Intaken:
    """Fetch one listed filing unless its URL is known; dedupe by content hash; record provenance; return its text."""
    known = store.find_document(url=item.url)
    if known is not None:
        return Intaken(int(known["doc_id"]), False, None, "ALREADY_STORED")
    try:
        got = fetcher.get(source_id or item.source_id, item.url)
    except FetchRefused as exc:
        return Intaken(None, False, None, f"REFUSED_{exc.reason}")
    if got.not_modified:
        return Intaken(None, False, None, "NOT_MODIFIED")
    if got.status != 200:
        return Intaken(None, False, None, f"HTTP_{got.status}")
    digest = hashlib.sha256(got.body).hexdigest()
    try:
        text, pages = document_text(got)
    except Exception as exc:   # a broken PDF is recorded with its reason, never retried in a loop
        text, pages = "", None
        item.notes.append(f"text not readable: {type(exc).__name__}")
    # source_id = the source it was FETCHED under (its switch and cap); publisher = who published it
    doc = FilingDocument(url=item.url, source_id=source_id or item.source_id, publisher=item.publisher, kind=item.kind,
                         title=item.title[:400], published_at=item.published_at, retrieved_at=got.retrieved_at,
                         sha256=digest, mime=got.content_type, pages=pages, bytes=len(got.body))
    doc_id, created = store.add_document(company_id, doc)
    if not created:
        return Intaken(doc_id, False, None, "DUPLICATE_CONTENT")
    if not text.strip():
        store.set_extraction(doc_id, "NO_TEXT", "; ".join(item.notes) or "no text layer (no OCR)")
        return Intaken(doc_id, True, None, "NEW")
    return Intaken(doc_id, True, text, "NEW")


def reread(fetcher: PoliteFetcher, doc: dict) -> str | None:
    """A stored document's text again (its extraction waited for the AI; the text is never kept): the same polite
    fetch under the source it was fetched from. None when refused, changed or unreadable."""
    try:
        got = fetcher.get(doc["source_id"], doc["url"], conditional=False)
    except FetchRefused:
        return None
    if got.status != 200 or hashlib.sha256(got.body).hexdigest() != doc["sha256"]:
        return None     # a changed document is a new document: the next listing finds it under its own hash
    try:
        return document_text(got)[0] or None
    except Exception:  # noqa: BLE001 - an unreadable body stays pending with its reason in the caller's count
        return None
