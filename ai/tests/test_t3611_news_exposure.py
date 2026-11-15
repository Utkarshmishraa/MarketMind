"""T-3611 step 4 (market intelligence): the exposure relation table and the entities an event reaches through it. Each
case failed before step 4: no relation existed and an event reached nothing but its own subject. Fixtures only (the
seeded relation file, the official NIFTY 50 list, or a test file); fixed clock; no network."""
from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from aiad.news import entities, events, exposure, history, labels

T = datetime(2026, 11, 16, 4, 0, tzinfo=UTC)
NAMES = [("ongc", "ONGC"), ("reliance industries", "RELIANCE"), ("infosys", "INFY")]


@pytest.fixture
def c():
    conn = sqlite3.connect(":memory:")
    history.ensure(conn)
    exposure.sync(conn, T)
    return conn


def _event(conn, title, *, region="IN", source_id="direct-test", at=T, config=exposure.CONFIG_PATH):
    entity = entities.resolve(title, "", NAMES)
    row = labels.classify(title=title, lede="", topic=None, source_class="SECONDARY", aggregator=False, entity=entity)
    event_id, _ = events.link(conn, article_id="a:" + title, revision=1, labels_row=row, entity=entity, region=region,
                              source_id=source_id, occurred_at=history.stamp(at), at=history.stamp(at))
    return {x["entity"]: x for x in exposure.affected(conn, event_id, history.stamp(at), config_path=config)["links"]}


def _config(tmp_path, relations, drivers, validated="2026-11-14", name="rel.json"):
    path = tmp_path / name
    path.write_text(json.dumps({"version": "test.v1", "calibration": "UNCALIBRATED", "event_drivers": drivers,
                                "evidence": {"e": {"source": "test source", "url": "https://x.test", "retrieved": "2026-11-14"}},
                                "relations": [{"evidence": ["e"], "confidence": "MEDIUM", "horizon": "DAYS",
                                               "conditions": ["test"], "validated_on": validated, **r} for r in relations]}))
    return path


def test_an_rbi_rate_decision_reaches_banks_directly_and_nbfcs_and_realty_indirectly_with_their_own_signs(c):
    reached = _event(c, "RBI hikes repo rate by 25 bps")
    bank, nbfc, realty = reached["INDEX:NIFTY BANK"], reached["SYM:BAJFINANCE"], reached["INDEX:NIFTY REALTY"]
    assert (bank["path"], bank["sign"]) == ("DIRECT", "MIXED")
    assert (nbfc["path"], nbfc["sign"]) == ("INDIRECT", "CONDITIONAL") and nbfc["conditions"]
    assert (realty["path"], realty["sign"]) == ("INDIRECT", "NEGATIVE")
    for link in (bank, nbfc, realty):
        assert link["calibration"] == "UNCALIBRATED" and link["observed_sensitivity"] is None
        assert link["evidence"][0]["url"].startswith("https://rbidocs.rbi.org.in/") and link["evidence"][0]["retrieved"]
    assert "SYM:HDFCBANK" not in reached          # no bank is given the index's sign


def test_crude_reaches_omcs_as_conditional_and_aviation_as_indirect_but_not_the_rest_of_its_sector(c):
    reached = _event(c, "EIA: oil prices and inflation outlook", region="US", source_id="eia-press")
    assert (reached["SYM:BPCL"]["path"], reached["SYM:BPCL"]["sign"]) == ("DIRECT", "CONDITIONAL")
    assert len(reached["SYM:BPCL"]["conditions"]) >= 2                 # the sign depends on retail price revisions
    assert (reached["SYM:INDIGO"]["path"], reached["SYM:INDIGO"]["sign"]) == ("INDIRECT", "NEGATIVE")
    assert reached["SYM:ONGC"]["sign"] == "CONDITIONAL"
    # same NSE industry as ONGC (Oil Gas & Consumable Fuels), but no relation of their own: not reached, not assumed alike
    assert "SYM:RELIANCE" not in reached and "SYM:COALINDIA" not in reached
    us_cpi = _event(c, "US CPI inflation rises", region="US", source_id="fed-press-all", at=T + timedelta(days=3))
    assert us_cpi == {}                                                # a US print from another source moves no crude


def test_a_company_event_is_direct_for_the_company_and_reaches_its_sector_by_membership_only(c):
    reached = _event(c, "ONGC Q2 results: net profit rises")
    assert (reached["SYM:ONGC"]["path"], reached["SYM:ONGC"]["hop"]) == ("DIRECT", 0)
    sector = reached["SECTOR:Oil Gas & Consumable Fuels"]
    assert (sector["path"], sector["sign"]) == ("INDIRECT", "UNKNOWN")
    assert sector["evidence"][0]["url"].startswith("https://archives.nseindia.com/")
    assert not any(k.startswith("SYM:") and k != "SYM:ONGC" for k in reached)   # peers never reached


