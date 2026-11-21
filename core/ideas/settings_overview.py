"""Settings overview (R-091): every setting that matters to a human, with its meaning and its EFFECTIVE value.

DISPLAY AND DOCUMENTATION ONLY. Nothing here changes a setting or a trading value, and nothing here is read by a
trading path. The catalogue is ``config/settings_registry.yaml``; the effective values are read from the real files
(``config/*.yaml``, ``backtest/settings.yaml``, ``deploy/ops.conf``) and from the process environment.

Secrets: a registry entry with ``source.secret: true`` only ever reports whether the variable is set. Its value is
never read into the response, the snapshot files or the logs.

Snapshots (in the Orchestrator data folder, next to the database):
  settings_snapshot.json       the settings live at the last start; the previous DIFFERENT one is kept as
                               settings_snapshot.prev.json. "Changed since last release" compares now with the previous one.
  settings_daily/settings-YYYY-MM-DD.json   written once per trading day, so post-market analysis knows which
                               settings were live that day.

Standalone enough for scripts/settings_overview.py: no FastAPI import at module level, every optional lookup (config
version hashes, machine-local signal-engine override) degrades to null instead of raising.
"""
from __future__ import annotations

import ast
import fnmatch
import json
import os
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from config_cache import load_yaml_view

MIA_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = MIA_DIR.parent
REGISTRY_PATH = MIA_DIR / "config" / "settings_registry.yaml"
from ideas.clock import IST
SNAPSHOT_NAME = "settings_snapshot.json"
PREV_SNAPSHOT_NAME = "settings_snapshot.prev.json"
DAILY_DIR = "settings_daily"
NOTICE = "Settings are changed through the validated route, not here."
# Environment variables the Orchestrator process can see. Others belong to other services and are shown as not visible.
ORCHESTRATOR_ENV_PREFIXES = ("ORCHESTRATOR_", "NIFTY_CONTEXT_", "IDEAS_WORKER_",
                             "CANDLE_", "MIA_HOST_GUARD", "MIA_ALLOWED_", "MIA_TEST_MODE", "ZERODHA_",
                             "MIA_SIGNAL_ENGINE_OVERRIDE")
# S-030..032 / T-363: what the CODE does with a setting. Derived from the registry field, never from a build-time map.
#   ENFORCED     code reads the value and acts on it (blocks, limits, schedules or delivers)
#   ADVISORY     read only to warn, label, order or display; nothing is blocked by it
#   NOT_ENFORCED no code reads it (or no blocking path does); the page must not present it as a protection
ENFORCEMENT_VALUES = ("ENFORCED", "ADVISORY", "NOT_ENFORCED")
GROUP_ALIASES = {"limits": "limits", "rules": "rules", "engine": "engine", "alerts": "alerts", "data": "data",
                 "ops": "ops", "safety": "safety"}


# ── registry and files ───────────────────────────────────────────────────────────────────────────────────────

def load_registry(path: Path | None = None) -> dict:
    # T-1660: parsed once per file content (config_cache); T-2803: the shared read-only tree, no 5 ms copy per read
    data = load_yaml_view(Path(path or REGISTRY_PATH)) or {}
    if not isinstance(data.get("settings"), list):
        raise ValueError("settings registry has no settings list")
    return data


def leaves(obj: Any, prefix: str = "") -> list[str]:
    """Dotted paths of every leaf. A non-empty mapping recurses; lists, scalars and empty mappings are leaves."""
    if isinstance(obj, dict) and obj:
        out: list[str] = []
        for key, value in obj.items():
            out.extend(leaves(value, f"{prefix}.{key}" if prefix else str(key)))
        return out
    return [prefix]


def path_exists(obj: Any, dotted: str) -> bool:
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return False
        cur = cur[part]
    return True


def get_path(obj: Any, dotted: str) -> Any:
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def covers(path: str, leaf: str) -> bool:
    return leaf == path or leaf.startswith(path + ".")


def read_conf(path: Path) -> dict[str, str]:
    """deploy/ops.conf: plain KEY=VALUE lines (the same format bash, Python and PowerShell read)."""
    out: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return out
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        out[key.strip()] = value.strip().strip('"').strip("'")
    return out


class Files:
    """Reads and caches the settings files of one checkout. ``config_dir`` mirrors ORCHESTRATOR_CONFIG_DIR."""

    def __init__(self, root: Path | None = None, config_dir: Path | None = None) -> None:
        self.root = Path(root or REPO_ROOT)
        self.config_dir = Path(config_dir) if config_dir else None
        self._cache: dict[str, Any] = {}

    def resolve(self, rel: str) -> Path:
        if self.config_dir and rel.startswith("core/config/"):
            return self.config_dir / rel.split("/", 2)[2]
        return self.root / rel

    def load(self, rel: str) -> Any:
        if rel not in self._cache:
            path = self.resolve(rel)
            try:
                if rel.endswith(".conf"):
                    self._cache[rel] = read_conf(path)
                else:
                    self._cache[rel] = load_yaml_view(path)   # T-2803: read only (the overview never changes it)
            except (OSError, yaml.YAMLError):
                self._cache[rel] = None
        return self._cache[rel]


# ── effective values ──────────────────────────────────────────────────────────────────────────────────────

def _norm(value: Any) -> Any:
    """Comparable form: environment values are text, YAML values are typed; compare their text, case-insensitively."""
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, default=str)
    if value is None:
        return ""
    return str(value).strip().lower()


def display(value: Any) -> str:
    if value is None:
        return "not set"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list):
        if value and all(isinstance(v, dict) and "name" in v for v in value):
            return f"{len(value)} items: " + ", ".join(str(v["name"]) for v in value[:12]) + (" ..." if len(value) > 12 else "")
        if len(value) > 8:
            return f"{len(value)} items"
        return ", ".join(str(v) for v in value) if all(not isinstance(v, (dict, list)) for v in value) else json.dumps(value, default=str)[:160]
    if isinstance(value, dict):
        text = json.dumps(value, default=str, sort_keys=False)
        return text if len(text) <= 160 else f"{len(value)} keys"
    return str(value)


def _env_observable(name: str, service: str | None, environ_scope: str) -> bool:
    if environ_scope == "any":
        return True
    if service:
        return service in ("orchestrator", "all")
    return name.startswith(ORCHESTRATOR_ENV_PREFIXES)


