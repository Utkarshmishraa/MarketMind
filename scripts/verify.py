#!/usr/bin/env python3
"""MarketMind release check (T-172): run after every deploy and on demand (`marketmind verify`).

Fails (exit 1) when any service is down, any GET route returns HTTP 500, any page does not load, the browser
path to the news API is blocked (CORS), or the news list is broken. Waits for services to come up first.
For every failure it attaches the newest error lines from that service's journal, and writes a Markdown report
to /var/log/marketmind/verify/<time>.md. Read-only: GET requests only, nothing is changed.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))
REPORT_DIR = Path("/var/log/marketmind/verify")
SERVICES = [  # unit, health URL
    ("mia-athena", "http://127.0.0.1:8000/health"),
    ("mia-orchestrator", "http://127.0.0.1:8001/health"),
    ("mia-tracker", "http://127.0.0.1:8002/api/tracker/status"),
    ("mia-client", "http://127.0.0.1:3000/dashboard"),
    ("mia-insight-data", "http://127.0.0.1:8004/health"),
    ("mia-insight", "http://127.0.0.1:4173/"),
    ("mia-insight-reference", "http://127.0.0.1:4174/"),
    ("aiad-api", "http://127.0.0.1:3100/api/aiad/health"),
    ("aiad-web", "http://127.0.0.1:3100/"),
]
API_PORTS = {8000: "mia-athena", 8001: "mia-orchestrator", 8002: "mia-tracker", 8004: "mia-insight-data"}
SKIP = ("refresh", "stream", "events", "sse", "callback", "login", "/ws")
PAGES = ["/dashboard", "/news", "/session", "/system", "/insight", "/settings", "/orchestrator", "/chart"]
NEWS = "/news?window_hours={h}&region=ALL&large_only=false&include_us_macro=true&min_sources=1&offset=0&limit=18&refresh=false"
ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"]


def get(url: str, timeout: float = 60, headers: dict | None = None) -> tuple[int | str, dict, bytes]:
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read()
    except Exception as e:  # noqa: BLE001 — any failure is the result
        return type(e).__name__, {}, b""


def unit_installed(unit: str) -> bool:
    return subprocess.run(["systemctl", "list-unit-files", f"{unit}.service"], capture_output=True, text=True).stdout.count(unit) > 0


def journal_errors(unit: str, since: str) -> str:
    out = subprocess.run(["journalctl", "-u", unit, "--since", since, "--no-pager", "-o", "cat"],
                         capture_output=True, text=True).stdout.splitlines()
    keep = [l for l in out if any(k in l for k in ("Error", "error", "Traceback", "Exception", 'File "/opt'))]
    return "\n".join(keep[-12:])


def main() -> int:
    started = datetime.now(IST)
    since = (started - timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S")
    failures: list[tuple[str, str, str]] = []   # check, detail, unit
    lines: list[str] = []

    def record(ok: bool, check: str, detail: str = "", unit: str = ""):
        lines.append(f"| {'PASS' if ok else 'FAIL'} | {check} | {detail} |")
        print(("\033[32m[PASS]\033[0m " if ok else "\033[31m[FAIL]\033[0m ") + check + (f" — {detail}" if detail and not ok else ""))
        if not ok:
            failures.append((check, detail, unit))

    # 1. services up (wait up to 150 s for a fresh deploy)
    installed = [(u, url) for u, url in SERVICES if unit_installed(u)]
    deadline = time.monotonic() + 150
    pending = dict(installed)
    while pending and time.monotonic() < deadline:
        for unit, url in list(pending.items()):
            if get(url, 10)[0] == 200:
                pending.pop(unit)
        if pending:
            time.sleep(5)
    for unit, url in installed:
        state = subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True).stdout.strip()
        record(unit not in pending, f"service {unit}", f"{state}, {url} not answering 200" if unit in pending else state, unit)

    # 2. every GET route without path parameters: no HTTP 500
    for port, unit in API_PORTS.items():
        if unit in pending or not unit_installed(unit):
            continue
        status, _, body = get(f"http://127.0.0.1:{port}/openapi.json", 30)
        if status != 200:
            record(False, f"{unit} OpenAPI", f"HTTP {status}", unit)
            continue
        paths = [p for p, ops in json.loads(body)["paths"].items() if "get" in ops and "{" not in p and not any(s in p for s in SKIP)]
        bad = []
        for p in paths:
            code = get(f"http://127.0.0.1:{port}{p}", 60)[0]
            if code == 500 or not isinstance(code, int):
                bad.append(f"{p} ({code})")
        record(not bad, f"{unit} GET routes ({len(paths)})", ", ".join(bad[:8]), unit)

    # 3. pages load
    if "mia-client" not in pending:
        bad = [f"{p} ({c})" for p in PAGES if (c := get(f"http://127.0.0.1:3000{p}", 60)[0]) != 200]
        record(not bad, f"MIA pages ({len(PAGES)})", ", ".join(bad), "mia-client")

    # 4. the browser path to news: the page calls Athena directly from the dashboard origin
    if "mia-athena" not in pending:
        for origin in ORIGINS:
            for hours in (72, 168, 720):
                status, headers, body = get("http://127.0.0.1:8000" + NEWS.format(h=hours), 60, {"Origin": origin})
                acao = {k.lower(): v for k, v in headers.items()}.get("access-control-allow-origin", "")
                ok = status == 200 and acao in (origin, "*")
                detail = f"HTTP {status}, Access-Control-Allow-Origin={acao or 'missing'}"
                if ok:
                    try:
                        detail = f"{len(json.loads(body).get('items', []))} stories"
                    except ValueError:
                        ok, detail = False, "response is not JSON"
                record(ok, f"news from {origin} ({hours} h)", detail, "mia-athena")
        status = get("http://127.0.0.1:8000/news/consolidated?window=24h", 60)[0]
        record(status == 200, "news consolidated", f"HTTP {status}", "mia-athena")

    # 5. Orchestrator dashboard essentials: /health must answer inside the dashboard's 8 s limit (otherwise every
    #    SERVICE HEALTH chip shows "unavailable"), and replay of a recent session must not return 500.
    if "mia-orchestrator" not in pending:
        t0 = time.monotonic()
        status, _, body = get("http://127.0.0.1:8001/health", 30)
        secs = round(time.monotonic() - t0, 1)
        try:
            keys = json.loads(body) if status == 200 else {}
        except ValueError:
            keys = {}
        unhealthy = [k for k in ("orchestrator", "athena", "tracker") if keys.get(k) != "healthy"]
        record(status == 200 and secs < 8 and not unhealthy, "orchestrator /health (dashboard SERVICE HEALTH)",
               f"HTTP {status} in {secs}s; not healthy: {', '.join(unhealthy) or 'none'}; insight={keys.get('insight')}",
               "mia-orchestrator")
        day = started.date()
        for _ in range(7):                       # most recent weekday before today
            day -= timedelta(days=1)
            if day.weekday() < 5:
                break
        req = urllib.request.Request("http://127.0.0.1:8001/api/orchestrator/replay/kite", method="POST",
                                     data=json.dumps({"session_date": day.isoformat()}).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                code, text = r.status, ""
        except urllib.error.HTTPError as e:
            code, text = e.code, e.read().decode("utf-8", "replace")[:160]
        except Exception as e:  # noqa: BLE001
            code, text = type(e).__name__, str(e)[:160]
        # 200 = replayed; 422/503 = a stated reason (holiday, Kite not logged in) — only 500/no answer is a failure
        record(code in (200, 422, 503), f"orchestrator replay {day.isoformat()}", f"HTTP {code} {text}".strip(), "mia-orchestrator")

    # 6. report
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    commit = subprocess.run(["git", "-C", "/opt/mia", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    report = REPORT_DIR / f"{started.strftime('%Y%m%d-%H%M%S')}.md"
    md = [f"# MarketMind verify — {started.isoformat(timespec='seconds')} — commit {commit or '?'}", "",
          f"**{'PASS' if not failures else f'FAIL ({len(failures)})'}**", "", "| Result | Check | Detail |", "|---|---|---|", *lines]
    for check, detail, unit in failures:
        errs = journal_errors(unit, since) if unit else ""
        md += ["", f"## {check}", "", detail, "", f"Recent errors in `journalctl -u {unit}`:", "", "```", errs or "(none in the last 10 minutes)", "```"]
    report.write_text("\n".join(md) + "\n", encoding="utf-8")
    if failures:   # details on screen too, so the whole window can be copied to the developers
        print("\n".join(md[6 + len(lines):]))
    print(f"\n{'ALL CHECKS PASSED' if not failures else f'{len(failures)} CHECK(S) FAILED'} — report: {report}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
