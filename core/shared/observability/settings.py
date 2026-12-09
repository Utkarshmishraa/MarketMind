"""Logging/retention settings from core/config/logging.yaml (+ MM_<SECTION>_<KEY> env overrides).

No third-party dependency is required: PyYAML is used when present, otherwise a parser for the two-level
subset the file uses. Legacy MIA_ names remain fallback inputs during the platform rename. Defaults below keep the
system working when the file is missing (fail safe: keep more).
"""
from __future__ import annotations

import os
import re
from pathlib import Path

DEFAULTS: dict[str, dict] = {
    'logging': {'journal_level': 'INFO', 'operations_plain_min_level': 'WARNING', 'message_max_chars': 2000,
                'traceback_max_chars': 6000, 'request_success_get_sample': 0.25, 'request_slow_ms': 1000},
    'retention': {'operations_events_days': 7, 'operations_reports_days': 14,
                  'high_volume_events': ['market_data_upstream', 'kite_market_request'], 'high_volume_events_days': 2,
                  'prune_interval_seconds': 3600, 'decision_evidence_days': 30},
    'telemetry_writer': {'flush_seconds': 5, 'flush_rows': 500, 'queue_max': 20000},   # T-567
    'archive': {'root': '/var/lib/core/orchestrator/archive'},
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
    return Path(os.getenv('MM_LOG_CONFIG') or os.getenv('MIA_LOG_CONFIG')
                or Path(__file__).resolve().parents[2] / 'config' / 'logging.yaml')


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
            raw = os.getenv(f'MM_{section}_{key}'.upper())
            if raw is None or raw == '':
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
