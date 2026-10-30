"""T-870 / T-872: per idea family, what its rule is BASED ON and what it has MEASURED (READ MODEL, display only).

Owner, 16 Oct 2026: a trader must see at a glance what each idea's rule is based on and what it has actually measured.
The basis line and the family list come from config/family_basis.yaml; the measured edge is the latest D-19 study
result the repo holds: evaluate --json reports of replay_lab/tools/target_exit_study.py (globs in the yaml) and the
review tables transcribed in the yaml's ``study_records`` (T-557, T-869). Measure: the B0 (live rules) entries judged on
the UNDERLYING, T1 before the stop, against the TIMED no-skill rate (driftless walk with each idea's own distances that
must resolve before the 15:15 exit; D-19, docs/reviews/2026-10/postsession-2026-10-09/expert-D19-D22.md).

Never a gate: nothing here is read by a rule, the ranking, the risk gate or an approval, and no verdict hides, blocks or
sizes a card (D-006 / alert-flow audit). Pure: ``build`` reads files only; GET /api/orchestrator/family-evidence serves it.
"""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any, Iterable

import yaml
from fastapi import APIRouter, HTTPException

_log = logging.getLogger(__name__)
MIA = Path(__file__).resolve().parents[1]
REPO = MIA.parent
BASIS_PATH = MIA / "config" / "family_basis.yaml"
VALIDATION_PATH = MIA / "config" / "validation.yaml"
BELOW, AT, ABOVE, NOT_MEASURED = "BELOW_CHANCE", "AT_CHANCE", "ABOVE_CHANCE", "NOT_MEASURED"
VERDICTS = (BELOW, AT, ABOVE, NOT_MEASURED)
SPLITS = ("held_out", "development")
VARIANT = "B0"   # the live rules (target_exit_study VARIANTS)
DEFAULT_MIN_N = 30
VERDICT_RULE = ("Underlying T1-before-stop rate of the live rules (B0) vs the timed no-skill rate, held-out split "
                "first, judged on its 95 % interval (symmetric): ABOVE_CHANCE only when the lower bound (less its "
                "rounding) is above the no-skill rate (the D-19 test); BELOW_CHANCE only when the upper bound (plus its "
                "rounding) is below it; otherwise AT_CHANCE (no edge shown). No interval reported: AT_CHANCE, never "
                "BELOW / ABOVE. NOT_MEASURED when no study covers the group, or n is known and below "
                "validation.yaml reporting.min_n.")
NO_SKILL_BASIS = "timed driftless walk with the same distances, resolved before the 15:15 exit (D-19)"
GROUP_LABELS = {"STOCK_CE": "stock CE entries", "STOCK_PE": "stock PE entries", "ALL": "all staged entries"}


class BasisError(ValueError):
    """config/family_basis.yaml is missing or malformed: the route answers 503, the Desk shows 'unavailable'."""


def load_basis(path: Path | None = None) -> dict:
    path = Path(path or BASIS_PATH)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise BasisError(f"{path.name} unreadable: {type(exc).__name__}") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("families"), dict) or not raw["families"]:
        raise BasisError(f"{path.name}: no families")
    for name, fam in raw["families"].items():
        if not isinstance(fam, dict) or not str(fam.get("basis") or "").strip() or not fam.get("source") or not fam.get("status"):
            raise BasisError(f"{path.name}: family {name} needs basis, source and status")
    return raw


def min_n_of(path: Path | None = None) -> tuple[int, str]:
    try:
        raw = yaml.safe_load(Path(path or VALIDATION_PATH).read_text(encoding="utf-8")) or {}
        value = int(raw["reporting"]["min_n"])
        return value, "config/validation.yaml reporting.min_n"
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError):
        return DEFAULT_MIN_N, f"default {DEFAULT_MIN_N} (validation.yaml reporting.min_n unreadable)"


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _ci(v: Any) -> list[float] | None:
    if isinstance(v, (list, tuple)) and len(v) == 2 and all(_num(x) is not None for x in v):
        return [float(v[0]), float(v[1])]
    return None


def _measurement(group: str, split: str, row: dict, *, study: str, source: str, layer: str, as_of: str | None,
                 rounding: float) -> dict | None:
    rate, ns = _num(row.get("rate")), _num(row.get("no_skill"))
    if rate is None or ns is None:
        return None
    n = row.get("n")
    return {"group": group, "split": split, "measure": rate, "ci": _ci(row.get("ci")), "ci_rounding": rounding,
            "no_skill_rate": ns, "no_skill_untimed": _num(row.get("no_skill_untimed")),
            "n": int(n) if _num(n) is not None else None,
            "sessions": int(row["sessions"]) if _num(row.get("sessions")) is not None else None,
            "layer": layer, "as_of": as_of, "study": study, "source": source, "variant": VARIANT}


