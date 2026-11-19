"""Versioned news/evidence contract (T-1158): what ai's news store holds and what GET /v1/news returns.

One story = one `NewsEvidence`, identified by ONE dedup key (`dedup_key`). Every field a citation needs is explicit:
the feed that delivered it (`source_id`), the article link, the publisher, when it was published (`published_at`,
None = unknown, never shown as fresh), when ai first stored it (`ingested_at`) and how it was gathered
(`provenance`). News is reported information: it never carries a trade signal, confidence or recommendation.

A page answers with `status`:
  OK           the last ingestion run is recent
  STALE        stored stories are served but the last successful run is older than STALE_AFTER_SECONDS
  UNAVAILABLE  nothing can be served (store locked or missing); `items` is empty and `reason` says why
"""
from __future__ import annotations

import hashlib
import re
import urllib.parse
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "aiad.news.v1"
COLLECTOR = "aiad.news.collector"
RETENTION_DAYS_DEFAULT = 90           # T-1067: 90 days of headlines; company events kept longer (news/retention.py)
STALE_AFTER_SECONDS = 45 * 60          # three missed 15-minute runs
MAX_PAGE = 60                          # the core web news page's largest page
_TRACKING = re.compile(r"^(utm_[a-z]+|fbclid|gclid|ref|cmpid)$", re.IGNORECASE)


def canonical_url(url: str | None) -> str:
    """Lower-case scheme and host, no fragment, no tracking parameters, no trailing slash."""
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        parts = urllib.parse.urlsplit(raw)
    except ValueError:
        return raw
    query = urllib.parse.urlencode([(k, v) for k, v in urllib.parse.parse_qsl(parts.query) if not _TRACKING.match(k)])
    return urllib.parse.urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), query, ""))


def dedup_key(url: str | None, title: str, publisher: str = "") -> str:
    """THE one dedup key of a story: its canonical link, or (no link) its normalised title + publisher.

    A story reported by several feeds is one cluster; every member's key is kept as an alias of the cluster's key in
    the store, so the next run finds the same story even when another feed becomes its representative."""
    link = canonical_url(url)
    basis = f"url|{link}" if link else "title|" + re.sub(r"\s+", " ", f"{title}|{publisher}".strip().lower())
    return hashlib.sha256(f"{SCHEMA_VERSION}|{basis}".encode("utf-8")).hexdigest()[:32]


class Provenance(BaseModel):
    model_config = ConfigDict(extra="forbid")
    collector: str = COLLECTOR
    kind: Literal["REPORTED_INFORMATION"] = "REPORTED_INFORMATION"
    feed_ids: list[str] = Field(default_factory=list)        # every feed that carried the story
    sources: list[str] = Field(default_factory=list)         # independent publisher evidence (counted)
    display_sources: list[str] = Field(default_factory=list) # feed + publisher names as shown to a reader
    source_count: int = 0
    cluster_size: int = 1
    verified: Literal[False] = False                         # source count is not fact verification


class SymbolEvidence(BaseModel):
    """T-1882: why a story carries a stock tag. `name` is the company name or alias found as a whole phrase, `where`
    the field it was found in; `confidence` is about the TAG only (high: named in the headline, medium: only in the
    article's own lede), never about the market or a trade."""
    model_config = ConfigDict(extra="forbid")
    symbol: str
    name: str
    where: Literal["headline", "summary", "provider"]   # T-4118: provider = the news provider linked it (Drishti)
    confidence: Literal["high", "medium"]


class StoryEntity(BaseModel):
    """T-3738: which company a story is about, the one resolver's answer (aiad.news.entities): RESOLVED (``symbol``),
    MULTIPLE (``companies`` named, a list article or several companies: about none of them alone), AMBIGUOUS (a name
    two companies share), MARKET (only an index or asset), UNRESOLVED (no company named)."""
    model_config = ConfigDict(extra="forbid")
    status: Literal["RESOLVED", "MULTIPLE", "AMBIGUOUS", "MARKET", "UNRESOLVED"]
    symbol: str | None = None
    companies: int = 0
    list_article: bool = False


class StoryReport(BaseModel):
    """T-3099: one outlet's report of a story on a read (aiad.news.grouping.merged_story). `summary` is that report's own
    text, "" when its feed gave only the headline."""
    model_config = ConfigDict(extra="forbid")
    dedup_key: str
    title: str
    publisher: str = ""
    url: str | None = None
    published_at: str | None = None
    summary: str = ""


class StoryMarks(BaseModel):
    """T-3611 step 8 (aiad.news.marks), set on a read: the story's event category and type, highest severity, source mark,
    sentiment (UNKNOWN is never NEUTRAL), classification state and its event (status, corrections linked)."""
    model_config = ConfigDict(extra="forbid")
    category: str = "UNKNOWN"
    event_type: str = "UNKNOWN"
    severity: str = "UNKNOWN"
    credibility: str = "UNKNOWN"
    official: bool = False
    sentiment: str = "UNKNOWN"
    classified: Literal["CLASSIFIED", "PENDING"] = "PENDING"
    event_id: str | None = None
    event_status: str | None = None
    corrections: int = 0


class NewsEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["aiad.news.v1"] = SCHEMA_VERSION
    dedup_key: str = Field(min_length=32, max_length=32)
    source_id: str = Field(min_length=1, max_length=80)
    url: str | None = None
    title: str = Field(min_length=1, max_length=400)
    publisher: str = ""
    published_at: str | None = None
    ingested_at: str
    last_seen_at: str
    region: str = "GLOBAL"
    symbols: list[str] = Field(default_factory=list)
    # T-1882: one row per tag in `symbols`. T-4118 / T-3738: a stored row also keeps a news provider's links (`where:
    # provider`): evidence only, never a tag (served as mentions)
    symbol_evidence: list[SymbolEvidence] = Field(default_factory=list)
    # Owner 16 Nov 2026 (aiad.news.collector.story_tags): `symbols` is the story's main stock only; every other company
    # it names is a mention ("also mentioned in"), never shown as that stock's story. `tag_version`: the tagger version
    # the stored row was tagged with (None: before versions); a read re-tags it and sets `tags_corrected` when the
    # served tags differ from the stored ones (the stored row itself is never rewritten).
    mentions: list[str] = Field(default_factory=list)
    # T-3738: the one resolver's answer (aiad.news.entities.served), set on a read: a story with no main stock says why
    entity: StoryEntity | None = None
    tag_version: int | None = None
    tags_corrected: bool | None = None
    summary: str = ""
    provenance: Provenance = Field(default_factory=Provenance)
    macro_factors: list[str] = Field(default_factory=list)
    market_cap_bucket: str = "LARGE"
    india_impact: list[dict[str, str]] = Field(default_factory=list)
    rank_score: float = 0.0
    # T-4118: the news provider's own sentiment label, kept as given (Drishti: positive / negative / neutral); None for
    # every other source. Never mapped onto the rule-based labels (aiad.news.labels).
    provider_sentiment: str | None = Field(default=None, max_length=20)
    # T-4119 (owner 19 Nov 2026, Research table): the provider's own category of the story (Drishti `article_type`, e.g.
    # "Financial Performance"), kept as given so the labels can be measured by category; None for every other source.
    provider_category: str | None = Field(default=None, max_length=80)
    topic: str | None = None   # T-3609: an official filing's topic from its subject line (aiad.news.taxonomy); None otherwise
    # T-3099, set on a read, never stored. detail: SOURCE_TEXT = `summary` is the feed's own text; HEADLINE_ONLY = the
    # feeds gave only the headline. published_at is the newest report's time, first_reported_at the oldest's.
    detail: Literal["SOURCE_TEXT", "HEADLINE_ONLY"] | None = None
    first_reported_at: str | None = None
    reports: list[StoryReport] = Field(default_factory=list)
    report_count: int = 1
    marks: StoryMarks | None = None


class PageInfo(BaseModel):
    offset: int
    limit: int
    returned: int
    hasMore: bool
    nextOffset: int | None


class MoodFactor(BaseModel):
    factor: str
    count: int


class MarketMood(BaseModel):
    bias: str = "balanced"
    top_factors: list[MoodFactor] = Field(default_factory=list)


class Ingestion(BaseModel):
    last_run_at: str | None = None
    last_ok_at: str | None = None
    source_ok_count: int = 0
    source_total_count: int = 0
    total_raw_fetched: int = 0
    errors: list[dict[str, str]] = Field(default_factory=list)
    dedupe_mode: str = "aiad-cluster+alias"
    sources: list[dict] = Field(default_factory=list)   # T-3609: per-source health (aiad.news.health.view)
    names: dict = Field(default_factory=dict)   # T-3837: the company names' freshness (aiad.news.universe.freshness)


class NewsPage(BaseModel):
    schema_version: Literal["aiad.news.v1"] = SCHEMA_VERSION
    status: Literal["OK", "STALE", "UNAVAILABLE"]
    reason: str | None = None
    items: list[NewsEvidence] = Field(default_factory=list)
    total: int = 0
    page: PageInfo
    market_mood: MarketMood = Field(default_factory=MarketMood)
    ingestion: Ingestion = Field(default_factory=Ingestion)
    fetched_at: str | None = None          # the last successful ingestion run
    reports_total: int = 0                 # T-3099: the stored reports behind `total` stories
    hidden_not_news: int = 0               # T-3099: price pages, sport and film left out (grouping.is_not_news)
    retention_days: int = RETENTION_DAYS_DEFAULT
    writer: str = "aiad"


def unavailable(reason: str, offset: int = 0, limit: int = 0) -> dict:
    """The UNAVAILABLE answer: no items, a plain reason, the same shape as every other page."""
    return NewsPage(status="UNAVAILABLE", reason=reason,
                    page=PageInfo(offset=offset, limit=limit, returned=0, hasMore=False, nextOffset=None)
                    ).model_dump(mode="json")
