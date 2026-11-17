"""T-3609: official feeds (NSE filings, RBI, SEBI; T-3611: Fed, ECB, EIA) in the one news collector: which are due, and
how an item is read. T-3611: the GDELT article list (an AGGREGATOR) has its own reader, parse_gdelt.

The list and its licence status are `aiad.news.source_list`; only ENABLED sources are fetched, each at most once per its
cadence (polite polling, from the per-source health table). An item is read as metadata and link (title, filing subject,
dates): the feeds state no reuse terms (RBI: all rights reserved), so no body text is stored. Every item still goes
through the one sanitiser (aiad.knowledge.sanitize): feed text is untrusted data. A filing's topic comes from its subject
line by a fixed rule table (aiad.news.taxonomy), never a model. Each filing is its own article: filings are never joined
into another report's story (collector.collect, grouping.same_story).
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

from aiad.knowledge import sanitize as clean
from aiad.news import releases, taxonomy
from aiad.news.contracts import dedup_key
from aiad.news.source_list import OFFICIAL_SOURCES

IST = timezone(timedelta(hours=5, minutes=30), "IST")
_ZONES = {"Asia/Kolkata": IST}
_SUBJECT = re.compile(r"\|\s*SUBJECT\s*:\s*(.+)$", re.IGNORECASE | re.DOTALL)
_DAY_ONLY = re.compile(r"^\s*(\d{1,2}) ([A-Za-z]{3}),? (\d{4})(?:\s+([+-]\d{4}))?\s*$")


def enabled() -> list[dict]:
    """The official sources that are fetched: state ENABLED only."""
    return [s for s in OFFICIAL_SOURCES if s.get("state") == "ENABLED"]


_IDS = frozenset(s["id"] for s in OFFICIAL_SOURCES if s.get("classification", "OFFICIAL") == "OFFICIAL")


def reader_for(source: dict):
    """The registry source's reader: GDELT's JSON article list, else the RSS reader."""
    return parse_gdelt if source.get("reader") == "gdelt" else parse_feed


def is_official(source_id: str | None) -> bool:
    return str(source_id or "") in _IDS


_FILINGS = frozenset(s["id"] for s in OFFICIAL_SOURCES if s.get("kind") == "EXCHANGE_FILING")


def is_filing(source_id: str | None) -> bool:
    """An exchange filing feed: its item's title names the company before the subject (aiad.news.entities)."""
    return str(source_id or "") in _FILINGS


def due(last_fetch: dict[str, str | None], now: datetime) -> list[dict]:
    """The ENABLED sources whose cadence has passed since their last fetch (never fetched = due)."""
    out = []
    for source in enabled():
        last = last_fetch.get(source["id"])
        try:
            when = datetime.fromisoformat(str(last)) if last else None
        except ValueError:
            when = None
        if when is None or (now - when).total_seconds() >= int(source.get("cadence_seconds") or 900):
            out.append(source)
    return out


def parse_time(raw: str, naive_zone: str | None) -> tuple[str | None, str]:
    """(UTC ISO time or None, precision): EXACT (the feed gave a zone), ASSUMED_IST (no zone: read in the source's
    stated zone, flagged), DAY (a day only: its start, flagged), MISSING (no time) or UNPARSED (kept as unknown)."""
    text = str(raw or "").strip()
    if not text:
        return None, "MISSING"
    zone = _ZONES.get(naive_zone or "", IST)
    day = _DAY_ONLY.match(text)
    if day:
        try:
            base = datetime.strptime(f"{day.group(1)} {day.group(2)} {day.group(3)}", "%d %b %Y")
        except ValueError:
            return None, "UNPARSED"
        return base.replace(tzinfo=zone).astimezone(UTC).isoformat(), "DAY"
    moment = None
    for fmt in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M"):
        try:
            moment = datetime.strptime(text, fmt)
            break
        except ValueError:
            continue
    if moment is None:
        try:
            moment = parsedate_to_datetime(text)
        except (TypeError, ValueError, IndexError):
            try:
                moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError:
                return None, "UNPARSED"
    if moment.tzinfo is None:
        return moment.replace(tzinfo=zone).astimezone(UTC).isoformat(), "ASSUMED_IST"
    return moment.astimezone(UTC).isoformat(), "EXACT"


def _text(entry: ET.Element, tag: str) -> str:
    return re.sub(r"\s+", " ", entry.findtext(tag, default="") or "").strip()


