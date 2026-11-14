"""T-3609: the official news source list (exchange filings, regulators): THE config of those feeds, kept as Python so the
installed ai package carries it (setuptools ships .py files only).

state: DISCOVERED | VERIFIED | APPROVED | ENABLED | DEGRADED | DISABLED | LICENSING_REVIEW; only ENABLED is fetched.
licence.content METADATA_AND_LINK: title, filing subject, dates and the link only (never the body) while reuse rights
are unclear. Each URL was read once by a plain RSS reader (no other user agent, no bypass) on 14 Nov 2026 ~21:45 IST;
`verified` records what it returned.
"""
from __future__ import annotations

STATES = ("DISCOVERED", "VERIFIED", "APPROVED", "ENABLED", "DEGRADED", "DISABLED", "LICENSING_REVIEW")
CHECKED = "2026-11-14T21:45:00+05:30"
NSE_INDEX = "https://www.nseindia.com/static/rss-feed"

_NSE_LICENCE = {"status": "UNCLEAR", "content": "METADATA_AND_LINK", "attribution": "Source: NSE (nseindia.com)",
                "note": "The feed states no reuse terms; NSE website terms not yet reviewed. Metadata and link only."}
_RBI_LICENCE = {"status": "RIGHTS_RESERVED", "content": "METADATA_AND_LINK",
                "attribution": "Source: Reserve Bank of India (rbi.org.in)",
                "note": "Feed channel copyright: 'Copyright Reserve Bank of India. All Rights Reserved.' Title and link only."}
_SEBI_LICENCE = {"status": "UNCLEAR", "content": "METADATA_AND_LINK", "attribution": "Source: SEBI (sebi.gov.in)",
                 "note": "The feed states no reuse terms; SEBI website policy not yet reviewed. Title and link only."}


def _nse(sid: str, name: str, file: str, cadence: int, max_items: int, topic: str | None, returned: str) -> dict:
    return {"id": sid, "name": name, "kind": "EXCHANGE_FILING", "tier": "OFFICIAL", "region": "IN", "state": "ENABLED",
            "url": f"https://nsearchives.nseindia.com/content/RSS/{file}", "cadence_seconds": cadence,
            "max_items": max_items, "naive_time_zone": "Asia/Kolkata", "default_topic": topic, "licence": _NSE_LICENCE,
            "verified": {"checked_at": CHECKED, "http": 200, "index": NSE_INDEX, "returned": returned}}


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
    {"id": "rbi-press-releases", "name": "RBI press releases", "kind": "REGULATOR", "tier": "OFFICIAL", "region": "IN",
     "state": "ENABLED", "url": "https://www.rbi.org.in/pressreleases_rss.xml", "cadence_seconds": 1800, "max_items": 60,
     "naive_time_zone": "Asia/Kolkata", "default_topic": None, "licence": _RBI_LICENCE,
     "verified": {"checked_at": CHECKED, "http": 200, "returned": "RSS 2.0: CDATA title, HTML body in CDATA, link "
                  "BS_PressReleaseDisplay.aspx?prid=..., pubDate 'Fri, 13 Nov 2026 17:50:00' with no time zone"}},
    {"id": "rbi-notifications", "name": "RBI notifications", "kind": "REGULATOR", "tier": "OFFICIAL", "region": "IN",
     "state": "ENABLED", "url": "https://www.rbi.org.in/notifications_rss.xml", "cadence_seconds": 1800, "max_items": 60,
     "naive_time_zone": "Asia/Kolkata", "default_topic": "REGULATOR_CIRCULAR", "licence": _RBI_LICENCE,
     "verified": {"checked_at": CHECKED, "http": 200, "returned": "RSS 2.0 notifications and circulars, HTML in CDATA"}},
    {"id": "sebi-updates", "name": "SEBI updates", "kind": "REGULATOR", "tier": "OFFICIAL", "region": "IN",
     "state": "ENABLED", "url": "https://www.sebi.gov.in/sebirss.xml", "cadence_seconds": 1800, "max_items": 60,
     "naive_time_zone": "Asia/Kolkata", "default_topic": None, "licence": _SEBI_LICENCE,
     "verified": {"checked_at": CHECKED, "http": 200, "returned": "RSS 2.0 orders, circulars, press releases; an item's "
                  "pubDate is a day only ('13 Nov, 2026 +0530'): its time within the day is kept as unknown"}},
]
