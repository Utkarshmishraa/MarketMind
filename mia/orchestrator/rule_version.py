"""T-828 (paper ledger): a per-strategy-family rule version, stamped on every idea event.

config_id (market_observability/provenance.py) hashes ALL config, so any edit anywhere starts a "new" sample for every family.
A family's rule_version hashes only the values config/rule_sets.yaml declares as that family's rules (parsed values, so
comments and unrelated edits never change it), plus the family's strategies.yaml entry (its status excluded: a status
is a verdict about the rules, not a rule) and the ``params`` of its class and direction-filter class. The scorer
(T-830) never pools samples of different versions.

Format: "<label>@<12 hex>", e.g. "staged-v1@ab12cd34ef56". A family not declared, or a declared path that is missing,
gives "UNVERSIONED:<family>" (labelled, never guessed, never an exception). Reads files only: safe to call before or
inside a write transaction (T-793: it opens no database connection). Cached on the involved files' mtime and size.
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
from pathlib import Path
from typing import Any

import yaml

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"
RULE_SETS = "rule_sets.yaml"
LEGACY = "pre-T-828"          # events and outcomes stored before rule versions existed: their own bucket
_MISSING = object()
_log = logging.getLogger(__name__)
_cache: dict[tuple, dict[str, str]] = {}


def _load(config_dir: Path, name: str) -> Any:
    with open(config_dir / name, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def _get(tree: Any, dotted: str) -> Any:
    node = tree
    for part in dotted.split(".") if dotted else []:
        if not isinstance(node, dict) or part not in node:
            return _MISSING
        node = node[part]
    return node


def _drop(tree: Any, dotted: str) -> None:
    parts = dotted.split(".")
    node = tree
    for part in parts[:-1]:
        if not isinstance(node, dict) or part not in node:
            return
        node = node[part]
    if isinstance(node, dict):
        node.pop(parts[-1], None)


def _signature(config_dir: Path) -> tuple:
    out = []
    for path in sorted(config_dir.glob("*.yaml")):
        try:
            st = path.stat()
            out.append((path.name, st.st_mtime_ns, st.st_size))
        except OSError:
            out.append((path.name, None, None))
    return tuple(out)


def _family_values(family: str, spec: dict, files: dict, strategies: dict) -> dict | None:
    values: dict[str, Any] = {}
    excludes = [k[1:] for k in spec.get("keys") or [] if str(k).startswith("-")]
    for key in [k for k in spec.get("keys") or [] if not str(k).startswith("-")]:
        name, _, dotted = str(key).partition(":")
        value = _get(files[name], dotted)
        if value is _MISSING:
            return None
        value = copy.deepcopy(value)
        for ex in excludes:
            ex_name, _, ex_dotted = ex.partition(":")
            if ex_name != name:
                continue
            if not dotted:
                _drop(value, ex_dotted)
            elif ex_dotted.startswith(dotted + "."):
                _drop(value, ex_dotted[len(dotted) + 1:])
        values[key] = value
    entry = (strategies.get("families") or {}).get(family)
    if isinstance(entry, dict):
        values["strategies.yaml:families"] = {k: v for k, v in entry.items() if k != "status"}
        classes = strategies.get("classes") or {}
        for role in ("class", "direction_filter"):
            cls = classes.get(entry.get(role)) if entry.get(role) else None
            if isinstance(cls, dict) and "params" in cls:
                values[f"strategies.yaml:classes.{entry[role]}.params"] = cls["params"]
    return values


def versions(config_dir: Path | None = None) -> dict[str, str]:
    """{family: rule_version} for every family declared in config/rule_sets.yaml."""
    config_dir = Path(config_dir or CONFIG_DIR)
    key = (str(config_dir), _signature(config_dir))
    if key in _cache:
        return _cache[key]
    out: dict[str, str] = {}
    try:
        declared = (_load(config_dir, RULE_SETS).get("families") or {})
        names = {str(k).lstrip("-").partition(":")[0] for spec in declared.values() for k in spec.get("keys") or []}
        files = {name: _load(config_dir, name) for name in names}
        strategies = _load(config_dir, "strategies.yaml") if (config_dir / "strategies.yaml").exists() else {}
        for family, spec in declared.items():
            values = _family_values(family, spec, files, strategies)
            if values is None:
                out[family] = f"UNVERSIONED:{family}"
                continue
            digest = hashlib.sha256(json.dumps(values, sort_keys=True, separators=(",", ":"), default=str)
                                    .encode("utf-8")).hexdigest()[:12]
            out[family] = f"{spec.get('label') or family.lower()}@{digest}"
    except Exception as exc:  # noqa: BLE001 - a stamp helper: never blocks saving an idea
        _log.warning("rule_version_unavailable error=%s", type(exc).__name__)
        out = {}
    _cache.clear()
    _cache[key] = out
    return out


def rule_version(family: str | None, config_dir: Path | None = None) -> str:
    return versions(config_dir).get(str(family or ""), f"UNVERSIONED:{family or 'UNKNOWN'}")