def record_measurements(basis: dict) -> list[dict]:
    """The review tables transcribed in family_basis.yaml study_records."""
    out = []
    for rec in basis.get("study_records") or []:
        if not isinstance(rec, dict):
            continue
        meta = {"study": str(rec.get("study") or "study"), "source": str(rec.get("source") or "config/family_basis.yaml"),
                "layer": str(rec.get("layer") or "UNKNOWN"), "as_of": str(rec.get("as_of")) if rec.get("as_of") else None,
                "rounding": float(_num(rec.get("ci_rounding")) or 0.0)}
        for row in rec.get("rows") or []:
            if isinstance(row, dict) and row.get("split") in SPLITS and row.get("group"):
                m = _measurement(str(row["group"]), row["split"], row, **meta)
                if m:
                    out.append(m)
    return out


def report_measurements(report: dict, source: str) -> list[dict]:
    """An evaluate --json report of target_exit_study: layers.<L>.results.UNDERLYING.B0.<group>.<split> summaries
    (t1_rate, t1_ci, no_skill_timed, n, sessions). as_of = the report's own as_of, else its newest session."""
    out = []
    for layer, body in ((report or {}).get("layers") or {}).items():
        if not isinstance(body, dict):
            continue
        sessions = [str(s)[:10] for s in (body.get("development") or []) + (body.get("held_out") or [])]
        as_of = str(report.get("as_of"))[:10] if report.get("as_of") else (max(sessions) if sessions else None)
        groups = (((body.get("results") or {}).get("UNDERLYING") or {}).get(VARIANT) or {})
        for group, parts in groups.items():
            if str(group).startswith("TIME") or not isinstance(parts, dict):
                continue
            for split in SPLITS:
                s = parts.get(split) or {}
                if not s.get("n"):
                    continue
                row = {"rate": s.get("t1_rate"), "ci": s.get("t1_ci"), "no_skill": s.get("no_skill_timed"),
                       "no_skill_untimed": s.get("no_skill"), "n": s.get("n"), "sessions": s.get("sessions")}
                m = _measurement(str(group), split, row, study=f"target_exit_study evaluate ({layer})", source=source,
                                 layer=str(layer), as_of=as_of, rounding=0.0)
                if m:
                    out.append(m)
    return out


def result_files(basis: dict, root: Path | None = None) -> list[Path]:
    root = Path(root or REPO)
    found: set[Path] = set()
    for pattern in basis.get("study_results") or []:
        found.update(p for p in root.glob(str(pattern)) if p.is_file())
    return sorted(found)


def verdict(m: dict | None, min_n: int) -> tuple[str, str]:
    if not m:
        return NOT_MEASURED, "no T1-versus-chance study of this group in the repo"
    if m["n"] is not None and m["n"] < min_n:
        return NOT_MEASURED, f"n {m['n']} is below min_n {min_n}: too few to judge"
    ns, ci, rounding = m["no_skill_rate"], m["ci"], m.get("ci_rounding") or 0.0
    if not ci:
        return AT, "interval not reported: no edge shown either way (never below / above without one)"
    if ci[0] - rounding > ns:
        return ABOVE, "the 95 % interval lies above the no-skill rate"
    if ci[1] + rounding < ns:
        return BELOW, "the 95 % interval lies below the no-skill rate"
    return AT, "the 95 % interval includes the no-skill rate: no edge shown"


def _runs(measurements: Iterable[dict], group: str) -> list[dict]:
    """One run per (source, layer, study) of this group, newest first (as_of, then more held-out sessions, then n)."""
    runs: dict[tuple, dict] = {}
    for m in measurements:
        if m["group"] == group:
            runs.setdefault((m["source"], m["layer"], m["study"]), {})[m["split"]] = m
    def key(run: dict) -> tuple:
        head = run.get("held_out") or run.get("development")
        return (head.get("as_of") or "", "held_out" in run, head.get("sessions") or 0, head.get("n") or 0)
    return sorted(runs.values(), key=key, reverse=True)


def _short(m: dict, min_n: int) -> dict:
    v, why = verdict(m, min_n)
    return {**m, "verdict": v, "verdict_reason": why}