def machine_override_mode() -> tuple[str | None, str | None]:
    """The machine-local signal-engine mode override (outside git), or (None, None). Never raises."""
    try:
        if str(MIA_DIR) not in sys.path:
            sys.path.append(str(MIA_DIR))
        from signal_mode import read_override
        return read_override()
    except Exception:  # noqa: BLE001 - display only
        return None, None


def _deploy_passed(file: str | None, key: str | None, environ: dict[str, str]) -> str | None:
    """T-1819: the containers hold no deploy/ops.conf; the deploy (Run-Docker.ps1) passes its FREEZE_START /
    FREEZE_END to them as shared.session.FREEZE_ENV. A missing file row reads that value, never 'missing'."""
    if file != "deploy/ops.conf" or key not in ("FREEZE_START", "FREEZE_END"):
        return None
    try:
        if str(MIA_DIR) not in sys.path:
            sys.path.append(str(MIA_DIR))
        from shared.session import FREEZE_ENV
    except Exception:  # noqa: BLE001 - display only: the row then shows the file value as missing
        return None
    name = dict(zip(("FREEZE_START", "FREEZE_END"), FREEZE_ENV))[key]
    return (environ.get(name) or "").strip() or None


def effective(entry: dict, files: Files, environ: dict[str, str], environ_scope: str = "orchestrator") -> dict:
    """-> {value, display, origin, observable, secret_set?}. ``environ_scope``: 'orchestrator' = only variables that
    process can see are reported as set/unset; 'any' = every variable in ``environ`` counts (the CLI)."""
    src = entry.get("source") or {}
    kind = src.get("kind")
    default = entry.get("default")
    if kind == "yaml":
        value = get_path(files.load(src["file"]), src["path"])
        origin = "file" if value is not None or path_exists(files.load(src["file"]), src["path"]) else "missing from file"
        if entry.get("id") == "engine.mode":
            override, error = machine_override_mode()
            if error:
                return {"value": "observe", "display": "observe (override file unreadable: fail closed)",
                        "origin": "machine override (invalid)", "observable": True}
            if override:
                return {"value": override, "display": override, "origin": "machine override", "observable": True}
        return {"value": value, "display": display(value), "origin": origin, "observable": True}
    if kind == "conf":
        value = (files.load(src["file"]) or {}).get(src["key"])
        if value is None:
            passed = _deploy_passed(src.get("file"), src.get("key"), environ)
            if passed is not None:
                return {"value": passed, "display": display(passed), "origin": "passed by the deploy", "observable": True}
        return {"value": value, "display": display(value), "origin": "file" if value is not None else "missing from file",
                "observable": True}
    if kind == "env":
        name = src["name"]
        observable = _env_observable(name, src.get("service"), environ_scope)
        if src.get("secret"):
            is_set = bool(environ.get(name)) if observable else None
            text = "set" if is_set else ("not set" if is_set is False else "not visible here")
            return {"value": None, "display": text, "origin": "environment" if is_set else "not set", "observable": observable,
                    "secret_set": is_set}
        if not observable:
            return {"value": None, "display": "not visible here (documented default: %s)" % (display(default) or "empty"),
                    "origin": "not visible here", "observable": False}
        raw = environ.get(name)
        if raw is None or raw == "":
            return {"value": default, "display": display(default) if default not in (None, "") else "not set",
                    "origin": "default (not set)", "observable": True}
        return {"value": raw, "display": raw, "origin": "environment", "observable": True}
    return {"value": None, "display": "shown by its own icon", "origin": "not a file setting", "observable": False}


def differs_from_default(entry: dict, eff: dict) -> bool:
    if not eff.get("observable", True):
        return False
    if (entry.get("source") or {}).get("secret") or entry.get("source", {}).get("kind") == "manual":
        return False
    return _norm(eff.get("value")) != _norm(entry.get("default"))


def config_versions(config_dir: Path) -> dict[str, str | None]:
    """The version hashes the system already computes; null when a lookup is unavailable."""
    out: dict[str, str | None] = {"risk_config_version": None, "idea_config_version": None, "backtest_gate_config_version": None}
    try:
        from shared.contracts import risk_rules
        out["risk_config_version"] = risk_rules.load_config(config_dir / "risk.yaml")[1]
    except Exception:  # noqa: BLE001
        pass
    try:   # T-1669: the version only (no YAML parse of ideas.yaml)
        from shared.contracts.ideas_params import config_version
        out["idea_config_version"] = config_version((config_dir / "ideas.yaml").read_bytes())
    except Exception:  # noqa: BLE001
        pass
    try:   # T-1669: hashed again only when one of its ~50 input files changed (memo by size + mtime)
        from backtest.core import gate_store
        out["backtest_gate_config_version"] = gate_store.current_version(config_dir)
    except Exception:  # noqa: BLE001
        pass
    return out


# ── snapshots ─────────────────────────────────────────────────────────────────────────────────────────────

def values_map(rows: list[dict]) -> dict[str, Any]:
    """id -> normalised effective value; secrets only ever as 'set' / 'not set'."""
    out: dict[str, Any] = {}
    for row in rows:
        if row.get("secret"):
            out[row["id"]] = row.get("display")
        elif row.get("observable", True):
            out[row["id"]] = _norm(row.get("value"))
    return out


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def rotate_snapshot(data_dir: Path, values: dict[str, Any], versions: dict | None = None, now: datetime | None = None) -> dict:
    """Record the settings live at start. A new snapshot replaces the current one only when the values differ; the
    replaced one is kept as settings_snapshot.prev.json (the baseline of "changed since last release")."""
    now = now or datetime.now(IST)
    current_path, prev_path = Path(data_dir) / SNAPSHOT_NAME, Path(data_dir) / PREV_SNAPSHOT_NAME
    current = _read_json(current_path)
    if current and current.get("values") == values:
        return {"rotated": False, "written_at": current.get("written_at")}
    if current:
        _write_json(prev_path, current)
    _write_json(current_path, {"written_at": now.isoformat(timespec="seconds"), "versions": versions or {}, "values": values})
    return {"rotated": bool(current), "written_at": now.isoformat(timespec="seconds")}


def read_snapshots(data_dir: Path) -> tuple[dict | None, dict | None]:
    return _read_json(Path(data_dir) / SNAPSHOT_NAME), _read_json(Path(data_dir) / PREV_SNAPSHOT_NAME)


def is_trading_day(day: datetime, files: Files) -> bool:
    """Is or may ``day`` be a session (T-956: shared.session's counting rule; an audit snapshot errs to being written
    on an UNKNOWN weekday, never on a known weekend, holiday or pending special session)."""
    import shared.session
    sched = shared.session.load(files.resolve("core/config/session_schedule.yaml"),
                                 calendar_path=files.resolve("core/config/market_calendar.json"))
    return sched.may_be_session(day.date())


