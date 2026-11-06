"""T-1263 manual owner actions on an approved certification: withdraw, suspend, resume, rollback (each needs a reason).

    python -m backtest.core.approvals withdraw FAMILY SIDE --reason "why"
    python -m backtest.core.approvals suspend  FAMILY SIDE --reason "why"
    python -m backtest.core.approvals resume   FAMILY SIDE --reason "why"
    python -m backtest.core.approvals rollback FAMILY SIDE --to <manifest digest of an earlier approval> --reason "why"
    python -m backtest.core.approvals show     FAMILY SIDE     # approvals with their manifests and the last action

Owner only, never run by any job. Every action is appended to the gate store (approval_actions, append-only) and to the
certification ledger; the gate HOLDs a withdrawn, suspended or rolled-back approval (backtest/core/manifest.py).
It never approves, sizes or places anything; a new approval goes through ``certify approve`` or, T-2873, the owner's
go-live button (backtest.core.go_live: :func:`approve_cell` and :func:`act` below, the button's only writes).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from backtest import trial_ledger
from backtest.core import data_root, load_config
from backtest.core.gate_rules import ALL_MARKETS
from backtest.core.manifest import ACTIONS


def ledger_path(root: Path) -> Path:
    """The certification ledger (validation.yaml backtest_gate.certification_ledger) under the replay data root."""
    from backtest.splits import load_validation
    return root / ((load_validation().get("backtest_gate") or {}).get("certification_ledger",
                                                                      "backtest/certifications.jsonl"))


def approve_cell(store, family: str, side: str, ref: str, version: str, layers, ledger: Path | None,
                 now: datetime | None = None, now_parts: dict | None = None) -> tuple[list[dict], list[str]]:
    """T-2873: the owner go-live button's approval: attach ``ref`` to the CERTIFIED certification of one family x side
    (all market types) on each of ``layers`` for config ``version`` (GateStore.record_approval, the write ``certify
    approve`` makes) and append an OWNER_APPROVAL line per approved layer to the certification ledger, the line
    ``certify approve`` writes. certify.py is a fingerprinted backtest input (gate_store.IMPLEMENTATION_FILES: an edit
    there marks every stored result as an older version), so its own loop stays as it is. Never run by a job."""
    done, errors = [], []
    for lay in sorted(set(layers)):
        try:
            done.append(store.record_approval(family, side, ALL_MARKETS, lay, version, ref, now=now,
                                              now_parts=now_parts))
        except ValueError as exc:
            errors.append(f"{lay}: {exc}")
    if done and ledger is not None:
        trial_ledger.append_jsonl(ledger, [
            {"event": "OWNER_APPROVAL", "family": r["family"], "side": r["side"], "market_regime": r["market_regime"],
             "layer": r["layer"], "config_version": version, "approval_ref": r["approval_ref"],
             "approved_at": r["approved_at"]} for r in done])
    return done, errors


def act(store, layers: dict, family: str, side: str, action: str, reason: str, target: str | None,
        ledger: Path | None) -> tuple[list[dict], list[str]]:
    """Record ``action`` on every deciding layer of one family x side that has an owner-approved certification."""
    done, errors = [], []
    for lay in sorted(set(layers.values())):
        try:
            done.append(store.record_approval_action(family, side, ALL_MARKETS, lay, action, reason,
                                                     target_digest=target))
        except ValueError as exc:
            errors.append(f"{lay}: {exc}")
    if done and ledger is not None:
        trial_ledger.append_jsonl(ledger, [{"event": f"OWNER_{r['action']}", **r} for r in done])
    return done, errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=[a.lower() for a in ACTIONS] + ["show"])
    parser.add_argument("family")
    parser.add_argument("side")
    parser.add_argument("--reason", default="")
    parser.add_argument("--to", dest="target", help="rollback only: the manifest digest of an earlier approval")
    args = parser.parse_args(argv)
    from backtest.core import gate_store
    bt = load_config()
    root = data_root(bt)
    if root is None or not root.is_dir():
        print("no replay data root found (config/backtest.yaml data.roots or MIA_BACKTEST_DATA_DIR)", file=sys.stderr)
        return 2
    risk, _ = gate_store._blocks_source(gate_store.CONFIG_DIR)   # config/risk.yaml, the gate's own parse
    layers = ((risk.get("backtest_gate") or {}).get("layers") or {})
    store = gate_store.GateStore(gate_store.store_path(root, bt))
    store.initialize()
    if args.command == "show":
        for lay in sorted(set(layers.values())):
            for r in store.approved_certifications(args.family, args.side, ALL_MARKETS, lay):
                print(f"{lay} config {r['config_version']} approved {r['approved_at']} ref {r['approval_ref']} "
                      f"manifest {r.get('manifest_digest') or '-'}")
            print(f"{lay} last action: {json.dumps(store.latest_approval_action(args.family, args.side, ALL_MARKETS, lay))}")
        return 0
    if not args.reason.strip():
        print("a --reason is required", file=sys.stderr)
        return 2
    ledger = ledger_path(root)
    done, errors = act(store, layers, args.family, args.side, args.command.upper(), args.reason, args.target, ledger)
    for r in done:
        print(f"{r['action']} {r['family']} {r['side']} {r['layer']} (approval {r['approval_ref']}): {r['reason']}")
    for e in errors:
        print(f"not recorded {e}", file=sys.stderr)
    return 0 if done else 1


if __name__ == "__main__":
    raise SystemExit(main())
