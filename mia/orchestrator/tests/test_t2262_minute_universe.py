"""T-2262: the minute-history universe has one owner (market_contracts.minute_universe); decisions' readiness reads
it without importing replay_lab, and the readiness numbers stay what the T-1960 rule gave."""
from __future__ import annotations

import ast
import json
from datetime import date
from pathlib import Path

from market_contracts import minute_universe
from orchestrator import batch_health
from replay_lab.tools import catalogue, fetch_minute_history

MIA = Path(__file__).resolve().parents[2]


def _catalogue(path: Path, names: list[str]) -> Path:
    rows = [{"tradingsymbol": f"{n}26OCT100CE", "instrument_token": i, "name": n, "expiry": "2026-10-27",
             "strike": 100.0, "option_type": "CE", "lot_size": 1} for i, n in enumerate(names)]
    path.write_text(json.dumps({"fetched_at": "2026-10-28T10:00:00+00:00", "rows": rows}), encoding="utf-8")
    return path


def _archive(folder: Path, name: str, last_day: str) -> None:
    (folder / f"{name}.json").write_text(json.dumps({
        "symbol": name, "interval": "minute", "from": "2026-10-01", "to": last_day,
        "candles": [[f"{last_day}T15:29:00+0530", 1, 1, 1, 1, 1]]}))


def test_t2262_universe_is_fno_underlyings_plus_sector_indices(tmp_path):
    cat = _catalogue(tmp_path / "nfo_options.json", ["RELIANCE", "ICICILIFE", "RELIANCE"])
    symbols = minute_universe.minute_history_symbols(cat)
    assert {k for k, v in symbols.items() if v == "STOCK"} == {"RELIANCE", "ICICILIFE"}
    indices = {k for k, v in symbols.items() if v == "INDEX"}
    assert len(indices) == 22 and {"NIFTY_50", "NIFTY_BANK", "NIFTY_IND_DEFENCE"} <= indices


def test_t2262_readiness_counts_unchanged_through_the_shared_owner(monkeypatch, tmp_path):
    monkeypatch.setattr(minute_universe, "CATALOGUE_FILE", _catalogue(tmp_path / "nfo_options.json",
                                                                      ["ICICILIFE", "RELIANCE", "TCS"]))
    minute = tmp_path / "minute"
    minute.mkdir()
    _archive(minute, "ICICILIFE", "2026-10-28")
    _archive(minute, "RELIANCE", "2026-10-28")
    _archive(minute, "TCS", "2026-10-27")
    _archive(minute, "NIFTY_50", "2026-10-28")
    _archive(minute, "ICICIPRULI", "2026-10-22")    # renamed: history, never counted
    coverage = batch_health.minute_history_coverage(date(2026, 10, 28), data_dir=minute)
    assert coverage["state"] == "PARTIAL" and coverage["files_with_session"] == 3 and coverage["files_total"] == 4
    assert coverage["missing_symbols"] == ["TCS"] and coverage["not_in_universe"] == ["ICICIPRULI"]


def test_t2262_missing_catalogue_counts_every_file(monkeypatch, tmp_path):
    monkeypatch.setattr(minute_universe, "CATALOGUE_FILE", tmp_path / "absent.json")
    assert batch_health._minute_history_universe() is None


def test_t2262_one_list_no_replay_lab_import_in_readiness():
    tree = ast.parse((MIA / "orchestrator" / "batch_health.py").read_text(encoding="utf-8"))
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert not any(m == "replay_lab" or m.startswith("replay_lab.") for m in imported)
    assert not hasattr(fetch_minute_history, "minute_history_symbols")
    assert fetch_minute_history.SECTOR_INDICES is minute_universe.SECTOR_INDICES


def test_t2262_catalogue_names_come_from_the_shared_reader(monkeypatch, tmp_path):
    _catalogue(tmp_path / "nfo_options.json", ["AAA", "BBB"])
    monkeypatch.setattr(catalogue, "CATALOGUE_DIR", tmp_path)
    assert catalogue.option_underlyings() == {"AAA", "BBB"}
