"""T-2685 (owner 2 Nov 2026): live checks run by themselves during the market session, so an IN REVIEW ticket closes on
recorded evidence instead of a manual sweep.

The check: one JSON object per ticket in the task database (`python scripts/tasks.py add|update ... --check '<json>'`,
validated on write by ``validate_check`` here, the one owner of the format). Three kinds:

  {"kind": "http",  "path": "/api/ideas/status", "json": "nifty_context.session", "expect": "== POST_MARKET"}
      GET the path on the live app; the value at the dotted ``json`` path (list items by index: "rows.0.state") must
      meet ``expect``. Without ``json`` the value is the HTTP status (expect defaults to "== 200").
  {"kind": "log",   "file": "local-data/.../x.jsonl", "match": {"event": "rest"}, "since": "today", "json": "result",
   "expect": "== done"}
      rows of a local JSONL file (under local-data/, never a secret file) whose fields equal ``match`` and whose time is
      at or after ``since`` ("today" = IST midnight, or an ISO time).
  {"kind": "event", "path": "/api/ideas/...", "list": "events", "match": {"event_type": "PLAN_STOP"}, "since": "today"}
      GET a route that returns events (a list, or the list at ``list`` / the first of events|items|rows|alerts|data) and
      wait until one matches.
  For log / event: with ``json`` the predicate is checked on the LATEST matching row (no row yet = WAIT); without it
  the value is the number of matching rows and ``expect`` (default "> 0") not met = WAIT, never FAIL.

  expect: "== x" | "!= x" | "< n" | "> n" | "<= n" | ">= n" | "exists" | "contains x" (x read as JSON when it parses,
  else as text: "== ok", "!= null", "> 0", "contains NIFTY").
  Optional on every kind: "when": "any" (default) | "session" (only while F&O trades; WAIT otherwise) | "after_close"
  (only after the F&O close of a session day); "service": "ideas" or ["ideas", "web"] (the services whose live build
  must contain the ticket's commit before --record closes it; default every app service); "note": free text.

  python scripts/live_checks.py run [--record] [--any-time] [--base <app url>]
  python scripts/live_checks.py validate '<json>'

`run` is read-only on the app (GET only, one read at a time, a timeout per read, the whole run within RUN_BUDGET_S) and
skips while the app does not answer. It runs only on a verified session day between LIVE_CHECKS_START and
LIVE_CHECKS_END (deploy/ops.conf; the one session reader core/shared/session.py through scripts/mm_policy.py), unless
--any-time (a manual look). Each result is one row in local-data/live-checks/YYYY-MM-DD.jsonl (IST day): ticket, kind,
result PASS / FAIL / WAIT, value seen, time IST. --record moves a PASS ticket that is IN REVIEW to DONE through
scripts/tasks.py with the evidence (the sweep's record.py wording), only when its commit (the last SHA in its status) is
in the live build (local-data/deploy-smoke/desired*.json; deploy-log.tsv when they are missing). FAIL never closes and
never reopens a ticket: it is listed in local-data/live-checks/latest.json and on stdout for the lead.
The host watchdog (deploy/docker/watchdog.py live_checks_step) starts `run --record` every LIVE_CHECKS_EVERY_MINUTES.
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
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _app_url() -> str:
    """The live app's address from the one environments file (deploy/docker/environments.json prod port)."""
    env = json.loads((REPO / "deploy" / "docker" / "environments.json").read_text(encoding="utf-8"))
    return f"http://127.0.0.1:{int(env['environments']['prod']['port'])}"


BASE_URL = _app_url()
OUT_REL = Path("local-data") / "live-checks"
SMOKE_REL = Path("local-data") / "deploy-smoke"
UP_PATH = "/api/ideas/status"           # the app answers at all (the read the post-deploy check uses)
READ_TIMEOUT_S = 10.0
RUN_BUDGET_S = 300.0                    # a run never outlasts half the watchdog's 10-minute cadence
LOG_TAIL_BYTES = 4 * 1024 * 1024        # a log check reads the file's last 4 MB only
MAX_CHECK_CHARS = 1000
WINDOW_DEFAULT = ("FO.open", "FO.close+50m")   # 09:15-16:30 IST on a regular day (ops.conf LIVE_CHECKS_START/_END)
SESSION_ANCHORS = ("FO.open", "FO.close")      # "when": "session"
IST = timezone(timedelta(hours=5, minutes=30))

