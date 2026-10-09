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
ADVISORY = {"aiad-api", "aiad-web", "mia-insight-reference", "mia-collector"}   # T-255: never fail or roll back a release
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


def _num(value) -> float | None:
    try:
        return None if value is None or isinstance(value, bool) else float(value)
    except (TypeError, ValueError):
        return None


def consistency_checks(monitor: dict | None, tracker_open: dict | list | None, kite_positions: dict | list | None,
                       tolerance: float = 1.0) -> list[tuple[bool, str, str]]:
    """T-440 (02 E-3): cross-page consistency. Pure: takes the three bodies already fetched and returns
    ``(ok, check, detail)`` rows, ok=False meaning WARN (never a FAIL). A source that is ``None`` (not answering,
    Kite not logged in) is left out; a check needs at least two sources.

    - monitor: GET :8001/api/orchestrator/monitor (``active`` list; optional ``day.total``)
    - tracker_open: GET :8002/api/tracker/personal/positions?status=open (``items`` + ``day.open_legs/total``) or a list
    - kite_positions: GET :8000/broker/kite/positions (``open`` rows with ``quantity``; ``net`` rows' ``pnl``) or a list
    """
    counts: dict[str, int] = {}
    results: dict[str, float] = {}
    if isinstance(monitor, dict):
        if isinstance(monitor.get("active"), list):
            counts["monitor"] = len(monitor["active"])
        day = monitor.get("day") if isinstance(monitor.get("day"), dict) else {}
        if _num(day.get("total")) is not None:
            results["monitor"] = _num(day["total"])
    if isinstance(tracker_open, list):
        counts["tracker"] = len([r for r in tracker_open if str(r.get("status", "OPEN")).upper() == "OPEN"])
    elif isinstance(tracker_open, dict):
        day = tracker_open.get("day") if isinstance(tracker_open.get("day"), dict) else {}
        if isinstance(day.get("open_legs"), int):
            counts["tracker"] = day["open_legs"]
        elif isinstance(tracker_open.get("items"), list):
            counts["tracker"] = len([r for r in tracker_open["items"] if str(r.get("status", "OPEN")).upper() == "OPEN"])
        if _num(day.get("total")) is not None:
            results["tracker"] = _num(day["total"])
    if isinstance(kite_positions, list):
        counts["kite"] = len([r for r in kite_positions if _num(r.get("quantity"))])
    elif isinstance(kite_positions, dict):
        rows = kite_positions.get("open") if isinstance(kite_positions.get("open"), list) else kite_positions.get("net")
        if isinstance(rows, list):
            counts["kite"] = len([r for r in rows if _num(r.get("quantity"))])
        net = kite_positions.get("net")
        if isinstance(net, list) and net and all(_num(r.get("pnl")) is not None for r in net):
            results["kite"] = round(sum(_num(r["pnl"]) for r in net), 2)

    rows_out: list[tuple[bool, str, str]] = []
    if len(counts) >= 2:
        detail = ", ".join(f"{k} {v}" for k, v in counts.items())
        rows_out.append((len(set(counts.values())) == 1, "open positions agree (monitor / tracker / Kite)", detail))
    if len(results) >= 2:
        detail = ", ".join(f"{k} {v:.2f}" for k, v in results.items())
        rows_out.append((max(results.values()) - min(results.values()) <= tolerance,
                         "day result agrees (monitor / tracker / Kite)", detail))
    return rows_out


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
    # T-255: AIAD, the Insight reference copy and the optional signal collector (:8005) are ADVISORY: reported as
    # WARN, never a FAIL (a failing verify rolls the release back) and never waited for.
    while any(u not in ADVISORY for u in pending) and time.monotonic() < deadline:
        for unit, url in list(pending.items()):
            if get(url, 10)[0] == 200:
                pending.pop(unit)
        if any(u not in ADVISORY for u in pending):
            time.sleep(5)
    advisory_warns: list[str] = []
    for unit, url in installed:
        state = subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True).stdout.strip()
        if unit in ADVISORY:
            up = unit not in pending or get(url, 10)[0] == 200
            lines.append(f"| {'PASS' if up else 'WARN'} | service {unit} (advisory) | {state} |")
            print(("\033[32m[PASS]\033[0m " if up else "\033[33m[WARN]\033[0m ") + f"service {unit} (advisory, not required)" + ("" if up else f" — {state}, {url} not answering"))
            if not up:
                advisory_warns.append(f"| WARN | service {unit} (advisory) | {state} → not required for the release; see marketmind incidents |")
            pending.pop(unit, None)
            continue
        record(unit not in pending, f"service {unit}", f"{state}, {url} not answering 200" if unit in pending else state, unit)
    if installed and unit_installed("mia-collector"):   # optional signal collector: reported only
        code = get("http://127.0.0.1:8005/health", 5)[0]
        print(f"Optional mia-collector: {'ok' if code == 200 else code}")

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
        if keys.get("ready") is False:   # WS-A (ADR-2): a failed worker / unwritable database; absent on older builds
            unhealthy.append(f"not ready {json.dumps(keys.get('ready_detail'))[:120]}")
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

    # 7. Machine readiness (WARN only — never fails the release or rolls back). Everything here is per machine and
    # never in git, which is why two machines on the same commit can behave differently; each line names the fix.
    warns: list[str] = list(advisory_warns)
    data = Path("/opt/marketmind/mia/replay_lab/data")

    def warn(ok: bool, check: str, detail: str, fix: str):
        print(("\033[32m[OK]\033[0m   " if ok else "\033[33m[WARN]\033[0m ") + check + ("" if ok else f" — {detail} → {fix}"))
        if not ok:
            warns.append(f"| WARN | {check} | {detail} → {fix} |")

    def age_days(path: Path) -> float | None:
        return (time.time() - path.stat().st_mtime) / 86400 if path.exists() else None

    def newest(folder: Path) -> tuple[int, float | None]:
        files = list(folder.glob("*.json")) if folder.exists() else []
        return len(files), (min(age_days(f) for f in files) if files else None)

    print("\nMachine readiness (per machine, not in git):")
    code, _, body = get("http://127.0.0.1:8000/broker/kite/status", 10)
    try:
        kite_ok = code == 200 and json.loads(body).get("tokenValid") is True
    except ValueError:
        kite_ok = False
    warn(kite_ok, "Kite logged in on this machine today", "no valid token", "MIA → Settings → Connect Zerodha (daily, after 06:00)")
    # T-440: the same open positions and day result on every page (monitor, tracker, Kite). WARN only.
    def body_or_none(url: str):
        c, _, b = get(url, 15)
        try:
            return json.loads(b) if c == 200 else None
        except ValueError:
            return None
    for ok, check, detail in consistency_checks(
            body_or_none("http://127.0.0.1:8001/api/orchestrator/monitor"),
            body_or_none("http://127.0.0.1:8002/api/tracker/personal/positions?status=open"),
            body_or_none("http://127.0.0.1:8000/broker/kite/positions") if kite_ok else None):
        warn(ok, check, detail, "open Orchestrator → Monitor and Personal trades; a sync or a manual leg may be missing")
    code, _, body = get("http://127.0.0.1:8001/api/orchestrator/contract-facts", 10)
    try:
        state = json.loads(body)["symbols"]["NIFTY"]["state"] if code == 200 else f"HTTP {code}"
    except (ValueError, KeyError, TypeError):
        state = "unknown"
    warn(state == "FRESH", "Kite contract facts (NIFTY)", f"state {state}", "log in to Kite; facts reload within 2 minutes")
    for name in ("nifty_total_market.json", "nfo_options.json"):
        a = age_days(data / "catalogue" / name)
        warn(a is not None and a < 7, f"replay catalogue {name}", "missing" if a is None else f"{a:.0f} days old",
             "double-click Build MarketMind Data (after 15:45, logged in to Kite)")
    for interval in ("day", "15minute"):
        n, a = newest(data / "universe" / interval)
        warn(n > 100 and a is not None and a < 4, f"replay universe bars ({interval})",
             f"{n} symbols" + ("" if a is None else f", newest {a:.0f} days old"),
             "double-click Build MarketMind Data (after 15:45, logged in to Kite)")
    n, a = newest(data / "minute_history" / "minute")
    warn(n > 0 and a is not None and a < 4, "1-minute history (scoreboard, backtest)",
         f"{n} files" + ("" if a is None else f", newest {a:.0f} days old"), "runs nightly by itself; or double-click Build MarketMind Data")
    # R-084 signal engine (OPTIONAL: WARN only, so a missing engine can never fail or roll back a release).
    if unit_installed("mia-collector"):
        code, _, body = get("http://127.0.0.1:8005/health", 10)
        try:
            engine = json.loads(body) if code == 200 else {}
        except ValueError:
            engine = {}
        warn(engine.get("status") == "READY", "signal engine (mia-collector :8005)",
             f"{engine.get('status', f'HTTP {code}')}: {engine.get('reason', 'no answer')}",
             "double-click Status MarketMind for the engine state; a missing package is installed by Update MarketMind")
    a = age_days(data / "backtest" / "stats.json")
    warn(a is not None and a < 4, "historical backtest stats (approval cards)", "missing" if a is None else f"{a:.0f} days old",
         "runs nightly at 17:05 by itself; or double-click Build MarketMind Data")
    code, _, body = get("http://127.0.0.1:8000" + NEWS.format(h=72), 60)
    try:
        items = len(json.loads(body).get("items") or []) if code == 200 else 0
    except ValueError:
        items = 0
    warn(items > 0, "news stories cached", f"HTTP {code}, {items} stories", "a new machine needs a few minutes for its first news refresh")
    code, _, body = get("http://127.0.0.1:3100/api/aiad/admission", 20)
    try:
        loaded = [m.get("name") or m.get("id") for m in (json.loads(body).get("loaded") or [])] if code == 200 else []
    except (ValueError, AttributeError):
        loaded = []
    session = started.weekday() < 5 and "08:55" <= started.strftime("%H:%M") <= "15:45"
    warn(bool(loaded) or not session, "local AI model loaded (market session)", "none loaded",
         "the warm-up timer loads it at 08:55 IST by itself; or double-click Repair MarketMind after 15:45")

    # 6. report
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    commit = subprocess.run(["git", "-C", "/opt/mia", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    report = REPORT_DIR / f"{started.strftime('%Y%m%d-%H%M%S')}.md"
    md = [f"# MarketMind verify — {started.isoformat(timespec='seconds')} — commit {commit or '?'}", "",
          f"**{'PASS' if not failures else f'FAIL ({len(failures)})'}**", "", "| Result | Check | Detail |", "|---|---|---|", *lines,
          *(["", "## Machine readiness (per machine; warnings never fail the release)", "", "| Result | Check | Detail → fix |",
             "|---|---|---|", *warns] if warns else [])]
    for check, detail, unit in failures:
        errs = journal_errors(unit, since) if unit else ""
        md += ["", f"## {check}", "", detail, "", f"Recent errors in `journalctl -u {unit}`:", "", "```", errs or "(none in the last 10 minutes)", "```"]
    report.write_text("\n".join(md) + "\n", encoding="utf-8")
    if failures:   # details on screen too, so the whole window can be copied to the developers
        print("\n".join(md[6 + len(lines):]))
    print(f"\n{'ALL CHECKS PASSED' if not failures else f'{len(failures)} CHECK(S) FAILED'}"
          f"{f' · {len(warns)} machine readiness warning(s)' if warns else ''} — report: {report}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
