"""Logging/retention settings from mia/config/logging.yaml (+ MIA_<SECTION>_<KEY> env overrides).

No third-party dependency is required: PyYAML is used when present, otherwise a parser for the two-level
subset the file uses. Defaults below keep the system working when the file is missing (fail safe: keep more).
"""
from __future__ import annotations

import os
import re
from pathlib import Path

DEFAULTS: dict[str, dict] = {
    'logging': {'journal_level': 'INFO', 'operations_plain_min_level': 'WARNING', 'message_max_chars': 2000,
                'traceback_max_chars': 6000, 'request_success_get_sample': 0.25, 'request_slow_ms': 1000},
    'journald': {'measured_peak_mb_per_day': 360, 'min_days_guaranteed': 45, 'system_max_use_mb': 20480,
                 'system_keep_free_mb': 10240, 'max_retention_days': 120, 'max_file_sec': '1day',
                 'rate_limit_interval_sec': 30, 'rate_limit_burst': 50000,
                 'units': ['mia-*', 'aiad-*', 'marketmind-*', 'ollama']},
    'retention': {'operations_events_days': 14, 'operations_reports_days': 14, 'incident_files_days': 400,
                  'prune_interval_seconds': 3600, 'decision_evidence_days': 30},
    'telemetry_writer': {'flush_seconds': 5, 'flush_rows': 500, 'queue_max': 20000},   # T-567
    'archive': {'root': '/var/lib/mia/archive', 'mirror': 'auto', 'min_free_gb': 20, 'mirror_min_free_gb': 20,
                'mirror_keep_days': 60},
    'bundle': {'required_jobs': ['market_events', 'insight_archive', 'minute_history', 'scoreboard'],
               'wait_minutes': 90, 'bundle_at_ist': '19:20', 'morning_rerun_at_ist': '08:00',
               'study_at_ist': '19:45'},
}


def _scalar(text: str):
    text = text.split(' #')[0].strip()
    if text.startswith('[') and text.endswith(']'):
        return [_scalar(p) for p in text[1:-1].split(',') if p.strip()]
    if len(text) >= 2 and text[0] == text[-1] and text[0] in '"\'':
        return text[1:-1]
    if re.fullmatch(r'-?\d+', text):
        return int(text)
    if re.fullmatch(r'-?\d+\.\d*', text):
        return float(text)
    return text


def parse_simple_yaml(text: str) -> dict:
    out: dict = {}
    section = None
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith('#'):
            continue
        indent = len(raw) - len(raw.lstrip())
        key, _, value = raw.strip().partition(':')
        if indent == 0:
            section = out.setdefault(key, {})
        elif section is not None:
            section[key] = _scalar(value)
    return out


def config_path() -> Path:
    return Path(os.getenv('MIA_LOG_CONFIG') or Path(__file__).resolve().parents[1] / 'config' / 'logging.yaml')


def load() -> dict:
    cfg = {k: dict(v) for k, v in DEFAULTS.items()}
    try:
        text = config_path().read_text(encoding='utf-8')
        try:
            import yaml
            data = yaml.safe_load(text) or {}
        except ImportError:
            data = parse_simple_yaml(text)
        for section, values in data.items():
            if isinstance(values, dict):
                cfg.setdefault(section, {}).update(values)
    except OSError:
        pass
    for section, values in cfg.items():
        for key, current in list(values.items()):
            raw = os.getenv(f'MIA_{section}_{key}'.upper())
            if raw is None or raw == '':
                continue
            try:
                if isinstance(current, list):
                    values[key] = [p.strip() for p in raw.split(',') if p.strip()]
                else:
                    values[key] = type(current)(raw)
            except ValueError:
                pass
    return cfg


_cache: dict | None = None


def get(section: str, key: str):
    global _cache
    if _cache is None:
        _cache = load()
    return _cache[section][key]


def reload() -> None:
    global _cache
    _cache = None
