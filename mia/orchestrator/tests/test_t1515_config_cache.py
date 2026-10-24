"""T-1515 / T-1509 (owner 23 Oct 2026 22:45: "response time of each page is too slow"): the ideas pass parsed its
config YAML again on every call. Profiled on the run_day sandbox fixture (09:15-09:40, no ban list loaded): 18.5 s,
13.7 s of it in batch_scheduler.load_settings, called 180 times by the ban gate's previous-trading-day walk
(76 ms each), plus ideas.yaml and risk.yaml parsed per save. After the caches: 4.8 s.

Each cache is keyed by the file (its content, or for batches.yaml path + mtime + size), so an edited file applies on
the next call without a restart, and callers get their own copy of the parsed config (mia/config_cache.py)."""
from __future__ import annotations

import os
from datetime import date

import pytest
import yaml

import config_cache
from orchestrator.ideas import ban_gate, risk_gate


class _NothingLoaded:
    def loaded(self, day):
        return False

    def symbols(self, day):
        return []


def test_config_cache_ban_walk_parses_batches_yaml_once(monkeypatch):
    from batch_scheduler import jobs
    calls = []
    real = jobs.load_settings
    monkeypatch.setattr(jobs, "load_settings", lambda *a, **k: calls.append(1) or real(*a, **k))
    ban_gate._CALENDAR_CACHE.clear()
    for _ in range(10):   # ten passes, each walking up to 31 days back
        ban_gate.fallback_day(_NothingLoaded(), date(2026, 10, 22))
    assert len(calls) == 1, f"batches.yaml parsed {len(calls)} times for 10 walks (once per file version)"