def write_daily_snapshot(data_dir: Path, rows: list[dict], versions: dict, files: Files, now: datetime | None = None) -> Path | None:
    """Once per trading day (IST): which settings were live. Returns the path when written, None otherwise."""
    now = (now or datetime.now(IST)).astimezone(IST)
    if not is_trading_day(now, files):
        return None
    path = Path(data_dir) / DAILY_DIR / f"settings-{now.date().isoformat()}.json"
    if path.exists():
        return None
    payload = {"day": now.date().isoformat(), "written_at": now.isoformat(timespec="seconds"), "versions": versions,
               "note": "Settings in force when this file was written (first start or first read of the trading day). "
                       "Secrets appear only as set / not set.",
               "settings": [{"id": r["id"], "group": r["group"], "value": r["display"], "status": r["status"],
                             "risk_class": r["risk_class"]} for r in rows if r.get("observable", True)]}
    _write_json(path, payload)
    return path


# -- completeness guard (used by ideas/tests/test_settings_registry.py) ---------------------------------

def settings_files(root: Path | None = None) -> list[str]:
    """Every settings file the registry must account for, relative to the repository root."""
    base = Path(root or REPO_ROOT)
    found = sorted(p.relative_to(base).as_posix() for p in (base / "core" / "config").glob("*.yaml")
                   if p.name != REGISTRY_PATH.name)
    for extra in ("core/backtest/settings.yaml", "deploy/ops.conf"):
        if (base / extra).is_file():
            found.append(extra)
    return found


def file_leaves(rel: str, root: Path | None = None) -> list[str]:
    data = Files(root).load(rel)
    if rel.endswith(".conf"):
        return sorted((data or {}).keys())
    return leaves(data) if isinstance(data, dict) else []


def ignore_matches(ignored: list[dict], rel: str, leaf: str) -> dict | None:
    for item in ignored:
        if item.get("file") in (rel, "*") and fnmatch.fnmatchcase(leaf, item.get("pattern", "")):
            return item
    return None


def uncovered(registry: dict, root: Path | None = None) -> list[tuple[str, str]]:
    """Leaf keys that are neither registered nor ignored with a reason: a new setting nobody explained."""
    paths: dict[str, list[str]] = {}
    for entry in registry["settings"]:
        src = entry.get("source") or {}
        if src.get("kind") == "yaml":
            paths.setdefault(src["file"], []).append(src["path"])
        elif src.get("kind") == "conf":
            paths.setdefault(src["file"], []).append(src["key"])
    out = []
    for rel in settings_files(root):
        for leaf in file_leaves(rel, root):
            if any(covers(p, leaf) for p in paths.get(rel, [])):
                continue
            if ignore_matches(registry.get("ignored") or [], rel, leaf):
                continue
            out.append((rel, leaf))
    return out


# ── VALIDATED_BY_FIT (T-3010, owner decision 6 Nov 2026 05:30 IST) ─────────────────────────────────────────────────
# A value fitted on our own recorded data is not a primary source (VALIDATED needs one, D-004), but a pre-registered
# fit whose holdout was read once is more than UNCALIBRATED. Such a row says VALIDATED_BY_FIT and carries
# ``fit_evidence``: {prereg (repo path of the pre-registration, committed before the run), prereg_sha256 (of the file
# with LF line ends: the committed bytes), report (the study report), holdout_digest (the row of
# core/backtest/holdout_spent.jsonl recording the one holdout read: digest = prereg_sha256[:16], prereg_file = the
# pre-registration's name), sessions {development, holdout} (both > 0), value (the fitted value = the row's own value),
# fit_date (YYYY-MM-DD, not in the future)}. Anything missing or not matching fails the guard (closed).

VALIDATED_BY_FIT = "VALIDATED_BY_FIT"
# T-1023 (owner 16 Nov 2026: every UNCALIBRATED setting is UNCALIBRATED, VALIDATED or OWNER CHOICE): a value that makes
# no claim about the market (an on/off switch, words, presentation, an operations pace or bound, a statistics
# convention, the owner's own advisory line) is OWNER_CHOICE with a ``choice`` sentence saying why; UNCALIBRATED is
# then left for market thresholds still to fit. Never on a SAFETY_LIMIT.
OWNER_CHOICE = "OWNER_CHOICE"
HOLDOUT_LEDGER = "core/backtest/holdout_spent.jsonl"
_HEX = re.compile(r"[0-9a-f]+")
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def _lf_sha256(path: Path) -> str:
    from hashlib import sha256
    return sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _ledger_rows(path: Path) -> list[dict]:
    rows = []
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict):
                rows.append(row)
    return rows


def fit_evidence_problems(fe: Any, value: Any, root: Path | None = None, status: str | None = VALIDATED_BY_FIT,
                          today: date | None = None) -> list[str]:
    """Why a VALIDATED_BY_FIT row's ``fit_evidence`` (``fe``) does not prove its ``value`` ([] when it does). Reads only
    the pre-registration and the holdout ledger under ``root`` (default the repository)."""
    base = Path(root or REPO_ROOT)
    if status != VALIDATED_BY_FIT:
        return [f"fit_evidence on a {status} row: only a VALIDATED_BY_FIT row carries it"]
    if not isinstance(fe, dict):
        return ["VALIDATED_BY_FIT needs fit_evidence {prereg, prereg_sha256, report, holdout_digest, sessions, value, "
                "fit_date}"]
    problems = []
    prereg, sha = str(fe.get("prereg") or ""), str(fe.get("prereg_sha256") or "")
    if not (len(sha) == 64 and _HEX.fullmatch(sha)):
        problems.append(f"fit_evidence.prereg_sha256 {sha!r} is not a sha256")
    path = base / prereg if prereg else None
    if path is None or not path.is_file():
        problems.append(f"fit_evidence.prereg {prereg!r} is not a file in the repository")
    elif _lf_sha256(path) != sha:
        problems.append(f"fit_evidence.prereg {prereg} does not hash to prereg_sha256 (changed after the fit?)")
    if not str(fe.get("report") or "").strip():
        problems.append("fit_evidence.report missing (the study report path)")
    digest = str(fe.get("holdout_digest") or "")
    if not (len(digest) == 16 and _HEX.fullmatch(digest)) or not sha.startswith(digest):
        problems.append(f"fit_evidence.holdout_digest {digest!r} is not the pre-registration's holdout digest "
                        "(prereg_sha256[:16])")
    else:
        hit = [r for r in _ledger_rows(base / HOLDOUT_LEDGER) if r.get("digest") == digest]
        if not hit:
            problems.append(f"fit_evidence.holdout_digest {digest}: no row in {HOLDOUT_LEDGER} (holdout not read once)")
        elif prereg and not any(r.get("prereg_file") == Path(prereg).name for r in hit):
            problems.append(f"fit_evidence.holdout_digest {digest}: the ledger row names another pre-registration")
    sessions = fe.get("sessions")
    if not (isinstance(sessions, dict) and all(type(sessions.get(k)) is int and sessions[k] > 0
                                               for k in ("development", "holdout"))):
        problems.append("fit_evidence.sessions needs {development, holdout} session counts > 0")
    if "value" not in fe or _plain(fe.get("value")) != _plain(value):
        problems.append(f"fit_evidence.value {fe.get('value')!r} is not the row's value {value!r}")
    text = str(fe.get("fit_date") or "")
    try:
        day = date.fromisoformat(text) if _DAY.fullmatch(text) else None
    except ValueError:
        day = None
    if day is None or day > (today or datetime.now(IST).date()):
        problems.append(f"fit_evidence.fit_date {fe.get('fit_date')!r} is not a past YYYY-MM-DD date")
    return problems


