"""T-3609: the topic of an official filing or regulator item from its subject line: a fixed, ordered rule table, no model.

The first rule whose pattern matches the lower-cased subject wins; nothing matched = the source's default topic, else
OTHER. TAXONOMY_VERSION names this table: a changed table is a new classification version (aiad.news.history keeps
every version with the time it became available). Subjects were taken from NSE's announcements feed of 14 Nov 2026
(Outcome of Board Meeting, Declaration of NAV, Copy of Newspaper Publication, ...). A topic says what kind of filing it
is, never what it means for a price.
"""
from __future__ import annotations

import re

TAXONOMY_VERSION = "filing-topics.v1"

# Routine filings (fund NAVs, newspaper copies, compliance certificates): stored and readable, but not market news, so
# the News page leaves them out (aiad.news.grouping.is_not_news counts them).
ROUTINE = frozenset({"NAV", "NEWSPAPER_PUBLICATION", "COMPLIANCE_ROUTINE"})

RULES: tuple[tuple[str, str, str], ...] = (
    # (rule id, topic, pattern)
    ("nav", "NAV", r"\bdeclaration of nav\b|\bnet asset value\b"),
    ("newspaper", "NEWSPAPER_PUBLICATION", r"newspaper (publication|advertisement)"),
    ("insolvency", "INSOLVENCY", r"insolvency|liquidation|\bcirp\b|\bnclt\b"),
    ("insider", "INSIDER_TRADING", r"insider trading|\bsast\b|regulation 7\(2\)|encumbrance"),
    ("buyback", "BUYBACK", r"buy ?back"),
    ("dividend", "CORPORATE_ACTION", r"dividend|record date|book closure|bonus|stock split|sub-division|rights issue"),
    ("results", "RESULTS", r"financial results?|limited review|integrated filing- ?financial|results? updates?"),
    ("board-outcome", "BOARD_MEETING", r"outcome of board meeting|board meeting"),
    ("acquisition", "ACQUISITION_MERGER", r"acquisition|amalgamation|merger|demerger|scheme of arrangement|divest"),
    ("orders", "ORDER_WIN", r"bagging|receiving of orders|order win|contracts? (won|awarded)"),
    ("auditor", "AUDITOR_CHANGE", r"(change in|resignation of|appointment of)( the)?( statutory| secretarial| internal)? "
                                  r"auditors?\b"),
    ("management", "MANAGEMENT_CHANGE", r"directors?|\bkmp\b|\bsmp\b|change in management|appointment|resignation"),
    ("rating", "CREDIT_RATING", r"credit rating|\brating\b"),
    ("funds", "FUND_RAISING", r"fund rais|preferential|qualified institutions placement|\bqip\b|allotment|"
                              r"issue proceeds|utili[sz]ation of funds|monitoring agency"),
    ("investor-meet", "INVESTOR_MEET", r"analyst|investor (meet|presentation)|con\. call|conference call|earnings call"),
    ("shareholding", "SHAREHOLDING", r"shareholding pattern|shareholders meeting|voting results|postal ballot|\bagm\b|\begm\b"),
    ("litigation", "LITIGATION", r"litigation|dispute|penalty|show cause"),
    ("press", "PRESS_RELEASE", r"press release|media release"),
    ("compliance", "COMPLIANCE_ROUTINE", r"regulation (51|52|74|23|32)|security cover|asset/liability|"
                                         r"statement of deviation|corporate governance|compliance certificate|"
                                         r"trading window|loss of share certificate|duplicate share"),
    ("sebi-order", "REGULATOR_ORDER", r"\border\b|adjudication|settlement order|recovery|remittance|enforcement"),
    ("circular", "REGULATOR_CIRCULAR", r"circular|master direction|notification|guidelines"),
    ("policy", "MONETARY_POLICY", r"monetary policy|repo rate|policy rate|\bmpc\b"),
    ("auction", "AUCTION", r"auction|treasury bills?|government securities|\bsgs\b|\bt-bills?\b"),
    ("general", "GENERAL_UPDATE", r"general updates?|^updates?$|clarification"),
)
_COMPILED = tuple((rid, topic, re.compile(pattern)) for rid, topic, pattern in RULES)
TOPICS = tuple(dict.fromkeys([topic for _, topic, _ in RULES] + ["OTHER"]))


def classify(subject: str, default_topic: str | None = None) -> dict:
    """{topic, rule, taxonomy_version} for one subject line (or a regulator item's title). Deterministic."""
    text = re.sub(r"\s+", " ", str(subject or "")).strip().lower()
    for rid, topic, pattern in _COMPILED:
        if text and pattern.search(text):
            return {"topic": topic, "rule": rid, "taxonomy_version": TAXONOMY_VERSION}
    if default_topic:
        return {"topic": default_topic, "rule": "source-default", "taxonomy_version": TAXONOMY_VERSION}
    return {"topic": "OTHER", "rule": "none", "taxonomy_version": TAXONOMY_VERSION}