KINDS = {
    "http": {"required": ("path",), "optional": ("json",)},
    "log": {"required": ("file", "match"), "optional": ("since", "json", "time_field")},
    "event": {"required": ("path", "match"), "optional": ("since", "json", "list", "time_field")},
}
COMMON = ("kind", "expect", "when", "service", "note")
WHENS = ("any", "session", "after_close")
OPS = ("==", "!=", "<=", ">=", "<", ">", "contains", "exists")
TIME_FIELDS = ("time", "ts", "at", "timestamp", "created_at", "recorded_at", "event_time", "time_ist", "generated_at")
LIST_KEYS = ("events", "items", "rows", "alerts", "data")
FORBIDDEN_PARTS = ("server-state", ".env", "secret", "token", "credential")
APP_SERVICES_FILE = "desired.json"
COLLECTOR_FILE = "desired-collector.json"
SHA_RE = re.compile(r"\b([0-9a-f]{7,40})\b")
RESULTS = ("PASS", "FAIL", "WAIT")


# ── the check format ──────────────────────────────────────────────────────────────────────────────────────────────────
def parse_expect(text) -> tuple[str, object]:
    """'== ok' -> ('==', 'ok'); '> 0' -> ('>', 0); 'exists' -> ('exists', None). ValueError when malformed."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("expect: a predicate such as '== ok', '> 0', 'exists' or 'contains NIFTY'")
    raw = text.strip()
    if raw == "exists":
        return "exists", None
    for op in OPS:
        if op != "exists" and raw.startswith(op):
            rest = raw[len(op):].strip()
            if not rest:
                raise ValueError(f"expect {raw!r}: nothing to compare with")
            try:
                operand = json.loads(rest)
            except ValueError:
                operand = rest
            if op in ("<", ">", "<=", ">=") and not _is_number(operand):
                raise ValueError(f"expect {raw!r}: {op} needs a number")
            return op, operand
    raise ValueError(f"expect {raw!r}: starts with one of {', '.join(OPS)}")


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _services() -> set[str]:
    try:
        return {s["name"] for s in json.loads((REPO / "deploy" / "docker" / "services.json").read_text(
            encoding="utf-8"))["services"]}
    except (OSError, ValueError, KeyError):
        return set()


def _safe_log_file(rel: str) -> Path:
    if not isinstance(rel, str) or not rel.strip():
        raise ValueError("file: a path under local-data/")
    p = Path(rel.replace("\\", "/"))
    low = rel.lower()
    if p.is_absolute() or ".." in p.parts or p.parts[:1] != ("local-data",):
        raise ValueError(f"file {rel!r}: a relative path under local-data/ (no .., no drive)")
    if p.suffix != ".jsonl" or any(part in low for part in FORBIDDEN_PARTS):
        raise ValueError(f"file {rel!r}: only .jsonl evidence files, never a secret or token file")
    return p


def _safe_path(path) -> str:
    if not isinstance(path, str) or not path.startswith("/api/") or "://" in path or ".." in path or " " in path:
        raise ValueError(f"path {path!r}: a GET route on the live app starting /api/ (no host, no ..)")
    return path


def validate_check(check) -> dict:
    """The check as stored (keys in a fixed order), or ValueError naming the problem. Accepts a dict or JSON text."""
    if isinstance(check, str):
        if len(check) > MAX_CHECK_CHARS:
            raise ValueError(f"check: at most {MAX_CHECK_CHARS} characters")
        try:
            check = json.loads(check)
        except ValueError as exc:
            raise ValueError(f"check is not JSON: {exc}") from exc
    if not isinstance(check, dict):
        raise ValueError("check: a JSON object")
    kind = check.get("kind")
    if kind not in KINDS:
        raise ValueError(f"check kind {kind!r}: one of {', '.join(KINDS)}")
    spec = KINDS[kind]
    allowed = set(COMMON) | set(spec["required"]) | set(spec["optional"])
    extra = sorted(set(check) - allowed)
    if extra:
        raise ValueError(f"{kind} check: unknown key(s) {', '.join(extra)} (allowed: {', '.join(sorted(allowed))})")
    missing = [k for k in spec["required"] if k not in check]
    if missing:
        raise ValueError(f"{kind} check: missing {', '.join(missing)}")
    if "path" in check:
        _safe_path(check["path"])
    if "file" in check:
        _safe_log_file(check["file"])
    if "match" in check:
        m = check["match"]
        if not isinstance(m, dict) or not m or not all(isinstance(k, str) and k for k in m) \
                or any(isinstance(v, (dict, list)) for v in m.values()):
            raise ValueError("match: a non-empty object of field -> plain value")
    for key in ("json", "list", "time_field", "note"):
        if key in check and (not isinstance(check[key], str) or not check[key].strip()):
            raise ValueError(f"{key}: non-empty text")
    if "since" in check:
        since_time(check["since"], datetime.now(IST))
    if "expect" in check:
        parse_expect(check["expect"])
    if check.get("when", "any") not in WHENS:
        raise ValueError(f"when {check.get('when')!r}: one of {', '.join(WHENS)}")
    if "service" in check:
        svc = check["service"]
        names = [svc] if isinstance(svc, str) else svc
        known = _services()
        if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names) \
                or (known and any(n not in known for n in names)):
            raise ValueError(f"service {svc!r}: a service name or list of them ({', '.join(sorted(known))})")
    order = ["kind", *spec["required"], *spec["optional"], "expect", "when", "service", "note"]
    return {k: check[k] for k in order if k in check}


# ── evaluation (pure: the reads come in) ─────────────────────────────────────────────────────────────────────────────
def dig(obj, dotted: str):
    """(found, value) at a dotted path; list items by index."""
    cur = obj
    for part in dotted.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and re.fullmatch(r"-?\d+", part) and -len(cur) <= int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return False, None
    return True, cur


def _num(v):
    if _is_number(v):
        return v
    if isinstance(v, str):
        try:
            return float(v)
        except ValueError:
            return None
    return None


def predicate(op: str, operand, found: bool, value) -> bool:
    if op == "exists":
        return found and value is not None
    if not found:
        return False
    if op in ("==", "!="):
        same = value == operand
        if not same and _num(value) is not None and _is_number(operand):
            same = _num(value) == operand
        if not same and isinstance(value, str) and isinstance(operand, (str, bool)):
            same = value == str(operand)
        return same if op == "==" else not same
    if op == "contains":
        if isinstance(value, str):
            return str(operand) in value
        if isinstance(value, list):
            return operand in value or str(operand) in [str(v) for v in value]
        if isinstance(value, dict):
            return str(operand) in value
        return False
    a = _num(value)
    if a is None:
        return False
    return {"<": a < operand, ">": a > operand, "<=": a <= operand, ">=": a >= operand}[op]


def since_time(since, now: datetime) -> datetime:
    if since == "today":
        return now.astimezone(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    t = parse_time(since)
    if t is None:
        raise ValueError(f"since {since!r}: 'today' or an ISO time")
    return t


def parse_time(v) -> datetime | None:
    if _is_number(v):
        return datetime.fromtimestamp(v / 1000 if v > 1e11 else v, timezone.utc)
    if not isinstance(v, str) or not v.strip():
        return None
    try:
        t = datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=IST)     # a time without a zone is IST (this machine's records)


def row_time(row: dict, field: str | None):
    for f in ([field] if field else TIME_FIELDS):
        if isinstance(row, dict) and f in row:
            return parse_time(row[f])
    return None


def _short(v, n: int = 160) -> str:
    text = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)
    return text if len(text) <= n else text[:n] + "..."


def _matches(row, match: dict) -> bool:
    if not isinstance(row, dict):
        return False
    for k, want in match.items():
        found, got = dig(row, k)
        if not found or not (got == want or (isinstance(got, (int, float, str)) and str(got) == str(want)
                                             and not isinstance(got, bool))):
            return False
    return True


def judge_rows(check: dict, rows: list, now: datetime) -> dict:
    """The log / event rule over the rows read: matching rows since ``since``; see the module doc."""
    since = since_time(check["since"], now) if "since" in check else None
    hits = []
    for r in rows:
        if not _matches(r, check["match"]):
            continue
        if since is not None:
            t = row_time(r, check.get("time_field"))
            if t is None or t < since:
                continue
        hits.append(r)
    if "json" in check:
        if not hits:
            return {"result": "WAIT", "value": "no matching row yet", "detail": f"0 rows match {_short(check['match'])}"}
        op, operand = parse_expect(check.get("expect", "exists"))
        found, value = dig(hits[-1], check["json"])
        ok = predicate(op, operand, found, value)
        return {"result": "PASS" if ok else "FAIL", "value": value if found else "missing",
                "detail": f"latest of {len(hits)} matching rows: {check['json']} = {_short(value) if found else 'missing'}"
                          f" (expect {check.get('expect', 'exists')})"}
    op, operand = parse_expect(check.get("expect", "> 0"))
    ok = predicate(op, operand, True, len(hits))
    return {"result": "PASS" if ok else "WAIT", "value": len(hits),
            "detail": f"{len(hits)} rows match {_short(check['match'])} (expect count {check.get('expect', '> 0')})"}


def _event_list(body, check: dict):
    if "list" in check:
        found, v = dig(body, check["list"])
        return v if found and isinstance(v, list) else None
    if isinstance(body, list):
        return body
    if isinstance(body, dict):
        for k in LIST_KEYS:
            if isinstance(body.get(k), list):
                return body[k]
    return None


def evaluate(check: dict, *, get, read_tail, now: datetime, phase: dict) -> dict:
    """One check -> {"result": PASS|FAIL|WAIT, "value", "detail"}. ``get(path)`` -> (status | None, body | None,
    error text); ``read_tail(rel)`` -> list of parsed rows or None (missing file). ``phase``: {"session",
    "after_close"} now."""
    when = check.get("when", "any")
    if when == "session" and not phase.get("session"):
        return {"result": "WAIT", "value": None, "detail": "needs the market session (when: session)"}
    if when == "after_close" and not phase.get("after_close"):
        return {"result": "WAIT", "value": None, "detail": "needs a session day after the F&O close (when: after_close)"}
    kind = check["kind"]
    if kind == "log":
        rows = read_tail(check["file"])
        if rows is None:
            return {"result": "WAIT", "value": None, "detail": f"{check['file']} not there yet"}
        return judge_rows(check, rows, now)
    status, body, err = get(check["path"])
    where = f"GET {check['path']}"
    if status is None:
        return {"result": "WAIT", "value": None, "detail": f"{where}: no answer ({err})"}
    if status in (502, 503, 504):
        return {"result": "WAIT", "value": status, "detail": f"{where}: HTTP {status} (not ready)"}
    if kind == "http" and "json" not in check:
        op, operand = parse_expect(check.get("expect", "== 200"))
        ok = predicate(op, operand, True, status)
        return {"result": "PASS" if ok else "FAIL", "value": status,
                "detail": f"{where}: HTTP {status} (expect {check.get('expect', '== 200')})"}
    if not 200 <= status < 300:
        return {"result": "FAIL", "value": status, "detail": f"{where}: HTTP {status}"}
    if body is None:
        return {"result": "FAIL", "value": None, "detail": f"{where}: the answer is not JSON"}
    if kind == "http":
        op, operand = parse_expect(check.get("expect", "exists"))
        found, value = dig(body, check["json"])
        ok = predicate(op, operand, found, value)
        return {"result": "PASS" if ok else "FAIL", "value": value if found else "missing",
                "detail": f"{where}: {check['json']} = {_short(value) if found else 'missing'} "
                          f"(expect {check.get('expect', 'exists')})"}
    rows = _event_list(body, check)
    if rows is None:
        return {"result": "FAIL", "value": None, "detail": f"{where}: no event list in the answer"}
    out = judge_rows(check, rows, now)
    out["detail"] = f"{where}: {out['detail']}"
    return out


# ── the live build (is the ticket's commit deployed?) ────────────────────────────────────────────────────────────────
def ticket_sha(status: str) -> str | None:
    """The ticket's commit: the last SHA-looking word of its status ("IN REVIEW; eff97367c")."""
    shas = [s for s in SHA_RE.findall(status or "") if not s.isdigit()]
    return shas[-1] if shas else None