# ── the calibration record of a setting (owner, 21 Nov 2026: "everything must be studied, nothing left untested") ───────
# A row whose status is UNCALIBRATED or UNVALIDATED carries ``calibration``: {class, state, ...}, so the report below can
# say per CLASS what is left and why, and a row can leave the report only by a recorded study, a citation, a documented
# effect or a justified reclassification, never by being forgotten.
#   class  MARKET       a market or trading parameter a backtest can calibrate
#          SAFETY       a safety or risk limit the owner chose: not fitted to profit, its EFFECT is measured or documented
#          SOURCE       a value that comes from a primary source (exchange, SEBI, broker): needs a citation, not a backtest
#          OPERATIONAL  no market meaning (a switch, a pace, a bound); the row is then OWNER_CHOICE with its ``choice``
#   open states (the row stays in the report): DUE_STUDY (data exists, the study is still to run), NEEDS_DATA (the data is
#          not captured yet: ``next`` says what to record), AWAITING_EDGE_STUDY (covered by the edge search; closes on its
#          stored result), SOURCE_DUE (a citation is still to be added)
#   closed states (the row leaves the report): STUDIED (a pre-registered walk-forward study is recorded: ``study`` {id,
#          verdict, record, span, n, metric, range, date}), SOURCED (cited: the row's ``evidence``), EFFECT_DOCUMENTED (a
#          safety switch or size unit whose effect is fixed by code and pinned by a test, said in ``why``), OPERATIONAL.
CALIBRATION_CLASSES = ("MARKET", "SAFETY", "SOURCE", "OPERATIONAL")
CALIBRATION_OPEN = ("DUE_STUDY", "NEEDS_DATA", "AWAITING_EDGE_STUDY", "SOURCE_DUE")
CALIBRATION_CLOSED = ("STUDIED", "SOURCED", "EFFECT_DOCUMENTED", "OPERATIONAL")
# NO_EDGE (stage 3): the setting reads something that was studied and shows no measured edge at any value tried ("context only")
CALIBRATION_VERDICTS = ("KEPT", "FLAT", "CHANGE_PROPOSED", "EFFECT_MEASURED", "NO_EDGE", "INSUFFICIENT")
CALIBRATION_DATA = ("exists", "partial", "not_recorded")
_STUDY_FIELDS = ("id", "verdict", "record", "span", "n", "metric", "range", "date")


def calibration_problems(entry: dict, root: Path | None = None) -> list[str]:
    """Why a row's ``calibration`` block is not valid ([] when it is). Every UNCALIBRATED / UNVALIDATED row must carry one."""
    rid, cal, status = entry.get("id", "?"), entry.get("calibration"), entry.get("status")
    if cal is None:
        return [f"{rid}: {status} needs a calibration block (class, state, why, next)"] if status in CALIBRATION_STATUSES else []
    if not isinstance(cal, dict):
        return [f"{rid}: calibration is not a block"]
    problems = []
    cls, state = cal.get("class"), cal.get("state")
    if cls not in CALIBRATION_CLASSES:
        problems.append(f"{rid}: bad calibration class {cls}")
    if state not in CALIBRATION_OPEN + CALIBRATION_CLOSED:
        problems.append(f"{rid}: bad calibration state {state}")
    if cal.get("data") not in (None,) + CALIBRATION_DATA:
        problems.append(f"{rid}: bad calibration data {cal.get('data')}")
    if state in CALIBRATION_OPEN:
        if status not in CALIBRATION_STATUSES:
            problems.append(f"{rid}: open calibration state {state} on a {status} row")
        for key in ("why", "next", "data"):
            if not str(cal.get(key) or "").strip():
                problems.append(f"{rid}: open calibration state {state} needs {key}")
        if state == "NEEDS_DATA" and not str(cal.get("earliest") or "").strip():
            problems.append(f"{rid}: NEEDS_DATA needs earliest (the date a study can run, or the event it waits for)")
        if state == "SOURCE_DUE" and cls != "SOURCE":
            problems.append(f"{rid}: SOURCE_DUE belongs to class SOURCE")
        if cls == "OPERATIONAL":
            problems.append(f"{rid}: an OPERATIONAL row is never open")
    if state == "OPERATIONAL" and (cls != "OPERATIONAL" or status != OWNER_CHOICE):
        problems.append(f"{rid}: OPERATIONAL is class OPERATIONAL and status OWNER_CHOICE with its choice")
    if state == "SOURCED" and not (entry.get("evidence") or str(cal.get("why") or "").strip()):
        problems.append(f"{rid}: SOURCED needs evidence or the reading in why")
    if state == "EFFECT_DOCUMENTED" and (cls != "SAFETY" or not str(cal.get("why") or "").strip()):
        problems.append(f"{rid}: EFFECT_DOCUMENTED is class SAFETY and says the effect in why")
    if state == "STUDIED":
        study = cal.get("study")
        if not isinstance(study, dict):
            problems.append(f"{rid}: STUDIED needs a study block {{{', '.join(_STUDY_FIELDS)}}}")
        else:
            problems += [f"{rid}: study.{k} missing" for k in _STUDY_FIELDS if study.get(k) in (None, "")]
            if study.get("verdict") not in CALIBRATION_VERDICTS:
                problems.append(f"{rid}: bad study verdict {study.get('verdict')}")
            if study.get("verdict") == "INSUFFICIENT":
                problems.append(f"{rid}: an INSUFFICIENT study is NEEDS_DATA, not STUDIED")
            record = str(study.get("record") or "")
            if record and not (Path(root or REPO_ROOT) / record).is_file():
                problems.append(f"{rid}: study.record {record} is not a file in the repository")
    return problems


