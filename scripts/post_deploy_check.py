#!/usr/bin/env python3
"""T-2123: the post-deploy check (owner 28-29 Oct 2026: "remove Playwright and browser/mobile testing after deploy";
industry standard: per-service health plus key reads, in seconds). `scripts/mm.ps1` runs it after every deploy,
rollback and hotfix (on the Windows host, standard library only); a failure rolls back as before.

For every service the deploy covers:
  1. its container is (healthy) in Docker (`docker inspect`; the compose healthcheck of each service), and
  2. its key reads answer over HTTP through the web front door (deploy/docker/services.json `health_reads`: GET only,
     nothing written): 200 within the wait, retried while the service warms up. Web's build stamp
     (/api/shell/machine `build`) must be the deployed commit unless the web container was not part of the deploy
     (--stamp none); the stream state read must not be 'unreadable'.
Evidence (T-1459, one folder per attempt): local-data/deploy-smoke/<UTC stamp>-<sha8>/attempt.txt + result.json,
latest.txt names it. A passed check of the live stack puts the commit at the top of good-history.txt (the one writer;
newest first, no duplicate, 20 kept): the rollback targets.

    python scripts/post_deploy_check.py --sha <sha> --services web,ideas [--stamp <sha|none>] [--base URL]
                                       [--prefix marketmind-prod] [--wait 180] [--root <repo>]
Exit 0 = PASS, 1 = FAIL.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def services_rows(root: Path = ROOT, sha: str = "", show=None) -> dict[str, dict]:
    """The services list of the deployed commit (T-2508 R2: a rollback to a commit from before the web address rename
    checks that commit's own key reads), else this checkout's."""
    text = None
    if sha:
        show = show or (lambda ref: subprocess.run(["git", "-C", str(root), "show", ref], capture_output=True, text=True,
                                                   encoding="utf-8", timeout=30, creationflags=NO_WINDOW))
        try:
            out = show(f"{sha}:deploy/docker/services.json")
            text = out.stdout if out.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            text = None
    if text is None:
        text = (root / "deploy" / "docker" / "services.json").read_text(encoding="utf-8")
    return {r["name"]: r for r in json.loads(text)["services"]}


def http_get(url: str, timeout: float = 5) -> tuple[int | None, object]:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="GET"), timeout=timeout) as resp:
            raw = resp.read()
            try:
                return resp.status, json.loads(raw)
            except ValueError:
                return resp.status, None
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except (urllib.error.URLError, OSError, TimeoutError):
        return None, None


def container_health(name: str) -> str:
    try:
        out = subprocess.run(["docker", "inspect", "-f", "{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}", name],
                             capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return out.stdout.strip() if out.returncode == 0 else "missing"


def read_problem(path: str, status, body, stamp: str) -> str | None:
    """Why one key read is not good yet (None = good)."""
    if status != 200:
        return f"GET {path} answered {status if status is not None else 'no connection'}"
    if path == "/api/shell/machine" and stamp and stamp != "none":
        got = str((body or {}).get("build") or "") if isinstance(body, dict) else ""
        if not got.startswith(stamp[:7]):
            return f"build stamp is {got or 'missing'}, not {stamp[:8]}"
    if path == "/api/shell/stream" and isinstance(body, dict) and body.get("state") == "unreadable":
        return f"stream state unreadable ({body.get('reason', '')})"
    return None


def check(services: list[str], base: str, prefix: str, stamp: str, wait_s: float, rows: dict[str, dict], *,
          get=http_get, health=container_health, clock=time.monotonic, sleep=time.sleep) -> dict:
    """Poll until every covered service is healthy and every key read is good, or the wait ends."""
    deadline = clock() + wait_s

    def once() -> dict:
        pending: dict[str, str] = {}
        results: dict[str, dict] = {}
        for svc in services:
            h = health(f"{prefix}-{svc}")
            reads = {}
            for path in rows.get(svc, {}).get("health_reads", []):
                status, body = get(base.rstrip("/") + path)
                reads[path] = read_problem(path, status, body, stamp if svc == "web" else "none")
            results[svc] = {"health": h, "reads": reads}
            if h not in ("healthy", "running"):
                pending[svc] = f"container {prefix}-{svc} is {h}"
            bad = [p for p in reads.values() if p]
            if bad:
                pending[svc] = "; ".join(bad)
        return {"ok": not pending, "problems": pending, "services": results}

    result = once()
    while not result["ok"] and clock() < deadline:   # bounded by the wait: a warming service gets its start time
        sleep(3)
        result = once()
    return result


def record(root: Path, sha: str, base: str, prod_url: str, result: dict, started: str) -> Path:
    smoke = root / "local-data" / "deploy-smoke"
    smoke.mkdir(parents=True, exist_ok=True)
    sha8 = sha[:8]
    folder = smoke / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{sha8 or 'latest'}"
    base_name, n = folder, 2
    while folder.exists():
        folder = Path(f"{base_name}-{n}")
        n += 1
    folder.mkdir()
    (smoke / "latest.txt").write_text(str(folder) + "\n", encoding="utf-8")
    (folder / "result.json").write_text(json.dumps(result, indent=1, sort_keys=True), encoding="utf-8")
    ended = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    (folder / "attempt.txt").write_text(
        f"sha\t{sha}\nbase\t{base}\nkind\thttp health + key reads\nstarted\t{started}\nexit\t{0 if result['ok'] else 1}\nended\t{ended}\n",
        encoding="utf-8")
    if result["ok"] and sha8 and base.rstrip("/") == prod_url.rstrip("/"):
        hist = smoke / "good-history.txt"
        old = [ln.strip() for ln in (hist.read_text(encoding="utf-8").splitlines() if hist.exists() else [])]
        rows = [sha8] + [x for x in old if x and x != sha8 and all(c in "0123456789abcdef" for c in x) and 7 <= len(x) <= 40]
        hist.write_text("\n".join(rows[:20]) + "\n", encoding="utf-8")
    return folder


def main(argv: list[str] | None = None) -> int:
    envs = json.loads((ROOT / "deploy" / "docker" / "environments.json").read_text(encoding="utf-8"))["environments"]
    ap = argparse.ArgumentParser(prog="post_deploy_check")
    ap.add_argument("--sha", default="")
    ap.add_argument("--services", required=True, help="comma-separated services the deploy covers")
    ap.add_argument("--stamp", default="")
    ap.add_argument("--base", default=envs["prod"]["url"])
    ap.add_argument("--prefix", default=envs["prod"]["name"])
    ap.add_argument("--wait", type=float, default=180)
    ap.add_argument("--root", default=str(ROOT))
    a = ap.parse_args(argv)
    root = Path(a.root)
    services = [s for s in a.services.split(",") if s]
    rows = services_rows(root, a.sha)
    unknown = [s for s in services if s not in rows]
    if unknown:
        print(f"[FAIL] post-deploy check — not a service: {', '.join(unknown)}")
        return 1
    started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    t0 = time.monotonic()
    result = check(services, a.base, a.prefix, a.stamp or a.sha, a.wait, rows)
    folder = record(root, a.sha, a.base, envs["prod"]["url"], result, started)
    secs = time.monotonic() - t0
    if result["ok"]:
        print(f"[PASS] post-deploy check — {len(services)} service(s) healthy, every key read 200 ({secs:.0f} s; {folder})")
        return 0
    for svc, why in result["problems"].items():
        print(f"[FAIL] post-deploy check — {svc}: {why}")
    print(f"post-deploy check FAILED after {secs:.0f} s; evidence {folder}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
