"""T-1263 manual owner actions on an approved certification: withdraw, suspend, resume, rollback (each needs a reason).

    python -m replay_lab.backtest.approvals withdraw FAMILY SIDE --reason "why"
    python -m replay_lab.backtest.approvals suspend  FAMILY SIDE --reason "why"
    python -m replay_lab.backtest.approvals resume   FAMILY SIDE --reason "why"
    python -m replay_lab.backtest.approvals rollback FAMILY SIDE --to <manifest digest of an earlier approval> --reason "why"
    python -m replay_lab.backtest.approvals show     FAMILY SIDE     # approvals with their manifests and the last action

Owner only, never run by any job. Every action is appended to the gate store (approval_actions, append-only) and to the
certification ledger; the gate HOLDs a withdrawn, suspended or rolled-back approval (replay_lab/backtest/manifest.py).
It never approves, sizes or places anything; a new approval still goes through ``certify approve``.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from replay_lab import trial_ledger
from replay_lab.backtest import data_root, load_config
from replay_lab.backtest.gate_rules import ALL_MARKETS
from replay_lab.backtest.manifest import ACTIONS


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
    from replay_lab.backtest import gate_store
    from replay_lab.splits import load_validation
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
    ledger = root / ((load_validation().get("backtest_gate") or {}).get("certification_ledger",
                                                                        "backtest/certifications.jsonl"))
    done, errors = act(store, layers, args.family, args.side, args.command.upper(), args.reason, args.target, ledger)
    for r in done:
        print(f"{r['action']} {r['family']} {r['side']} {r['layer']} (approval {r['approval_ref']}): {r['reason']}")
    for e in errors:
        print(f"not recorded {e}", file=sys.stderr)
    return 0 if done else 1


if __name__ == "__main__":
    raise SystemExit(main())