def registry_problems(registry: dict, root: Path | None = None) -> list[str]:
    """Entries whose file or key does not exist, duplicate ids, missing fields, ignore rules that match nothing."""
    files, problems, seen = Files(root), [], set()
    required = ("id", "group", "source", "label", "meaning", "unit", "range", "risk_class", "status", "decided_by", "how_to_change",
                "enforcement")
    risk = {"TRADING_RULE", "SAFETY_LIMIT", "OPERATIONS", "DISPLAY"}
    status = {"VALIDATED", VALIDATED_BY_FIT, "UNVALIDATED", "UNCALIBRATED", "DECISION_PENDING", "NOT_APPLICABLE", OWNER_CHOICE}
    for entry in registry["settings"]:
        rid = entry.get("id", "?")
        for key in required:
            if entry.get(key) in (None, ""):
                problems.append(f"{rid}: missing {key}")
        if rid in seen:
            problems.append(f"{rid}: duplicate id")
        seen.add(rid)
        if entry.get("group") not in (registry.get("groups") or {}):
            problems.append(f"{rid}: unknown group {entry.get('group')}")
        if entry.get("risk_class") not in risk:
            problems.append(f"{rid}: bad risk_class {entry.get('risk_class')}")
        if entry.get("status") not in status:
            problems.append(f"{rid}: bad status {entry.get('status')}")
        if entry.get("status") == OWNER_CHOICE and not str(entry.get("choice") or "").strip():
            problems.append(f"{rid}: OWNER_CHOICE needs choice (why it is a choice, not a market value to fit)")
        if entry.get("status") == OWNER_CHOICE and entry.get("risk_class") == "SAFETY_LIMIT":
            problems.append(f"{rid}: a SAFETY_LIMIT is never only a choice: VALIDATED, UNVALIDATED or UNCALIBRATED")
        if entry.get("status") == VALIDATED_BY_FIT or "fit_evidence" in entry:
            problems += [f"{rid}: {p}" for p in fit_evidence_problems(entry.get("fit_evidence"), entry.get("default"),
                                                                      root, entry.get("status"))]
        problems += calibration_problems(entry, root)
        if entry.get("decided_by") not in ("USER", "ARCHITECT"):
            problems.append(f"{rid}: bad decided_by")
        if entry.get("enforcement") not in ENFORCEMENT_VALUES:
            problems.append(f"{rid}: bad enforcement {entry.get('enforcement')}")
        src = entry.get("source") or {}
        kind = src.get("kind")
        if kind == "yaml":
            data = files.load(src.get("file", ""))
            if data is None or not path_exists(data, src.get("path", "")):
                problems.append(f"{rid}: {src.get('file')} has no key {src.get('path')}")
        elif kind == "conf":
            if src.get("key") not in (files.load(src.get("file", "")) or {}):
                problems.append(f"{rid}: {src.get('file')} has no key {src.get('key')}")
        elif kind == "env":
            if not re.fullmatch(r"[A-Z][A-Z0-9_]*", str(src.get("name", ""))):
                problems.append(f"{rid}: bad environment name")
            if src.get("secret") and entry.get("default") not in (None, ""):
                problems.append(f"{rid}: a secret entry must not carry a default value")
        elif kind != "manual":
            problems.append(f"{rid}: unknown source kind {kind}")
    for item in registry.get("ignored") or []:
        if not item.get("reason"):
            problems.append(f"ignored {item.get('file')} {item.get('pattern')}: reason missing")
        rels = settings_files(root) if item.get("file") == "*" else [item.get("file")]
        if not any(fnmatch.fnmatchcase(leaf, item.get("pattern", "")) for rel in rels for leaf in file_leaves(rel, root)):
            problems.append(f"ignored {item.get('file')} {item.get('pattern')}: matches no key (stale)")
    return problems


# ── code constants (T-1193) ───────────────────────────────────────────────────────────────────────────────
# A trading value written as a module constant must not escape the registry. Every module-level UPPER_CASE constant
# whose value is a number, or a tuple/list/dict of numbers, in the `code_constants.scope` folders must be classified
# by exactly one `code_constants.constants` entry. TRADING_VALUE and MARKET_FACT entries name one constant and record
# its value (a silent change fails the guard) and status; VALIDATED needs evidence. Other classes give a reason.

CODE_VALUE_CLASSES = ("TRADING_VALUE", "MARKET_FACT")
CODE_OTHER_CLASSES = ("OPERATIONS", "PROTOCOL", "MATH", "DISPLAY")
_CONST_NAME = re.compile(r"_?[A-Z][A-Z0-9_]*")


def _numeric_node(node: Any) -> bool:
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        node = node.operand
    if isinstance(node, (ast.Tuple, ast.List)) and node.elts:
        return all(_numeric_node(e) for e in node.elts)
    if isinstance(node, ast.Dict) and node.values:
        return (all(isinstance(k, ast.Constant) for k in node.keys)        # literal keys only (not names / ** spread)
                and all(_numeric_node(v) for v in node.values))
    return isinstance(node, ast.Constant) and type(node.value) in (int, float)


def _plain(value: Any) -> Any:
    if isinstance(value, (tuple, list)):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    return value


def code_constants_found(scope: list[str], root: Path | None = None) -> dict[tuple[str, str], Any]:
    """(repo-relative file, NAME) -> literal value of every numeric module-level constant in ``scope`` (tests excluded)."""
    base = Path(root or REPO_ROOT)
    files: list[Path] = []
    for rel in scope:
        path = base / rel
        files.extend([path] if path.is_file() else sorted(path.rglob("*.py")))
    found: dict[tuple[str, str], Any] = {}
    for path in files:
        rel = path.relative_to(base).as_posix()
        if "/tests/" in f"/{rel}" or path.name.startswith("test_") or path.name == "conftest.py":
            continue
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                name, value = node.targets[0].id, node.value
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
                name, value = node.target.id, node.value
            else:
                continue
            if _CONST_NAME.fullmatch(name) and _numeric_node(value):
                found[(rel, name)] = _plain(ast.literal_eval(value))
    return found


