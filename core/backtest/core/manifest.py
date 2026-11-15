"""T-1263 / T-368 / T-1153 (owner approved 25 Oct 2026): one evidence manifest per certification approval, owner-only
withdraw / suspend / resume / rollback of an approval, and bounded experiment manifests with every attempted trial.

Manifest of an approval = four part fingerprints, recorded with the owner's approval (GateStore.record_approval):

* ``code``       the executable strategy, outcome and gate rules (gate_store.IMPLEMENTATION_FILES hashes)
* ``settings``   the versioned config files and blocks except the cost model, plus the gate config version
* ``dataset``    the certification's own evidence: its dev / holdout results and the exact holdout sessions
* ``cost_model`` config/costs.yaml

The gate re-derives the parts at decision time (cheap: gate_store.current_inputs is memoised). STRICTER ONLY: an
approval whose recorded digest no longer matches HOLDs (MANIFEST_MISMATCH); a matching digest, or an approval recorded
before manifests existed (no digest), behaves exactly as before. An owner action newer than the approval HOLDs
(WITHDRAWN, SUSPENDED, ROLLED_BACK); RESUME lifts a suspension; ROLLBACK names an earlier approved digest and only that
one is eligible. Actions are manual CLI commands (``python -m backtest.core.approvals``), each needs a reason;
nothing calls them automatically. Pure functions here; never a size, an order or an approval.
"""
from __future__ import annotations

import json
from hashlib import sha256
from typing import Any

PARTS = ("code", "settings", "dataset", "cost_model")
ACTIONS = ("WITHDRAW", "SUSPEND", "RESUME", "ROLLBACK")
HOLD_OF_ACTION = {"WITHDRAW": "WITHDRAWN", "SUSPEND": "SUSPENDED", "ROLLBACK": "ROLLED_BACK"}
TRIAL_STATUSES = ("DONE", "FAILED", "CANCELLED")
COSTS_KEY = "config/costs.yaml"


def _hash(value: Any, size: int = 16) -> str:
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()[:size]


def current_parts(config_version: str, inputs: dict[str, str]) -> dict[str, str]:
    """The code, settings and cost-model parts from gate_store.version_inputs / current_inputs (dataset comes from the
    certification itself)."""
    code = {k: v for k, v in inputs.items() if not k.startswith("config/")}
    settings = {k: v for k, v in inputs.items() if k.startswith("config/") and k != COSTS_KEY}
    return {"code": _hash(code), "settings": _hash({"config_version": config_version, **settings}),
            "cost_model": str(inputs.get(COSTS_KEY) or "<missing>")}


def dataset_digest(cert: dict) -> str:
    """The certification's evidence identity: its stored results and the exact holdout sessions it used."""
    return _hash({k: cert.get(k) for k in ("family", "side", "market_regime", "layer", "dev_json", "holdout_json",
                                           "holdout_sessions", "evaluated_at")})


def build(cert: dict, now_parts: dict[str, str]) -> dict:
    """The manifest recorded with an approval: the four parts and their digest."""
    parts = {**{k: now_parts[k] for k in ("code", "settings", "cost_model")}, "dataset": dataset_digest(cert)}
    return {"parts": parts, "digest": _hash(parts)}


def mismatch(cert: dict | None, now_parts: dict[str, str] | None) -> str | None:
    """Why an approved certification's manifest no longer matches, or None (matching, or no manifest recorded)."""
    digest = str((cert or {}).get("manifest_digest") or "").strip()
    if not digest:
        return None
    try:
        stored = json.loads(cert.get("manifest_json") or "null")["parts"]
    except (TypeError, ValueError, KeyError):
        return "the recorded manifest is unreadable"
    if _hash(stored) != digest:
        return "the recorded manifest does not hash to its digest"
    if not now_parts:
        return "the current code / settings / cost model fingerprint is unavailable"
    now = {**{k: now_parts.get(k) for k in ("code", "settings", "cost_model")}, "dataset": dataset_digest(cert)}
    changed = [k for k in PARTS if stored.get(k) != now.get(k)]
    return f"changed since the approval: {', '.join(changed)}" if changed else None


