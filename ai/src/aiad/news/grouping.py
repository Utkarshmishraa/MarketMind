"""T-3099 (owner 6 Nov 2026: "news page feels empty and duplicate and not getting full details"): what one story is on a read.

The collector joins reports of a story only inside one fetch batch (`collector.build_clusters`), so the same story from
another outlet in a later run stays a separate row: measured 6 Nov, 2,768 stored stories in 72 h held 196 exact repeats
of a title and many rewordings. `group_stories` is the ONE near-duplicate rule on a read; it never changes the store, and
every report stays listed with its own link (`merged_story`, field `reports`), so a wrong join hides nothing.

`own_text` answers whether a report holds any text beyond its headline: a Google News item's description is Google's own
page text (T-1882), so such a story is honestly HEADLINE_ONLY. `is_not_news` names what the feeds carry that is no news.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from functools import lru_cache

from aiad.news import collector, entities, official
from aiad.news.taxonomy import ROUTINE
from aiad.news.sources import GENERAL_FEEDS, india_channels
from aiad.news.store import epoch_of

NEAR_HOURS = 18      # reworded headlines older than this apart are a later story ("Sensex rallies" comes daily)
EXACT_HOURS = 48     # the same headline repeated
MAX_REPORTS = 12     # reports listed under one story (the count stays honest in provenance)

# T-3946 (live 19 Nov): an outlet's automatic price page per stock ("M&M Share Price Live Updates: M&M Shows Strong
# Market Performance", joined on a read with Wipro's and Divis Labs' pages of the same template and shown under them)
# and a bank's recruitment exam ("SBI Clerk Prelims Result 2026: Will SBI Announce the Result Today?", under SBIN)
# are no market news.
_NOT_NEWS = re.compile(r"share price, stock price|live streaming|where to watch|live telecast|on tradingview, \d{4}|"
                       r"share price (today )?live\b|"
                       r"\b(clerk|po|apprentice) (prelims|mains|result|exam|admit card|recruitment|notification|"
                       r"scorecard|cut[- ]?off)|\badmit card\b|\bscorecard\b", re.I)
# T-4218 (live 19 Nov 2026: the newest SBIN story was a Hindi Zee Business promo): an item whose headline is written mostly
# in another script (Hindi video and promo pages) cannot be matched to a company by the name rule, which reads Latin
# names, and this page is English; and a promo asks to subscribe, download an app or join a channel.
_NON_LATIN = re.compile(r"[Ͱ-῿⺀-￯]")
_LATIN = re.compile(r"[A-Za-z]")
_PROMO = re.compile(r"\b(subscribe (to|now|and)|download (the |our )?(\w+ ){0,3}app|join (our |us on )?(telegram|whatsapp)|"
                    r"follow us on|click here to|watch (the )?video)\b", re.I)
_MARKET_WORD = re.compile(
    r"\b(stocks?|shares?|sensex|nifty|markets?|nse|bse|sebi|rbi|ipo|q[1-4]|fy\d*|profit|loss|revenue|earnings|results|"
    r"dividend|brokerages?|bank|banks|rupee|dollar|crude|oil|gold|silver|inflation|gdp|tariffs?|fed|bonds?|yields?|"
    r"mutual funds?|investors?|economy|budget|tax|gst|deal|merger|acquisition|stake|cabinet|ministry|government|"
    r"elections?|midterms?|trump)\b", re.I)
_NUMBER = re.compile(r"(?<![A-Za-z0-9.,])\d[\d,.]*")   # "1,718", "5%", "2.01"; not the 2 of "Q2"
_YEAR = re.compile(r"(19|20)\d\d")


@lru_cache(maxsize=50000)
def _words(title: str, publisher: str) -> str:
    words = re.findall(r"[a-z0-9]+", title.lower())
    outlet = re.findall(r"[a-z0-9]+", publisher.lower())
    return " ".join(words[:-len(outlet)] if outlet and len(words) > len(outlet) and words[-len(outlet):] == outlet else words)


def normal_title(story: dict) -> str:
    """The headline in lower-case words, without the outlet's name some publishers end it with."""
    return _words(str(story.get("title") or ""), str(story.get("publisher") or ""))


def _numbers(title: str) -> set[str]:
    """The figures a headline states (years left out), to tell "jumps 593" from "jumps 1,718"."""
    found = {m.group().replace(",", "").rstrip(".") for m in _NUMBER.finditer(title or "")}
    return {n for n in found if not _YEAR.fullmatch(n)}


def _headline_symbols(story: dict) -> list[str]:
    evidence = story.get("symbol_evidence") or []
    return [e["symbol"] for e in evidence if e.get("where") == "headline"] if evidence else list(story.get("symbols") or [])