def code_constant_problems(registry: dict, root: Path | None = None) -> list[str]:
    """Unclassified constants, entries naming a constant that does not exist, wrong recorded values, bad fields."""
    block = registry.get("code_constants") or {}
    scope = block.get("scope") or []
    if not scope:
        return ["code_constants.scope is missing"]
    found = code_constants_found(scope, root)
    problems: list[str] = []
    claimed: dict[tuple[str, str], int] = {}
    status = {"VALIDATED", VALIDATED_BY_FIT, "UNVALIDATED", "UNCALIBRATED"}
    for i, entry in enumerate(block.get("constants") or []):
        cls, rel = entry.get("class"), entry.get("file", "")
        names = [entry["name"]] if entry.get("name") else list(entry.get("names") or [])
        where = f"code_constants[{i}] {rel} {','.join(names) or '?'}"
        if not names:
            problems.append(f"{where}: no name")
        for name in names:
            key = (rel, name)
            claimed[key] = claimed.get(key, 0) + 1
            if key not in found:
                problems.append(f"{where}: {rel} has no numeric constant {name} (stale entry)")
        if cls in CODE_VALUE_CLASSES:
            if not entry.get("name"):
                problems.append(f"{where}: a {cls} entry names exactly one constant (name:)")
            elif (rel, entry["name"]) in found and _plain(entry.get("value")) != found[(rel, entry["name"])]:
                problems.append(f"{where}: recorded value {entry.get('value')!r} differs from the code "
                                f"{found[(rel, entry['name'])]!r} (a trading value changed without the registry)")
            if entry.get("status") not in status:
                problems.append(f"{where}: bad status {entry.get('status')}")
            if not entry.get("meaning"):
                problems.append(f"{where}: missing meaning")
            if entry.get("status") == "VALIDATED":
                evidence = entry.get("evidence") or []
                if not evidence or not all(isinstance(e, dict) and str(e.get("url", "")).startswith("https://")
                                           and e.get("title") and e.get("retrieved") for e in evidence):
                    problems.append(f"{where}: VALIDATED needs evidence [{{url, title, retrieved}}]")
            if entry.get("status") == VALIDATED_BY_FIT or "fit_evidence" in entry:
                problems += [f"{where}: {p}" for p in fit_evidence_problems(entry.get("fit_evidence"),
                                                                            entry.get("value"), root, entry.get("status"))]
        elif cls in CODE_OTHER_CLASSES:
            if not entry.get("reason"):
                problems.append(f"{where}: missing reason")
        else:
            problems.append(f"{where}: bad class {cls}")
    for key in sorted(found):
        if claimed.get(key, 0) == 0:
            problems.append(f"{key[0]} {key[1]} = {found[key]!r}: unclassified code constant (add it to "
                            "code_constants in core/config/settings_registry.yaml)")
        elif claimed[key] > 1:
            problems.append(f"{key[0]} {key[1]}: classified more than once")
    return problems


# ── the overview ──────────────────────────────────────────────────────────────────────────────────────────

_NOTE_CITATION = re.compile(r"(https?://[^\s,;()]+)[^()]{0,80}?retrieved (\d{4}-\d{2}-\d{2})")


def citations(entry: dict) -> list[dict]:
    """T-1548 (live 29 Oct: the citations were in the registry but never on screen): the row's primary sources as
    [{url, title, retrieved}] from its ``evidence`` block; a row without one gets the sources its note cites as
    '(URL, retrieved YYYY-MM-DD' (title None), so an UNVALIDATED row still shows what was read and when."""
    out = [{"url": str(e.get("url") or ""), "title": e.get("title"), "retrieved": str(e.get("retrieved") or "") or None}
           for e in (entry.get("evidence") or []) if isinstance(e, dict) and e.get("url")]
    if out:
        return out
    return [{"url": url, "title": None, "retrieved": day} for url, day in _NOTE_CITATION.findall(str(entry.get("note") or ""))]


SCHEDULE_FILE = "core/config/session_schedule.yaml"
_SEGMENT_WORDS = (("FO", "F&O"), ("CM_CAS", "cash market (F&O stocks)"))


def special_session_rows(files: Files) -> list[dict]:
    """T-1548: one read-only row per special session of the one schedule (Muhurat Sun 8 Nov 2026, Budget Sun 1 Feb
    2026): its hours by segment, whether the schedule serves it (shared.session) and the circulars it was read from.
    Not a registry setting: the exchange decides it; the row only shows it with its citation."""
    raw = files.load(SCHEDULE_FILE)
    try:
        if str(MIA_DIR) not in sys.path:
            sys.path.append(str(MIA_DIR))
        import shared.session
        sched = shared.session.load(files.resolve(SCHEDULE_FILE))
        served, problems = sched.special, sched.special_problems
    except Exception:  # noqa: BLE001 - display only: the row then says the schedule could not confirm it
        served, problems = {}, {}
    rows = []
    for sp in (raw.get("special_sessions") or []) if isinstance(raw, dict) else []:
        if not isinstance(sp, dict) or not sp.get("date"):
            continue
        day = str(sp["date"])
        try:
            weekday = date.fromisoformat(day).strftime("%a %d %b %Y")
        except ValueError:
            weekday = day
        segs = sp.get("segments") or {}
        hours = [f"{word} {segs[k]['continuous'][0]}-{segs[k]['continuous'][1]}" for k, word in _SEGMENT_WORDS
                 if isinstance(segs.get(k), dict) and segs[k].get("continuous")]
        auction = (segs.get("CM_CAS") or {}).get("auction")
        if auction:
            hours.append(f"closing auction {auction[0]}-{auction[1]}")
        span = sp.get("session_span") or []
        text = "; ".join(hours) + (f" (whole session {span[0]}-{span[1]} IST)" if len(span) == 2 else "")
        state = ("served by the session schedule" if day in served
                 else f"not served: {problems[day]}" if day in problems else "not confirmed by the session schedule")
        rows.append({
            "id": f"schedule.special_session.{day}", "group": "rules",
            "label": f"Special session: {sp.get('name') or sp.get('id')} ({weekday})",
            "meaning": (f"An NSE trading session on an otherwise closed day, with its own hours (IST); {state}. "
                        "Alerts, approvals, square-off reminders and the change freeze follow these hours that day."),
            "unit": "IST", "range": None, "risk_class": "TRADING_RULE",
            "status": "VALIDATED" if day in served else "UNVALIDATED", "decided_by": None,
            "how_to_change": "Only from the NSE circular (URL, title, read date) in session_schedule.yaml special_sessions.",
            "note": sp.get("notes"), "glance": None, "enforcement": "ENFORCED" if day in served else "NOT_ENFORCED",
            "enforcement_evidence": "core/shared/session.py Schedule.special_session", "evidence": citations(sp),
            "where": f"{SCHEDULE_FILE} : special_sessions {sp.get('id')}", "default": None, "value": text,
            "display": text, "origin": "file", "observable": True, "secret": False, "differs_from_default": False})
    return rows


