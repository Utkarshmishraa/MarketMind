"""T-3611 step 3 (market intelligence): event identity apart from article and story, versioned rule-based labels of
every article version (UNKNOWN is not NEUTRAL), and one entity resolver. Fixtures only (SIMULATED feeds in the shapes
NSE and a publisher deliver); no network. Each case failed before step 3: no event existed and media reports had no
labels at all."""
from __future__ import annotations

import sqlite3
from datetime import timedelta

import pytest

from aiad.news import entities, events, history, labels, sources
from tests.test_t3609_news_history_official import FILING, NSE, T0, WIRE, _nse, _run, _wire, conn  # noqa: F401

MAP = list(sources.STATIC_KEYWORD_MAP)


@pytest.fixture(autouse=True)
def _static_names(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_UNIVERSE_FILE", str(tmp_path / "no-universe.json"))   # the static list, fixed


def _items(c, at):
    return {i["title"]: i for i in history.known_before(c, at)["items"]}


def _label(title, lede="", *, topic=None, source_class="SECONDARY", aggregator=False, ambiguous=None):
    entity = entities.resolve(title, lede, MAP, ambiguous=ambiguous)
    return labels.classify(title=title, lede=lede, topic=topic, source_class=source_class, aggregator=aggregator,
                           entity=entity)


# ---- events ----

def test_two_sources_one_event_the_filing_leads_and_a_past_read_sees_it_developing(conn):
    report = "Reliance Industries board meeting today approves fund raising plan"
    _run(conn, {"direct-test": _wire(report, "Reliance board met.", "https://wire.test/ril")}, [WIRE], T0)
    _run(conn, {"nse-announcements": _nse(FILING)}, [NSE], T0 + timedelta(minutes=10))
    now = _items(conn, T0 + timedelta(minutes=10))
    wire, filing = now[report], now["Reliance Industries Limited: Outcome of Board Meeting"]
    assert wire["event"]["event_id"] == filing["event"]["event_id"] and wire["story_id"] != filing["story_id"]
    event = filing["event"]
    assert (event["status"], event["confidence"], event["subject"]) == ("CONFIRMED", "HIGH", "SYM:RELIANCE")
    assert event["lead_article_id"] == filing["article_id"]            # official beats the media report
    assert event["occurred_at"] == history.stamp(T0.replace(minute=42, second=43) - timedelta(hours=1))
    assert [e["role"] for e in event["evidence"]] == ["PRIMARY", "REPORT"]
    assert (wire["classification"]["labels"]["novelty"], filing["classification"]["labels"]["novelty"]) == ("NEW", "REPEAT")
    then = _items(conn, T0)[report]["event"]                          # before the filing was seen
    assert (then["status"], then["confidence"], len(then["evidence"])) == ("DEVELOPING", "LOW", 1)


def test_a_correction_links_to_the_event_and_never_overwrites_it(conn):
    _run(conn, {"nse-announcements": _nse(FILING)}, [NSE], T0)
    fix = ("Reliance Industries Limited", "https://nsearchives.nseindia.com/corporate/RELIANCE_2.pdf",
           "Corrigendum |SUBJECT: Corrigendum to Outcome of Board Meeting", "14-Nov-2026 22:00:00")
    _run(conn, {"nse-announcements": _nse(FILING, fix)}, [NSE], T0 + timedelta(hours=1))
    items = _items(conn, T0 + timedelta(hours=1))
    first, second = items["Reliance Industries Limited: Outcome of Board Meeting"], \
        items["Reliance Industries Limited: Corrigendum to Outcome of Board Meeting"]
    assert first["event"]["event_id"] == second["event"]["event_id"]
    assert first["event"]["status"] == "CORRECTED" and [e["role"] for e in first["event"]["evidence"]] == \
        ["PRIMARY", "CORRECTION"]
    assert second["classification"]["labels"]["novelty"] == "CORRECTION"
    assert _items(conn, T0)["Reliance Industries Limited: Outcome of Board Meeting"]["event"]["status"] == "CONFIRMED"


def test_an_official_denial_contradicts_the_reported_event(conn):
    rumour = "Reliance Industries in talks to acquire a stake in a telecom firm, sources say"
    _run(conn, {"direct-test": _wire(rumour, "", "https://wire.test/rumour")}, [WIRE], T0)
    denial = ("Reliance Industries Limited", "https://nsearchives.nseindia.com/corporate/RELIANCE_3.pdf",
              "x |SUBJECT: Clarification - denies news of acquisition", "14-Nov-2026 21:50:00")
    _run(conn, {"nse-announcements": _nse(denial)}, [NSE], T0 + timedelta(minutes=30))
    item = _items(conn, T0 + timedelta(minutes=30))[rumour]
    assert item["classification"]["labels"]["credibility"] == "UNVERIFIED"   # "sources say"
    event = item["event"]
    assert (event["status"], event["confidence"]) == ("CONTRADICTED", "LOW")
    assert [e["role"] for e in event["evidence"]] == ["PRIMARY", "CONTRADICTION"]


def test_two_filings_of_one_kind_by_one_company_are_two_events(conn):
    orders = [("Reliance Industries Limited", f"https://nsearchives.nseindia.com/corporate/RIL_ORDER_{n}.pdf",
               f"Order {n} |SUBJECT: Bagging/Receiving of orders/contracts", "14-Nov-2026 21:0{n}:00") for n in (1, 2)]
    _run(conn, {"nse-announcements": _nse(*orders)}, [NSE], T0)
    found = history.known_before(conn, T0)["items"]
    assert len(found) == 2 and len({i["event"]["event_id"] for i in found}) == 2


def test_same_name_different_company_is_never_joined(conn, monkeypatch):
    monkeypatch.setattr(sources, "ambiguous_names", lambda: ["tata"])
    reports = {"direct-test": b"<rss><channel>" + b"".join(
        f"<item><title>{t}</title><description>{t}.</description><link>https://wire.test/{n}</link>"
        f"<pubDate>Sat, 14 Nov 2026 15:5{n}:00 GMT</pubDate></item>".encode()
        for n, t in enumerate(["SBI Holdings to acquire stake in crypto exchange", "SBI to acquire stake in a lender",
                               "Tata wins order worth Rs 500 crore", "Tata bags order from railways"])) +
        b"</channel></rss>"}
    _run(conn, reports, [WIRE], T0)
    items = _items(conn, T0)
    holdings, sbi = items["SBI Holdings to acquire stake in crypto exchange"], items["SBI to acquire stake in a lender"]
    assert holdings["classification"]["labels"]["entity"]["status"] == "UNRESOLVED"
    assert sbi["classification"]["labels"]["entity"]["symbol"] == "SBIN"
    assert holdings["event"]["event_id"] != sbi["event"]["event_id"] and holdings["event"]["subject"] is None
    tata = [items["Tata wins order worth Rs 500 crore"], items["Tata bags order from railways"]]
    assert {t["classification"]["labels"]["entity"]["status"] for t in tata} == {"AMBIGUOUS"}
    assert tata[0]["event"]["event_id"] != tata[1]["event"]["event_id"]   # alike headlines, unresolved: two events


# ---- labels ----

def test_unknown_is_not_neutral():
    plain = _label("Market wrap: what moved stocks on Friday")
    assert (plain["sentiment"], plain["directional_bias"], plain["severity"], plain["horizon"]) == ("UNKNOWN",) * 4
    assert plain["event_types"] == ["UNKNOWN"] and plain["scope"] == "UNKNOWN"
    held = _label("RBI keeps repo rate unchanged at 6.5%")
    assert (held["sentiment"], held["directional_bias"], held["scope"]) == ("NEUTRAL", "NONE", "MACRO")
    assert held["event_types"] == ["MONETARY_POLICY"] and held["severity"] == "HIGH"
    nav = _label("Some Mutual Fund: Declaration of NAV", topic={"topic": "NAV", "rule": "nav", "taxonomy_version": "x"},
                 source_class="OFFICIAL")
    assert (nav["sentiment"], nav["directional_bias"], nav["credibility"]) == ("NEUTRAL", "NONE", "OFFICIAL")
    board = _label("Reliance Industries Limited: Outcome of Board Meeting", source_class="OFFICIAL",
                   topic={"topic": "BOARD_MEETING", "rule": "board-outcome", "taxonomy_version": "x"})
    assert board["sentiment"] == "UNKNOWN"   # a board outcome says nothing about its content


def test_labels_are_rule_based_and_deterministic():
    beat = _label("Infosys Q2 results: net profit beats estimates, shares surge")
    assert beat == _label("Infosys Q2 results: net profit beats estimates, shares surge")
    assert (beat["sentiment"], beat["directional_bias"], beat["credibility"], beat["scope"]) == \
        ("POSITIVE", "UP", "REPORTED", "COMPANY")
    assert beat["event_types"][0] == "RESULTS" and beat["entity"]["symbol"] == "INFY"
    mixed = _label("Infosys profit jumps but revenue misses estimates")
    assert mixed["sentiment"] == "MIXED"
    assert _label("Banks rally as bond yields ease")["scope"] == "SECTOR"
    assert _label("Infosys wins a large deal", aggregator=True)["credibility"] == "UNVERIFIED"
    assert labels.classifier_version().startswith("news-labels.v2+filing-topics.")


def test_the_classification_version_available_at_the_moment_is_returned(conn, monkeypatch):
    current = labels.classifier_version()                        # news-labels.v2 (step 5)
    with monkeypatch.context() as m:                             # a row classified before the v2 rules: it stays v1
        m.setattr(labels, "classifier_version", lambda: "news-labels.v1+filing-topics.v1")
        _run(conn, {"direct-test": _wire("Infosys wins large deal", "", "https://wire.test/a")}, [WIRE], T0)
    later = T0 + timedelta(hours=1)
    _run(conn, {"direct-test": _wire("Infosys wins large deal", "", "https://wire.test/a")}, [WIRE], later)
    old, new = (history.known_before(conn, at)["items"][0]["classification"] for at in (T0, later))
    assert (old["version"], old["classifier_version"]) == (1, "news-labels.v1+filing-topics.v1")
    assert (new["version"], new["classifier_version"], new["available_at"]) == (2, current, history.stamp(later))
    assert current.startswith("news-labels.v2+")


@pytest.mark.parametrize("headline", ["US crude inventories fall 3 million barrels: EIA",
                                      "EIA: crude oil inventory rises for a second week",
                                      "Crude stocks drop more than expected"])
def test_v2_crude_inventory_reports_are_macro_data(headline):
    # v1's 'crude inventor' never matched a whole word ('inventories', 'inventory'): these were UNKNOWN
    assert "MACRO_DATA" in _label(headline)["event_types"]


def test_a_step_one_store_gains_the_label_columns(tmp_path):
    c = sqlite3.connect(tmp_path / "old.sqlite3")
    c.execute("CREATE TABLE news_classifications (article_id TEXT NOT NULL, version INTEGER NOT NULL, topic TEXT NOT "
              "NULL, rule TEXT NOT NULL, taxonomy_version TEXT NOT NULL, subject TEXT NOT NULL, observation_revision "
              "INTEGER NOT NULL, classified_at TEXT NOT NULL, available_at TEXT NOT NULL, PRIMARY KEY (article_id, version))")
    history.ensure(c)
    cols = {r[1] for r in c.execute("PRAGMA table_info(news_classifications)")}
    assert {"classifier_version", "labels"} <= cols
    assert {"news_events", "news_event_evidence"} <= {r[0] for r in c.execute("SELECT name FROM sqlite_master")}


# ---- the entity resolver ----

@pytest.mark.parametrize("headline,lede,filing,status,symbol", [
    ("Reliance Industries Limited: Outcome of Board Meeting", "", True, "RESOLVED", "RELIANCE"),
    ("Infosys Limited: Analysts/Institutional Investor Meet mentions TCS", "", True, "RESOLVED", "INFY"),
    ("Infosys and TCS shares rise", "", False, "MULTIPLE", None),
    ("Sensex ends 300 points higher", "", False, "MARKET", None),
    ("Stocks to watch today", "Infosys signed a deal.", False, "MULTIPLE", None),   # T-3738: a list article (one rule)
    ("SBI Holdings chairman speaks on XRP", "", False, "UNRESOLVED", None),
    ("Nothing named here", "", False, "UNRESOLVED", None),
])
def test_one_resolver_names_one_company_or_none(headline, lede, filing, status, symbol):
    got = entities.resolve(headline, lede, MAP, filing=filing)
    assert (got["status"], got["symbol"]) == (status, symbol)


def test_a_google_items_description_never_resolves_and_shared_names_stay_ambiguous():
    assert entities.resolve("Stocks to watch", "Infosys signed a deal.", MAP, google=True)["status"] == "UNRESOLVED"
    got = entities.resolve("Tata shares in focus", "", MAP, ambiguous=["tata"])
    assert (got["status"], got["symbol"], got["candidates"]) == ("AMBIGUOUS", None, ["tata"])


def test_event_links_are_only_added(conn):
    _run(conn, {"nse-announcements": _nse(FILING)}, [NSE], T0)
    _run(conn, {"nse-announcements": _nse(FILING)}, [NSE], T0 + timedelta(hours=1))   # a re-read links nothing new
    assert conn.execute("SELECT COUNT(*) FROM news_event_evidence").fetchone()[0] == 1
    assert set(events.ROLES) >= {r[0] for r in conn.execute("SELECT role FROM news_event_evidence")}