def edge_of(measurements: list[dict], group: str | None, min_n: int, label: str | None = None) -> dict:
    """The latest run of the group: the held-out split as the headline (development if it has none), the other split
    of the same run as ``development``, older runs as ``history``."""
    base = {"group": group, "group_label": label or GROUP_LABELS.get(group or "", f"{group} entries" if group else None),
            "measure_name": "underlying T1 before stop (live rules, B0)", "no_skill_basis": NO_SKILL_BASIS}
    runs = _runs(measurements, group) if group else []
    if not runs:
        v, why = verdict(None, min_n)
        return {**base, "verdict": v, "verdict_reason": why, "measure": None, "no_skill_rate": None, "n": None,
                "sessions": None, "split": None, "layer": None, "as_of": None, "source": None, "study": None,
                "development": None, "history": []}
    run = runs[0]
    head = run.get("held_out") or run["development"]
    other = run.get("development") if head is run.get("held_out") else None
    return {**base, **_short(head, min_n), "development": _short(other, min_n) if other else None,
            "history": [_short(r.get("held_out") or r["development"], min_n) for r in runs[1:]]}


def build(basis_path: Path | None = None, root: Path | None = None, validation_path: Path | None = None) -> dict:
    """{families: {F: {label, basis, source, status, edge, groups}}, verdict_rule, ...}. Pure (reads files only)."""
    basis = load_basis(basis_path)
    min_n, min_n_source = min_n_of(validation_path)
    root = Path(root or REPO)
    measurements = record_measurements(basis)
    files, unreadable = [], []
    for path in result_files(basis, root):
        rel = path.relative_to(root).as_posix() if path.is_relative_to(root) else path.name
        try:
            measurements += report_measurements(json.loads(path.read_text(encoding="utf-8")), rel)
            files.append(rel)
        except (OSError, ValueError, AttributeError, TypeError) as exc:   # one bad report never hides the others
            unreadable.append({"file": rel, "error": type(exc).__name__})
            _log.warning("family_evidence_report_unreadable file=%s error=%s", rel, type(exc).__name__)
    families = {}
    for name, fam in basis["families"].items():
        sg = fam.get("study_groups") or {}
        stock = sg.get("stock")
        groups = {}
        if stock:
            groups["stock"] = edge_of(measurements, str(stock), min_n)
        for idx in sg.get("index") or []:
            groups[str(idx)] = edge_of(measurements, str(idx), min_n, f"{idx} staged entries (CE and PE together)")
        primary = "stock" if stock else (next(iter(groups)) if groups else None)
        families[name] = {"family": name, "label": fam.get("label") or name, "basis": str(fam["basis"]).strip(),
                          "source": fam["source"], "status": fam["status"],
                          "primary_group": primary,
                          "edge": groups[primary] if primary else edge_of(measurements, None, min_n),
                          "groups": groups}
    return {"families": families, "verdict_rule": VERDICT_RULE, "min_n": min_n, "min_n_source": min_n_source,
            "basis_file": "mia/config/family_basis.yaml", "study_files": files, "unreadable_study_files": unreadable,
            "never_a_gate": True,
            "note": "Information only: never a gate; no verdict hides, blocks or sizes an idea card (D-006)."}


# T-2248 (perf sweep 30 Oct: family-evidence 0.85 s in the session probe): every read re-parsed the basis and globbed and
# decoded every study report in the repo, although they change only with a deploy or a research run. The built answer
# is now kept (read_flights.KeptAnswers): an edit of the basis or validation file is read at once; a new or changed
# study report shows within KEEP_SECONDS (served while one background build replaces it up to SERVE_STALE_SECONDS, then
# built while the read waits). Information only (never a gate, D-006); technical windows, no trading value.
KEEP_SECONDS = 300.0
SERVE_STALE_SECONDS = 3600.0


def _file_stamp(*paths: Path) -> tuple:
    out = []
    for p in paths:
        try:
            st = p.stat()
            out.append((st.st_size, st.st_mtime_ns))
        except OSError:
            out.append(None)
    return tuple(out)


def build_router(basis_path: Path | None = None, root: Path | None = None) -> APIRouter:
    from orchestrator import clock as clk
    from orchestrator.read_flights import KeptAnswers
    router = APIRouter()
    kept = KeptAnswers(lambda: clk.monotonic(), lambda: KEEP_SECONDS, lambda: SERVE_STALE_SECONDS, 1,
                       on_error=lambda exc: _log.warning("family_evidence_rebuild_failed error=%s", exc))

    @router.get("/api/orchestrator/family-evidence")
    async def family_evidence():
        try:
            hard = _file_stamp(Path(basis_path or BASIS_PATH), VALIDATION_PATH)
            return (await kept.read("evidence", hard, None, lambda: asyncio.to_thread(build, basis_path, root)))[1]
        except BasisError as exc:
            _log.warning("family_evidence_unavailable error=%s", exc)
            raise HTTPException(503, f"Family evidence unavailable: {exc}") from exc

    return router