def build_rows(registry: dict, files: Files, environ: dict[str, str], environ_scope: str = "orchestrator") -> list[dict]:
    rows = []
    for entry in registry["settings"]:
        eff = effective(entry, files, environ, environ_scope)
        src = entry.get("source") or {}
        where = (f"{src.get('file')} : {src.get('path')}" if src.get("kind") == "yaml"
                 else f"{src.get('file')} : {src.get('key')}" if src.get("kind") == "conf"
                 else f"environment variable {src.get('name')}" if src.get("kind") == "env" else "not a file setting")
        row = {k: entry.get(k) for k in ("id", "group", "label", "meaning", "unit", "range", "risk_class", "status",
                                         "decided_by", "how_to_change", "note", "glance", "enforcement",
                                         "enforcement_evidence", "runtime_override", "calibration")}
        row["evidence"] = citations(entry)
        row.update({"where": where, "default": entry.get("default") if not src.get("secret") else None,
                    "value": eff.get("value"), "display": eff.get("display"), "origin": eff.get("origin"),
                    "observable": eff.get("observable", True), "secret": bool(src.get("secret")),
                    "differs_from_default": differs_from_default(entry, eff)})
        if src.get("secret"):
            row["secret_set"] = eff.get("secret_set")
            row["value"] = None            # never carry a secret value
        rows.append(row)
    return rows


def _anchor_fields(value: Any, is_anchor) -> dict[str, str]:
    """{'': anchor} for a value that is an anchor, {key: anchor} for a block's top-level anchor values, else {}."""
    if is_anchor(value):
        return {"": str(value).strip()}
    if isinstance(value, dict):
        return {str(k): str(v).strip() for k, v in value.items() if is_anchor(v)}
    return {}


def resolve_anchors(rows: list[dict], files: Files, now: datetime | None = None) -> None:
    """Owner 17 Oct (Settings showed 'INDEX.close' as a value): a value that is a session-schedule anchor
    ('INDEX.close', 'CM_CAS.open', 'FO.close-20m') gets ``resolved`` = the clock time it means for today's session, or
    for the next trading day when today has none, by shared.session.resolve_time (the resolver the RiskEngine and the
    idea gate use). Display only: ``value`` / ``display`` keep the anchor, so snapshots and diffs are unchanged.
    {session_date, session_is_today, era, fields: {'' | key: {anchor, time ('HH:MM' or None)}}, error?}."""
    try:
        if str(MIA_DIR) not in sys.path:
            sys.path.append(str(MIA_DIR))
        import shared.session
    except Exception:  # noqa: BLE001 - display only: the page shows the time as UNAVAILABLE
        return
    todo = [(row, _anchor_fields(row.get("value"), shared.session.is_anchor)) for row in rows if not row.get("secret")]
    todo = [(row, fields) for row, fields in todo if fields]
    if not todo:
        return
    sched = shared.session.load(files.resolve("core/config/session_schedule.yaml"))
    today = (now or datetime.now(IST)).astimezone(IST).date()
    day = today
    for _ in range(15):   # today if it is a trading day, else the next one (an UNVERIFIED day stops the search there)
        if sched.is_trading_day(day) is not False:
            break
        day += timedelta(days=1)
    else:
        day = today
    era = sched.era_of(day)
    for row, fields in todo:
        out = {}
        for key, anchor in fields.items():
            try:
                at = shared.session.resolve_time(anchor, day, sched)
            except Exception:  # noqa: BLE001 - an unreadable anchor resolves to nothing (shown as UNAVAILABLE)
                at = None
            out[key] = {"anchor": anchor, "time": at.strftime("%H:%M") if at else None}
        row["resolved"] = {"session_date": day.isoformat(), "session_is_today": day == today,
                           "era": era.id if era else None, "fields": out}
        if sched.errors:
            row["resolved"]["error"] = "; ".join(sched.errors)


def mark_changes(rows: list[dict], prev: dict | None, current: dict | None) -> None:
    """changed_since_last_release: now vs the previous different snapshot. changed_since_start: now vs this start."""
    now = values_map(rows)
    prev_vals = (prev or {}).get("values") or {}
    cur_vals = (current or {}).get("values") or {}
    for row in rows:
        rid = row["id"]
        row["changed_since_last_release"] = bool(prev) and rid in prev_vals and rid in now and prev_vals[rid] != now[rid]
        row["changed_since_start"] = bool(current) and rid in cur_vals and rid in now and cur_vals[rid] != now[rid]
        row["previous_value"] = prev_vals.get(rid) if row["changed_since_last_release"] and not row["secret"] else None


def glance(rows: list[dict]) -> list[dict]:
    # T-887: no personal 1R, daily budget or trades-per-day tile (removed, T-882 / T-874)
    order = ["capital_base", "last_entry", "engine_mode", "risk_gate", "backtest_gate"]   # T-2122: no trading mode
    by_tag = {r["glance"]: r for r in rows if r.get("glance")}
    out = []
    for tag in order:
        r = by_tag.get(tag)
        if r:
            out.append({"tag": tag, "id": r["id"], "label": r["label"], "value": r["display"], "unit": r["unit"],
                        "meaning": r["meaning"], "status": r["status"], "decided_by": r["decided_by"],
                        "enforcement": r.get("enforcement"),
                        "how_to_change": r["how_to_change"]})
    return out


CALIBRATION_STATUSES = ("UNCALIBRATED", "UNVALIDATED")
DECIDING_CLASSES = ("TRADING_RULE", "SAFETY_LIMIT")


def _rule_of(row: dict) -> str:
    """The rule a value belongs to, from its file ('risk.yaml: family_ladder' -> 'risk'); not a file setting: 'environment'."""
    where = str(row.get("where") or "")
    if " : " not in where:
        return "environment" if where.startswith("environment variable") else "other"
    return Path(where.split(" : ", 1)[0]).stem.replace("_", " ")


def _cal(row: dict) -> dict:
    cal = row.get("calibration")
    return cal if isinstance(cal, dict) else {}


