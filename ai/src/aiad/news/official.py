"""T-3609: official feeds (NSE filings, RBI, SEBI; T-3611: Fed, ECB, EIA) in the one news collector: which are due, and
how an item is read. T-3611: the GDELT article list (an AGGREGATOR) has its own reader, parse_gdelt.

The list and its licence status are `aiad.news.source_list`; only ENABLED sources are fetched, each at most once per its
cadence (polite polling, from the per-source health table). An item is read as metadata and link (title, filing subject,
dates): the feeds state no reuse terms (RBI: all rights reserved), so no body text is stored. Every item still goes
through the one sanitiser (aiad.knowledge.sanitize): feed text is untrusted data. A filing's topic comes from its subject
line by a fixed rule table (aiad.news.taxonomy), never a model. Each filing is its own article: filings are never joined
into another report's story (collector.collect, grouping.same_story).

T-4067 (owner decision 19 Nov 2026): BSE's corporate announcements feed is read as a personal feed reader (`parse_bse`),
knowing BSE's Terms of Use forbid automated collection without its written consent (source_list.py records the
decision): company, time, link and BSE's one-line subject only, never anything more, and the items are owner-only on
screen (`owner_only`, aiad.news.store.page).
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from collections import Counter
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
_BSE_CODE = re.compile(r"\s*\(\s*\d{4,8}\s*\)\s*$")   # BSE's title ends "Company Ltd (500042)": the scrip code
_BSE_MARKS = re.compile(r"[-\s]*[$#*]+\s*$")           # and some names carry a status mark ("Bloom Dekor Ltd-$")
BSE_WATERMARK_BACK_SECONDS = 3600   # a read looks back an hour before the newest item it saw (stored items are alias hits)
_WATERMARK: dict[str, float] = {}   # source id -> the newest item's time (epoch) of its last good read, this process only
_DAY_ONLY = re.compile(r"^\s*(\d{1,2}) ([A-Za-z]{3}),? (\d{4})(?:\s+([+-]\d{4}))?\s*$")


def enabled() -> list[dict]:
    """The official sources that are fetched: state ENABLED only."""
    return [s for s in OFFICIAL_SOURCES if s.get("state") == "ENABLED"]


_IDS = frozenset(s["id"] for s in OFFICIAL_SOURCES if s.get("classification", "OFFICIAL") == "OFFICIAL")


def reader_for(source: dict):
    """The registry source's reader: GDELT's JSON article list, BSE's announcement list, else the RSS reader."""
    return {"gdelt": parse_gdelt, "bse": parse_bse}.get(source.get("reader"), parse_feed)


def is_official(source_id: str | None) -> bool:
    return str(source_id or "") in _IDS


_FILINGS = frozenset(s["id"] for s in OFFICIAL_SOURCES if s.get("kind") == "EXCHANGE_FILING")


def _field(source_id: str | None, name: str):
    return next((s.get(name) for s in OFFICIAL_SOURCES if s["id"] == str(source_id or "")), None)


def owner_only(source_id: str | None) -> bool:
    """T-4067: a source whose items are for the owner's screen only (BSE: owner decision 19 Nov 2026)."""
    return bool(_field(source_id, "owner_only"))


def exchange_of(source_id: str | None) -> str | None:
    """The exchange an exchange-filing source belongs to (NSE, BSE), None for any other source."""
    return _field(source_id, "exchange")


def shown_name(source: dict) -> str:
    """How a report names its source on a card: the registry's short label (BSE) when it has one, else its name."""
    return source.get("label") or source["name"]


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


