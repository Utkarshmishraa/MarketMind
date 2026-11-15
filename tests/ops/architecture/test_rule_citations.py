"""T-1239 (owner 22 Oct 2026: "no assumptions, every information must be verified with reliable resources"; D-004:
market rules from primary sources with URL and date).

1. core/config/settings_registry.yaml: a TRADING_RULE or SAFETY_LIMIT row with status VALIDATED carries
   evidence: [{url, title, retrieved: YYYY-MM-DD}] whose URL host is on PRIMARY_HOSTS. A row without such evidence is
   not VALIDATED: it is UNVALIDATED / UNCALIBRATED (or DECISION_PENDING / NOT_APPLICABLE), and then its enforcement is
   ADVISORY or the rule fails closed (D-006: personal limits are advisory, never gates).
2. core/config/strategies.yaml: a strategy class with status VALIDATED needs citation_verified: true and the same
   evidence entries.
3. Any `evidence` written on a registry row is well-formed, whatever the status.
3b. T-3010 (owner decision 6 Nov 2026 05:30 IST): a value fitted on our own recorded data is not a primary source, so it
   is never VALIDATED; it may be VALIDATED_BY_FIT, and then (settings row or code constant) it carries `fit_evidence`
   that ideas.settings_overview.fit_evidence_problems accepts: the committed pre-registration and its sha256, the
   report, the holdout_spent.jsonl row of the one holdout read, the sessions, the fitted value and the fit date.
4. T-1548: core/config/session_schedule.yaml (eras and special sessions) and core/config/market_calendar.json, which the
   registry excludes as exchange data, carry primary-source URLs / evidence too, and a future special session that no
   reader serves stays pending (fail closed).

The rows that were VALIDATED without a citation on 22 Oct are UNCITED_VALIDATED below: a shrink-only list (T-1240
re-verifies each one from a primary source, or moves it to UNVALIDATED / UNCALIBRATED with an owner-visible reason).
They were NOT silently downgraded. Never add a row to this list: cite it or do not call it VALIDATED."""
from __future__ import annotations

import datetime as dt
import json
import re
from urllib.parse import urlsplit

import pytest
import yaml

from .index import ROOT

REGISTRY = ROOT / "core" / "config" / "settings_registry.yaml"
STRATEGIES = ROOT / "core" / "config" / "strategies.yaml"
SCHEDULE = ROOT / "core" / "config" / "session_schedule.yaml"      # T-1548: exchange session data, outside the registry
CALENDAR = ROOT / "core" / "config" / "market_calendar.json"
RULE_CLASSES = {"TRADING_RULE", "SAFETY_LIMIT"}
# Primary sources: the regulator, the exchanges, the broker's own docs, RBI (policy rates), and DOI / journal hosts for
# research. A blog, forum, summary site or a person's statement is not a primary source.
# T-2786: nseix.com is NSE IX (NSE International Exchange, GIFT City), the exchange of GIFT NIFTY: its own circulars.
# T-3621: the GST tax authorities (CBIC, which issues the CGST rate notifications, and the GST Council secretariat,
# constitutional body under Art. 279A, which hosts the notification texts) for the GST rate on charges.
PRIMARY_HOSTS = ("sebi.gov.in", "nseindia.com", "nsearchives.nseindia.com", "nseix.com", "kite.trade", "zerodha.com",
                 "bseindia.com", "rbi.org.in", "cbic.gov.in", "cbic-gst.gov.in", "gstcouncil.gov.in", "doi.org", "ssrn.com", "jstor.org", "sciencedirect.com",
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


def _settings_overview():
    import sys
    if str(ROOT / "core") not in sys.path:
        sys.path.insert(0, str(ROOT / "core"))
    from ideas import settings_overview
    return settings_overview


def fit_problems(registry: dict, check) -> list[str]:
    """T-3010: every VALIDATED_BY_FIT row (settings and code constants) has fit evidence ``check`` accepts; a row with
    fit_evidence but another status is reported too (``check``: settings_overview.fit_evidence_problems)."""
    problems = []
    for row in registry.get("settings") or []:
        if row.get("status") == "VALIDATED_BY_FIT" or "fit_evidence" in row:
            problems += [f"{row.get('id')}: {p}" for p in check(row.get("fit_evidence"), row.get("default"),
                                                                status=row.get("status"))]
    for row in (registry.get("code_constants") or {}).get("constants") or []:
        if row.get("status") == "VALIDATED_BY_FIT" or "fit_evidence" in row:
            problems += [f"{row.get('file')} {row.get('name')}: {p}"
                         for p in check(row.get("fit_evidence"), row.get("value"), status=row.get("status"))]
    return problems


def test_validated_by_fit_rows_carry_well_formed_fit_evidence():
    registry = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))
    problems = fit_problems(registry, _settings_overview().fit_evidence_problems)
    assert not problems, "\n".join(problems)
    assert any(r.get("status") == "VALIDATED_BY_FIT" for r in registry["code_constants"]["constants"]), \
        "T-3010: the volume pace exponent is VALIDATED_BY_FIT"