def live_build(smoke_dir: Path) -> dict[str, str]:
    """{service: live sha} from the desired-stack records; the last DEPLOYED 'all' row of deploy-log.tsv for the app
    services when desired.json cannot be read."""
    out: dict[str, str] = {}
    for name in (APP_SERVICES_FILE, COLLECTOR_FILE):
        try:
            body = json.loads((smoke_dir / name).read_text(encoding="utf-8-sig"))
            for svc, row in (body.get("services") or {}).items():
                if isinstance(row, dict) and SHA_RE.fullmatch(str(row.get("sha8", ""))):
                    out[svc] = row["sha8"]
        except (OSError, ValueError, AttributeError):
            continue
    if not any(s != "collector" for s in out):
        try:
            for line in (smoke_dir / "deploy-log.tsv").read_text(encoding="utf-8-sig").splitlines():
                c = line.split("\t")
                if len(c) > 3 and c[2] == "all" and c[3].startswith("DEPLOYED") and SHA_RE.fullmatch(c[1]):
                    for svc in sorted(_services() - {"collector"}):
                        out[svc] = c[1]
        except OSError:
            pass
    return out


def git_contains(commit: str, live: str, root: Path = REPO) -> bool:
    """git merge-base --is-ancestor: the live build contains the commit (read-only)."""
    try:
        r = subprocess.run(["git", "-C", str(root), "merge-base", "--is-ancestor", commit, live],
                           capture_output=True, timeout=20, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def deployed(item: dict, check: dict, build: dict[str, str], contains=git_contains) -> tuple[bool, str]:
    sha = ticket_sha(item.get("status", ""))
    if not sha:
        return False, "no commit on the ticket"
    svc = check.get("service")
    names = [svc] if isinstance(svc, str) else list(svc or [s for s in build if s != "collector"])
    if not names:
        return False, "live build unknown (local-data/deploy-smoke/desired.json)"
    for n in names:
        if n not in build:
            return False, f"no live build recorded for {n}"
        if not contains(sha, build[n]):
            return False, f"{sha} not in the live {n} build {build[n]}"
    return True, f"{sha} in the live build ({', '.join(f'{n} {build[n]}' for n in names)})"


# ── reads (GET only) ─────────────────────────────────────────────────────────────────────────────────────────────────
class Reader:
    """GET-only reads of the live app, one at a time, cached per run, each with a timeout."""

    def __init__(self, base: str = BASE_URL, timeout: float = READ_TIMEOUT_S, opener=urllib.request.urlopen):
        self.base, self.timeout, self.opener, self.cache = base.rstrip("/"), timeout, opener, {}

    def __call__(self, path: str):
        _safe_path(path)
        if path not in self.cache:
            self.cache[path] = self._get(path)
        return self.cache[path]

    def _get(self, path: str):
        req = urllib.request.Request(self.base + path, method="GET", headers={"Accept": "application/json"})
        try:
            with self.opener(req, timeout=self.timeout) as resp:
                raw, status = resp.read(), resp.status
        except urllib.error.HTTPError as exc:
            return exc.code, None, f"HTTP {exc.code}"
        except (urllib.error.URLError, OSError, TimeoutError, ValueError) as exc:
            return None, None, type(exc).__name__
        try:
            return status, json.loads(raw.decode("utf-8")), ""
        except ValueError:
            return status, None, "not JSON"


def read_tail(rel: str, root: Path = REPO, limit: int = LOG_TAIL_BYTES):
    path = root / _safe_log_file(rel)
    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - limit))
            data = fh.read()
    except OSError:
        return None
    lines = data.decode("utf-8", "replace").splitlines()
    if size > limit and lines:
        lines = lines[1:]                     # the first line of a tail is cut
    rows = []
    for line in lines:
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