def same_story(a: dict, b: dict) -> bool:
    """THE near-duplicate rule: the same headline within EXACT_HOURS, or within NEAR_HOURS a reworded one that matches by
    `collector.title_match` (never two different stocks, never a shared template alone) and states no different figures.
    An undated report joins only on the same headline, because its age is unknown."""
    if official.is_official(a.get("source_id")) or official.is_official(b.get("source_id")):
        return False   # T-3609: a filing is its own story, never joined with another report on a read
    ta, tb = epoch_of(a.get("published_at")), epoch_of(b.get("published_at"))
    apart = abs(ta - tb) / 3600 if ta is not None and tb is not None else None
    if normal_title(a) == normal_title(b):
        return apart is None or apart <= EXACT_HOURS
    if apart is None or apart > NEAR_HOURS:
        return False
    na, nb = _numbers(a.get("title", "")), _numbers(b.get("title", ""))
    if na and nb and not na & nb:
        return False
    return collector.title_match({"title": a.get("title", ""), "tickers": _headline_symbols(a)},
                                 {"title": b.get("title", ""), "tickers": _headline_symbols(b)})


def group_stories(stories: list[dict]) -> list[list[dict]]:
    """Stories (newest first) as groups, newest report first. Each report is compared with a group's first report only,
    so a chain of look-alikes cannot grow into one story. Candidates come from shared words, so a 72-hour read stays fast."""
    groups: list[list[dict]] = []
    newest: list[float | None] = []   # each group's first report time
    by_word: dict[str, list[int]] = defaultdict(list)
    by_title: dict[str, list[int]] = defaultdict(list)

    def live(ids: list[int], ts: float | None, hours: int) -> list[int]:
        """Input runs newest first, so a group too far ahead of this report can join nothing older: dropped for good."""
        while ids and ts is not None and newest[ids[0]] is not None and newest[ids[0]] - ts > hours * 3600:
            ids.pop(0)
        return ids

    for story in stories:
        ts, title = epoch_of(story.get("published_at")), normal_title(story)
        words = collector._canonical_tokens(title)
        candidates = dict.fromkeys(live(by_title[title], ts, EXACT_HOURS))
        if ts is not None:   # an undated report joins only on the same headline (same_story)
            shared = Counter(i for word in words for i in live(by_word[word], ts, NEAR_HOURS))
            need = 3 if len(words) > 4 else 2   # title_match needs three shared words, or two thirds of a short headline
            candidates.update(dict.fromkeys(sorted(i for i, n in shared.items() if n >= need)))
        home = next((i for i in candidates if same_story(groups[i][0], story)), None)
        if home is not None:
            groups[home].append(story)
            continue
        groups.append([story])
        newest.append(ts)
        by_title[title].append(len(groups) - 1)
        for word in words:
            by_word[word].append(len(groups) - 1)
    return groups


def own_text(story: dict) -> str:
    """The report's text beyond its headline, or "" when the feed gave only the headline."""
    if collector.is_google_item(story.get("source_id", ""), story.get("url") or ""):
        return ""
    text = str(story.get("summary") or "").strip()
    if not text or text.startswith("No summary provided"):
        return ""
    head = normal_title(story)
    body = " ".join(re.findall(r"[a-z0-9]+", text.lower()))
    return "" if not body or body == head or (head and body.startswith(head) and len(body) - len(head) < 40) else text


def is_not_news(story: dict) -> bool:
    """A price page, a sports stream or a chart widget; or a general feed's story with no market subject (NDTV Profit's
    feed also carries film and sport). A story naming a stock always stays."""
    title = str(story.get("title") or "")
    if _NOT_NEWS.search(title) or _PROMO.search(title):
        return True
    if len(_NON_LATIN.findall(title)) > len(_LATIN.findall(title)):
        return True   # T-4218: a headline mostly in another script (the page and the name rule are English)
    if story.get("topic") in ROUTINE and official.is_official(story.get("source_id")):
        return True   # T-3609: a fund NAV, a newspaper copy or a compliance certificate is a filing, not market news
    feeds = (story.get("provenance") or {}).get("feed_ids") or [story.get("source_id")]
    if story.get("symbols") or not all(f in GENERAL_FEEDS for f in feeds):
        return False
    return not _MARKET_WORD.search(f"{title} {story.get('summary') or ''}")


def _own_answer(story: dict, assets: frozenset[str]) -> tuple[str | None, str | None]:
    """(company, where it is named) of one report: the resolver's answer it carries (``entity``, T-3738). A row stored
    before the answer was kept, read before store.verified_tags judged it again, has none: its one headline company
    tag stands in. A provider's link (T-4118) is never an answer."""
    rows = [e for e in story.get("symbol_evidence") or []
            if isinstance(e, dict) and e.get("where") != "provider" and e.get("symbol") not in assets]
    entity = story.get("entity")
    if isinstance(entity, dict):
        symbol = entity.get("symbol") if entity.get("status") == "RESOLVED" else None
        return (symbol, next((e.get("where") for e in rows if e.get("symbol") == symbol), "headline")) if symbol else (None, None)
    named = (list(dict.fromkeys(e["symbol"] for e in rows if e.get("where") == "headline")) if story.get("symbol_evidence")
             else [s for s in story.get("symbols") or [] if s not in assets])
    return (named[0], "headline") if len(named) == 1 else (None, None)


