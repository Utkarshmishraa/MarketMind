#!/usr/bin/env python3
"""F&O ban list from the command line: `marketmind ban-list fetch|load|status` (the "Load F&O Ban List" icon).

  fetch    one polite NSE attempt through the SAME code as the retry timer (systemctl start mia-ban-list.service:
           python -m market_events.cli download --source nse_fo_ban --scheduled-retry), then checks whether the list for
           the target trading day is stored. Exit 0 loaded, 1 NSE did not answer (use load).
  load     [--file F | --symbols "A B C" | stdin] [--date YYYY-MM-DD] [--none]: validate and POST to the Orchestrator over
           loopback (same route and rules as the Batch-page panel: source MANUAL).
  status   which dates have a list, and whether the target day is loaded.
Parsing and validation mirror mia/athena/app/client/lib/ban-list.js and mia/orchestrator/ban_list.py: NSE csv text
("Securities in Ban For Trade Date 06-OCT-2026:" then "1,SYMBOL"), one symbol per line, or comma/space separated;
lines starting with # are comments; the word NONE alone means "no stocks in ban". Standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mm_policy  # noqa: E402

URL = "http://127.0.0.1:8001/api/orchestrator/ban-list"
IST = ZoneInfo("Asia/Kolkata")
SYMBOL = re.compile(r"[A-Z0-9&-]{1,32}")      # orchestrator/ban_list.py SYMBOL_PATTERN
MAX_SYMBOLS = 500
EVENING_CUTOFF = time(16, 0)                   # same as batch/ban_retry: the list published after 16:00 is for the next day
MONTHS = {m: i + 1 for i, m in enumerate(["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"])}
HEADER = re.compile(r"trade\s+date\s+(\d{1,2})-([A-Za-z]{3})-(\d{4})", re.I)
NSE_ROW = re.compile(r"^(\d+)\s*,\s*(\S+)$")


def parse_text(text: str) -> dict:
    """{symbols, header_date (date|None), invalid [tokens], none (explicit 'no bans'), too_many}."""
    lines = [l.strip() for l in str(text or "").splitlines()]
    lines = [l for l in lines if l and not l.startswith("#")]
    header_date, header_seen, raw = None, False, []
    none = bool(lines) and all(l.upper() in ("NONE", "NO BANS", "NO STOCKS IN BAN") for l in lines)
    if none:
        return {"symbols": [], "header_date": None, "invalid": [], "none": True, "too_many": False}
    for line in lines:
        m = HEADER.search(line)
        if m:
            header_seen = True
            month = MONTHS.get(m.group(2).upper())
            try:
                header_date = date(int(m.group(3)), month, int(m.group(1))) if month else None
            except ValueError:
                header_date = None
            continue
        row = NSE_ROW.match(line)
        if header_seen:                      # NSE csv mode: every row is "serial,SYMBOL"
            raw.append(row.group(2) if row else line)
            continue
        raw.extend(t for t in re.split(r"[\s,;]+", line) if t)
    symbols, invalid = [], []
    for token in raw:
        sym = token.strip().upper()
        if not SYMBOL.fullmatch(sym) or sym.isdigit():
            invalid.append(token[:40])
        elif sym not in symbols:
            symbols.append(sym)
    return {"symbols": symbols, "header_date": header_date, "invalid": invalid, "none": False,
            "too_many": len(symbols) > MAX_SYMBOLS}


def target_date(now: datetime, conf: dict | None = None) -> date:
    """The trade date a list loaded now should cover: the list published in the evening is for the NEXT trading day."""
    conf = conf or mm_policy.load_conf()
    local = now.astimezone(IST)
    day = local.date()
    if local.time() >= EVENING_CUTOFF:
        day += timedelta(days=1)
    for _ in range(10):
        if mm_policy.is_trading_day(day, conf):
            return day
        day += timedelta(days=1)
    return local.date()


def build_payload(text: str, as_of: date | None, now: datetime, none_flag: bool = False) -> tuple[dict | None, str]:
    """(payload, message). payload None = refused, message says why in plain words."""
    parsed = parse_text(text)
    if parsed["invalid"]:
        return None, f"Not a valid symbol: {', '.join(parsed['invalid'][:5])} (A-Z, 0-9, & and - only, max 32 characters). Nothing was loaded."
    if parsed["too_many"]:
        return None, f"Too many symbols ({len(parsed['symbols'])}, max {MAX_SYMBOLS}). Nothing was loaded."
    explicit_none = none_flag or parsed["none"]
    if explicit_none and parsed["symbols"]:
        return None, "Both symbols and 'none' were given. Nothing was loaded."
    if not explicit_none and not parsed["symbols"]:
        return None, "No symbols found. Paste NSE's list (or just the symbols); write NONE if NSE lists no stocks in ban. Nothing was loaded."
    day = as_of or parsed["header_date"] or target_date(now)
    return {"symbols": parsed["symbols"], "as_of": day.isoformat(), "source": "MANUAL"}, f"{len(parsed['symbols']) or 'no'} symbol(s) for {day.isoformat()}"


def http_json(url: str, body: dict | None = None, timeout: float = 15):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"} if data else {}
    token = os.getenv("MARKETMIND_API_TOKEN", "").strip()
    if data and token:
        headers["X-MarketMind-API-Token"] = token
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, json.loads(r.read() or b"null")


def loaded_dates() -> tuple[dict[str, dict] | None, str]:
    try:
        _, body = http_json(URL)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return None, f"The Orchestrator did not answer ({type(exc).__name__}). Is MarketMind running?"
    loads = {str(r.get("as_of_date")): r for r in (body or {}).get("loads") or [] if isinstance(r, dict)}
    for r in (body or {}).get("entries") or []:
        if isinstance(r, dict):
            loads.setdefault(str(r.get("as_of_date")), {"as_of_date": r.get("as_of_date"), "source": r.get("source"), "symbols": None})
    return loads, ""


def cmd_status(now: datetime) -> int:
    target = target_date(now)
    loads, err = loaded_dates()
    if loads is None:
        print(err)
        print("F&O BAN LIST: UNKNOWN")
        return 1
    for day in sorted(loads, reverse=True)[:5]:
        r = loads[day]
        count = r.get("symbols")
        print(f"  {day}: {'?' if count is None else count} symbol(s), source {r.get('source')}")
    ok = target.isoformat() in loads
    print(f"Target trading day {target.isoformat()}: {'loaded' if ok else 'NOT loaded - stock F&O ideas stay blocked, index ideas are unaffected'}")
    print(f"F&O BAN LIST: {'LOADED' if ok else 'NOT LOADED'} for {target.isoformat()}")
    return 0 if ok else 1


def cmd_fetch(now: datetime, runner=subprocess.run) -> int:
    print("Asking NSE once for the F&O ban list (same attempt as the retry timer; can take up to ~4 minutes) ...")
    try:
        runner(["systemctl", "start", "mia-ban-list.service"], timeout=1000)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"Could not run the fetch: {exc}")
    target = target_date(now)
    loads, err = loaded_dates()
    if loads is not None and target.isoformat() in loads:
        print(f"F&O BAN LIST: LOADED for {target.isoformat()} (NSE)")
        return 0
    print("NSE did not answer (it stalls intermittently). Load the list by hand: marketmind ban-list load --file <file>")
    print(f"F&O BAN LIST: NOT LOADED for {target.isoformat()}")
    return 1


def cmd_load(a, now: datetime) -> int:
    if a.file:
        try:
            text = Path(a.file).read_text(encoding="utf-8-sig")
        except OSError as exc:
            print(f"Cannot read {a.file}: {exc}")
            return 2
    elif a.symbols is not None:
        text = a.symbols
    else:
        text = sys.stdin.read()
    as_of = None
    if a.date:
        try:
            as_of = date.fromisoformat(a.date)
        except ValueError:
            print("--date must be YYYY-MM-DD.")
            return 2
    payload, msg = build_payload(text, as_of, now, a.none)
    if payload is None:
        print(msg)
        print("F&O BAN LIST: NOT LOADED")
        return 2
    if a.dry_run:
        print(f"DRY RUN: would load {msg}: {', '.join(payload['symbols']) or '(none)'}")
        return 0
    try:
        _, body = http_json(URL, payload)
    except urllib.error.HTTPError as exc:
        print(f"The Orchestrator refused the list (HTTP {exc.code}): {exc.read()[:200].decode('utf-8', 'replace')}")
        print("F&O BAN LIST: NOT LOADED")
        return 1
    except (urllib.error.URLError, OSError, ValueError) as exc:
        print(f"The Orchestrator did not answer ({type(exc).__name__}). Is MarketMind running? Nothing was loaded.")
        print("F&O BAN LIST: NOT LOADED")
        return 1
    print(f"Loaded {body.get('set')} symbol(s) for {body.get('as_of')} (source MANUAL): {', '.join(payload['symbols']) or 'no stocks in ban'}")
    print(f"F&O BAN LIST: LOADED for {body.get('as_of')}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="marketmind ban-list")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("fetch")
    sub.add_parser("status")
    ld = sub.add_parser("load")
    ld.add_argument("--file")
    ld.add_argument("--symbols", help="symbols separated by spaces or commas")
    ld.add_argument("--date", help="trade date YYYY-MM-DD (default: from the NSE header, else the next trading day)")
    ld.add_argument("--none", action="store_true", help="NSE lists no stocks in ban")
    ld.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    now = datetime.now(IST)
    return {"fetch": lambda: cmd_fetch(now), "status": lambda: cmd_status(now), "load": lambda: cmd_load(a, now)}[a.cmd]()


if __name__ == "__main__":
    sys.exit(main())