def test_a_driver_on_a_sector_reaches_its_index_with_the_sign_and_its_members_with_none(c, tmp_path):
    path = _config(tmp_path, [
        {"id": "fx_it", "from": "CURRENCY:USDINR", "to": ["SECTOR:Information Technology"], "type": "REVENUE_CURRENCY",
         "path": "DIRECT", "sign": "POSITIVE"},
        {"id": "it_idx", "from": "SECTOR:Information Technology", "to": ["INDEX:NIFTY IT"], "type": "SECTOR_INDEX",
         "path": "DIRECT", "sign": "POSITIVE"}],
        [{"event_type": "MACRO_DATA", "subject": "MACRO:IN", "driver": "CURRENCY:USDINR"}])
    exposure.sync(c, T, config_path=path)
    reached = _event(c, "India trade deficit widens", config=path)
    assert (reached["SECTOR:Information Technology"]["path"], reached["SECTOR:Information Technology"]["sign"]) == \
        ("DIRECT", "POSITIVE")
    assert (reached["INDEX:NIFTY IT"]["path"], reached["INDEX:NIFTY IT"]["sign"]) == ("INDIRECT", "POSITIVE")
    members = {k: v for k, v in reached.items() if k.startswith("SYM:")}
    assert {"SYM:INFY", "SYM:TCS", "SYM:HCLTECH", "SYM:TECHM"} <= set(members)
    assert {(v["path"], v["sign"]) for v in members.values()} == {("INDIRECT", "UNKNOWN")}


def test_a_relation_counts_only_after_its_validation_date_and_a_change_is_a_new_version(c, tmp_path):
    rel = {"id": "fx", "from": "CURRENCY:USDINR", "to": ["SYM:INFY"], "type": "REVENUE_CURRENCY", "path": "DIRECT",
           "sign": "POSITIVE"}
    drivers = [{"event_type": "MACRO_DATA", "subject": "MACRO:IN", "driver": "CURRENCY:USDINR"}]
    later = _config(tmp_path, [rel], drivers, validated="2026-11-20")
    exposure.sync(c, T, config_path=later)
    assert exposure.relations(c, history.stamp(T), from_key="CURRENCY:USDINR") == []
    assert len(exposure.relations(c, history.stamp(T + timedelta(days=5)), from_key="CURRENCY:USDINR")) == 1
    changed = _config(tmp_path, [{**rel, "sign": "CONDITIONAL"}], drivers, validated="2026-11-20", name="rel2.json")
    exposure.sync(c, T + timedelta(days=6), config_path=changed)
    before = exposure.relations(c, history.stamp(T + timedelta(days=5)), from_key="CURRENCY:USDINR")
    after = exposure.relations(c, history.stamp(T + timedelta(days=7)), from_key="CURRENCY:USDINR")
    assert [(r["version"], r["sign"]) for r in before] == [(1, "POSITIVE")]
    assert [(r["version"], r["sign"]) for r in after] == [(2, "CONDITIONAL")]
    assert exposure.sync(c, T + timedelta(days=8), config_path=changed)["skipped"]


def test_observed_sensitivity_is_never_taken_from_the_modelled_relation(c, tmp_path):
    for r in exposure.relations(c, history.stamp(T)):
        assert r["observed_sensitivity"] is None
    bad = _config(tmp_path, [{"id": "x", "from": "COMMODITY:CRUDE_OIL", "to": ["SYM:BPCL"], "type": "INPUT_COST",
                              "path": "DIRECT", "sign": "NEGATIVE", "observed_sensitivity": -0.4}], [])
    with pytest.raises(ValueError, match="observed sensitivity"):
        exposure.load_config(bad)
    c.execute("INSERT INTO news_exposure_observed VALUES ('crude_omc:SYM:BPCL', ?, -0.3, 'beta', 'event study', 40)",
              (history.stamp(T + timedelta(days=1)),))
    assert exposure.observed(c, "crude_omc:SYM:BPCL", history.stamp(T)) is None        # not measured yet at T
    assert exposure.observed(c, "crude_omc:SYM:BPCL", history.stamp(T + timedelta(days=2)))["value"] == -0.3


def test_the_seeded_file_is_evidenced_uncalibrated_and_a_conditional_sign_needs_conditions(tmp_path):
    config = exposure.load_config()
    assert config["rows"] and {r["calibration"] for r in config["rows"]} == {"UNCALIBRATED"}
    for r in config["rows"]:
        assert r["evidence"] and all(e["url"].startswith("https://") and e["retrieved"] for e in r["evidence"])
    bad = _config(tmp_path, [{"id": "x", "from": "COMMODITY:CRUDE_OIL", "to": ["SYM:BPCL"], "type": "INPUT_COST",
                              "path": "DIRECT", "sign": "CONDITIONAL", "conditions": []}], [])
    with pytest.raises(ValueError, match="CONDITIONAL"):
        exposure.load_config(bad)