def calibration_due(rows: list[dict]) -> dict:
    """The calibration report (T-3751, reworked 21 Nov 2026): every value still to be calibrated, sourced or studied, by
    CLASS (market, safety, source, operational) with its reason and next step, and what has been closed and how. A value is
    due when its registry status is UNCALIBRATED or UNVALIDATED and its calibration state is open (or it has none). It
    leaves the report only through a recorded study, a citation, a documented effect or a justified reclassification
    (OWNER_CHOICE). DISPLAY AND DOCUMENTATION ONLY: nothing reads this to decide, gate, rank or size anything, and it
    switches nothing off. A value is named by its registry id: what feeds it (the enforcement evidence) is that row's field
    in the overview's ``settings``."""
    due = [r for r in rows if r.get("status") in CALIBRATION_STATUSES and _cal(r).get("state") not in CALIBRATION_CLOSED]
    closed = [r for r in rows if _cal(r).get("state") in CALIBRATION_CLOSED]
    by_rule: dict[str, list[dict]] = {}
    for r in due:
        cal = _cal(r)
        decides = r.get("enforcement") == "ENFORCED" and r.get("risk_class") in DECIDING_CLASSES
        by_rule.setdefault(_rule_of(r), []).append({
            "id": r["id"], "label": r.get("label"), "status": r["status"], "decides": decides, "class": cal.get("class"),
            "state": cal.get("state") or "NOT_CLASSIFIED", "why": cal.get("why"), "next": cal.get("next"),
            **({"earliest": cal["earliest"]} if cal.get("earliest") else {})})   # stage 3: the date a waiting study can run
    rules = []
    for rule, values in by_rule.items():
        values.sort(key=lambda v: (not v["decides"], str(v["class"]), str(v["label"] or v["id"])))
        rules.append({"rule": rule, "count": len(values), "decides": sum(1 for v in values if v["decides"]),
                      "uncalibrated": sum(1 for v in values if v["status"] == "UNCALIBRATED"), "values": values})
    rules.sort(key=lambda g: (-g["decides"], -g["count"], g["rule"]))

    def tally(items: list[dict], key) -> dict[str, int]:
        out: dict[str, int] = {}
        for r in items:
            out[key(r)] = out.get(key(r), 0) + 1
        return dict(sorted(out.items()))
    return {"count": len(due), "decides": sum(g["decides"] for g in rules), "of": len(rows), "rules": rules,
            "by_class": tally(due, lambda r: _cal(r).get("class") or "NOT_CLASSIFIED"),
            "by_state": tally(due, lambda r: _cal(r).get("state") or "NOT_CLASSIFIED"),
            "closed": {"count": len(closed), "by_state": tally(closed, lambda r: _cal(r)["state"]),
                       "by_class": tally(closed, lambda r: _cal(r)["class"]),
                       "by_verdict": tally([r for r in closed if _cal(r)["state"] == "STUDIED"], lambda r: (_cal(r).get("study") or {}).get("verdict") or "UNKNOWN")},
            "basis": "A value is due when the registry marks it UNCALIBRATED (no study fixed it) or UNVALIDATED (no primary "
                     "source cited) and no recorded study, citation, documented effect or justified reclassification closes it. "
                     "'Decides' = the code acts on it as a trading rule or safety limit.",
            "not_this": "A report, never a gate: it changes no value and switches no rule off."}


def build_overview(registry: dict | None = None, files: Files | None = None, environ: dict[str, str] | None = None,
                   data_dir: Path | None = None, group: str | None = None, only_changed: bool = False,
                   environ_scope: str = "orchestrator", write_snapshots: bool = False, write_daily: bool = False, now: datetime | None = None) -> dict:
    registry = registry or load_registry()
    files = files or Files()
    environ = os.environ if environ is None else environ
    rows = build_rows(registry, files, environ, environ_scope) + special_session_rows(files)
    resolve_anchors(rows, files, now)
    config_dir = files.config_dir or (files.root / "core" / "config")
    versions = config_versions(config_dir)
    current = prev = None
    if data_dir:
        try:
            if write_snapshots:
                rotate_snapshot(Path(data_dir), values_map(rows), versions, now)
            if write_snapshots or write_daily:
                write_daily_snapshot(Path(data_dir), rows, versions, files, now)
        except OSError:
            pass
        current, prev = read_snapshots(Path(data_dir))
    mark_changes(rows, prev, current)
    changed = [r for r in rows if r["changed_since_last_release"]]
    pending = [r for r in rows if r["changed_since_start"]]
    shown = [r for r in rows if (not group or r["group"] == group) and (not only_changed or r["changed_since_last_release"] or r["changed_since_start"])]
    groups = [{"id": gid, "title": g.get("title"), "blurb": g.get("blurb"),
               "count": sum(1 for r in rows if r["group"] == gid)} for gid, g in (registry.get("groups") or {}).items()]
    return {"generated_at": (now or datetime.now(IST)).isoformat(timespec="seconds"), "read_only": True, "notice": NOTICE,
            "versions": versions,
            "baseline": {"previous_snapshot_at": (prev or {}).get("written_at"), "current_snapshot_at": (current or {}).get("written_at"),
                         "note": "Compared with the previous different snapshot; none yet means nothing has changed since tracking began."},
            "groups": groups, "glance": glance(rows), "calibration_due": calibration_due(rows),
            "changed_since_last_release": changed,
            "changed_since_start": pending, "count": len(shown), "settings": shown,
            "environment_note": "Environment values are those of the ideas service process; variables of other services "
                                "show as 'not visible here' with their documented default. Secrets show set / not set only."}


def router(settings: Any):
    """GET /api/ideas/settings-overview. Read-only; writes only the snapshot files next to the database."""
    from fastapi import APIRouter, Query

    api = APIRouter()
    data_dir = Path(settings.database_path).parent
    config_dir = Path(settings.config_dir)
    files_factory = lambda: Files(REPO_ROOT, config_dir if config_dir.is_absolute() else None)  # noqa: E731
    try:   # record the start snapshot now, so the previous one is kept before anything reads it
        build_overview(files=files_factory(), data_dir=data_dir, write_snapshots=True)
    except Exception:  # noqa: BLE001 - the overview must never stop the Orchestrator from starting
        pass

    @api.get("/api/ideas/settings-overview")
    def settings_overview(group: str | None = Query(None, pattern="^(limits|rules|engine|alerts|data|ops|safety)$"),
                          changed: bool = Query(False)):
        return build_overview(files=files_factory(), data_dir=data_dir, group=group, only_changed=changed, write_daily=True)

    return api