def test_the_fit_checker_fails_closed_on_bad_fit_evidence():
    check = _settings_overview().fit_evidence_problems
    good = {"prereg": "core/backtest/studies/t1023_calibration_fits_preregistration.json",
            "prereg_sha256": "d83c83d656f649e327c852801c92bd6149273cd994e0fbd4f4ba2df55e036dd7",
            "report": "local-data/reviews/2026-11-06-calibration-fits.txt", "holdout_digest": "d83c83d656f649e3",
            "sessions": {"development": 1858, "holdout": 621}, "value": 0.87, "fit_date": "2026-11-06"}
    registry = {"code_constants": {"constants": [{"file": "f.py", "name": "X", "status": "VALIDATED_BY_FIT",
                                                  "value": 0.87, "fit_evidence": good}]}}
    assert fit_problems(registry, check) == []
    for key, bad, needle in [("prereg_sha256", "0" * 64, "does not hash"), ("holdout_digest", "d83c83d656f649e4", "holdout"),
                             ("value", 0.7, "not the row's value"), ("fit_date", "2999-01-01", "fit_date"),
                             ("sessions", {"development": 10}, "sessions"), ("report", "", "report"),
                             ("prereg", "core/backtest/studies/missing.json", "not a file")]:
        registry["code_constants"]["constants"][0]["fit_evidence"] = {**good, key: bad}
        assert any(needle in p for p in fit_problems(registry, check)), key
    registry["code_constants"]["constants"][0].pop("fit_evidence")
    assert any("needs fit_evidence" in p for p in fit_problems(registry, check))
    registry["code_constants"]["constants"][0].update(status="UNCALIBRATED", fit_evidence=good)
    assert any("only a VALIDATED_BY_FIT row" in p for p in fit_problems(registry, check))


def test_validated_strategy_classes_are_cited():
    data = yaml.safe_load(STRATEGIES.read_text(encoding="utf-8"))
    assert data.get("classes"), "strategies.yaml has no classes"
    problems = strategy_citation_problems(data["classes"])
    assert not problems, "\n".join(problems)


def _past_date(value) -> bool:
    text = str(value or "")
    try:
        return bool(DATE.match(text)) and dt.date.fromisoformat(text) <= dt.date.today()
    except ValueError:
        return False


def calendar_citation_problems(cal: dict) -> list[str]:
    """T-1548: market_calendar.json (the NSE holiday list every service reads) carries checked citations: its sources
    are https primary-source URLs, `evidence` is well-formed and verified_on is a past date. Special-session timings
    and their citations live in session_schedule.yaml (one place), checked by schedule_citation_problems."""
    problems = [f"calendar: {p}" for p in evidence_problems(cal.get("evidence"))]
    sources = cal.get("sources") or []
    if not sources:
        problems.append("calendar: sources missing")
    problems += [f"calendar: source {u!r} is not an https primary source" for u in sources if not primary_host(u)]
    if not _past_date(cal.get("verified_on")):
        problems.append(f"calendar: verified_on {cal.get('verified_on')!r} is not a past YYYY-MM-DD date")
    return problems


def schedule_citation_problems(raw: dict, pending: set[str], unserved: dict) -> list[str]:
    """T-1548: session_schedule.yaml (excluded from the settings registry as exchange data) carries checked citations:
    every era names https primary-source URLs and a past verified_on; every special session has well-formed evidence
    and (T-1613) is served by core/shared/session.py: a listed row the reader rejects would silently keep a real session
    closed, so it fails here (``unserved``: shared.session's ``special_problems``). The calendar keeps only days with no notified timings."""
    problems = []
    for era in raw.get("eras") or []:
        eid = era.get("id", "?")
        sources = era.get("sources") or []
        if not sources:
            problems.append(f"era {eid}: sources missing")
        problems += [f"era {eid}: source {u!r} is not an https primary source" for u in sources if not primary_host(u)]
        if not _past_date(era.get("verified_on")):
            problems.append(f"era {eid}: verified_on {era.get('verified_on')!r} is not a past YYYY-MM-DD date")
    for s in raw.get("special_sessions") or []:
        sid = s.get("id", "?")
        problems += [f"special session {sid}: {p}" for p in evidence_problems(s.get("evidence"))]
        if not _past_date(s.get("verified_on")):
            problems.append(f"special session {sid}: verified_on {s.get('verified_on')!r} is not a past date")
        day = str(s.get("date") or "")
        if day in pending:
            problems.append(f"special session {sid}: {day} has cited timings, remove it from the calendar's "
                            "special_sessions_pending_times")
    problems += [f"special session on {d}: not served by shared.session ({why})" for d, why in sorted(unserved.items())]
    return problems


def _schedule_raw() -> dict:
    return yaml.safe_load(SCHEDULE.read_text(encoding="utf-8"))


def _calendar() -> dict:
    return json.loads(CALENDAR.read_text(encoding="utf-8"))


