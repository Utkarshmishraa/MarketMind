#!/usr/bin/env python3
"""After-market study across machines: move one session's evidence from the live machine to the study machine.

    marketmind session export [--date YYYY-MM-DD] <file.tgz>   (live machine, root; services keep running)
    marketmind session import <file.tgz>                       (study machine, root)
    marketmind session list                                    (imported studies)

Export takes a consistent online copy of every runtime SQLite database (Orchestrator, Tracker, Notifier and the
signal engine's state/engine.sqlite3 with its T-300 signal_outcomes; sqlite3 backup API, read-only source,
busy_timeout 30 s, WAL-safe), the day's alert-history and ack/snooze rows as CSV (alerts/), plus that day's recorder
log, Athena session notes/screenshots, Insight archive, batch scheduler state, watchdog incidents, verify reports and
the journald log of the mia-*/aiad-*/marketmind-* units. Paths come from the same sources the services use:
/etc/mia/mia.conf (APP_DIR), the whitelisted path keys of /etc/mia/orchestrator.env and /etc/mia/athena.env, the
Environment= lines of the installed mia-* units, mia/config/batches.yaml, else the code defaults. No other line of
those env files is kept or printed.

Never exported: .env files, tokens, secrets, credentials, keys, cookies (refused by path) and symlinks.
Import never touches this machine's live databases: it extracts into <study root>/<host>-<date>/ and verifies
every sha256 against manifest.json.

Test overrides (no root needed): SESSION_ETC_DIR, SESSION_APP_DIR, SESSION_UNIT_DIR, SESSION_LOG_DIR,
SESSION_STUDY_ROOT, SESSION_OWNER, SESSION_JOURNAL=0.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))
FORMAT = "marketmind-session/1"
# Path keys the services read for their data locations. Only these lines are taken from the env files.
PATH_KEYS = ("ORCHESTRATOR_DB_PATH", "TRACKER_DB_PATH", "NOTIFICATION_DB_PATH", "INSIGHT_DATA_CACHE",
             "MIA_ARCHIVE_DIR", "BATCH_SCHEDULER_STATE", "ATHENA_DATA_DIR", "MIA_SIGNAL_DATA_DIR",
             "MIA_REPORTS_DIR", "MIA_BACKTEST_DATA_DIR")
# The two keys replay_lab/paths.py reports_dir() resolves the nightly reports home from (T-919).
REPORTS_KEYS = ("MIA_REPORTS_DIR", "MIA_BACKTEST_DATA_DIR")
# Alert study evidence (R-090 / T-331 / alert history): the day's rows of these Orchestrator tables are also written as
# CSV next to the databases so the alerts can be studied later without SQL. The first alert-history table that exists
# is used (the name is owned by orchestrator/alert_history.py; the candidates cover its likely spellings).
ALERT_HISTORY_TABLES = ("alert_history", "alerts_history", "alert_log", "alert_events")
ALERT_TIME_COLUMNS = ("event_at", "generated_at", "created_at", "fired_at", "received_at", "timestamp", "at")
# Columns never written to the CSV even when the table has them (the study is counts and rates, never account data).
ALERT_DROP_COLUMNS = re.compile(r"(?i)^(quantity|qty|lots?|avg_price|average_price|pnl|pnl_pct|realised|account.*|"
                                r"user_id|client_id|token|access_token|api_key|api_secret)$")
SECRET = re.compile(r"(^|/)\.env|\.env(\.|$)|token|secret|credential|passw|api[_-]?key|cookie|\.netrc$|id_rsa|"
                    r"(^|/)\.ssh(/|$)|\.pem$|\.key$|\.p12$|\.pfx$", re.I)
# Journal lines are free text: redact credential-looking assignments before they enter the archive.
REDACT = re.compile(r"(?i)\b(access_token|request_token|refresh_token|enctoken|api_secret|api_key|"
                    r"AIAD_CLIENT_TOKEN|[A-Z_]*TOKEN|password|authorization)(\s*[=:]\s*|\"\s*:\s*\")"
                    r"(bearer\s+)?[^\s\"',&]+")
NAME = re.compile(r"^[A-Za-z0-9._-]{1,64}-\d{4}-\d{2}-\d{2}$")
PERSONAL_NOTE = ("NOTE: this file contains your account and trade data (personal trades, decisions, session notes "
                 "and screenshots).\n      Move it only between your own machines. Do not share it, attach it to "
                 "tickets or commit it to git.")


def die(msg: str, code: int = 1) -> None:
    print(f"session: {msg}", file=sys.stderr)
    sys.exit(code)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# ── where the data lives ─────────────────────────────────────────────────────
def _assignments(path: Path, keys: tuple[str, ...], prefix: str = "") -> dict[str, str]:
    """KEY=VALUE for whitelisted keys only; every other line is discarded unread-into-memory beyond the match."""
    out: dict[str, str] = {}
    pat = re.compile(r"^\s*" + re.escape(prefix) + r"(?:export\s+)?(" + "|".join(keys) + r")=(.*)$")
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                m = pat.match(line)
                if m:
                    out[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def side_db(trading_db: Path, kind: str) -> Path:
    """T-567: `<stem>-<kind>.sqlite3` next to the trading database (same rule as mia/orchestrator/side_stores.py):
    kind 'observability' holds operational_events / operational_reports, kind 'evidence' holds decision_evidence."""
    p = Path(trading_db)
    return p.with_name(f"{p.stem}-{kind}.sqlite3")


def ops_db(cfg: dict) -> Path:
    """Where the Operations telemetry is: the observability file once it exists, else (older installs, or before the
    first T-567 start) the trading database."""
    trading = Path(cfg["databases"]["orchestrator.sqlite3"])
    side = side_db(trading, "observability")
    return side if side.is_file() else trading


def discover(day: str) -> dict:
    etc = Path(os.getenv("SESSION_ETC_DIR", "/etc/mia"))
    conf = _assignments(etc / "mia.conf", ("APP_DIR", "MIA_USER"))
    app = Path(os.getenv("SESSION_APP_DIR") or conf.get("APP_DIR") or "/opt/mia").resolve()
    env: dict[str, str] = {}
    units = Path(os.getenv("SESSION_UNIT_DIR", "/etc/systemd/system"))
    for unit in sorted(units.glob("mia-*.service")):            # Environment= in units (non-secret by design)
        env.update(_assignments(unit, PATH_KEYS, prefix="Environment="))
    for name in ("orchestrator.env", "athena.env"):             # EnvironmentFile= wins over Environment=
        env.update(_assignments(etc / name, PATH_KEYS))

    def rel(value: str | None, default: Path, base: Path = app) -> Path:
        if not value:
            return default
        p = Path(value).expanduser()
        return p if p.is_absolute() else base / p

    state = None
    m = re.search(r"^\s*state_file:\s*([^\s#]+)", (app / "config" / "batches.yaml").read_text(encoding="utf-8")
                  if (app / "config" / "batches.yaml").exists() else "", re.M)
    if m:
        state = m.group(1)
    cache = rel(env.get("INSIGHT_DATA_CACHE"), app / "insight_data" / ".cache")
    athena_data = rel(env.get("ATHENA_DATA_DIR"), app / "athena" / "app" / "ai" / "data", app / "athena" / "app" / "ai")
    # Signal engine data root: MIA_SIGNAL_DATA_DIR (unit Environment= / env file) else the code default
    # (signal_engine/config.py). Its state/engine.sqlite3 holds signals, transitions and the T-300 signal_outcomes.
    engine_root = rel(env.get("MIA_SIGNAL_DATA_DIR"), app / "replay_lab" / "data" / "market_minds")
    logs = Path(os.getenv("SESSION_LOG_DIR", "/var/log/marketmind"))
    stamp = day.replace("-", "")
    orch_db = rel(env.get("ORCHESTRATOR_DB_PATH"), app / "orchestrator" / "data" / "orchestrator.sqlite3")
    # T-567: telemetry and decision evidence moved to their own files; bundled when present (older installs: absent).
    side = {f"orchestrator-{k}.sqlite3": side_db(orch_db, k) for k in ("observability", "evidence")}
    return {
        "app_dir": app,
        # T-919: the services' values of the reports-home keys (relative ones resolved against APP_DIR, like every
        # other path key); session_bundle.py hands them to replay_lab.paths.reports_dir().
        "reports_env": {k: str(rel(env.get(k), Path())) for k in REPORTS_KEYS if env.get(k)},
        "owner": os.getenv("SESSION_OWNER") or conf.get("MIA_USER") or "mia",
        "databases": {
            "orchestrator.sqlite3": orch_db,
            "tracker.sqlite3": rel(env.get("TRACKER_DB_PATH"), app / "trade_tracker" / "data" / "tracker.sqlite3"),
            "notifications.sqlite3": rel(env.get("NOTIFICATION_DB_PATH"), app / "telegram_bot" / "data" / "notifications.sqlite3"),
            "engine.sqlite3": engine_root / "state" / "engine.sqlite3",
            **{name: path for name, path in side.items() if path.is_file()},
        },
        "files": {
            "batch_scheduler/state.json": rel(env.get("BATCH_SCHEDULER_STATE") or state,
                                              app / "orchestrator" / "data" / "batch_scheduler" / "state.json"),
        },
        "dirs": {
            f"recorder/{day}": app / "replay_lab" / "data" / "live_sessions" / day,
            f"athena_session/{day}": athena_data / "session" / day,
            f"insight_archive/{day}": rel(env.get("MIA_ARCHIVE_DIR"), cache / "archive") / day,
        },
        "globs": {"incidents": (logs / "incidents", f"{stamp}-*.md"), "verify": (logs / "verify", f"{stamp}-*.md")},
    }


# ── export ───────────────────────────────────────────────────────────────────
def backup_db(src: Path, dst: Path) -> dict:
    """Consistent online copy: backup API from a read-only connection; the live writers keep running."""
    uri = "file:" + urllib.parse.quote(str(src)) + "?mode=ro"
    source = sqlite3.connect(uri, uri=True, timeout=30)
    try:
        source.execute("PRAGMA busy_timeout=30000")
        target = sqlite3.connect(dst)
        try:
            source.backup(target)
            target.execute("PRAGMA journal_mode=DELETE")         # self-contained file, no -wal/-shm to carry
            check = target.execute("PRAGMA quick_check").fetchone()[0]
            tables = {t: target.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for (t,) in target.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")}
        finally:
            target.close()
    finally:
        source.close()
    if check != "ok":
        raise RuntimeError(f"quick_check on the copy of {src} returned {check}")
    return {"quick_check": check, "tables": tables}


def journal(day: str, dst: Path) -> str:
    if os.getenv("SESSION_JOURNAL", "1") == "0":
        return "skipped (SESSION_JOURNAL=0)"
    if not shutil.which("journalctl"):
        return "skipped (journalctl not found)"
    start = datetime.combine(date.fromisoformat(day), datetime.min.time(), IST)
    cmd = ["journalctl", "--no-pager", "-o", "short-iso-precise", "-u", "mia-*", "-u", "aiad-*", "-u", "marketmind-*",
           "--since", f"@{int(start.timestamp())}", "--until", f"@{int((start + timedelta(days=1)).timestamp())}"]
    res = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    redacted = 0
    lines = []
    for line in res.stdout.splitlines():
        new, n = REDACT.subn(lambda m: m.group(1) + m.group(2) + "<redacted>", line)
        redacted += n
        lines.append(new)
    dst.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    note = f"{len(lines)} lines, {redacted} credential-like values redacted"
    if res.returncode not in (0, 1) or (not lines and res.stderr.strip()):
        note += f"; journalctl: {res.stderr.strip()[:200]}"
    return note


def stage_tree(src: Path, dst: Path, refused: list[str]) -> None:
    for root, dirs, files in os.walk(src, followlinks=False):
        for name in dirs + files:
            p = Path(root) / name
            if p.is_symlink():
                refused.append(f"{p} (symlink)")
        for name in files:
            p = Path(root) / name
            if p.is_symlink() or not p.is_file():
                continue
            out = dst / p.relative_to(src)
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, out, follow_symlinks=False)


SLIM_TABLES = (("decision_evidence", "created_at"), ("operational_events", "timestamp"),
               ("operational_reports", "captured_at"))
# T-567: the big tables live in the side files now; older installs still have them in orchestrator.sqlite3.
SLIM_DATABASES = ("orchestrator.sqlite3", "orchestrator-observability.sqlite3", "orchestrator-evidence.sqlite3")


def slim_copy(db: Path, day: str) -> dict:
    """T-251 (ADR-4 defect a): the nightly bundle must not carry the whole, ever-growing evidence table every day.
    In the STAGED COPY only (never the live database) rows outside day-1..day+1 are removed from the big tables
    (Operations events of the day are exported in full as their own file by the bundle; decision evidence stays in the
    live database and in the bundles of its own days). The immutability triggers are dropped in the copy so the
    copy can be reduced; the manifest records kept/total per table."""
    lo = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
    hi = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    conn = sqlite3.connect(db)
    report: dict = {}
    try:
        existing = {t for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for (trigger,) in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall():
            conn.execute(f'DROP TRIGGER IF EXISTS "{trigger}"')
        for table, col in SLIM_TABLES:
            if table not in existing:
                continue
            total = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            conn.execute(f'DELETE FROM "{table}" WHERE substr({col},1,10) < ? OR substr({col},1,10) > ?', (lo, hi))
            kept = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            report[table] = {"kept": kept, "total": total, "window": [lo, hi]}
        conn.commit()
        conn.execute("VACUUM")
    finally:
        conn.close()
    return report


def _ist_day(value) -> str | None:
    try:
        dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00").replace(" ", "T", 1))
    except (TypeError, ValueError):
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(IST).date().isoformat()


def alert_history_table(conn: sqlite3.Connection) -> str | None:
    have = {t for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    return next((t for t in ALERT_HISTORY_TABLES if t in have), None)


def write_alert_csv(db: Path, day: str, dst_dir: Path) -> dict:
    """The day's alert evidence as CSV (study without SQL): every row of the alert-history table (when the Orchestrator
    has one) and of ``alert_acks`` whose IST day is ``day``. Read-only source; account-looking columns are dropped.
    Returns ``{file: {table, rows}}`` or a ``note`` when the database or the tables are absent."""
    if not db.is_file():
        return {"note": f"{db} not found"}
    import csv
    uri = "file:" + urllib.parse.quote(str(db)) + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=30)
    conn.row_factory = sqlite3.Row
    out: dict = {}
    try:
        conn.execute("PRAGMA busy_timeout=30000")
        tables = [(alert_history_table(conn), f"alert_history-{day}.csv"), ("alert_acks", f"alert_acks-{day}.csv")]
        have = {t for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table, name in tables:
            if not table or table not in have:
                out[name] = {"table": table, "rows": 0, "note": "table not present"}
                continue
            cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')]
            tcol = next((c for c in ALERT_TIME_COLUMNS if c in cols), None) or ("acked_at" if "acked_at" in cols else None)
            keep = [c for c in cols if not ALERT_DROP_COLUMNS.match(c)]
            rows = []
            query = f'SELECT {", ".join(chr(34) + c + chr(34) for c in keep)} FROM "{table}"'
            if tcol:   # cheap pre-filter on the stored ISO day (UTC or IST), exact IST-day filter in Python
                lo = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
                hi = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
                query += f' WHERE substr("{tcol}",1,10) BETWEEN ? AND ?'
                cursor = conn.execute(query, (lo, hi))
            else:
                cursor = conn.execute(query)
            for r in cursor:
                if tcol is None or _ist_day(r[tcol]) == day:
                    rows.append([r[c] for c in keep])
            if not rows:
                out[name] = {"table": table, "rows": 0, "note": "no rows for the day"}
                continue
            dst_dir.mkdir(parents=True, exist_ok=True)
            with open(dst_dir / name, "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(keep)
                w.writerows(rows)
            out[name] = {"table": table, "rows": len(rows), "time_column": tcol}
    finally:
        conn.close()
    return out


def export(args) -> None:
    day = args.date or datetime.now(IST).date().isoformat()
    date.fromisoformat(day)
    out = Path(args.file).expanduser().resolve()
    if out.exists() and not args.force:
        die(f"{out} exists (use --force to replace it)")
    cfg = discover(day)
    host = re.sub(r"[^A-Za-z0-9._-]", "-", socket.gethostname())[:64] or "host"
    top = f"{host}-{day}"
    os.umask(0o077)
    work = Path(tempfile.mkdtemp(prefix="mm-session-"))
    stage = work / top
    stage.mkdir()
    refused: list[str] = []
    missing: list[str] = []
    sources: dict[str, str] = {}
    databases: dict[str, dict] = {}
    try:
        for name, src in cfg["databases"].items():
            if SECRET.search(str(src)):
                refused.append(str(src)); continue
            if not src.is_file():
                missing.append(f"db/{name} ({src})"); continue
            (stage / "db").mkdir(exist_ok=True)
            databases[f"db/{name}"] = backup_db(src, stage / "db" / name)
            if getattr(args, "slim", False) and name in SLIM_DATABASES:
                databases[f"db/{name}"]["slim"] = slim_copy(stage / "db" / name, day)
            sources[f"db/{name}"] = str(src)
            print(f"  db   {name:28s} {src}  ({sum(databases[f'db/{name}']['tables'].values())} rows)")
        # Alert study evidence: the day's alert-history and ack/snooze rows as CSV (from the live Orchestrator DB,
        # read-only), so the alerts can be studied later without SQL. Absent tables are noted, never fatal.
        alerts = write_alert_csv(cfg["databases"]["orchestrator.sqlite3"], day, stage / "alerts")
        for name, info in alerts.items():
            if name != "note":
                print(f"  csv  alerts/{name:21s} {info.get('table') or '-'}: {info['rows']} row(s){' (' + info['note'] + ')' if info.get('note') else ''}")
        if (stage / "alerts").is_dir():
            sources["alerts"] = str(cfg["databases"]["orchestrator.sqlite3"])
        for rel, src in cfg["files"].items():
            if SECRET.search(str(src)):
                refused.append(str(src)); continue
            if src.is_symlink():
                refused.append(f"{src} (symlink)"); continue
            if not src.is_file():
                missing.append(f"files/{rel} ({src})"); continue
            (stage / "files" / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, stage / "files" / rel)
            sources[f"files/{rel}"] = str(src)
            print(f"  file {rel:28s} {src}")
        for rel, src in cfg["dirs"].items():
            if SECRET.search(str(src)):
                refused.append(str(src)); continue
            if src.is_symlink():
                refused.append(f"{src} (symlink)"); continue
            if not src.is_dir():
                missing.append(f"files/{rel} ({src})"); continue
            stage_tree(src, stage / "files" / rel, refused)
            sources[f"files/{rel}"] = str(src)
            print(f"  dir  {rel:28s} {src}")
        for rel, (folder, pattern) in cfg["globs"].items():
            found = sorted(p for p in folder.glob(pattern) if p.is_file() and not p.is_symlink())
            for p in found:
                (stage / "logs" / rel).mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, stage / "logs" / rel / p.name)
            if found:
                sources[f"logs/{rel}"] = str(folder)
            print(f"  logs {rel:28s} {len(found)} file(s) from {folder}")
        (stage / "logs").mkdir(exist_ok=True)
        jnote = journal(day, stage / "logs" / "journal.txt")
        print(f"  logs journal.txt                  {jnote}")

        files = []
        for p in sorted(x for x in stage.rglob("*") if x.is_file() or x.is_symlink()):
            rel = p.relative_to(stage).as_posix()
            if p.is_symlink() or SECRET.search(rel):
                # Left out, never exported: a secret-looking name or a symlink is dropped from the archive and
                # listed (name only) in the manifest, instead of failing the whole export (5 Oct, RTX 5070 Ti).
                refused.append(f"{rel} (symlink)" if p.is_symlink() else rel)
                p.unlink()
                continue
            files.append({"path": rel, "sha256": sha256(p), "bytes": p.stat().st_size})
        if refused:
            print("  [SKIP] left out of the export (secret-looking name or symlink; never exported):")
            for item in refused:
                print(f"         {item}")

        commit = subprocess.run(["git", "-c", "safe.directory=*", "-C", str(cfg["app_dir"]), "rev-parse", "HEAD"],
                                capture_output=True, text=True).stdout.strip() or "unknown"
        manifest = {"format": FORMAT, "hostname": socket.gethostname(), "session_date": day,
                    "created_at": datetime.now(IST).isoformat(timespec="seconds"), "git_commit": commit,
                    "app_dir": str(cfg["app_dir"]), "sources": sources, "databases": databases, "alerts": alerts,
                    "journal": jnote, "missing": missing, "excluded": refused, "contains_personal_data": True,
                    "note": "Account/trade data of the operator. Do not share or commit.", "files": files}
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")

        partial = out.with_name(out.name + ".partial")
        with tarfile.open(partial, "w:gz") as tar:
            def clean(info: tarfile.TarInfo) -> tarfile.TarInfo:
                info.uid = info.gid = 0; info.uname = info.gname = ""
                return info
            tar.add(stage, arcname=top, filter=clean)
        os.replace(partial, out)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    for m in missing:
        print(f"  [WARN] not found: {m}")
    if any(m.startswith(f"files/insight_archive/{day}") for m in missing):
        print("         Insight archive for the day is not written yet (the export now starts the archiver itself; if it still shows, run Export again after 20:00)")
    print(f"Wrote {out} ({out.stat().st_size // 1024} KiB, {len(files)} files, commit {commit[:10]}).")
    print(PERSONAL_NOTE)
    print(f"On the study machine: wsl -u root -- marketmind session import <path to {out.name}>")


# ── import / list ────────────────────────────────────────────────────────────
def study_root() -> Path:
    return Path(os.getenv("SESSION_STUDY_ROOT", "/var/lib/mia/study"))


def _own(path: Path, owner: str) -> None:
    for p in [path, *path.rglob("*")]:
        os.chmod(p, 0o750 if p.is_dir() else 0o640)
        if os.geteuid() == 0:
            shutil.chown(p, owner, owner)


def import_(args) -> None:
    src = Path(args.file).expanduser()
    if not src.is_file():
        die(f"{src} not found")
    owner = os.getenv("SESSION_OWNER") or _assignments(Path(os.getenv("SESSION_ETC_DIR", "/etc/mia")) / "mia.conf",
                                                       ("MIA_USER",)).get("MIA_USER") or "mia"
    root = study_root()
    root.mkdir(parents=True, exist_ok=True)
    os.chmod(root, 0o750)
    if os.geteuid() == 0:
        shutil.chown(root, owner, owner)
    with tarfile.open(src, "r:gz") as tar:
        members = tar.getmembers()
        tops = {m.name.split("/", 1)[0] for m in members}
        if len(tops) != 1:
            die("archive must hold exactly one top folder")
        top = tops.pop()
        for m in members:
            parts = Path(m.name).parts
            if m.name.startswith("/") or ".." in parts or not (m.isfile() or m.isdir()):
                die(f"refusing: unsafe archive entry {m.name!r}", 3)
            if SECRET.search(m.name):
                die(f"refusing: archive contains a secret-looking path {m.name!r}", 3)
        mf = tar.extractfile(f"{top}/manifest.json") if f"{top}/manifest.json" in tar.getnames() else None
        if mf is None:
            die("archive has no manifest.json (not made by `marketmind session export`)")
        manifest = json.load(mf)
        if manifest.get("format") != FORMAT:
            die(f"unknown archive format {manifest.get('format')!r}")
        name = f"{re.sub(r'[^A-Za-z0-9._-]', '-', str(manifest.get('hostname', 'host')))[:64]}-{manifest.get('session_date')}"
        if not NAME.match(name) or name != top:
            die(f"manifest names {name!r} but the archive folder is {top!r}")
        target = (root / name)
        if target.exists():
            die(f"{target} already exists (already imported). Remove it first to import again.")
        incoming = Path(tempfile.mkdtemp(prefix=".incoming-", dir=root))
        try:
            for m in members:
                rel = m.name[len(top):].lstrip("/")
                if not rel:
                    continue
                dest = (incoming / rel)
                if not str(dest.resolve()).startswith(str(incoming.resolve()) + os.sep):
                    die(f"refusing: {m.name!r} escapes the study folder", 3)
                if m.isdir():
                    dest.mkdir(parents=True, exist_ok=True); continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(m) as fh, open(dest, "wb") as out:
                    shutil.copyfileobj(fh, out)
            expected = {f["path"]: f for f in manifest["files"]}
            present = {p.relative_to(incoming).as_posix() for p in incoming.rglob("*") if p.is_file()} - {"manifest.json"}
            bad = [f"unlisted file {p}" for p in sorted(present - expected.keys())]
            bad += [f"missing file {p}" for p in sorted(expected.keys() - present)]
            for rel, f in expected.items():
                if rel in present and (sha256(incoming / rel) != f["sha256"] or (incoming / rel).stat().st_size != f["bytes"]):
                    bad.append(f"checksum mismatch {rel}")
            if bad:
                die("verification FAILED, nothing imported:\n  " + "\n  ".join(bad))
            (incoming / "import.json").write_text(json.dumps({
                "imported_at": datetime.now(IST).isoformat(timespec="seconds"), "from_file": src.name,
                "imported_on": socket.gethostname(), "verified_files": len(expected)}, indent=1), encoding="utf-8")
            _own(incoming, owner)
            os.rename(incoming, target)
        except BaseException:
            shutil.rmtree(incoming, ignore_errors=True)
            raise
    day = manifest["session_date"]
    print(f"Imported and verified {len(expected)} files (sha256) into {target}")
    print(f"From {manifest['hostname']}, commit {manifest['git_commit'][:10]}, session {day}. Live databases untouched.")
    for m in manifest.get("missing") or []:
        print(f"  [note] was not present on the source machine: {m}")
    print(PERSONAL_NOTE)
    print(usage_hint(target, day))


def usage_hint(s: Path, day: str) -> str:
    run = "runuser -u mia -- env PYTHONPATH=/opt/mia /opt/mia/.venv/bin/python -m"
    return f"""
