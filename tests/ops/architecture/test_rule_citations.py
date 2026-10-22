"""T-1239 (owner 22 Oct 2026: "no assumptions, every information must be verified with reliable resources"; D-004:
market rules from primary sources with URL and date).

1. mia/config/settings_registry.yaml: a TRADING_RULE or SAFETY_LIMIT row with status VALIDATED carries
   evidence: [{url, title, retrieved: YYYY-MM-DD}] whose URL host is on PRIMARY_HOSTS. A row without such evidence is
   not VALIDATED: it is UNVALIDATED / UNCALIBRATED (or DECISION_PENDING / NOT_APPLICABLE), and then its enforcement is
   ADVISORY or the rule fails closed (D-006: personal limits are advisory, never gates).
2. mia/config/strategies.yaml: a strategy class with status VALIDATED needs citation_verified: true and the same
   evidence entries.
3. Any `evidence` written on a registry row is well-formed, whatever the status.

The rows that were VALIDATED without a citation on 22 Oct are UNCITED_VALIDATED below: a shrink-only list (T-1240
re-verifies each one from a primary source, or moves it to UNVALIDATED / UNCALIBRATED with an owner-visible reason).
They were NOT silently downgraded. Never add a row to this list: cite it or do not call it VALIDATED."""
from __future__ import annotations

import datetime as dt
import re
from urllib.parse import urlsplit

import pytest
import yaml

from .index import ROOT

REGISTRY = ROOT / "mia" / "config" / "settings_registry.yaml"
STRATEGIES = ROOT / "mia" / "config" / "strategies.yaml"
RULE_CLASSES = {"TRADING_RULE", "SAFETY_LIMIT"}
# Primary sources: the regulator, the exchanges, the broker's own docs, RBI (policy rates), and DOI / journal hosts for
# research. A blog, forum, summary site or a person's statement is not a primary source.
PRIMARY_HOSTS = ("sebi.gov.in", "nseindia.com", "nsearchives.nseindia.com", "kite.trade", "zerodha.com",
                 "bseindia.com", "rbi.org.in", "doi.org", "ssrn.com", "jstor.org", "sciencedirect.com",
                 "onlinelibrary.wiley.com", "academic.oup.com", "emerald.com", "tandfonline.com", "springer.com",
                 "link.springer.com")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# 22 Oct 2026: VALIDATED trading / safety rows without a primary-source citation. Shrink-only (T-1240).
UNCITED_VALIDATED: set[str] = set()   # emptied by T-1240 (22 Oct 2026): every row cited or reclassified


def primary_host(url: str) -> bool:
    parts = urlsplit(str(url))
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(host == h or host.endswith("." + h) for h in PRIMARY_HOSTS)


def evidence_problems(evidence, today: dt.date | None = None) -> list[str]:
    today = today or dt.date.today()
    if not isinstance(evidence, list) or not evidence:
        return ["evidence missing (a list of {url, title, retrieved})"]
    problems = []
    for item in evidence:
        if not isinstance(item, dict):
            problems.append(f"evidence entry {item!r} is text, not {{url, title, retrieved}}")
            continue
        if not primary_host(item.get("url", "")):
            problems.append(f"{item.get('url')!r} is not an https primary source ({', '.join(PRIMARY_HOSTS[:7])}, ...)")
        if not str(item.get("title") or "").strip():
            problems.append(f"{item.get('url')}: title missing")
        retrieved = str(item.get("retrieved") or "")
        try:
            day = dt.date.fromisoformat(retrieved) if DATE.match(retrieved) else None
        except ValueError:
            day = None
        if day is None or day > today:
            problems.append(f"{item.get('url')}: retrieved {retrieved!r} is not a past YYYY-MM-DD date")
    return problems


def registry_citation_problems(rows: list[dict], uncited: set[str]) -> list[str]:
    problems = []
    for row in rows:
        rid = row.get("id", "?")
        if "evidence" in row:
            problems += [f"{rid}: {p}" for p in evidence_problems(row["evidence"])]
        if row.get("risk_class") not in RULE_CLASSES or row.get("status") != "VALIDATED":
            continue
        if rid in uncited:
            continue
        if "evidence" not in row:
            problems.append(f"{rid}: VALIDATED {row.get('risk_class')} without evidence: cite a primary source or "
                            "set status UNVALIDATED / UNCALIBRATED (ADVISORY, or the rule fails closed)")
    return problems


def strategy_citation_problems(classes: dict) -> list[str]:
    problems = []
    for name, spec in (classes or {}).items():
        if spec.get("status") != "VALIDATED" and spec.get("citation_verified") is not True:
            continue
        if spec.get("citation_verified") is not True:
            problems.append(f"{name}: VALIDATED needs citation_verified: true")
        problems += [f"{name}: {p}" for p in evidence_problems(spec.get("evidence"))]
    return problems


@pytest.fixture(scope="module")
def rows():
    return yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))["settings"]


def test_validated_trading_and_safety_rules_cite_a_primary_source(rows):
    problems = registry_citation_problems(rows, UNCITED_VALIDATED)
    assert not problems, "\n".join(problems)


def test_the_uncited_list_only_shrinks(rows):
    by_id = {r["id"]: r for r in rows}
    stale = sorted(rid for rid in UNCITED_VALIDATED if rid not in by_id or by_id[rid].get("status") != "VALIDATED"
                   or by_id[rid].get("risk_class") not in RULE_CLASSES or "evidence" in by_id[rid])
    assert not stale, f"cited or no longer VALIDATED: delete from UNCITED_VALIDATED (T-1240): {stale}"
    assert len(UNCITED_VALIDATED) <= 29, "the uncited list never grows (22 Oct: 29 rows)"


def test_validated_strategy_classes_are_cited():
    data = yaml.safe_load(STRATEGIES.read_text(encoding="utf-8"))
    assert data.get("classes"), "strategies.yaml has no classes"
    problems = strategy_citation_problems(data["classes"])
    assert not problems, "\n".join(problems)


def test_the_checker_catches_an_uncited_or_badly_cited_rule():
    row = {"id": "rules.planted", "risk_class": "TRADING_RULE", "status": "VALIDATED"}
    assert registry_citation_problems([row], set())
    row["evidence"] = [{"url": "https://www.example-blog.com/stt", "title": "STT", "retrieved": "2026-10-01"}]
    assert any("not an https primary source" in p for p in registry_citation_problems([row], set()))
    row["evidence"] = [{"url": "https://nsearchives.nseindia.com/content/circulars/FATAX73524.pdf",
                        "title": "NSE circular", "retrieved": "2999-01-01"}]
    assert any("past YYYY-MM-DD" in p for p in registry_citation_problems([row], set()))
    row["evidence"][0]["retrieved"] = "2026-10-09"
    assert registry_citation_problems([row], set()) == []
    advisory = {"id": "rules.p2", "risk_class": "TRADING_RULE", "status": "UNVALIDATED", "enforcement": "ADVISORY"}
    assert registry_citation_problems([advisory], set()) == []
    assert strategy_citation_problems({"S9": {"status": "VALIDATED", "evidence": ["Some (2020), Journal"]}})
    assert primary_host("https://www.sebi.gov.in/legal/circulars/x.html") and not primary_host("http://sebi.gov.in/")
    assert not primary_host("https://sebi.gov.in.evil.example/")