def _market_schedule():
    import sys
    if str(ROOT / "core") not in sys.path:
        sys.path.insert(0, str(ROOT / "core"))
    import shared.session
    return shared.session


def test_market_calendar_cites_primary_sources():
    problems = calendar_citation_problems(_calendar())
    assert not problems, "\n".join(problems)


def test_session_schedule_cites_primary_sources():
    problems = schedule_citation_problems(_schedule_raw(), set(_calendar().get("special_sessions_pending_times") or []),
                                          _market_schedule().load(SCHEDULE, CALENDAR).special_problems)
    assert not problems, "\n".join(problems)


def test_the_schedule_reader_still_parses_the_file_with_special_sessions():
    """The special_sessions block must not break core/shared/session.py's small YAML reader (an unparsable file makes
    every day UNVERIFIED): its subset parse equals PyYAML's, the file loads without errors, and a normal day is open."""
    ms = _market_schedule()
    assert ms.parse_yaml_subset(SCHEDULE.read_text(encoding="utf-8"))["special_sessions"] == \
        _schedule_raw()["special_sessions"]
    sched = ms.load(SCHEDULE, CALENDAR)
    assert not sched.errors, sched.errors
    assert sched.day_state(dt.date(2026, 10, 23)) == ms.OPEN


def test_muhurat_2026_times_are_the_nse_circulars_and_the_day_is_served():
    """NSE/FAOP/76940 and NSE/CMTR/76941 (19 Oct 2026, read 24 Oct 2026). Served since T-1613: OPEN."""
    muhurat = {s["id"]: s for s in _schedule_raw()["special_sessions"]}["NSE-MUHURAT-2026"]
    seg = muhurat["segments"]
    assert muhurat["date"] == "2026-11-08"
    assert seg["FO"]["preopen_phases"] == {"order_entry": ["14:05", "14:10"], "limit_only": ["14:10", "14:15"],
                                           "random_close": ["14:13", "14:15"], "matching": ["14:15", "14:17"],
                                           "buffer": ["14:17", "14:20"]}
    assert seg["FO"]["continuous"] == ["14:20", "15:40"] and seg["FO"]["trade_modification_end"] == "15:50"
    assert seg["CM_CAS"]["continuous"] == ["14:20", "15:15"] and seg["CM_CAS"]["auction"] == ["15:15", "15:35"]
    assert seg["CM_CAS"]["auction_phases"]["limit_only_random_close"] == ["15:25", "15:30"]
    assert seg["CM_CAS"]["postclose"] == ["15:50", "16:00"]
    assert seg["CM_NONCAS"]["continuous"] == ["14:20", "15:30"]
    assert muhurat["session_span"] == ["14:05", "15:50"]
    assert "2026-11-08" not in _calendar()["special_sessions_pending_times"]
    ms = _market_schedule()
    assert ms.load(SCHEDULE, CALENDAR).day_state(dt.date(2026, 11, 8)) == ms.OPEN


def test_15_jan_2026_holiday_is_cited():
    """NSE/FAOP/72262 and NSE/CMTR/72260 (12 Jan 2026) add 15 Jan 2026 to the list of NSE/FAOP/71777."""
    cal = _calendar()
    assert "2026-01-15" in cal["holidays"]
    assert {"https://nsearchives.nseindia.com/content/circulars/FAOP72262.pdf",
            "https://nsearchives.nseindia.com/content/circulars/CMTR72260.pdf"} <= {e["url"] for e in cal["evidence"]}


def test_the_calendar_and_schedule_checkers_catch_bad_citations():
    good = {"url": "https://nsearchives.nseindia.com/content/circulars/FAOP76940.pdf", "title": "t",
            "retrieved": "2026-10-24"}
    problems = calendar_citation_problems({"sources": ["https://www.example-blog.com/holidays"],
                                           "verified_on": "2999-01-01", "evidence": [good]})
    assert any("not an https primary source" in p for p in problems)
    assert any("verified_on '2999-01-01'" in p for p in problems)
    assert any("evidence missing" in p for p in calendar_citation_problems({"sources": [good["url"]],
                                                                           "verified_on": "2026-10-24"}))
    raw = {"eras": [{"id": "E", "sources": [], "verified_on": "2999-01-01"}],
           "special_sessions": [{"id": "S", "date": "2999-11-08", "verified_on": "2026-10-24",
                                 "evidence": [{"url": "https://blog.example/x", "title": "", "retrieved": "x"}]}]}
    problems = schedule_citation_problems(raw, {"2999-11-08"}, {"2999-11-08": "session_span does not match"})
    for needle in ("sources missing", "verified_on '2999-01-01'", "not an https primary source", "title missing",
                   "not served by shared.session (session_span", "remove it from the calendar"):
        assert any(needle in p for p in problems), needle
    ok = {"eras": [{"id": "E", "sources": [good["url"]], "verified_on": "2026-10-24"}],
          "special_sessions": [{"id": "S", "date": "2999-11-08", "verified_on": "2026-10-24", "evidence": [good]}]}
    assert schedule_citation_problems(ok, set(), {}) == []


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
