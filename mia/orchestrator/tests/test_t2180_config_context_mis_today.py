"""T-2180: the config/context payload carries the day's Zerodha MIS square-off per segment (facts.misToday) from the one
reader (market_contracts/broker_mis.py). Before T-2180 the payload had only the regular-day F&O value (facts.misFo), so
the web had to print "not available" on every special session, even Muhurat Sun 8 Nov 2026 whose times Zerodha cited
(bulletin 461711). A special session without its own cited row has no time (None for every segment: fail closed)."""
from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path

import yaml

from orchestrator import config_context as cc

CONFIG = Path(cc.__file__).resolve().parents[1] / "config"
MUHURAT, MON = date(2026, 11, 8), date(2026, 11, 9)


def test_muhurat_day_carries_the_cited_times_with_evidence():
    mis = cc.build_context(today=MUHURAT, loaded_at="t")["facts"]["misToday"]
    assert mis["day"] == "2026-11-08" and mis["special"] is True
    assert (mis["fo"], mis["cas_stocks"], mis["non_cas_stocks"]) == ("15:26", "15:12", "15:25")
    assert any("461711" in e["url"] and e["retrieved"] and e["title"] for e in mis["evidence"])
    assert mis["source"].endswith("zerodha.special_sessions")


def test_regular_day_uses_the_regular_times_without_special_evidence():
    mis = cc.build_context(today=MON, loaded_at="t")["facts"]["misToday"]
    assert mis["special"] is False and mis["evidence"] == []
    assert (mis["fo"], mis["cas_stocks"], mis["non_cas_stocks"]) == ("15:26", "15:12", "15:25")


def test_special_session_without_a_cited_row_has_no_time(tmp_path):
    folder = tmp_path / "config"
    shutil.copytree(CONFIG, folder)
    rules = yaml.safe_load((folder / "broker_rules.yaml").read_text(encoding="utf-8"))
    rules["zerodha"]["special_sessions"].pop("2026-11-08")
    (folder / "broker_rules.yaml").write_text(yaml.safe_dump(rules), encoding="utf-8")
    mis = cc.build_context(config_dir=folder, today=MUHURAT, loaded_at="t")["facts"]["misToday"]
    assert mis["special"] is True and mis["evidence"] == []
    assert (mis["fo"], mis["cas_stocks"], mis["non_cas_stocks"]) == (None, None, None)
