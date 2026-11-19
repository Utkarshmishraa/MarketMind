"""T-3609 / T-3611: the news source registry (exchange filings, regulators, central banks, statistics offices, one
aggregator): THE config of those feeds, kept as Python so the installed ai package carries it (setuptools ships .py
files only). The direct publisher feeds stay in `aiad.news.sources` and are listed as SECONDARY on the health view.

Every source records:
  state           DISCOVERED | VERIFIED | APPROVED | ENABLED | DEGRADED | DISABLED | LICENSING_REVIEW; only ENABLED is
                  fetched. A source is ENABLED only after one plain RSS read answered with a well-formed feed.
  classification  OFFICIAL (the issuer itself) | SECONDARY (a publisher reporting it) | AGGREGATOR (an index of others)
  licence         status, content (METADATA_AND_LINK: title, subject, dates and link only, never the body, while reuse
                  rights are unreviewed), attribution (shown with every item)
  retention       how long the store keeps its items (the store's window; company events longer, aiad.news.retention)
  redistribution  NONE: shown to the owner only with a link to the source; never republished (owner 30 Oct 2026)
  polling         cadence_seconds (at most one read per cadence) and max_items per read
  verified        the one confirming read: when, HTTP status, what it returned
  owner_only      (T-4067) the items are for the owner's screen only, never served to a viewer (BSE)
  exchange, label (T-4067) the exchange of a filing source (NSE, BSE: a filing both publish is one card, aiad.news.
                  filing_match) and the short name a card shows for it
  reader, incremental, timeout_seconds, gzip, user_agent, ask_once, refused_hold_seconds, rate_limited_hold_seconds
                  (T-4067, BSE) its own reader, a read that takes only what is new, a timeout for a 3 MB list, gzip, the
                  client name, one ask per run and how long a 403 / a 429 holds the site (aiad.news.collector)
  owner_decision  (T-4067) when and what the owner decided for a source whose terms do not allow a machine read
Last attempt / success and the error history are the per-source health rows (aiad.news.health), not config.
"""
from __future__ import annotations

STATES = ("DISCOVERED", "VERIFIED", "APPROVED", "ENABLED", "DEGRADED", "DISABLED", "LICENSING_REVIEW")
CLASSIFICATIONS = ("OFFICIAL", "SECONDARY", "AGGREGATOR")
CHECKED = "2026-11-14T21:45:00+05:30"
CHECKED_2 = "2026-11-14T23:05:00+05:30"   # T-3611: each new URL read once by the collector's plain reader
NSE_INDEX = "https://www.nseindia.com/static/rss-feed"
NO_REDISTRIBUTION = "NONE: owner-only display with a link to the source; never republished"
RETENTION = {"days": 90, "basis": "the news store window (AIAD_NEWS_RETENTION_DAYS, default 90); a named company's "
                                  "results or corporate action kept longer as evidence (aiad.news.retention)"}


def _licence(status: str, attribution: str, note: str) -> dict:
    return {"status": status, "content": "METADATA_AND_LINK", "attribution": attribution, "note": note}


_NSE_LICENCE = _licence("UNCLEAR", "Source: NSE (nseindia.com)",
                        "The feed states no reuse terms; NSE website terms not yet reviewed. Metadata and link only.")
_RBI_LICENCE = _licence("RIGHTS_RESERVED", "Source: Reserve Bank of India (rbi.org.in)",
                        "Feed channel copyright: 'Copyright Reserve Bank of India. All Rights Reserved.' Title and link only.")
_SEBI_LICENCE = _licence("UNCLEAR", "Source: SEBI (sebi.gov.in)",
                         "The feed states no reuse terms; SEBI website policy not yet reviewed. Title and link only.")
_US_GOV = ("A US federal government work (17 U.S.C. 105); the site's own reuse page not yet reviewed. Title and link "
           "only.")


def _source(sid: str, name: str, kind: str, region: str, url: str, *, state: str = "ENABLED",
            classification: str = "OFFICIAL", cadence: int = 1800, max_items: int = 60, topic: str | None = None,
            licence: dict, verified: dict, **extra) -> dict:
    return {"id": sid, "name": name, "kind": kind, "tier": "OFFICIAL" if classification == "OFFICIAL" else classification,
            "classification": classification, "region": region, "state": state, "url": url, "cadence_seconds": cadence,
            "max_items": max_items, "naive_time_zone": "Asia/Kolkata" if region == "IN" else None,
            "default_topic": topic, "licence": licence, "retention": RETENTION, "redistribution": NO_REDISTRIBUTION,
            "verified": verified, **extra}


