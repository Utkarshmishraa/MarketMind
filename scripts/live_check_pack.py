"""T-3743 (lead's manual steps): the after-deploy live-check pack. A YAML of checks as data (scripts/live_check_pack.yaml)
is run once after a deploy and prints ONE evidence line per ticket in the exact words a board row uses:

    T-3975 | PASS | GET /api/ideas/day-review/table: schema = day_table/1 (expect == day_table/1) on the live app, 22:41 IST

``RESULT`` is PASS, FAIL or NEEDS-NEXT-SESSION. A ticket with several checks gets the worst result (FAIL, then
NEEDS-NEXT-SESSION, then PASS) and the evidence of each check joined with "; ". The line is what `python scripts/tasks.py
update T-xxxx --status "DONE; live <date> <evidence>"` takes: the lead decides, this runner never writes the board.

READ ONLY, always. Three kinds, all fixed in this file (a pack cannot ask for anything else):
  http   GET one /api/ route of the live app (never POST / PUT / DELETE; no cookies, no token). The one answer is checked by
         ``asserts`` (a list of {json, expect, [note], [missing_item]}) or by one ``json`` + ``expect`` (without ``json`` the
         HTTP status is checked, default "== 200"). ``max_ms``: the read must answer within that many milliseconds.
         The json path is dotted ("parts.strategies.status"); list items by index ("rows.0.state"), the list length by "#"
         ("rows.#"), and the first item of a list whose fields equal values by "[field=value&field2=value2]"
         ("indices[provider_symbol=BSE:SENSEX].has_members"). ``missing_item: needs_next_session`` on an assert: when no list
         item matches the filter yet (an idea that has not appeared) the check is NEEDS-NEXT-SESSION, not FAIL.
  log    `docker logs --since <n s|m|h> <container>` (reads only; never exec, restart or stop) with a regex that must be
         ``absent`` or ``present``. A line that looks like a secret is never printed.
  file   a stored file of this repository / the machine's local-data (never a secret file): ``exists`` (default),
         ``max_age_h`` (modified at most that many hours ago), ``min_bytes``, ``contains`` (text in its first MiB).
  expect: "== x" | "!= x" | "< n" | "> n" | "<= n" | ">= n" | "exists" | "contains x" (the one predicate of
  scripts/live_checks.py, T-2685).

Time (core/shared/session.py through scripts/live_checks.phase_at and scripts/mm_policy.py): ``when: session`` needs F&O trading
now, ``when: after_close`` needs a verified session day after the F&O close; otherwise the check is NEEDS-NEXT-SESSION and its
read is not made, never guessed. A day that is not verified fails closed the same way.

    python -X utf8 scripts/live_check_pack.py run [--base <app url>] [--pack <yaml>] [--ticket T-3975 ...]
    python -X utf8 scripts/live_check_pack.py dry-run      # validates the pack and lists every read it WOULD make; reads nothing
    python -X utf8 scripts/live_check_pack.py validate     # the pack's format only

Exit code: 0 when no check failed, 1 when a check failed, 2 when the pack is invalid.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
PACK_REL = Path("scripts") / "live_check_pack.yaml"
SCHEMA = "live_check_pack/1"
PASS, FAIL, NEXT = "PASS", "FAIL", "NEEDS-NEXT-SESSION"
RANK = {PASS: 0, NEXT: 1, FAIL: 2}
READ_TIMEOUT_S = 15.0
DOCKER_TIMEOUT_S = 40.0
FILE_HEAD_BYTES = 1024 * 1024
KINDS = {
    "http": {"required": ("path",), "optional": ("json", "asserts", "expect", "max_ms")},
    "log": {"required": ("container", "since", "pattern"), "optional": ("expect",)},
    "file": {"required": ("path",), "optional": ("max_age_h", "min_bytes", "contains", "expect")},
}
COMMON = ("id", "ticket", "what", "kind", "when")
WHENS = ("any", "session", "after_close")
ASSERT_KEYS = ("json", "expect", "note", "missing_item")
CONTAINER_RE = re.compile(r"^marketmind-(prod|local|dev)-[a-z0-9-]+$")
SINCE_RE = re.compile(r"^[1-9]\d{0,3}[smh]$")
TICKET_RE = re.compile(r"^T-\d{3,5}$")
FILE_ROOTS = ("local-data", "core", "deploy", "scripts", "docs")
FORBIDDEN_PARTS = ("server-state", ".env", "secret", "token", "credential", "password", "key.")
SECRET_LINE = re.compile(r"token|secret|password|passwd|api[_-]?key|authorization|bearer|cookie", re.I)
ITEM_RE = re.compile(r"^\[([^\]=&]+=[^\]&]*(?:&[^\]=&]+=[^\]&]*)*)\]$")


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, REPO / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_LC = None


def lc():
    """scripts/live_checks.py (T-2685): the one predicate, session phase and path rules; loaded once."""
    global _LC
    if _LC is None:
        _LC = _load("live_checks_for_pack", "scripts/live_checks.py")
    return _LC


# ── the pack format ───────────────────────────────────────────────────────────────────────────────────────────────────
def _expect_ok(text) -> None:
    lc().parse_expect(text)


def _safe_file(rel) -> str:
    if not isinstance(rel, str) or not rel.strip():
        raise ValueError("path: a file path inside the repository")
    p = Path(rel.replace("\\", "/"))
    low = rel.lower()
    if p.is_absolute() or ".." in p.parts or p.parts[:1] == () or p.parts[0] not in FILE_ROOTS:
        raise ValueError(f"path {rel!r}: relative, under one of {', '.join(FILE_ROOTS)} (no .., no drive)")
    if any(part in low for part in FORBIDDEN_PARTS):
        raise ValueError(f"path {rel!r}: never a secret, token or key file")
    return rel


def _check_assert(a, where: str) -> dict:
    if not isinstance(a, dict) or "json" not in a or "expect" not in a:
        raise ValueError(f"{where}: each assert is {{json, expect}}")
    extra = sorted(set(a) - set(ASSERT_KEYS))
    if extra:
        raise ValueError(f"{where}: unknown key(s) {', '.join(extra)}")
    _expect_ok(a["expect"])
    if a.get("missing_item", "fail") not in ("fail", "needs_next_session"):
        raise ValueError(f"{where}: missing_item is 'fail' or 'needs_next_session'")
    return a


def validate_check(check) -> dict:
    """The check, or ValueError naming the problem (and the check's id)."""
    if not isinstance(check, dict):
        raise ValueError("a check is a mapping")
    cid = check.get("id", "?")
    kind = check.get("kind")
    if kind not in KINDS:
        raise ValueError(f"{cid}: kind {kind!r}: one of {', '.join(KINDS)}")
    spec = KINDS[kind]
    allowed = set(COMMON) | set(spec["required"]) | set(spec["optional"])
    extra = sorted(set(check) - allowed)
    if extra:
        raise ValueError(f"{cid}: unknown key(s) {', '.join(extra)} (allowed: {', '.join(sorted(allowed))})")
    missing = [k for k in (*COMMON[:4], *spec["required"]) if not check.get(k)]
    if missing:
        raise ValueError(f"{cid}: missing {', '.join(missing)}")
    if not TICKET_RE.match(str(check["ticket"])):
        raise ValueError(f"{cid}: ticket {check['ticket']!r}: T-1234")
    if check.get("when", "any") not in WHENS:
        raise ValueError(f"{cid}: when {check.get('when')!r}: one of {', '.join(WHENS)}")
    if kind == "http":
        lc()._safe_path(check["path"])
        if "asserts" in check:
            if "json" in check or "expect" in check:
                raise ValueError(f"{cid}: use asserts OR json + expect, not both")
            if not isinstance(check["asserts"], list) or not check["asserts"]:
                raise ValueError(f"{cid}: asserts is a non-empty list")
            for i, a in enumerate(check["asserts"]):
                _check_assert(a, f"{cid}.asserts[{i}]")
        elif "json" in check and "expect" not in check:
            raise ValueError(f"{cid}: json needs an expect")
        if "expect" in check:
            _expect_ok(check["expect"])
        if "max_ms" in check and not (isinstance(check["max_ms"], int) and 0 < check["max_ms"] <= 60000):
            raise ValueError(f"{cid}: max_ms is a whole number of milliseconds up to 60000")
    elif kind == "log":
        if not CONTAINER_RE.match(str(check["container"])):
            raise ValueError(f"{cid}: container {check['container']!r}: a marketmind-<env>-<service> name")
        if not SINCE_RE.match(str(check["since"])):
            raise ValueError(f"{cid}: since {check['since']!r}: such as 15m, 2h, 90s")
        try:
            re.compile(check["pattern"])
        except re.error as exc:
            raise ValueError(f"{cid}: pattern is not a regex: {exc}") from exc
        if check.get("expect", "absent") not in ("absent", "present"):
            raise ValueError(f"{cid}: expect is 'absent' or 'present'")
    else:
        _safe_file(check["path"])
        for key in ("max_age_h", "min_bytes"):
            if key in check and (isinstance(check[key], bool) or not isinstance(check[key], (int, float)) or check[key] < 0):
                raise ValueError(f"{cid}: {key} is a number of at least 0")
        if check.get("expect", "exists") not in ("exists", "absent"):
            raise ValueError(f"{cid}: expect is 'exists' or 'absent'")
    return check


def validate_pack(doc) -> list[dict]:
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA or not isinstance(doc.get("checks"), list):
        raise ValueError(f"the pack is a mapping with schema: {SCHEMA} and a checks list")
    seen: set[str] = set()
    out = []
    for check in doc["checks"]:
        validate_check(check)
        if check["id"] in seen:
            raise ValueError(f"{check['id']}: the id is used twice")
        seen.add(check["id"])
        out.append(check)
    return out


def load_pack(path: Path | None = None) -> list[dict]:
    path = path or REPO / PACK_REL
    return validate_pack(yaml.safe_load(path.read_text(encoding="utf-8")))


# ── reading the answer ────────────────────────────────────────────────────────────────────────────────────────────────
class _Missing:
    """Why a json path found nothing: the list item (no item matched a [field=value] filter) or the key."""

    def __init__(self, kind: str, at: str):
        self.kind, self.at = kind, at


def _has(row: dict, key: str, text: str) -> bool:
    found, value = lc().dig(row, key)
    return found and str(value) == text


def pick(body, path: str):
    """(value, None) at the dotted ``path``, or (None, _Missing). '#' = list length; '[a=b&c=d]' = first matching list item."""
    cur = body
    walked = []
    for part in path.split("."):
        walked.append(part)
        at = ".".join(walked)
        name, _, rest = part.partition("[")
        steps = [name] if name else []
        if rest:
            steps.append("[" + rest)
        for step in steps:
            if step == "#":
                if not isinstance(cur, (list, dict)):
                    return None, _Missing("key", at)
                cur = len(cur)
                continue
            m = ITEM_RE.match(step)
            if m:
                if not isinstance(cur, list):
                    return None, _Missing("key", at)
                want = dict(pair.split("=", 1) for pair in m.group(1).split("&"))
                hit = next((r for r in cur if isinstance(r, dict) and all(_has(r, k, v) for k, v in want.items())), None)
                if hit is None:
                    return None, _Missing("item", at)
                cur = hit
                continue
            found, val = lc().dig(cur, step)
            if not found:
                return None, _Missing("key", at)
            cur = val
    return cur, None


def _holds(expect: str, value, miss) -> bool:
    op, operand = lc().parse_expect(expect)
    return lc().predicate(op, operand, miss is None, value)


def _short(v, n: int = 90) -> str:
    return lc()._short(v, n)


def _stamp(now: datetime) -> str:
    return f"{now.astimezone(lc().IST):%H:%M} IST"


def _needs_phase(check: dict, phase: dict) -> str | None:
    """Why the check cannot run now (the one session reader), or None."""
    when = check.get("when", "any")
    if when == "session" and not phase.get("session"):
        why = "not a verified session day" if not phase.get("day_ok") else "the market is not open"
        return f"needs the market session ({why}); not read, not guessed"
    if when == "after_close" and not phase.get("after_close"):
        why = "not a verified session day" if not phase.get("day_ok") else "the F&O session has not closed"
        return f"needs a session day after the F&O close ({why}); not read, not guessed"
    return None


# ── one check ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def run_check(check: dict, io, now: datetime, phase: dict) -> tuple[str, str]:
    """(result, evidence) of one check; ``io`` has get(path) -> (status, body, error, ms), logs(container, since) ->
    (text | None, error) and stat(rel) -> {"mtime": datetime, "size": int, "head": str} | None."""
    wait = _needs_phase(check, phase)
    if wait:
        return NEXT, f"{check['what']}: {wait}"
    try:
        kind = check["kind"]
        return (_run_http if kind == "http" else _run_log if kind == "log" else _run_file)(check, io, now)
    except Exception as exc:   # noqa: BLE001 - one broken check is a FAIL line, never the end of the run
        return FAIL, f"{check['what']}: the check itself failed ({type(exc).__name__}: {_short(str(exc), 80)})"


def _run_http(check: dict, io, now: datetime) -> tuple[str, str]:
    path, what = check["path"], check["what"]
    status, body, err, ms = io.get(path)
    where = f"GET {path}"
    if status is None:
        return FAIL, f"{what}: {where}: no answer ({err})"
    notes, result = [], PASS
    if "asserts" not in check and "json" not in check:
        expect = check.get("expect", "== 200")
        ok = _holds(expect, status, None)
        notes.append(f"HTTP {status}" if ok else f"HTTP {status} (expected {expect})")
        result = PASS if ok else FAIL
    elif not 200 <= status < 300:
        return FAIL, f"{what}: {where}: HTTP {status}"
    elif body is None:
        return FAIL, f"{what}: {where}: the answer is not JSON"
    else:
        asserts = check.get("asserts") or [{"json": check["json"], "expect": check["expect"]}]
        waiting = False
        for a in asserts:
            value, miss = pick(body, a["json"])
            label = a.get("note") or a["json"]
            if miss is not None and miss.kind == "item" and a.get("missing_item") == "needs_next_session":
                waiting = True
                notes.append(f"{label}: no such item yet ({miss.at}), checked when it appears")
                continue
            ok = _holds(a["expect"], value, miss)
            seen = _short(value, 70) if miss is None else f"missing at {miss.at}"
            notes.append(f"{label} = {seen}" if ok else f"{label} = {seen} (expected {a['expect']})")
            if not ok:
                result = FAIL
        if waiting and result == PASS:
            result = NEXT
    if "max_ms" in check:
        slow = ms is not None and ms > check["max_ms"]
        notes.append((f"answered in {ms:.0f} ms" + (f", over the {check['max_ms']} ms limit" if slow else "")) if ms is not None else "no timing")
        if slow:
            result = FAIL
    return result, f"{what}: {where}: " + "; ".join(notes) + f", {_stamp(now)}"


def _run_log(check: dict, io, now: datetime) -> tuple[str, str]:
    text, err = io.logs(check["container"], check["since"])
    where = f"docker logs --since {check['since']} {check['container']}"
    if text is None:
        return FAIL, f"{check['what']}: {where}: cannot be read ({err})"
    rx = re.compile(check["pattern"])
    lines = text.splitlines()
    hits = [ln for ln in lines if rx.search(ln)]
    want = check.get("expect", "absent")
    ok = (not hits) if want == "absent" else bool(hits)
    seen = f"{len(hits)} of {len(lines)} lines match /{check['pattern']}/" + ("" if ok else f" (expected {want})")
    if hits and want == "absent":
        first = "[a line with a secret-like word, not shown]" if SECRET_LINE.search(hits[0]) else _short(hits[0].strip(), 110)
        seen += f", first: {first}"
    return (PASS if ok else FAIL), f"{check['what']}: {where}: {seen}, {_stamp(now)}"


def _run_file(check: dict, io, now: datetime) -> tuple[str, str]:
    rel, what = check["path"], check["what"]
    info = io.stat(rel)
    want = check.get("expect", "exists")
    if want == "absent":
        return (PASS if info is None else FAIL), f"{what}: {rel} is {'not there' if info is None else 'there'} (expect absent), {_stamp(now)}"
    if info is None:
        return FAIL, f"{what}: {rel} is not there, {_stamp(now)}"
    notes, result = [], PASS
    mtime = info["mtime"].astimezone(lc().IST)
    age_h = max(0.0, (now - info["mtime"]).total_seconds() / 3600)
    notes.append(f"modified {mtime:%d %b %H:%M} IST ({age_h:.1f} h ago), {info['size']} bytes")
    if "max_age_h" in check and age_h > check["max_age_h"]:
        result = FAIL
        notes.append(f"older than {check['max_age_h']} h")
    if "min_bytes" in check and info["size"] < check["min_bytes"]:
        result = FAIL
        notes.append(f"smaller than {check['min_bytes']} bytes")
    if "contains" in check and check["contains"] not in info.get("head", ""):
        result = FAIL
        notes.append(f"does not contain {_short(check['contains'], 40)!r}")
    elif "contains" in check:
        notes.append(f"contains {_short(check['contains'], 40)!r}")
    return result, f"{what}: {rel}: " + ", ".join(notes) + f", {_stamp(now)}"


# ── one line per ticket ───────────────────────────────────────────────────────────────────────────────────────────────
def run_pack(checks: list[dict], io, now: datetime, phase: dict, tickets: list[str] | None = None) -> list[dict]:
    """[{ticket, result, evidence, checks: [ids]}] in the pack's ticket order; the worst result wins."""
    order: list[str] = []
    per: dict[str, dict] = {}
    for check in checks:
        t = check["ticket"]
        if tickets and t not in tickets:
            continue
        result, evidence = run_check(check, io, now, phase)
        if t not in per:
            order.append(t)
            per[t] = {"ticket": t, "result": PASS, "parts": [], "checks": []}
        row = per[t]
        row["parts"].append(evidence)
        row["checks"].append(check["id"])
        if RANK[result] > RANK[row["result"]]:
            row["result"] = result
    return [{"ticket": t, "result": per[t]["result"], "evidence": "; ".join(per[t]["parts"]), "checks": per[t]["checks"]}
            for t in order]


def board_line(row: dict) -> str:
    return f"{row['ticket']} | {row['result']} | {row['evidence']}"


def dry_run_lines(checks: list[dict], phase: dict, tickets: list[str] | None = None) -> list[str]:
    """What a run would read, one line per check: no network, no docker, no file read."""
    out = []
    for c in checks:
        if tickets and c["ticket"] not in tickets:
            continue
        wait = _needs_phase(c, phase)
        if c["kind"] == "http":
            what = f"GET {c['path']}"
        elif c["kind"] == "log":
            what = f"docker logs --since {c['since']} {c['container']} ({c.get('expect', 'absent')} /{c['pattern']}/)"
        else:
            what = f"stat {c['path']}"
        tail = f"would be NEEDS-NEXT-SESSION now ({wait})" if wait else "would be read now"
        out.append(f"{c['ticket']} | DRY-RUN | {c['id']}: {what}: {tail}")
    return out


# ── the real reads (GET / docker logs / stat only) ────────────────────────────────────────────────────────────────────
class LiveIO:
    def __init__(self, base: str, root: Path = REPO, timeout: float = READ_TIMEOUT_S):
        self.base, self.root, self.timeout = base.rstrip("/"), root, timeout
        self.cache: dict[str, tuple] = {}

    def get(self, path: str):
        lc()._safe_path(path)
        if path not in self.cache:
            self.cache[path] = self._get(path)
        return self.cache[path]

    def _get(self, path: str):
        req = urllib.request.Request(self.base + path, method="GET", headers={"Accept": "application/json"})
        started = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:   # noqa: S310 - http://127.0.0.1 only
                raw, status = resp.read(), resp.status
        except urllib.error.HTTPError as exc:
            return exc.code, None, f"HTTP {exc.code}", (time.monotonic() - started) * 1000
        except (urllib.error.URLError, OSError, TimeoutError, ValueError) as exc:
            return None, None, type(exc).__name__, None
        ms = (time.monotonic() - started) * 1000
        try:
            return status, json.loads(raw.decode("utf-8")), "", ms
        except ValueError:
            return status, None, "not JSON", ms

    def logs(self, container: str, since: str):
        if not CONTAINER_RE.match(container) or not SINCE_RE.match(since):
            return None, "refused: not a marketmind container or a plain duration"
        try:
            r = subprocess.run(["docker", "logs", "--since", since, container], capture_output=True, timeout=DOCKER_TIMEOUT_S,
                               check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            return None, type(exc).__name__
        if r.returncode != 0:
            return None, (r.stderr.decode("utf-8", "replace").strip().splitlines() or ["docker failed"])[-1][:120]
        return (r.stdout + r.stderr).decode("utf-8", "replace"), ""

    def stat(self, rel: str):
        path = self.root / _safe_file(rel)
        try:
            st = path.stat()
            with open(path, "rb") as fh:
                head = fh.read(FILE_HEAD_BYTES).decode("utf-8", "replace") if path.is_file() else ""
        except OSError:
            return None
        return {"mtime": datetime.fromtimestamp(st.st_mtime, lc().IST), "size": st.st_size, "head": head}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="live_check_pack.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("cmd", choices=("run", "dry-run", "validate"))
    ap.add_argument("--base", default=None, help="the live app's address (default: the prod port of deploy/docker/environments.json)")
    ap.add_argument("--pack", default=None, help="a pack file (default scripts/live_check_pack.yaml)")
    ap.add_argument("--ticket", action="append", help="only this ticket's checks (repeatable)")
    a = ap.parse_args(argv)
    try:
        checks = load_pack(Path(a.pack) if a.pack else None)
    except (ValueError, OSError, yaml.YAMLError) as exc:
        print(f"invalid pack: {exc}")
        return 2
    if a.cmd == "validate":
        print(f"{len(checks)} checks, {len({c['ticket'] for c in checks})} tickets: the pack is valid")
        return 0
    now = datetime.now(lc().IST)
    phase = lc().phase_at(now)
    if a.cmd == "dry-run":
        print(f"dry run {now:%d %b %H:%M} IST ({'session' if phase['session'] else 'market not open'}); nothing is read")
        for line in dry_run_lines(checks, phase, a.ticket):
            print(line)
        return 0
    io = LiveIO(a.base or lc().BASE_URL)
    rows = run_pack(checks, io, now, phase, a.ticket)
    for row in rows:
        print(board_line(row))
    counts = {r: sum(1 for x in rows if x["result"] == r) for r in (PASS, FAIL, NEXT)}
    print(f"-- {len(rows)} tickets, {sum(len(r['checks']) for r in rows)} checks: PASS {counts[PASS]}, FAIL {counts[FAIL]}, {NEXT} {counts[NEXT]}")
    return 1 if counts[FAIL] else 0


if __name__ == "__main__":
    sys.exit(main())