def test_config_cache_ban_walk_rereads_an_edited_batches_yaml(monkeypatch, tmp_path):
    from batch_scheduler import jobs
    config = tmp_path / "batches.yaml"
    config.write_bytes(jobs.CONFIG_PATH.read_bytes())
    monkeypatch.setenv("BATCH_SCHEDULER_CONFIG", str(config))
    calls = []
    real = jobs.load_settings
    monkeypatch.setattr(jobs, "load_settings", lambda *a, **k: calls.append(1) or real(*a, **k))
    ban_gate._CALENDAR_CACHE.clear()
    ban_gate.trading_day(date(2026, 10, 22))
    ban_gate.trading_day(date(2026, 10, 21))
    assert len(calls) == 1
    config.write_bytes(config.read_bytes() + b"\n# edited\n")
    st = config.stat()
    os.utime(config, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    ban_gate.trading_day(date(2026, 10, 22))
    assert len(calls) == 2, "an edited batches.yaml must be parsed again"
    ban_gate._CALENDAR_CACHE.clear()


def test_config_cache_unreadable_batches_yaml_stays_fail_closed(monkeypatch, tmp_path):
    monkeypatch.setenv("BATCH_SCHEDULER_CONFIG", str(tmp_path / "missing.yaml"))
    ban_gate._CALENDAR_CACHE.clear()
    answer, note = ban_gate.trading_day(date(2026, 10, 22))
    assert answer is None and "unreadable" in note
    ban_gate._CALENDAR_CACHE.clear()


def test_config_cache_risk_config_parse_once_per_content_and_return_a_copy(monkeypatch, tmp_path):
    source = tmp_path / "risk.yaml"
    source.write_text("idea_gate: {ban_exempt_underlyings: [NIFTY]}\n", encoding="utf-8")
    parsed = []
    real = yaml.safe_load
    monkeypatch.setattr(yaml, "safe_load", lambda raw: parsed.append(1) or real(raw))
    data, version = risk_gate.load_config(source)
    data["idea_gate"]["ban_exempt_underlyings"].append("X")
    again, version2 = risk_gate.load_config(source)
    assert again == {"idea_gate": {"ban_exempt_underlyings": ["NIFTY"]}} and version2 == version and len(parsed) == 1
    source.write_text("idea_gate: {}\n", encoding="utf-8")
    assert risk_gate.load_config(source)[0] == {"idea_gate": {}} and len(parsed) == 2
    assert risk_gate.load_config(tmp_path / "missing.yaml") == ({}, None)


def test_config_cache_shared_reader_parses_once_per_content(monkeypatch, tmp_path):
    source = tmp_path / "x.yaml"
    source.write_text("a: [1, 2]\n", encoding="utf-8")
    parsed = []
    real = yaml.safe_load
    monkeypatch.setattr(yaml, "safe_load", lambda raw: parsed.append(1) or real(raw))
    first = config_cache.load_yaml(source)
    first["a"].append(3)
    assert config_cache.load_yaml(source) == {"a": [1, 2]} and len(parsed) == 1
    assert config_cache.parse_yaml(source.read_bytes(), str(source)) == {"a": [1, 2]}   # a bytes reader: own slot
    assert config_cache.load_yaml(source) == {"a": [1, 2]} and len(parsed) == 2         # ...and evicts no text reader
    source.write_text("a: [9]\n", encoding="utf-8")
    assert config_cache.load_yaml(source) == {"a": [9]} and len(parsed) == 3


def test_config_cache_alert_service_and_engine_settings_parse_once_per_content(monkeypatch, tmp_path):
    """Gate aaab946c (24 Oct): a warm Desk refresh parsed alerts.yaml (orchestrator/alerts/config.load, behind only a
    30 s clock window in the alert service, which a loaded gate outlived) and signal_engine.yaml (signal_router.
    engine_settings, read on every Observed-signals view). Old code: one parse per call."""
    from orchestrator import signal_router
    from orchestrator.alerts import config as alert_config
    alerts, engine = tmp_path / "alerts.yaml", tmp_path / "signal_engine.yaml"
    alerts.write_bytes(alert_config.ALERTS_CONFIG.read_bytes())
    engine.write_bytes(signal_router.DEFAULT_CONFIG.read_bytes())
    parsed = []
    real = yaml.safe_load
    monkeypatch.setattr(yaml, "safe_load", lambda raw: parsed.append(1) or real(raw))
    first = alert_config.load(alerts)
    assert first["error"] is None and alert_config.load(alerts) == first
    engine_once = signal_router.engine_settings(engine)
    assert signal_router.engine_settings(engine) == engine_once and engine_once["error"] is None
    assert len(parsed) == 2, f"{len(parsed)} parses for two reads of each file (once per content)"
    alerts.write_text("service: {}\n", encoding="utf-8")   # an edit applies on the next read (fails toward safe values)
    assert alert_config.load(alerts)["error"] and len(parsed) == 3


def test_t1719_gate_version_has_one_memo_in_gate_store():
    """T-1719: orchestrator/ideas/backtest_gate.live_gate_version() was a second copy of gate_store.current_version()
    (own input list, own memo key), so an edited config was hashed twice and the two could drift. The memoised gate
    version lives only in gate_store; no orchestrator module keeps its own copy."""
    from pathlib import Path
    from orchestrator.ideas import backtest_gate
    from replay_lab.backtest import gate_store
    assert not hasattr(backtest_gate, "live_gate_version")
    root = Path(gate_store.__file__).resolve().parents[2]
    copies = [str(f.relative_to(root)) for f in (root / "orchestrator").rglob("*.py")
              if "tests" not in f.parts and "memo_by_stat" in f.read_text(encoding="utf-8")
              and "gate_config_version" in f.read_text(encoding="utf-8")]
    assert copies == [], f"own memo of the gate version outside gate_store.current_version: {copies}"


def test_config_cache_shared_reader_keeps_the_errors_of_a_plain_read(tmp_path):
    with pytest.raises(OSError):
        config_cache.load_yaml(tmp_path / "missing.yaml")
    bad = tmp_path / "bad.yaml"
    bad.write_text("a: [1\n", encoding="utf-8")
    with pytest.raises(yaml.YAMLError):
        config_cache.load_yaml(bad)