def _report(source: dict, *, name: str, headline: str, body: str, link: str, subject: str, raw_time: str,
            article_key: str, filing: bool, description: str, keyword_map: list[tuple[str, str]],
            dropped: dict | None) -> dict | None:
    """One official item as a raw report for the collector (None when the sanitiser drops it): the one builder of
    parse_feed (every official RSS feed) and parse_bse. Metadata and link only; the filing's topic is a fixed rule
    over its subject line, its symbols the one resolver's answer."""
    from aiad.news import collector, filing_match

    item = clean.sanitize(headline, body, link, max_title=260, max_body=300, keep_urls=False)
    if item.dropped:
        if dropped is not None:
            dropped[item.dropped] = dropped.get(item.dropped, 0) + 1
        return None
    published, precision = parse_time(raw_time, source.get("naive_time_zone"))
    topic = taxonomy.classify(subject or (name if not filing else ""), source.get("default_topic"))
    tags = collector.story_tags(False, item.title, "", keyword_map, filing=filing)   # T-3738: the one resolver
    shown = shown_name(source)
    return {
        "title": item.title, "description": item.body or "No summary provided by source.", "link": item.url,
        "source": shown, "publisher": shown, "supportingSources": [shown],
        "sourceEvidence": [shown], "sourceId": source["id"], "publishedAt": published or "",
        "region": source.get("region", "IN"), "tickers": tags["symbols"], "symbolEvidence": tags["symbol_evidence"],
        "mentions": tags["mentions"], "entity": tags["entity"], "macroFactors": [],
        "marketCapBucket": "LARGE", "official": True, "subject": subject, "topic": topic,
        "publishedRaw": raw_time[:60], "timePrecision": precision,
        "release": releases.match(source["id"], item.title),   # T-3611: a scheduled release's own announcement
        "licence": (source.get("licence") or {}).get("content", "METADATA_AND_LINK"),
        # T-4067: the words the store matches one filing's two exchange copies by (aiad.news.filing_match); never shown
        "matchWords": filing_match.words(description) if filing else [],
        "articleKey": article_key,
    }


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
        # the article's one key, stable across its corrections: its link, or (a link shared by several items: NSE
        # results all link one page) the company and filing text; a re-dated or corrected item is a new VERSION
        key = (dedup_key(link, name) if link and links.count(link) == 1
               else dedup_key(None, f"{name}|{description}", source["id"]))
        report = _report(source, name=name, headline=headline, body=body, link=link, subject=subject,
                         raw_time=_text(entry, "pubDate"), article_key=key, filing=filing, description=description,
                         keyword_map=keyword_map, dropped=dropped)
        if report:
            out.append(report)
    return out


def bse_company(title: str) -> str:
    """BSE's item title as the company's name: 'Bloom Dekor Ltd-$ (526225)' is 'Bloom Dekor Ltd'."""
    return _BSE_MARKS.sub("", _BSE_CODE.sub("", title)).strip()


def parse_bse(source: dict, content: bytes, keyword_map: list[tuple[str, str]], dropped: dict | None = None) -> list[dict]:
    """T-4067 (owner decision 19 Nov 2026, source_list.py): BSE's corporate announcements feed
    (https://www.bseindia.com/data/xml/announcements.aspx, the day's announcements newest first: 8,799 items by 17:00).
    An item is <title>Company Ltd (scripcode)</title>, <link> the filing PDF, <description> the filer's one-line subject
    ('.' or 'Letter attached' often), <pubDate> '19-Nov-2026 16:52:48' with no zone (IST). Kept as company, subject line,
    time and link only, and only where the one resolver (aiad.news.entities) ties the company to a traded stock: the
    feed's mutual-fund lines and BSE-only micro-caps are counted as dropped, not stored. After the first read only items
    from an hour before the newest one seen are read again (the rest are stored already; a repeat is an alias hit)."""
    from aiad.news import collector

    try:
        root = ET.fromstring(content)  # noqa: S314 - fixed official RSS, no entity expansion in ElementTree
    except ET.ParseError as exc:
        raise ValueError("BSE returned invalid RSS XML (possibly HTML)") from exc
    entries = root.findall(".//item")
    if not entries:
        if collector.is_feed_root(root):
            raise collector.EmptyFeed("the feed answered with no items")
        raise ValueError("BSE returned XML with no RSS items")
    entries = entries[: int(source.get("max_items") or 3000)]
    since = _WATERMARK.get(source["id"])
    links = Counter(_text(e, "link") for e in entries)
    out, newest, seen = [], since or 0.0, set()
    for entry in entries:
        raw_time = _text(entry, "pubDate")
        moment = parse_time(raw_time, source.get("naive_time_zone"))[0]
        at = datetime.fromisoformat(moment).timestamp() if moment else None
        if at is not None:
            newest = max(newest, at)
            if since is not None and at < since - BSE_WATERMARK_BACK_SECONDS:
                continue   # the feed is newest first, but one late item must not end the read
        name, subject, link = bse_company(_text(entry, "title")), _text(entry, "description"), _text(entry, "link")
        subject = "" if subject.strip(" .") == "" else subject
        label = subject[:160]
        key = dedup_key(link, name) if link and links[link] == 1 else dedup_key(None, f"{name}|{subject}", source["id"])
        if key in seen:   # one filing PDF is listed once per security of the issuer (Aditya Birla Capital: 76 lines)
            continue
        seen.add(key)
        report = _report(source, name=name, headline=f"{name}: {label}" if label else name,
                         body=f"Filing: {label}" if label else "", link=link, subject=subject, raw_time=raw_time,
                         article_key=key, filing=True, description=subject, keyword_map=keyword_map, dropped=dropped)
        if report is None:
            continue
        if report["entity"].get("status") != "RESOLVED" or not report["tickers"]:
            if dropped is not None:
                dropped["bse_not_a_traded_company"] = dropped.get("bse_not_a_traded_company", 0) + 1
            continue
        out.append(report)
    if newest:
        _WATERMARK[source["id"]] = newest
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
