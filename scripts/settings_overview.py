#!/usr/bin/env python3
"""`marketmind settings` (R-091): every setting that matters, with its meaning and its effective value.

    marketmind settings [--group limits|rules|engine|alerts|data|ops|safety] [--changed] [--json]

Read-only and works with every service stopped: it reads mia/config/settings_registry.yaml, the real config files and
deploy/ops.conf directly. Nothing here changes a setting. Secrets are shown as "set" / "not set" only.
Environment values are those of THIS shell; a service's own environment is not read (shown as the documented default).
`--changed` lists what changed since the last release (needs the Orchestrator's settings_snapshot files; without them
it lists the settings that differ from their documented default).

Also imported by scripts/go_no_go.py for the "Your limits at a glance" block at the end of the Morning Check.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "mia"))

from orchestrator import settings_overview as so  # noqa: E402

GROUPS = ("limits", "rules", "engine", "alerts", "data", "ops", "safety")
LABELS = {"one_r": "1R (risk per trade)", "daily_budget": "Daily loss budget", "capital_base": "Capital base",
          "max_trades": "Trades per day",
          "no_trade_window": "No-trade opening window", "last_entry": "Last entry time", "engine_mode": "Signal engine mode",
          "forwarding": "Forward to Telegram", "risk_gate": "Risk gate", "backtest_gate": "Backtest gate", "trading_mode": "Trading mode"}


def data_dir() -> Path:
    configured = os.getenv("ORCHESTRATOR_DB_PATH", "").strip()
    return Path(configured).parent if configured else ROOT / "mia" / "orchestrator" / "data"


def overview(group: str | None = None, only_changed: bool = False, environ: dict | None = None) -> dict:
    return so.build_overview(files=so.Files(ROOT), environ=environ if environ is not None else dict(os.environ),
                             data_dir=data_dir(), group=group, only_changed=only_changed, environ_scope="any")


def _rupees(value: float) -> str:
    whole, _, frac = f"{abs(value):.2f}".partition(".")
    if len(whole) > 3:
        head, tail, groups = whole[:-3], whole[-3:], []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        whole = ",".join(([head] if head else []) + groups + [tail])
    return f"Rs {whole}.{frac}"


def live_budget(now=None) -> dict | None:
    """T-400: today's computed risk budget from the stored Kite start-of-day cash (the Orchestrator's capital snapshot,
    read through Repository.connect). None when no Orchestrator database exists here. Never calls Kite."""
    from datetime import datetime, timezone
    path = Path(os.getenv("ORCHESTRATOR_DB_PATH", "").strip() or data_dir() / "orchestrator.sqlite3")
    if not path.is_file():
        return None
    try:
        from orchestrator import capital_snapshot, risk_budget
        from orchestrator.storage import Repository
        capital_snapshot.bind(Repository(path))
        cfg = risk_budget.load_config()
        cap = capital_snapshot.capital(cfg, None, "Kite margins not read yet", now or datetime.now(timezone.utc))
        return risk_budget.build_budget(cfg, cap, "Kite margins not read yet")
    except Exception:  # noqa: BLE001 - the Morning Check must never fail on this block
        return None


def live_line(tag: str, budget: dict | None) -> str | None:
    """The live 1R / daily budget / capital base line (design 8: "your setting: X (recommended Y-Z)")."""
    if tag not in ("one_r", "daily_budget", "capital_base"):
        return None
    b = budget or {}
    why = (b.get("unavailable") or {}).get("base") or "Kite margins not read yet"
    setting = b.get("your_setting") or {}
    base, as_of = b.get("equity"), str(b.get("equity_as_of") or "")[11:16]
    if tag == "one_r":
        if b.get("one_r") is None:
            return f"UNAVAILABLE: {(b.get('unavailable') or {}).get('one_r') or why} ({setting.get('risk_pct') or 'risk_pct'})"
        return (f"{_rupees(b['one_r'])} = {setting.get('risk_pct')} of Kite start-of-day cash {_rupees(base)}"
                + (f" ({as_of})" if as_of else ""))
    if tag == "daily_budget":
        if b.get("daily_budget_rupees") is None:
            return f"UNAVAILABLE: {(b.get('unavailable') or {}).get('daily_budget_rupees') or why}"
        return (f"{_rupees(b['daily_budget_rupees'])} = {setting.get('daily_limit_r')}; "
                f"{setting.get('daily_budget_pct_of_base') or ''}").rstrip("; ")
    if base is None:
        return f"UNAVAILABLE: {why}"
    return f"{_rupees(base)} ({b.get('equity_source')}, first read {as_of or 'today'})"


def glance_text(data: dict | None = None, budget: dict | None = None) -> str:
    """The "Your limits at a glance" block (plain text, a few lines). 1R, the daily budget and the capital base are
    the live computed figures (T-400), or "UNAVAILABLE: Kite margins not read yet"; never a typed rupee number."""
    data = data or overview()
    budget = budget if budget is not None else live_budget()
    lines = ["  YOUR LIMITS AT A GLANCE (read-only; change them through the validated route, see `marketmind settings`)"]
    for g in data.get("glance", []):
        unit = f" {g['unit']}" if g.get("unit") and g["unit"] not in ("mode", "yes/no", "IST HH:MM", "block") else ""
        value = g["value"]
        live = live_line(g["tag"], budget)
        if live is not None:
            lines.append(f"    {LABELS.get(g['tag'], g['label']):<28} {live}")
            continue
        lines.append(f"    {LABELS.get(g['tag'], g['label']):<28} {value}{unit if value not in ('not set',) else ''}")
    lines.append(f"    {len(data.get('changed_since_last_release', []))} setting(s) changed since the last release, "
                 f"{len(data.get('changed_since_start', []))} edited since the services started.")
    return "\n".join(lines)


def render(data: dict, only_changed: bool) -> str:
    lines = [f"MARKETMIND SETTINGS  ({data['count']} shown)  {so.NOTICE}", ""]
    versions = data.get("versions") or {}
    lines.append("Config versions: " + ", ".join(f"{k.replace('_config_version', '')} {v or 'n/a'}" for k, v in versions.items()))
    lines.append("")
    if not data["settings"]:
        lines.append("Nothing changed." if only_changed else "Nothing to show.")
    current_group = None
    for row in data["settings"]:
        if row["group"] != current_group:
            current_group = row["group"]
            title = next((g["title"] for g in data["groups"] if g["id"] == current_group), current_group)
            lines += ["", f"== {title} =="]
        chips = [row["status"]] + (["differs from default"] if row.get("differs_from_default") else []) \
            + (["CHANGED since last release"] if row.get("changed_since_last_release") else []) \
            + (["EDITED since start"] if row.get("changed_since_start") else [])
        unit = row.get("unit") or ""
        shown = f"{row['display']} {unit}" if unit in ("rupees", "minutes", "seconds", "percent", "days", "GB", "MB", "sessions", "trades") \
            and row.get("value") is not None and not isinstance(row["value"], (dict, list)) else row["display"]
        lines.append(f"  {row['label']}: {shown}   [{row['risk_class']}, {', '.join(chips)}, decided by {row['decided_by']}]")
        lines.append(f"      {row['meaning']}")
        lines.append(f"      where: {row['where']}   how to change: {row['how_to_change']}")
    lines += ["", glance_text(data)]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="marketmind settings", description=__doc__.split("\n\n")[0])
    ap.add_argument("--group", choices=GROUPS)
    ap.add_argument("--changed", action="store_true", help="only settings changed since the last release (or differing from the default)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    data = overview(args.group, args.changed)
    if args.changed and not data["baseline"]["previous_snapshot_at"] and not data["changed_since_start"]:
        # no snapshot baseline on this machine yet: fall back to what differs from the documented default
        data["settings"] = [r for r in overview(args.group)["settings"] if r["differs_from_default"]]
        data["count"] = len(data["settings"])
        data["baseline"]["note"] = "No snapshot baseline yet: showing settings that differ from their documented default."
    print(json.dumps(data, indent=1, default=str) if args.json else render(data, args.changed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