def action_hold(action: dict | None, cert: dict | None) -> tuple[str, str] | None:
    """The HOLD an owner action puts on this approval, or None. Only an action newer than the approval counts: a new
    certification approved after it starts clean."""
    if not action or str(action.get("action")) == "RESUME":
        return None
    approved_at = str((cert or {}).get("approved_at") or "")
    if approved_at and str(action.get("at") or "") <= approved_at:
        return None
    kind = str(action.get("action"))
    if kind == "ROLLBACK" and action.get("target_digest") and action["target_digest"] == (cert or {}).get("manifest_digest"):
        return None
    code = HOLD_OF_ACTION.get(kind, "OWNER_ACTION_UNKNOWN")
    return code, f"owner {kind.lower()} {action.get('at')}: {action.get('reason')}"


GO_LIVE_HOW = ("the owner presses Go live on the family's card (Research > My strategies; T-2873, backtest.core.go_live) "
               "or records an approval reference on a CERTIFIED holdout verdict (python -m backtest.core.certify approve "
               "FAMILY SIDE --ref REFERENCE); withdraw on the card or with python -m backtest.core.approvals (also "
               "suspend / rollback); the system never approves itself")


def go_live_switch(cert: dict | None, action: dict | None = None) -> dict:
    """T-2873: the owner go-live switch of one family x side, READ ONLY, from the gate store: its first holdout verdict
    (``cert``), the owner's approval reference on it (T-1152, the only way a family goes live) and the newest owner
    action on that cell (``action_hold``: a withdraw / suspend / rollback newer than the approval turns it OFF). ON only
    with a CERTIFIED verdict, a reference and no such hold; OFF otherwise (the default), with what is missing. The live
    gate still applies its own checks (the approval manifest, the gate mode). Never a new way to go live: nothing here
    writes, approves or routes. Pure."""
    cert = cert or {}
    ref = str(cert.get("approval_ref") or "").strip()
    certified = cert.get("verdict") == "CERTIFIED"
    hold = action_hold(action, cert) if certified and ref else None
    on = certified and bool(ref) and hold is None
    missing = (None if on else hold[1] if hold else "the owner's approval reference" if certified
               else "a CERTIFIED holdout verdict")
    return {"switch": "ON" if on else "OFF", "owner_approved": on, "approval_ref": ref or None,
            "approved_at": cert.get("approved_at") if ref else None, "certified": certified,
            "owner_hold": hold[0] if hold else None, "missing": missing, "read_only": True, "how": GO_LIVE_HOW}


# ── T-1153 bounded experiments ────────────────────────────────────────────────────────────────────────────────

def experiment(inputs: dict, bounds: dict[str, list], seed: int) -> dict:
    """A deterministic experiment identity from immutable inputs (a manifest digest, dataset id, versions), validated
    search bounds ({param: [low, high]}, low <= high, numbers) and the seed."""
    for name, span in bounds.items():
        if (not isinstance(span, (list, tuple)) or len(span) != 2
                or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in span) or span[0] > span[1]):
            raise ValueError(f"search bound {name}: need [low, high] numbers with low <= high, got {span!r}")
    if not inputs:
        raise ValueError("an experiment needs its immutable inputs (manifest digest, dataset, versions)")
    body = {"inputs": inputs, "bounds": {k: list(v) for k, v in bounds.items()}, "seed": int(seed)}
    return {**body, "experiment_id": _hash(body)}


def trial(exp: dict, variant: dict, status: str, reason: str = "") -> dict:
    """One attempted trial; FAILED and CANCELLED trials are recorded too and need a reason. Out-of-bounds refused."""
    if status not in TRIAL_STATUSES:
        raise ValueError(f"trial status must be one of {TRIAL_STATUSES}")
    if status != "DONE" and not str(reason).strip():
        raise ValueError(f"a {status} trial needs a reason")
    for name, value in variant.items():
        span = exp["bounds"].get(name)
        if span is None or not span[0] <= value <= span[1]:
            raise ValueError(f"trial parameter {name}={value!r} is outside the experiment's bounds {span}")
    return {"experiment_id": exp["experiment_id"], "trial_id": _hash({"e": exp["experiment_id"], "v": variant}),
            "variant": variant, "status": status, "reason": str(reason).strip()}


def record_trials(path, rows: list[dict]) -> int:
    """Append trials to an append-only JSONL ledger once each (a repeated trial_id is skipped). Returns rows added."""
    from pathlib import Path
    from backtest.trial_ledger import append_jsonl, read_rows
    path = Path(path)
    seen = {r.get("trial_id") for r in read_rows(path)}
    new = [r for r in rows if r["trial_id"] not in seen and not seen.add(r["trial_id"])]
    if new:
        append_jsonl(path, new)
    return len(new)