def _nse(sid: str, name: str, file: str, cadence: int, max_items: int, topic: str | None, returned: str) -> dict:
    return _source(sid, name, "EXCHANGE_FILING", "IN", f"https://nsearchives.nseindia.com/content/RSS/{file}",
                   cadence=cadence, max_items=max_items, topic=topic, licence=_NSE_LICENCE, exchange="NSE",
                   verified={"checked_at": CHECKED, "http": 200, "index": NSE_INDEX, "returned": returned})


OFFICIAL_SOURCES: list[dict] = [
    _nse("nse-announcements", "NSE corporate announcements", "Online_announcements.xml", 900, 400, None,
         "RSS 2.0, ~1,300 items: title = company, link = filing PDF, description ends '|SUBJECT: <subject>', pubDate "
         "'14-Nov-2026 21:42:43' with no time zone (read as IST, flagged)"),
    _nse("nse-financial-results", "NSE financial results", "Financial_Results.xml", 900, 200, "RESULTS",
         "RSS 2.0: title = company, description = period / audited / consolidated fields, pubDate with no time zone"),
    _nse("nse-board-meetings", "NSE board meetings", "Board_Meetings.xml", 1800, 200, "BOARD_MEETING",
         "RSS 2.0 board meeting intimations, pubDate with no time zone"),
    _nse("nse-corporate-actions", "NSE corporate actions", "Corporate_action.xml", 1800, 200, "CORPORATE_ACTION",
         "RSS 2.0 corporate actions (dividend, split, record date), pubDate with no time zone"),
    _nse("nse-insider-trading", "NSE insider trading disclosures", "Insider_Trading.xml", 1800, 200, "INSIDER_TRADING",
         "RSS 2.0 insider trading disclosures, pubDate with no time zone"),
    # ---- company research intake (audit 2026-11-16 section 3: BSE and company IR missing; owner 16 Nov "scraping
    # allowed", politely). Both are read by core's filing intake (core/fundamentals/intake.py: its own switch, daily
    # request cap, robots check; a refusal disables the source). Held here: this collector never fetches them. ----
    # T-4051 (17 Nov 2026 ~20:00 IST, one plain read with this collector's client name): BSE publishes its own RSS of
    # every corporate announcement, https://www.bseindia.com/data/xml/announcements.xml (channel "BSE - Latest Corporate
    # Announcements", channel link https://www.bseindia.com/corporates/ann.html): HTTP 200, application/rss+xml, 2.9 MB,
    # 8,618 items of the day. The JSON list core's filing intake asked (api.bseindia.com) answers HTTP 403 "Access
    # Denied" even to robots.txt: a refusal, never worked around. Held VERIFIED, not read: the items need the BSE reader
    # (subject in <description>, "(scripcode)" after the company, pubDate with no zone, lastBuildDate labelled GMT but in
    # IST) and a same-filing match with NSE's feed, or every dual-listed company's filing shows twice (ticket proposed).
    # T-4067 (BSE's own pages, read 19 Nov 2026 09:15 IST). The official feed: BSE's RSS page
    # https://www.bseindia.com/rss-feed ("BSE RSS Feeds": "Subscribe to BSE RSS feeds to receive real-time content
    # directly in your preferred feed reader or browser"; "updated as soon as new information is published") links
    # "Corporate Announcements RSS" to /data/xml/announcements.aspx (HTTP 200, application/rss+xml, the day's items
    # so far: 990 at 09:14 IST); its other feeds: Notices, Corporate Actions, Voting Results, Annual Reports, Board
    # Meetings, Insider Trading, Financial Results, Shareholding patterns, Media Releases. The terms: BSE's Terms of Use
    # (https://www.bseindia.com/ footer > Website Policies > Terms of Use) say "You should not conduct any systematic or
    # automated data collection activities (including scraping, data mining, data extraction and data harvesting) on or
    # in relation to our website without our express written consent", list "Aggregate, copy or duplicate in any manner
    # any of the content or information available from the Site" as a prohibited use, and allow the site "for
    # non-commercial purposes only"; BSE's Disclaimer (https://www.bseindia.com/static/about/disclaimer) prohibits
    # "any reproduction, redistribution or transmission" of its information. A feed reader that shows the feed is what
    # the RSS page offers; storing, joining and reading the items by machine is not clearly covered, so the source is
    # held in LICENSING_REVIEW (never fetched) until the owner decides or BSE consents in writing (D-004).
    # OWNER DECISION 19 Nov 2026 (evening), T-4067: YES, read it as a personal feed reader, the owner deciding it KNOWING
    # that BSE's Terms of Use forbid automated collection without BSE's express written consent. So the state is ENABLED
    # on the owner's say, not on BSE's consent, and it stays inside what a feed reader shows: owner-only display (never
    # served to a viewer: aiad.news.store.page), the company, time, link and BSE's one-line subject only (no body text, no
    # PDF read), no redistribution, one read per 15 minutes at most, an honest client name, a long back-off on a refusal
    # or a rate limit. If BSE objects or consents in writing, change `state` here (DISABLED) and nothing else.
    # Read once 19 Nov 2026 16:53 IST with that client name: HTTP 200, application/rss+xml, gzip 160 KB (2.9 MB
    # unpacked), 8,799 items of the day newest first, no ETag and no Last-Modified header (Cache-Control private,
    # max-age=60), so a conditional GET has nothing to send until BSE adds one (the reader sends one the moment an
    # answer carries one).
    _source("bse-announcements", "BSE corporate announcements", "EXCHANGE_FILING", "IN",
            "https://www.bseindia.com/data/xml/announcements.aspx", cadence=900, max_items=3000, reader="bse",
            exchange="BSE", label="BSE", owner_only=True, timeout_seconds=30, gzip=True,
            user_agent="MarketMind-FeedReader/1.0 (personal, non-commercial feed reader; owner-only display)",
            incremental=True, ask_once=True, refused_hold_seconds=4 * 3600, rate_limited_hold_seconds=3600,
            owner_decision={"date": "2026-11-19", "ticket": "T-4067", "decision": "YES: read BSE's corporate "
                            "announcements feed as a personal feed reader, owner-only display, title and link only, no "
                            "redistribution, knowing BSE's Terms of Use forbid automated collection without its "
                            "express written consent"},
            licence=_licence("OWNER_DECISION", "Source: BSE (bseindia.com)",
                             "BSE's Terms of Use forbid automated data collection and aggregating or copying its "
                             "content without its written consent; the owner decided on 19 Nov 2026 to read the feed "
                             "anyway as a personal feed reader. Metadata and link only, owner-only display, no "
                             "redistribution."),
            verified={"checked_at": "2026-11-19T16:53:00+05:30", "http": 200, "index": "https://www.bseindia.com/rss-feed",
                      "returned": "RSS 2.0, 8,799 items of the day so far (gzip 160 KB, 2.9 MB unpacked): "
                      "title 'BASF India Ltd (500042)', link = the filing PDF (xml-data/corpfiling/AttachLive), "
                      "scripcode, description = the filer's one-line subject ('.' for fund lines), pubDate "
                      "'19-Nov-2026 16:52:48' with no time zone (IST), lastBuildDate labelled GMT but in IST"}),
    _source("company-ir", "Company investor-relations pages (one per company)", "COMPANY_DISCLOSURE", "IN",
            "https://per-company.invalid/", state="DISCOVERED", cadence=86400, max_items=20, per_company=True,
            licence=_licence("UNREVIEWED", "Source: the company's own website",
                             "Each company's robots.txt is read before any fetch; terms per company not yet reviewed. "
                             "Facts and short quotes only."),
            verified={"checked_at": "2026-11-16T12:00:00+05:30", "http": None, "returned": "not one URL: each company's "
                      "page is listed in core config/fundamentals.yaml companies[].ir_page and fetched at most once a "
                      "day by core's filing intake"}),
    _source("rbi-press-releases", "RBI press releases", "REGULATOR", "IN", "https://www.rbi.org.in/pressreleases_rss.xml",
            licence=_RBI_LICENCE, verified={"checked_at": CHECKED, "http": 200, "returned": "RSS 2.0: CDATA title, HTML "
            "body in CDATA, link BS_PressReleaseDisplay.aspx?prid=..., pubDate 'Fri, 13 Nov 2026 17:50:00' with no time zone"}),
    _source("rbi-notifications", "RBI notifications", "REGULATOR", "IN", "https://www.rbi.org.in/notifications_rss.xml",
            topic="REGULATOR_CIRCULAR", licence=_RBI_LICENCE,
            verified={"checked_at": CHECKED, "http": 200, "returned": "RSS 2.0 notifications and circulars, HTML in CDATA"}),
    _source("sebi-updates", "SEBI updates", "REGULATOR", "IN", "https://www.sebi.gov.in/sebirss.xml", licence=_SEBI_LICENCE,
            verified={"checked_at": CHECKED, "http": 200, "returned": "RSS 2.0 orders, circulars, press releases; an item's "
                      "pubDate is a day only ('13 Nov, 2026 +0530'): its time within the day is kept as unknown"}),
    # ---- T-3611: central banks, statistics offices, government, one aggregator ----
    _source("fed-press-all", "Federal Reserve press releases", "CENTRAL_BANK", "US",
            "https://www.federalreserve.gov/feeds/press_all.xml",
            licence=_licence("UNREVIEWED", "Source: Board of Governors of the Federal Reserve System (federalreserve.gov)", _US_GOV),
            verified={"checked_at": CHECKED_2, "http": 200, "returned": "RSS 2.0, 20 items: CDATA link, category, pubDate "
                      "'Fri, 13 Nov 2026 21:15:00 GMT'; the FOMC decision is titled 'Federal Reserve issues FOMC statement'"}),
    _source("ecb-press", "ECB press releases and speeches", "CENTRAL_BANK", "EU", "https://www.ecb.europa.eu/rss/press.html",
            licence=_licence("RIGHTS_STATED", "Source: European Central Bank (ecb.europa.eu)",
                             "Feed channel: 'Copyright 2026, European Central Bank'; the ECB reuse policy not yet "
                             "reviewed. Title and link only."),
            verified={"checked_at": CHECKED_2, "http": 200, "returned": "RSS 2.0, 15 items: title, link, pubDate "
                      "'Fri, 13 Nov 2026 08:20:00 +0100' (press releases, speeches, interviews)"}),
    _source("eia-press", "US EIA press releases", "STATISTICS", "US", "https://www.eia.gov/rss/press_rss.xml",
            cadence=3600, link_base="https://www.eia.gov",
            licence=_licence("UNREVIEWED", "Source: U.S. Energy Information Administration (eia.gov)", _US_GOV),
            verified={"checked_at": CHECKED_2, "http": 200, "returned": "RSS 2.0, 13 items: relative links "
                      "('/pressroom/releases/press594.php'), pubDate 'Tue, 10 Nov 2026 12:00:00 EST'. The Weekly "
                      "Petroleum Status Report is not in this feed: its schedule is core market_events eia_wpsr"}),
    _source("pib-press", "PIB press releases (all ministries)", "GOVERNMENT", "IN",
            "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3", state="VERIFIED",
            licence=_licence("RIGHTS_RESERVED", "Source: Press Information Bureau (pib.gov.in)",
                             "Feed channel: 'Copyright 2009 - 2020 . All rights reserved.' Title and link only."),
            verified={"checked_at": CHECKED_2, "http": 200, "returned": "RSS 2.0, 20 items of title and link only (no "
                      "pubDate); Lang=1 and Lang=2 both returned the same Hindi titles to a plain reader. Held: no "
                      "English feed and no publish time found; enable once one is"}),
    _source("mospi-press", "MoSPI press releases", "STATISTICS", "IN", "https://www.mospi.gov.in/press-release",
            state="DISCOVERED", licence=_licence("UNREVIEWED", "Source: Ministry of Statistics and Programme "
                                                 "Implementation (mospi.gov.in)", "Not reviewed: no feed found."),
            verified={"checked_at": CHECKED_2, "http": 200, "returned": "a 2.6 KB page that builds itself in the "
                      "browser (script only, no feed, no items). Held. The release dates stay in core "
                      "config/event_calendar.yaml from the MoSPI advance release calendar"}),
    _source("gdelt-doc", "GDELT DOC 2.0 article list (India)", "AGGREGATOR", "GLOBAL",
            "https://api.gdeltproject.org/api/v2/doc/doc?query=sourcecountry:IN%20(economy%20OR%20markets)&mode=artlist"
            "&format=json&maxrecords=75&sort=datedesc", state="DISCOVERED", classification="AGGREGATOR", cadence=3600,
            max_items=75, reader="gdelt",
            licence=_licence("UNREVIEWED", "Index: The GDELT Project (gdeltproject.org); each article belongs to its "
                             "publisher", "GDELT terms not reviewed; the article text is the publisher's. Title, "
                             "domain, seen time and link only."),
            verified={"checked_at": CHECKED_2, "http": 429, "returned": "HTTP 429 Too Many Requests on the one check "
                      "(query '\"Reserve Bank of India\"', artlist, JSON). "
                      "Held, never fetched; the reader (aiad.news.official.parse_gdelt) is built and tested on a fixture"}),
]
