"""The strategy register and the experiment registry (MM-MVP-026 / 027). Write-once, versioned JSON under local-data.

**Storage choice: versioned JSON files, one file per entry, created exclusively and never rewritten.** Why not an
append-only SQLite store: the research runs in WSL and writes to the Windows data folder (/mnt/d/MarketMind/local-data),
and SQLite's WAL mode (connect_db / Repository.connect, the only allowed connections) needs shared memory that the
Windows drive mount in WSL does not provide reliably; the same files must also be readable from Windows. One JSON file
per entry, opened with ``x`` (fails if it exists), is atomic per entry, readable anywhere, diffable, and cannot overwrite
an earlier entry: a change is a NEW version file with ``supersedes``. Nothing here is a live store and nothing live reads
it (research only).

Location: ``$MM_RESEARCH_REGISTRY`` when set, else ``<repo>/local-data/research/registry`` with ``strategies/`` and
``experiments/``. Ownership (docs/architecture/owners.yaml): the research/backtest domain (service ``jobs``, paths
``core/backtest/``), writers ``core/backtest/``; no other domain writes here.

Relation to the trial ledger (backtest.trial_ledger): that ledger COUNTS attempted variants for the multiple-testing
bar; this registry RECORDS what was tried, why, on which data, what came out and what was decided (failures too).

Option-lane scenarios (MM-MVP-026): ``sync_scenarios`` gives every scenario of option_lane.scenarios (B1, R, B2 ... T1)
one write-once strategy record per content config hash (a changed hash is a new version with ``supersedes``), so the
hash an alert's audit carries resolves to a record (System > Strategies flags one that does not). It reads the lane's
own facts from ``python -m ideas.ideas.option_lane.config_hash --scenarios`` in a child process (the hash rule lives
once, in ideas; no in-process import). Nightly job ``scenario_records`` (config/batches.yaml).

Independence rule: a candidate's result on the days it was tuned on is never evidence for promoting it. Such a result
carries ``validation`` = ``POST_TUNING`` ("post-initial-tuning comparison — not independent validation"), and
``can_promote`` refuses it.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

POST_TUNING = "post-initial-tuning comparison — not independent validation"
INDEPENDENT = "independent out-of-sample (no tuning on these days)"
MATURITIES = ("IDEA", "EXPERIMENTAL", "CANDIDATE", "APPROVED_LIVE", "RETIRED")
STRATEGY_FIELDS = ("id", "parent", "regime", "scenario", "config_hash", "periods", "metrics", "maturity")
EXPERIMENT_FIELDS = ("hypothesis", "baseline", "candidate", "changes", "dataset", "assumptions", "results", "decision",
                     "reason", "status")
STATUSES = ("OK", "FAILED")


def root() -> Path:
    explicit = os.getenv("MM_RESEARCH_REGISTRY", "").strip()
    if explicit:
        return Path(explicit)
    return Path(__file__).resolve().parents[3] / "local-data" / "research" / "registry"


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:60] or "entry"


def _digest(entry: dict) -> str:
    return hashlib.sha256(json.dumps(entry, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:10]


def _write(kind: str, entry: dict, base: Path | None) -> Path:
    folder = (base or root()) / kind
    folder.mkdir(parents=True, exist_ok=True)
    stamp = entry["recorded_at"][:19].replace(":", "").replace("-", "")
    path = folder / f"{stamp}-{_slug(entry.get('id') or entry.get('name') or kind)}-{entry['digest']}.json"
    with open(path, "x", encoding="utf-8") as fh:   # x: never overwrite an earlier entry
        json.dump(entry, fh, indent=1, sort_keys=True, default=str)
    return path


def read(kind: str, base: Path | None = None) -> list[dict]:
    """Every entry of ``kind`` ("strategies" or "experiments"), oldest first, each with its ``path``."""
    folder = (base or root()) / kind
    if not folder.is_dir():
        return []
    out = []
    for p in sorted(folder.glob("*.json")):
        entry = json.loads(p.read_text(encoding="utf-8"))
        entry["path"] = str(p)
        out.append(entry)
    return sorted(out, key=lambda e: (e["recorded_at"], e["path"]))


def validation(tuned_on: list[str], judged_on: list[str]) -> str:
    """The label of a result judged on ``judged_on`` for a candidate tuned on ``tuned_on``."""
    return POST_TUNING if set(tuned_on or ()) & set(judged_on or ()) else INDEPENDENT


def can_promote(tuned_on: list[str], judged_on: list[str]) -> tuple[bool, str]:
    """Never on the days it was tuned on; independent days only."""
    overlap = sorted(set(tuned_on or ()) & set(judged_on or ()))
    if overlap:
        return False, f"{POST_TUNING}: tuned on {', '.join(overlap)}"
    if not judged_on:
        return False, "no judged days"
    return True, INDEPENDENT


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def register_strategy(entry: dict, base: Path | None = None) -> Path:
    """Add one strategy version. Required: id, parent (None for a root), regime, scenario, config_hash, periods,
    metrics, maturity. A later version of the same id names the one it ``supersedes``; no file is ever rewritten."""
    missing = [f for f in STRATEGY_FIELDS if f not in entry]
    if missing:
        raise ValueError(f"strategy entry misses {', '.join(missing)}")
    if entry["maturity"] not in MATURITIES:
        raise ValueError(f"maturity must be one of {', '.join(MATURITIES)}")
    previous = [e for e in read("strategies", base) if e["id"] == entry["id"]]
    body = {**entry, "version": len(previous) + 1, "supersedes": previous[-1]["digest"] if previous else None,
            "recorded_at": entry.get("recorded_at") or _now()}
    body["digest"] = _digest({k: v for k, v in body.items() if k != "recorded_at"})
    return _write("strategies", body, base)


def register_experiment(entry: dict, base: Path | None = None) -> Path:
    """Add one experiment (successful or FAILED). Required: hypothesis, baseline, candidate, changes, dataset,
    assumptions, results, decision, reason, status; ``tuned_on`` / ``judged_on`` set ``validation``."""
    missing = [f for f in EXPERIMENT_FIELDS if f not in entry]
    if missing:
        raise ValueError(f"experiment entry misses {', '.join(missing)}")
    if entry["status"] not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)}")
    body = {**entry, "validation": validation(entry.get("tuned_on") or [], entry.get("judged_on") or []),
            "recorded_at": entry.get("recorded_at") or _now()}
    body["digest"] = _digest({k: v for k, v in body.items() if k != "recorded_at"})
    return _write("experiments", body, base)


def rule_hash(params: dict) -> str:
    """The 12-hex hash of a rule's settings (the same width as qualify.version)."""
    return hashlib.sha256(json.dumps(params, sort_keys=True).encode("utf-8")).hexdigest()[:12]