def parse_feed(source: dict, content: bytes, keyword_map: list[tuple[str, str]], dropped: dict | None = None) -> list[dict]:
    """One official feed's items (at most its max_items) as raw reports for the collector, metadata and link only."""
    from aiad.news import collector

    try:
        root = ET.fromstring(content)  # noqa: S314 - fixed official RSS, no entity expansion in ElementTree
    except ET.ParseError as exc:
        raise ValueError("Official source returned invalid RSS XML (possibly HTML)") from exc
    entries = root.findall(".//item")
    if not entries:
        if collector.is_feed_root(root):   # T-4051: a well-formed feed listing nothing right now answered
            raise collector.EmptyFeed("the feed answered with no items")
        raise ValueError("Official source returned XML with no RSS items")
    filing = source.get("kind") == "EXCHANGE_FILING"
    entries = entries[: int(source.get("max_items") or 60)]
    links = [_text(e, "link") for e in entries]
    out = []
    for entry in entries:
        name, description, link = _text(entry, "title"), _text(entry, "description"), _text(entry, "link")
        if link.startswith("/") and source.get("link_base"):   # T-3611: EIA's feed links are site-relative
            link = urljoin(source["link_base"], link)
        found = _SUBJECT.search(description) if filing else None
        subject = found.group(1).strip() if found else ""
        if filing:
            label = subject or (description[:160] if source.get("default_topic") else "")
            headline, body = (f"{name}: {label}" if label else name), (f"Filing: {label}" if label else "")
        else:
            headline, body = name, ""   # regulator items: title and link only (licence)
        item = clean.sanitize(headline, body, link, max_title=260, max_body=300, keep_urls=False)
        if item.dropped:
            if dropped is not None:
                dropped[item.dropped] = dropped.get(item.dropped, 0) + 1
            continue
        raw_time = _text(entry, "pubDate")
        published, precision = parse_time(raw_time, source.get("naive_time_zone"))
        topic = taxonomy.classify(subject or (name if not filing else ""), source.get("default_topic"))
        tags = collector.story_tags(False, item.title, "", keyword_map, filing=filing)   # T-3738: the one resolver
        out.append({
            "title": item.title, "description": item.body or "No summary provided by source.", "link": item.url,
            "source": source["name"], "publisher": source["name"], "supportingSources": [source["name"]],
            "sourceEvidence": [source["name"]], "sourceId": source["id"], "publishedAt": published or "",
            "region": source.get("region", "IN"), "tickers": tags["symbols"], "symbolEvidence": tags["symbol_evidence"],
            "mentions": tags["mentions"], "entity": tags["entity"], "macroFactors": [],
            "marketCapBucket": "LARGE", "official": True, "subject": subject, "topic": topic,
            "publishedRaw": raw_time[:60], "timePrecision": precision,
            "release": releases.match(source["id"], item.title),   # T-3611: a scheduled release's own announcement
            "licence": (source.get("licence") or {}).get("content", "METADATA_AND_LINK"),
            # the article's one key, stable across its corrections: its link, or (a link shared by several items: NSE
            # results all link one page) the company and filing text; a re-dated or corrected item is a new VERSION
            "articleKey": (dedup_key(link, name) if link and links.count(link) == 1
                           else dedup_key(None, f"{name}|{description}", source["id"])),
        })
    return out


_GDELT_SEEN = "%Y%m%dT%H%M%SZ"


def parse_gdelt(source: dict, content: bytes, keyword_map: list[tuple[str, str]], dropped: dict | None = None) -> list[dict]:
    """T-3611: GDELT DOC 2.0 `mode=artlist&format=json`: {"articles": [{url, title, seendate, domain, language,
    sourcecountry, ...}]}. An AGGREGATOR: each article is its publisher's (the domain), kept as title, domain, seen time
    and link only, and clusters with the publishers' own reports (never official). GDELT's seen time is when GDELT saw
    it, not a publish time (precision SEEN). Tone and themes are kept only when the answer carries them: absent means
    unknown, never neutral."""
    from aiad.news import collector

    try:
        payload = json.loads(content)
    except ValueError as exc:
        raise ValueError("GDELT returned no JSON (possibly a rate-limit page)") from exc
    articles = payload.get("articles") if isinstance(payload, dict) else None
    if not isinstance(articles, list):
        raise ValueError("GDELT answer has no articles list")
    out = []
    for a in articles[: int(source.get("max_items") or 75)]:
        if not isinstance(a, dict):
            continue
        domain = re.sub(r"[^a-z0-9.-]", "", str(a.get("domain") or "").lower())[:80] or "unknown publisher"
        item = clean.sanitize(str(a.get("title") or ""), "", str(a.get("url") or ""), max_title=260, keep_urls=False)
        if item.dropped or not item.url:
            if dropped is not None:
                key = item.dropped or "no_link"
                dropped[key] = dropped.get(key, 0) + 1
            continue
        try:
            seen = datetime.strptime(str(a.get("seendate") or ""), _GDELT_SEEN).replace(tzinfo=UTC).isoformat()
        except ValueError:
            seen = ""
        tone, themes = a.get("tone"), a.get("themes")
        tags = collector.story_tags(False, item.title, "", keyword_map)   # T-3738: the one resolver
        out.append({
            "title": item.title, "description": "No summary provided by source.", "link": item.url,
            "source": domain, "publisher": domain, "supportingSources": [domain], "sourceEvidence": [domain],
            "sourceId": source["id"], "publishedAt": seen, "region": str(a.get("sourcecountry") or "")[:40] or "GLOBAL",
            "tickers": tags["symbols"], "symbolEvidence": tags["symbol_evidence"], "mentions": tags["mentions"],
            "entity": tags["entity"], "macroFactors": [], "marketCapBucket": "LARGE", "official": False, "aggregator": source["name"], "timePrecision": "SEEN" if seen else "MISSING",
            "language": str(a.get("language") or "")[:40],
            "tone": float(tone) if isinstance(tone, (int, float)) and not isinstance(tone, bool) else None,
            "themes": [str(t)[:60] for t in themes][:20] if isinstance(themes, list) else None,
            "licence": "METADATA_AND_LINK", "articleKey": dedup_key(item.url, item.title),
        })
    return out