Study it (as root inside WSL; every tool below reads the study copy, never the live databases):
  S={s}
  # session review (decisions, ideas, AI, operator notes)
  cd /opt/mia && {run} replay_lab.tools.session_review --date {day} \\
      --orchestrator-db $S/db/orchestrator.sqlite3 --session-dir $S/files/athena_session --out $S/review
  # scoreboard vs reference alerts (bars/catalogue come from this machine's replay data)
  cd /opt/mia && {run} replay_lab.tools.scoreboard --mode live --sessions {day} \\
      --ideas-db $S/db/orchestrator.sqlite3 --out $S/scoreboard
  # Insight archive: verify, then restore the day into a study-only database
  cd /opt/mia && runuser -u mia -- env PYTHONPATH=/opt/mia MIA_ARCHIVE_DIR=$S/files/insight_archive INSIGHT_DATA_CACHE=$S \\
      /opt/mia/.venv/bin/python -m insight_data.archive --verify --date {day}
  (same with --restore {day} --db $S/db/snapshots-{day}.db)
  # tracker / personal trades, operations events, logs
  sqlite3 -readonly $S/db/tracker.sqlite3 .tables ;  less $S/logs/journal.txt ;  ls $S/logs/incidents
  # alerts study: the day's alert rows + acks as CSV, engine shadow outcomes (T-300) in the engine copy
  ls $S/alerts ;  sqlite3 -readonly $S/db/engine.sqlite3 'SELECT status, first_event, COUNT(*) FROM signal_outcomes GROUP BY 1,2'
  (the session report folds both into its "Alerts" and "Signal engine shadow outcomes" sections)"""


def list_(args) -> None:
    root = study_root()
    try:
        entries = sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))
    except PermissionError:
        die(f"cannot read {root}: run as root (wsl -u root -- marketmind session list)")
    except FileNotFoundError:
        entries = []
    try:                                    # T-251: nightly bundles are listed first (the permanent record)
        import session_bundle
        session_bundle.print_bundles()
    except Exception as exc:                # a broken archive listing must not hide the imported studies
        print(f"(bundle listing unavailable: {type(exc).__name__}: {exc})")
    if not entries:
        print(f"No imported studies in {root}."); return
    print(f"{'study':40s} {'session':10s} {'commit':10s} {'files':>5s} {'size':>8s}  imported")
    for p in entries:
        try:
            m = json.loads((p / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print(f"{p.name:40s} (no readable manifest)"); continue
        try:
            imp = json.loads((p / "import.json").read_text(encoding="utf-8")).get("imported_at", "?")
        except (OSError, ValueError):
            imp = "?"
        size = sum(f["bytes"] for f in m.get("files", []))
        print(f"{p.name:40s} {m.get('session_date', '?'):10s} {str(m.get('git_commit', '?'))[:10]:10s} "
              f"{len(m.get('files', [])):5d} {size / 1048576:7.1f}M  {imp}")
    print(f"Folder: {root}  (study with: marketmind session import prints the commands)")


def main() -> None:
    ap = argparse.ArgumentParser(prog="marketmind session", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export"); e.add_argument("--date"); e.add_argument("--force", action="store_true")
    e.add_argument("--slim", action="store_true", help="reduce the big evidence/telemetry tables of the staged copy")
    e.add_argument("file")
    i = sub.add_parser("import"); i.add_argument("file")
    sub.add_parser("list")
    args = ap.parse_args()
    {"export": export, "import": import_, "list": list_}[args.cmd](args)


if __name__ == "__main__":
    main()