# ── time (the one session reader) ────────────────────────────────────────────────────────────────────────────────────
def _policy():
    spec = importlib.util.spec_from_file_location("mm_policy_live_checks", REPO / "scripts" / "mm_policy.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def phase_at(now: datetime, conf: dict | None = None, policy=None, schedule=None) -> dict:
    """{"in_window", "session", "after_close", "day_ok", "why"} at ``now``. Only a verified session day counts (an
    unknown day fails closed: no run)."""
    policy = policy or _policy()
    conf = conf if conf is not None else policy.load_conf()
    sched = schedule if schedule is not None else policy.session_reader(conf)
    start = conf.get("LIVE_CHECKS_START") or WINDOW_DEFAULT[0]
    end = conf.get("LIVE_CHECKS_END") or WINDOW_DEFAULT[1]
    win = policy.hold_at(now, start, end, conf, schedule=sched)
    ses = policy.hold_at(now, *SESSION_ANCHORS, conf, schedule=sched)
    ok = bool(win.get("verified"))
    after = ok and ses.get("end") is not None and win["clock"] >= ses["end"]
    why = "" if ok and win["held"] else (f"not a verified session day ({win.get('state')})" if not ok
                                         else f"outside {win['start']}-{win['end']} IST")
    return {"in_window": ok and bool(win["held"]), "session": ok and bool(ses["held"]), "after_close": after,
            "day_ok": ok, "why": why, "window": f"{win.get('start')}-{win.get('end')}"}


# ── the run ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def evidence_text(row: dict, deploy_note: str, now: datetime) -> str:
    """The note --record appends (record.py's wording: 'Live check <day> (<label>, <how>): <evidence>')."""
    local = now.astimezone(IST)
    return (f"Live check {local.day} {local:%b} (live_checks.py, AUTO-{row['kind'].upper()}): {row['detail']} at "
            f"{local:%H:%M} IST; {deploy_note}")


def tasks_record(ticket: str, note: str, root: Path = REPO) -> tuple[bool, str]:
    r = subprocess.run([sys.executable, str(root / "scripts" / "tasks.py"), "update", ticket, "--status", "DONE",
                        "--note", note], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=120, check=False)
    return r.returncode == 0, (r.stderr or r.stdout).strip()[-200:]


def open_checks(elements: list[dict], tasks) -> list[tuple[dict, dict]]:
    out = []
    for it in tasks._items(elements):
        if it.get("check") and tasks.is_open(it):
            try:
                out.append((it, validate_check(it["check"])))
            except ValueError as exc:
                out.append((it, {"kind": "invalid", "error": str(exc)}))
    return out


def run(items: list[tuple[dict, dict]], *, get, read_rows, now: datetime, phase: dict, build: dict, out_dir: Path,
        record: bool = False, record_fn=tasks_record, contains=git_contains, state_of=None,
        clock=time.monotonic, budget_s: float = RUN_BUDGET_S) -> dict:
    """Run every check once; write one evidence row per result; with ``record`` close deployed PASS tickets that are
    IN REVIEW. ``state_of(item)`` -> board state (tasks.state of the status)."""
    state_of = state_of or (lambda it: "IN REVIEW" if "IN REVIEW" in (it.get("status") or "").upper() else "")
    local = now.astimezone(IST)
    summary = {"at": local.isoformat(timespec="seconds"), "checked": 0, "PASS": 0, "FAIL": 0, "WAIT": 0,
               "closed": [], "fail": [], "not_closed": [], "skipped": ""}
    up = get(UP_PATH)
    if up[0] is None or up[0] >= 500:
        summary["skipped"] = f"the app does not answer ({UP_PATH}: {up[2] or up[0]}); nothing checked"
        _write_summary(out_dir, summary)
        return summary
    started, rows = clock(), []
    for it, check in items:
        if check.get("kind") == "invalid":
            res = {"result": "FAIL", "value": None, "detail": f"the stored check is invalid: {check['error']}"}
        elif clock() - started > budget_s:
            res = {"result": "WAIT", "value": None, "detail": f"run budget {int(budget_s)} s used; next run"}
        else:
            try:
                res = evaluate(check, get=get, read_tail=read_rows, now=now, phase=phase)
            except Exception as exc:   # noqa: BLE001 - one bad check never stops the others; it is reported as FAIL
                res = {"result": "FAIL", "value": None, "detail": f"check error {type(exc).__name__}: {exc}"[:200]}
        row = {"ticket": it["id"], "kind": check.get("kind"), "result": res["result"], "value": _jsonable(res["value"]),
               "detail": res["detail"], "time_ist": local.strftime("%H:%M:%S"), "day": local.date().isoformat()}
        summary["checked"] += 1
        summary[res["result"]] += 1
        if res["result"] == "FAIL":
            summary["fail"].append(f"{it['id']}: {res['detail']}")
        if res["result"] == "PASS" and record:
            if state_of(it) != "IN REVIEW":
                row["record"] = f"not closed: the ticket is {state_of(it) or 'not IN REVIEW'}"
            else:
                ok, note = deployed(it, check, build, contains)
                if not ok:
                    row["record"] = f"not closed: {note}"
                else:
                    done, msg = record_fn(it["id"], evidence_text(row, note, now))
                    row["record"] = "closed DONE" if done else f"close failed: {msg}"
                    if done:
                        summary["closed"].append(it["id"])
            if row["record"].startswith(("not closed", "close failed")):
                summary["not_closed"].append(f"{it['id']}: {row['record']}")
        rows.append(row)
    if rows:
        out_dir.mkdir(parents=True, exist_ok=True)
        with open(out_dir / f"{local.date().isoformat()}.jsonl", "a", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    _write_summary(out_dir, summary)
    return summary


def _jsonable(v):
    try:
        json.dumps(v)
        return v if not isinstance(v, str) else _short(v, 300)
    except (TypeError, ValueError):
        return _short(v, 300)


def _write_summary(out_dir: Path, summary: dict) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_dir / "latest.json.tmp"
    tmp.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(out_dir / "latest.json")


def _tasks_module():
    spec = importlib.util.spec_from_file_location("tasks_live_checks", REPO / "scripts" / "tasks.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="live_checks.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run", help="run every open ticket's check once (read-only)")
    p.add_argument("--record", action="store_true", help="close deployed PASS tickets (IN REVIEW -> DONE)")
    p.add_argument("--any-time", action="store_true", help="run outside the session window too (a manual look)")
    p.add_argument("--base", default=BASE_URL)
    p = sub.add_parser("validate", help="check one check's JSON")
    p.add_argument("check")
    a = ap.parse_args(argv)
    if a.cmd == "validate":
        try:
            print(json.dumps(validate_check(a.check)))
            return 0
        except ValueError as exc:
            print(f"invalid: {exc}")
            return 2
    now = datetime.now(IST)
    phase = phase_at(now)
    if not phase["in_window"] and not a.any_time:
        print(f"skipped: {phase['why']} (live checks run {phase['window']} IST on session days; --any-time to look now)")
        return 0
    tasks = _tasks_module()
    items = open_checks(tasks.Board(REPO).read(), tasks)
    summary = run(items, get=Reader(a.base), read_rows=read_tail, now=now, phase=phase,
                  build=live_build(REPO / SMOKE_REL), out_dir=REPO / OUT_REL, record=a.record,
                  state_of=lambda it: tasks.state(it.get("status", "")))
    if summary["skipped"]:
        print("skipped:", summary["skipped"])
        return 0
    print(f"{summary['checked']} checks: PASS {summary['PASS']}, FAIL {summary['FAIL']}, WAIT {summary['WAIT']}; "
          f"closed {len(summary['closed'])} {' '.join(summary['closed'])}")
    for line in summary["fail"]:
        print("FAIL", line)
    for line in summary["not_closed"]:
        print("PASS, open:", line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
