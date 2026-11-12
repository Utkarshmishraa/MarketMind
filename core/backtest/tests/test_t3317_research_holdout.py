"""T-3317: the research tools' development / holdout boundary is ONE fixed, dated value (backtest.yaml
research_split.holdout_from, settings registry backtest.research_holdout_from). It used to be the latest 25 % of the
history a copy held, so on the 9 Nov copy (NIFTY from 2016-01-01) the holdout moved from 2024-04-30 to 2024-02-19 and
2024-02-19 .. 2024-04-25 was read as development. No market data, no Kite; synthetic sessions from the market calendar."""
from __future__ import annotations

import re
import shutil
from datetime import date, timedelta
from pathlib import Path

import yaml

import shared.session
from backtest.tools import index_study_common as common
from backtest.tools import ema_cross_timeframes_study as study

CORE = Path(__file__).resolve().parents[2]
PINNED = "2024-04-30"


def sessions(start: str, end: str) -> list[str]:
    day, last, out = date.fromisoformat(start), date.fromisoformat(end), []
    while day <= last:
        if shared.session.may_be_session(day):
            out.append(day.isoformat())
        day += timedelta(days=1)
    return out


def test_the_pinned_value_is_the_pre_registered_date_in_config_and_registry():
    assert common.research_holdout_from() == PINNED
    registry = yaml.safe_load((CORE / "config" / "settings_registry.yaml").read_text(encoding="utf-8"))
    entries = registry if isinstance(registry, list) else registry.get("settings") or registry.get("entries") or []
    row = next(r for r in entries if isinstance(r, dict) and r.get("id") == "backtest.research_holdout_from")
    assert row["source"] == {"kind": "yaml", "file": "core/config/backtest.yaml", "path": "research_split.holdout_from"}
    assert str(row["default"]) == PINNED
    for name in ("t3131_index_ema45_holdout_preregistration.json", "t3212_close_entry_pullback_holdout_preregistration.json"):
        assert f'"first_session": "{PINNED}"' in (CORE / "backtest" / "studies" / name).read_text(encoding="utf-8")


def test_the_boundary_does_not_move_when_history_grows():
    # the 6 Nov copy (NIFTY from 2016-10-18) and the 9 Nov copy (from 2016-01-01), each to 12 Nov 2026
    short = common.research_split(sessions("2016-10-18", "2026-11-12"))
    grown = common.research_split(sessions("2016-01-01", "2026-11-12"))
    longer = common.research_split(sessions("2016-01-01", "2028-12-29"))
    for split in (short, grown, longer):
        assert split["holdout_from"] == PINNED and split["holdout"][0] == PINNED
        assert split["embargo"] == ["2024-04-26", "2024-04-29"]
        assert split["development"][-1] == "2024-04-25"
    assert "2024-02-19" in grown["development"] and "2024-04-25" in grown["development"]


def test_development_windows_and_study_windows_use_the_one_value(monkeypatch):
    days = sessions("2016-01-01", "2026-11-12")
    windows = common.development_windows(days)
    assert windows["holdout_from"] == PINNED and windows["range"][1] == "2024-04-25" and windows["embargo"] == 2
    monkeypatch.setattr(common, "research_holdout_from", lambda: "2023-01-02")   # every reader follows the one value
    assert common.development_windows(days)["holdout_from"] == "2023-01-02"
    assert max(common.development_windows(days)["development"]) < "2023-01-02"
    assert study.development_windows is common.development_windows


def test_a_missing_value_refuses(tmp_path, monkeypatch):
    bad = tmp_path / "backtest.yaml"
    bad.write_text("research_split: {}\n", encoding="utf-8")
    monkeypatch.setattr(common, "RESEARCH_CONFIG", bad)
    try:
        common.research_holdout_from()
    except (TypeError, ValueError):
        return
    raise AssertionError("a missing research holdout start must refuse")


def test_no_research_tool_computes_its_own_boundary():
    """The history studies read research_split only: no share-of-history split and no copied date beside it."""
    tools = CORE / "backtest" / "tools"
    readers = [p for p in sorted(tools.glob("*.py")) if re.search(r"\b(development_windows|research_split|study_windows)\b",
                                                                   p.read_text(encoding="utf-8"))]
    readers += [CORE / "backtest" / "research_rules.py"]
    assert len(readers) >= 10
    for path in readers:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"\b(embargoed_split|chronological_split)\(", text), path.name
        assert not re.search(r"date\(2024, ?4, ?(2\d|30)\)|['\"]2024-04-(2\d|30)['\"]", text), path.name
    from backtest.tools import pullback_model_bench as bench
    assert not hasattr(bench, "HOLDOUT_FROM") and bench.development_before() == date(2024, 4, 26)


def test_the_research_boundary_leaves_the_backtest_version(tmp_path):
    """The backtest gate's split is validation.yaml's; moving the research date keeps the backtest version."""
    from backtest.core import gate_store
    config = tmp_path / "config"
    shutil.copytree(CORE / "config", config)
    before = gate_store.gate_config_version(config)
    path = config / "backtest.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace(f'holdout_from: "{PINNED}"', 'holdout_from: "2023-01-02"'),
                    encoding="utf-8")
    assert "2023-01-02" in path.read_text(encoding="utf-8")
    assert gate_store.gate_config_version(config) == before