def story_subject(group: list[dict], rep: dict) -> dict:
    """{symbols, symbol_evidence, mentions, entity} of one story: which company it is about, by the one resolver only.

    T-3738 (live 19 Nov 2026: 19 of 594 served stories carried company chips the resolver had not given: "Max Healthcare
    among 10 Nifty stocks rallied ..." showed BAJFINANCE and ICICIBANK, the companies of two joined reports of an
    outlet's per-stock pages, and a story a news provider linked to five companies showed all five). A story's company
    is the resolver's answer of its reports and nothing else:
      one company in the reports' headline answers  -> that company (its report's ``entity``)
      two or more different companies               -> about none of them alone (MULTIPLE), each a mention
      none in a headline                            -> the shown report's own answer (a company of its lede, or why not)
    Index and asset tags stay (the shown report's, and the other reports' headline ones). Every other company the
    reports name or a provider linked (store.provider_links) is a mention ("also mentioned in"), never a chip."""
    assets = entities._asset_symbols()
    answers = [(s, *_own_answer(s, assets)) for s in group]
    heads = list(dict.fromkeys(symbol for _, symbol, where in answers if symbol and where == "headline"))
    company = heads[0] if len(heads) == 1 else None if heads else next(sym for s, sym, _ in answers if s is rep)
    source = next((s for s, symbol, _ in answers if company and symbol == company), rep)
    rows: dict[str, dict] = {}
    if company:
        rows[company] = next((dict(e) for e in source.get("symbol_evidence") or []
                              if isinstance(e, dict) and e.get("symbol") == company and e.get("where") != "provider"),
                             {})
    for s in group:
        evidence = [e for e in s.get("symbol_evidence") or [] if isinstance(e, dict) and e.get("symbol") in assets]
        for e in evidence:
            if (s is rep or e.get("where") == "headline") and e["symbol"] not in rows:
                rows[e["symbol"]] = dict(e)
        if s is rep and not evidence:   # a row stored before evidence was kept
            rows.update({t: {} for t in s.get("symbols") or [] if t in assets and t not in rows})
    symbols = list(rows)[:8]
    named = [*heads, *(t for s in group for t in s.get("symbols") or [] if t not in assets),
             *(e["symbol"] for s in group for e in s.get("symbol_evidence") or []
               if isinstance(e, dict) and e.get("where") == "provider" and e.get("symbol")),
             *(m for s in group for m in s.get("mentions") or [])]
    mentions = [m for m in dict.fromkeys(named) if m not in symbols][:entities.MENTIONS_MAX]
    if len(heads) > 1:
        entity = {"status": "MULTIPLE", "symbol": None, "companies": len(mentions), "list_article": True}
    else:
        entity = source.get("entity")
    return {"symbols": symbols, "symbol_evidence": [rows[t] for t in symbols if rows[t]], "mentions": mentions,
            "entity": entity}


def merged_story(group: list[dict]) -> dict:
    """One group as one story: its text from the newest report that has any, its newest time, every outlet, every report."""
    rep = next((s for s in group if own_text(s)), group[0])
    prov = rep.get("provenance") or {}
    region, bucket = collector.region_now(rep)   # T-3947: a stored "US" from the old letter search is judged again
    union = {f: list(dict.fromkeys(x for s in group for x in (s.get("provenance") or {}).get(f) or []))
             for f in ("feed_ids", "sources", "display_sources")}
    dated = sorted(s["published_at"] for s in group if epoch_of(s.get("published_at")) is not None)
    subject = story_subject(group, rep)
    text = own_text(rep)
    reports, seen = [], set()
    for s in group:
        mark = (s.get("publisher"), normal_title(s))
        if mark not in seen:
            seen.add(mark)
            reports.append({"dedup_key": s["dedup_key"], "title": s.get("title") or "", "publisher": s.get("publisher") or "",
                            "url": s.get("url"), "published_at": s.get("published_at"), "summary": own_text(s)})
    return {**rep, "summary": text, "detail": "SOURCE_TEXT" if text else "HEADLINE_ONLY",
            "published_at": dated[-1] if dated else rep.get("published_at"),
            "first_reported_at": dated[0] if dated else None,
            "ingested_at": min(s["ingested_at"] for s in group),
            "region": "IN" if any(collector.region_now(s)[0] == "IN" for s in group) else region,
            "market_cap_bucket": bucket,
            **subject,   # T-3738: symbols, symbol_evidence, mentions and entity, the one resolver's answer only
            "tags_corrected": any(s.get("tags_corrected") for s in group) if any("tags_corrected" in s for s in group)
            else None,
            "macro_factors": list(dict.fromkeys(f for s in group for f in s.get("macro_factors") or [])),
            # T-3968: the channels are read from each report's own text by today's rule (sources.india_channels),
            # so a stored channel of the old letter search ("trade" in "traders") is not served again
            "india_impact": list({c["channel"]: c for s in group
                                  for c in india_channels(str(s.get("title") or ""), own_text(s))}.values()),
            "provenance": {**prov, **union, "source_count": len(union["sources"]),
                           "cluster_size": sum(int((s.get("provenance") or {}).get("cluster_size") or 1) for s in group)},
            "reports": reports[:MAX_REPORTS], "report_count": len(group)}