def file_ref(path: Path) -> dict:
    """A dataset reference: the file's path, size and SHA-256 (what a later reader checks the data against)."""
    path = Path(path)
    return {"path": str(path), "bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


# --------------------------------------------------------------------------------- option-lane scenario records (MVP 026)
SCENARIO_MATURITY = {"experimental": "EXPERIMENTAL", "shadow-validated": "CANDIDATE", "approved": "APPROVED_LIVE"}
SCENARIO_FACTS_COMMAND = ("-m", "ideas.ideas.option_lane.config_hash", "--scenarios")
SCENARIO_NOTE = ("option-lane scenario as configured (option_lane.scenarios); not yet measured: its results are the "
                 "nightly scorecard / challenger experiments")


def scenario_record_id(scenario_id: str) -> str:
    return f"lane-scenario-{scenario_id}"


def sync_scenarios(contract: dict, base: Path | None = None, recorded_at: str | None = None) -> dict:
    """One write-once strategy record per scenario content hash (MM-MVP-026). ``contract`` is the ideas lane's own
    scenario facts (``python -m ideas.ideas.option_lane.config_hash --scenarios``: the hash rule lives there once). A
    scenario whose hash already has a record is left alone; a changed hash is a NEW version of the same id with
    ``supersedes`` (register_strategy). The switch and the maturity are not part of the hash (MVP 029), so a maturity
    change alone adds no record. An invalid entry (``problem``) is never recorded: it cannot alert.
    Returns {"added": [paths], "kept": [ids], "skipped": [{id, why}]}."""
    have = {(e["id"], e.get("config_hash")) for e in read("strategies", base)}
    out: dict = {"added": [], "kept": [], "skipped": []}
    for s in contract.get("scenarios") or []:
        sid, digest = str(s.get("id") or ""), s.get("config_hash")
        if not sid or not isinstance(digest, str) or not digest:
            out["skipped"].append({"id": sid or "?", "why": "no id or config hash"})
            continue
        if s.get("problem"):
            out["skipped"].append({"id": sid, "why": f"invalid entry: {s['problem']}"})
            continue
        rid = scenario_record_id(sid)
        if (rid, digest) in have:
            out["kept"].append(sid)
            continue
        out["added"].append(register_strategy({
            "id": rid, "parent": contract.get("strategy_id"), "regime": ", ".join(s.get("regimes") or []) or "any",
            "scenario": f"{sid} {s.get('name') or ''}".strip(), "config_hash": digest,
            "maturity": SCENARIO_MATURITY.get(s.get("maturity"), "EXPERIMENTAL"),
            "scenario_id": sid, "engine": s.get("engine"), "scenario_version": s.get("version"),
            "periods": {}, "metrics": {}, "note": SCENARIO_NOTE,
            "recorded_at": recorded_at or _now()}, base))
        have.add((rid, digest))
    return out


def scenario_contract() -> dict:
    """The ideas lane's scenario facts, read from its own CLI in a child process (no in-process import of ideas)."""
    import subprocess
    import sys
    done = subprocess.run([sys.executable, *SCENARIO_FACTS_COMMAND], capture_output=True, text=True, timeout=120,
                          check=False)
    if done.returncode != 0:
        raise ValueError(f"scenario facts not read (exit {done.returncode}): {done.stderr.strip()[:300]}")
    return json.loads(done.stdout.strip().splitlines()[-1])


def main(argv=None) -> int:
    """``python -m backtest.research.registry --sync-scenarios [--facts FILE]``: the nightly scenario records.
    Exit 2 when the facts cannot be read; with no MM_RESEARCH_REGISTRY on this machine it says so and writes nothing."""
    import argparse
    import sys
    parser = argparse.ArgumentParser(description="Research registry upkeep (records only; no orders, no Kite).")
    parser.add_argument("--sync-scenarios", action="store_true", help="record every option-lane scenario hash")
    parser.add_argument("--facts", help="a scenario facts JSON file instead of the ideas lane's CLI")
    args = parser.parse_args(argv)
    if not args.sync_scenarios:
        parser.print_help()
        return 2
    try:
        contract = (json.loads(Path(args.facts).read_text(encoding="utf-8")) if args.facts else scenario_contract())
    except (OSError, ValueError) as exc:
        print(f"CONFIG: {exc}", file=sys.stderr)
        return 2
    if not os.getenv("MM_RESEARCH_REGISTRY", "").strip():
        print(f"scenario records not written: MM_RESEARCH_REGISTRY is not set on this machine "
              f"({len(contract.get('scenarios') or [])} scenarios read)")
        return 0
    result = sync_scenarios(contract)
    print(f"scenario records: {len(result['added'])} added, {len(result['kept'])} already recorded, "
          f"{len(result['skipped'])} skipped" + "".join(f"; {s['id']}: {s['why']}" for s in result["skipped"]))
    return 0


THIRTEEN = ["2026-10-23", "2026-10-26", "2026-10-27", "2026-10-28", "2026-10-29", "2026-10-30", "2026-11-02",
            "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06", "2026-11-08", "2026-11-09"]
TUNING = ["2026-10-23", "2026-10-26"]


def seed(reviews: Path, base: Path | None = None) -> list[Path]:
    """Register the 10 Nov baseline matrix and the router runs as the first entries (idempotent: an entry whose
    ``seed_key`` is already registered is left alone, never rewritten)."""
    have = {e.get("seed_key") for e in read("experiments", base)} | {e.get("seed_key") for e in read("strategies", base)}
    out = []
    dataset = {"days": THIRTEEN, "tuning_days": TUNING, "inputs": "9 Nov after-close volume backup "
               "(local-data/volume-backup/2026-11-09), 13 lane_check replay folders, scoring-only (no rule applied)"}
    runs = [
        ("matrix-baseline-2026-11-10", "2026-11-10-qualification-matrix-BASELINE",
         "Score every qualification rule of the grid on all 13 recorded days from one scoring-only replay per day",
         "the single live rule 3 of 4, ADX 20", "every grid rule", TUNING,
         "baseline: the reference every later run is compared with"),
        ("matrix-2026-11-10", "2026-11-10-qualification-matrix",
         "The same matrix after the regime labelling fix", "matrix-baseline-2026-11-10", "every grid rule", TUNING,
         "kept as the matrix of record for 10 Nov"),
        ("router-2026-11-10", "2026-11-10-regime-router-matrix",
         "A regime router (uptrend: 3 of 4 DI gap 10; downtrend: off; sideways: 4 of 5 with Fisher) beats the live single "
         "rule", "3 of 4, ADX 20", "regime router (live config)", THIRTEEN,
         "router deployed by the owner on 10 Nov; its picks were read from these same 13 days"),
        ("router-parity-2026-11-10", "2026-11-10-regime-router-matrix-parity",
         "Live and replay classify the regime on the same 260 closed 5-minute bars; numbers unchanged",
         "router-2026-11-10", "router with regime parity (T-3291)", THIRTEEN,
         "parity confirmed: every label and figure identical"),
    ]
    for key, stem, hyp, baseline, candidate, tuned, decision in runs:
        if key in have:
            continue
        md, csv_path = reviews / f"{stem}.md", reviews / f"{stem}.csv"
        refs = [file_ref(p) for p in (md, csv_path) if p.is_file()]
        if not refs:
            continue
        out.append(register_experiment({
            "seed_key": key, "name": key, "hypothesis": hyp, "baseline": baseline, "candidate": candidate,
            "changes": "see the report", "dataset": {**dataset, "files": refs},
            "assumptions": ["1 lot after costs (option_charges.round_trip)", "entry at the alert's ask",
                            "exit exactly at stop / T1 touch / plan-exit close (no bid, no spread, no gap)",
                            "same-day judge", "stop first when one bar touches both"],
            "results": {"report": str(md)}, "decision": decision,
            "reason": "first registry entries (owner MVP 11 Nov 2026): registered as recorded, never overwritten",
            "status": "OK", "tuned_on": tuned, "judged_on": THIRTEEN, "recorded_at": "2026-11-10T23:59:00+05:30"}, base))
    strategies = [
        ("strategy-live-single-rule", {"id": "lane-qualification-3of4-adx20", "parent": None, "regime": "any",
                                       "scenario": "options lane qualification",
                                       "maturity": "RETIRED", "note": "the single rule live before the router",
                                       "config_hash": rule_hash({"components": ["adx", "breakout", "ema", "market"],
                                                                 "min_agree": 3, "adx_min": 20, "min_di_gap": 0})}),
        ("strategy-router", {"id": "lane-regime-router", "parent": "lane-qualification-3of4-adx20",
                             "regime": "uptrend / downtrend / sideways", "scenario": "options lane qualification",
                             "maturity": "APPROVED_LIVE",
                             "note": "owner deployed 10 Nov 2026; picks read from the 13 days it is judged on",
                             "config_hash": "225165d800cb"}),
    ]
    for key, body in strategies:
        if key in have:
            continue
        out.append(register_strategy({**body, "seed_key": key,
                                      "periods": {"tuned_on": TUNING if "single" in key else THIRTEEN,
                                                  "judged_on": THIRTEEN},
                                      "metrics": {"report": str(reviews / "2026-11-10-regime-router-matrix-parity.md")},
                                      "recorded_at": "2026-11-10T23:59:00+05:30"}, base))
    return out


if __name__ == "__main__":
    import sys
    sys.exit(main())
