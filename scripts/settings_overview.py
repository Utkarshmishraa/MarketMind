#!/usr/bin/env python3
"""`marketmind settings` (R-091): every setting that matters, with its meaning and its effective value.

    marketmind settings [--group limits|rules|engine|alerts|data|ops|safety] [--changed] [--json]

Read-only and works with every service stopped: it reads core/config/settings_registry.yaml, the real config files and
deploy/ops.conf directly. Nothing here changes a setting. Secrets are shown as "set" / "not set" only.
Environment values are those of THIS shell; a service's own environment is not read (shown as the documented default).
`--changed` lists what changed since the last release (needs the Orchestrator's settings_snapshot files; without them
it lists the settings that differ from their documented default).

Also imported by scripts/go_no_go.py for the "Your limits at a glance" block at the end of the Morning Check.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "core"))

from ideas import settings_overview as so  # noqa: E402
from ideas.config import trading_db_path  # noqa: E402  T-1251: the ideas store's place, from its owner

sys.path.insert(0, str(HERE))
from git_env import strip_git_env  # noqa: E402  (T-1628: never inherit GIT_DIR / GIT_WORK_TREE)

GROUPS = ("limits", "rules", "engine", "alerts", "data", "ops", "safety")
# T-887: no 1R, daily budget, trades-per-day or opening-window tile (personal rules removed, T-882 / T-874)
LABELS = {"capital_base": "Capital base", "last_entry": "Last entry time", "engine_mode": "Signal engine mode",
          "risk_gate": "Risk gate", "backtest_gate": "Backtest gate"}


def data_dir() -> Path:
    return trading_db_path().parent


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
    path = trading_db_path()
    if not path.is_file():
        return None
    try:
        from shared.contracts import risk_config
        from ideas import capital_snapshot, risk_budget
        from ideas.storage import Repository
        capital_snapshot.bind(Repository(path))
        cfg = risk_config.load_config()
        cap = capital_snapshot.capital(cfg, None, "Kite margins not read yet", now or datetime.now(timezone.utc))
        return risk_budget.build_budget(cfg, cap, "Kite margins not read yet")
    except Exception:  # noqa: BLE001 - the Morning Check must never fail on this block
        return None


def live_line(tag: str, budget: dict | None) -> str | None:
    """The live capital base line (the Kite fact). T-887: no 1R or daily budget line (personal rules removed, T-882)."""
    if tag != "capital_base":
        return None
    b = budget or {}
    why = (b.get("unavailable") or {}).get("base") or "Kite margins not read yet"
    base, as_of = b.get("equity"), str(b.get("equity_as_of") or "")[11:16]
    if base is None:
        return f"UNAVAILABLE: {why}"
    return f"{_rupees(base)} ({b.get('equity_source')}, first read {as_of or 'today'})"


def glance_text(data: dict | None = None, budget: dict | None = None) -> str:
    """The "Your limits at a glance" block (plain text, a few lines). The capital base is the live Kite fact, or
    "UNAVAILABLE: Kite margins not read yet"; never a typed rupee number (T-887: no 1R or daily budget line)."""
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


# web app read-proxy paths (core/web/lib/front-door-routes.json); T-1915: the Tracker's own effective settings
LIVE_READS = {"version": "/api/ideas/version",
              "overview": "/api/ideas/settings-overview",
              "tracker": "/api/trades/settings-effective"}
HOST_FILE = "deploy/ops.conf"   # T-1915: read by the host scripts (freeze, restart budget), not by any container


def fetch_live(base_url: str, timeout: float = 20.0) -> dict:
    """T-1151: the running services' own answers, GET only, through the web app's read proxy (``base_url`` = the web
    app). A read that fails is recorded as an error (the check then says UNVERIFIED)."""
    import urllib.request
    out: dict = {}
    for key, path in LIVE_READS.items():
        try:
            with urllib.request.urlopen(base_url.rstrip("/") + path, timeout=timeout) as resp:   # noqa: S310 - GET only
                out[key] = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:  # noqa: BLE001 - recorded, never hidden: the row becomes UNVERIFIED
            out[key] = {"error": type(exc).__name__}
    return out


def ideas_code_unchanged(built: str, expected: str, *, repo: Path = ROOT, run=subprocess.run) -> bool | None:
    """T-2587: True when no file that enters the ideas image changed between the commit ideas was built from and the
    recorded commit (git diff, mapped by hotfix_plan.enters_image: what the ideas image is built from, the build recipe
    included); False when one did; None when git cannot tell (an unknown commit): never assumed.
    T-3802 (17 Nov): hotfix_plan.services_of went with the hotfix lane, so `mm start`'s readiness check raised
    AttributeError here; it now asks the one image-inputs rule the in-session deploy reads."""
    sha = re.compile(r"[0-9a-f]{7,40}")
    if not (sha.fullmatch(built or "") and sha.fullmatch(expected or "")):
        return None
    try:
        out = run(["git", "-C", str(repo), "diff", "--name-only", built, expected], capture_output=True, text=True,
                  timeout=60, env=strip_git_env())
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    plan = _hotfix_plan()
    try:
        context = (repo / "deploy" / "docker" / "context-paths.txt").read_text(encoding="utf-8")
    except OSError:
        return None   # without the image's context list a runtime doc cannot be placed: never assumed unchanged
    return not any(plan.enters_image("ideas", p.strip(), context) for p in out.stdout.splitlines() if p.strip())


def _hotfix_plan():
    spec = importlib.util.spec_from_file_location("hotfix_plan_settings", HERE / "hotfix_plan.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def verify_policy(live: dict, source: dict, expect_sha: str | None = None, same_code=None) -> dict:
    """T-1151: compare the deployed EFFECTIVE policy with the repo source, read-only.

    Checked: every SAFETY_LIMIT setting (live value must equal its documented default, else DIFFERS with the live origin
    as the reason), every removed personal limit (NOT_ENFORCED with a null default must still be null) and the running
    commit (T-2122: no trading mode exists any more). A missing read or row is UNVERIFIED. ``ok`` is False on any
    DIFFERS or UNVERIFIED (fail closed). Secrets are never read: the overview reports them as set / not set only.
    ``same_code(built, expected)`` (T-2587, ideas_code_unchanged): a running commit that differs from the record is OK,
    explained as "same code, earlier build", only when it answers True."""
    rows: list[dict] = []
    live_rows = {r["id"]: r for r in (live.get("overview") or {}).get("settings") or []}
    tracker = (live.get("tracker") or {}).get("settings") or {}
    for sid, got in tracker.items():   # T-1915: the Tracker answers for its own environment
        if sid in live_rows and isinstance(got, dict):
            live_rows[sid] = {**live_rows[sid], "value": got.get("value"), "observable": True,
                              "origin": f"tracker: {got.get('origin')}"}
    for src in source.get("settings") or []:   # T-1915: host file settings are read on the host (this machine)
        if str(src.get("where") or "").startswith(HOST_FILE) and src["id"] in live_rows:
            live_rows[src["id"]] = {**live_rows[src["id"]], "value": src.get("value"), "observable": True,
                                    "origin": f"host {HOST_FILE}: {src.get('origin')}"}
    for src in source.get("settings") or []:
        safety = src.get("risk_class") == "SAFETY_LIMIT"
        removed = src.get("enforcement") == "NOT_ENFORCED" and src.get("default") is None
        if src.get("secret") or not (safety or removed):
            continue
        got = live_rows.get(src["id"])
        if got is None:
            rows.append({"id": src["id"], "result": "UNVERIFIED", "why": "not in the live settings overview"})
            continue
        expected = src.get("default")
        if got.get("observable") is False or got.get("origin") == "missing from file":
            rows.append({"id": src["id"], "result": "UNVERIFIED", "expected": expected, "live_origin": got.get("origin"),
                         "why": "the Orchestrator cannot see this value (another service's environment or file)"})
            continue
        result = "OK" if so._norm(got.get("value")) == so._norm(expected) else "DIFFERS"
        rows.append({"id": src["id"], "result": result, "unit": src.get("unit"), "where": src.get("where"),
                     "source_value": src.get("value"), "expected": expected, "live": got.get("value"),
                     "live_origin": got.get("origin"), "kind": "removed limit" if removed else "safety"})
    commit = (live.get("version") or {}).get("commit")
    why = None
    if commit is None:
        sha_result = "UNVERIFIED"
    elif expect_sha:
        n = min(len(commit), len(expect_sha))
        sha_result = "OK" if n >= 7 and commit[:n] == expect_sha[:n] else "DIFFERS"
        # T-2587: a deploy that did not change ideas keeps its running container (T-1707 restart plan), so /version names
        # the earlier build. That is the same code only when nothing entering the ideas image changed in between.
        if sha_result == "DIFFERS" and n >= 7 and same_code is not None and same_code(commit, expect_sha) is True:
            sha_result = "OK"
            why = (f"same code, earlier build: ideas runs the build of {commit[:8]}; nothing that enters the ideas image "
                   f"changed up to {expect_sha[:8]}")
    else:
        sha_result = "OK"
    rows.append({"id": "running_commit", "result": sha_result, "expected": expect_sha, "live": commit,
                 **({"why": why} if why else {})})
    return {"ok": all(r["result"] == "OK" for r in rows), "rows": rows,
            "versions": (live.get("overview") or {}).get("versions"), "read_only": True}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="marketmind settings", description=__doc__.split("\n\n")[0])
    ap.add_argument("--group", choices=GROUPS)
    ap.add_argument("--changed", action="store_true", help="only settings changed since the last release (or differing from the default)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--verify-live", nargs="?", const="prod", choices=("prod", "dev"), metavar="ENV",
                    help="T-1151: GET-only check of the deployed effective policy of ENV (deploy/docker/environments.json, default prod)")
    ap.add_argument("--expect-sha", help="with --verify-live: the commit the live stack should run")
    args = ap.parse_args(argv)
    if args.verify_live:
        envs = json.loads((ROOT / "deploy" / "docker" / "environments.json").read_text(encoding="utf-8"))["environments"]
        base = envs[args.verify_live]["url"].rstrip("/")   # the web app; its read proxy reaches each service
        report = verify_policy(fetch_live(base), overview(environ={}), args.expect_sha, same_code=ideas_code_unchanged)
        if args.json:
            print(json.dumps(report, indent=1, default=str))
        else:
            for r in report["rows"]:
                print(f"  {r['result']:<10} {r['id']:<34} live={r.get('live')!r} expected={r.get('expected')!r}"
                      + (f" ({r['live_origin']})" if r.get("live_origin") else "") + (f" {r['why']}" if r.get("why") else ""))
            print("POLICY OK" if report["ok"] else "POLICY NOT VERIFIED: see DIFFERS / UNVERIFIED rows")
        return 0 if report["ok"] else 1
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
