#!/usr/bin/env python3
"""Nightly session bundle (T-251, ADR-4, R-077): the permanent, complete record of one trading session.

    marketmind session bundle [--date YYYY-MM-DD] [--no-wait] [--force]    (root; run by the systemd timer)
    marketmind session bundles                                              (list bundles)
    marketmind session bundle-status [--date D]                             (JSON: exists / complete / reasons)
    marketmind session verify [--date D]                                    (re-check every sha256, local + mirror;
                                                                             exit 1 on a mismatch, 2 = no bundle)
    marketmind session bundle-verify [--date D | --all]                     (same)

Runs AFTER the after-close batches (waits up to bundle.wait_minutes for the jobs in config/logging.yaml
`bundle.required_jobs` to finish for that session; the systemd timer fires at 19:20 IST and again at 08:00 the
next morning). Writes <archive.root>/<yyyy>/<mm>/bundle-<day>/ :

    session-<host>-<day>.tgz      the existing `session export` (slimmed copy of the Orchestrator DB: evidence and
                                  Operations rows of other days are NOT repeated; Tracker DB, the signal engine's
                                  engine.sqlite3 with its T-300 signal_outcomes, the day's alert-history and
                                  ack/snooze rows as CSV under alerts/, notes, Insight archive, batch state,
                                  incidents, verify reports, journal.txt)
    journal.jsonl.gz              that day's journald (JSON lines, credentials redacted)
    ops_events.jsonl.gz           that day's Operations events in full
    scoreboard/                   <reports home>/scoreboard_<day>_*   (outcome labels; replay_lab.paths.reports_dir:
                                  MIA_REPORTS_DIR > MIA_BACKTEST_DATA_DIR/reports > app_dir/replay_lab/reports)
    settings/                     the settings live that day (R-091: settings-<day>.json + start snapshots)
    manifest.json                 sha256 + size of every file, `complete`, `incomplete_reasons`, batch status

Retention is indefinite. Low free space only WARNS (incident file + error log); nothing is ever deleted to make
room. The off-VM mirror (archive.mirror; 'auto' = Windows %LOCALAPPDATA%/MarketMind/bundles through /mnt/c) receives
a verified copy; mirror COPIES older than archive.mirror_keep_days are removed only while the local bundle verifies.
A complete bundle is never replaced by an incomplete one; an incomplete bundle is replaced by the next run.

Test overrides: SESSION_ARCHIVE_ROOT, SESSION_MIRROR, SESSION_LOG_DIR, SESSION_JOURNAL=0, BUNDLE_BATCHES_ACTIVE=0|1,
SESSION_MIA_DIR (where the market_observability package lives), MIA_LOG_CONFIG, plus session_transfer's overrides.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.parse
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, os.getenv("SESSION_MIA_DIR") or str(HERE.parent / "mia"))

import session_transfer as st  # noqa: E402
from market_observability import settings  # noqa: E402
from market_observability.archive import disk_free_gb, month_dir, sha256_file, verify_bundle_folder  # noqa: E402

IST = st.IST
FORMAT = "marketmind-session-bundle/1"
TERMINAL = {"SUCCESS", "FAILED", "TIMEOUT", "SKIPPED"}


def archive_root() -> Path:
    return Path(os.getenv("SESSION_ARCHIVE_ROOT") or settings.get("archive", "root"))


WINDOWS_SYSTEM_PROFILES = {"Default", "Default User", "Public", "All Users", "defaultuser0", "WDAGUtilityAccount"}
NO_WINDOWS_PROFILE = Path("/nonexistent-windows-localappdata/MarketMind/bundles")


def windows_localappdata() -> Path | None:
    """The Windows %LOCALAPPDATA% of the MarketMind owner as seen from WSL (/mnt/c/Users/<user>/AppData/Local).
    The profile that already has a MarketMind folder wins (the launcher creates it); otherwise the only real profile.
    None when it cannot be told apart (several candidates, or C: not mounted). SESSION_WIN_USERS is a test seam."""
    users = Path(os.getenv("SESSION_WIN_USERS", "/mnt/c/Users"))
    try:
        candidates = sorted(p / "AppData" / "Local" for p in users.iterdir()
                            if p.name not in WINDOWS_SYSTEM_PROFILES and (p / "AppData" / "Local").is_dir())
    except OSError:
        return None
    owned = [p for p in candidates if (p / "MarketMind").is_dir()]
    pick = owned or candidates
    return pick[0] if len(pick) == 1 else None


def mirror_root() -> Path | None:
    """Off-VM copy target. archive.mirror: '' = none; 'auto' = Windows %LOCALAPPDATA%/MarketMind/bundles; else a path."""
    value = os.getenv("SESSION_MIRROR", settings.get("archive", "mirror"))
    if not value:
        return None
    if value == "auto":
        local = windows_localappdata()
        return local / "MarketMind" / "bundles" if local else NO_WINDOWS_PROFILE
    return Path(value)


def bundle_dir(root: Path, day: str) -> Path:
    return month_dir(root, day) / f"bundle-{day}"


def read_manifest(folder: Path) -> dict | None:
    try:
        return json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ── telemetry + incidents ────────────────────────────────────────────────────
class Reporter:
    """Operations events through market_observability (service BATCH_SCHEDULER) and an incident file for WARN."""
    def __init__(self) -> None:
        self.client = None
        try:
            import logging
            from market_observability.client import configure
            self.client = configure("BATCH_SCHEDULER")
            self.log = logging.getLogger("session_bundle")
        except Exception:   # reporting must never stop the bundle
            import logging
            self.log = logging.getLogger("session_bundle")

    def info(self, event: str, **fields) -> None:
        self.log.info(event, extra={"athena_event": event, "athena_fields": fields})

    def warn(self, day: str, kind: str, text: str) -> None:
        self.log.error("session_bundle_%s: %s", kind, text,
                       extra={"athena_event": f"session_bundle_{kind}", "athena_fields": {"session": day}})
        folder = Path(os.getenv("SESSION_LOG_DIR", "/var/log/marketmind")) / "incidents"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"{day.replace('-', '')}-000000-session-bundle-{kind}.md"
            if not path.exists():
                path.write_text(f"# Session bundle {kind} ({day})\n\n{text}\n\nNothing was deleted.\n", encoding="utf-8")
        except OSError:
            pass

    def close(self) -> None:
        if self.client:
            try:
                self.client.close()
            except Exception:
                pass


# ── gates ────────────────────────────────────────────────────────────────────
def batch_status(cfg: dict, day: str, required: list[str]) -> dict[str, str]:
    path = cfg["files"]["batch_scheduler/state.json"]
    try:
        jobs = json.loads(Path(path).read_text(encoding="utf-8")).get("jobs", {})
    except (OSError, ValueError):
        jobs = {}
    return {name: (jobs.get(name, {}).get(day, {}) or {}).get("status", "MISSING") for name in required}


def batches_active() -> bool:
    forced = os.getenv("BUNDLE_BATCHES_ACTIVE")
    if forced is not None:
        return forced == "1"
    try:
        res = subprocess.run(["systemctl", "is-active", "mia-batches.service"], capture_output=True, text=True)
        return res.stdout.strip() in ("active", "activating")
    except OSError:
        return False


def wait_for_batches(cfg: dict, day: str, required: list[str], minutes: float) -> dict[str, str]:
    deadline = time.monotonic() + minutes * 60
    while True:
        status = batch_status(cfg, day, required)
        pending = [j for j, s in status.items() if s not in TERMINAL]
        if not pending and not batches_active():
            return status
        if time.monotonic() >= deadline:
            return status
        time.sleep(min(60, max(1, deadline - time.monotonic())))


# ── content ──────────────────────────────────────────────────────────────────
def day_bounds_utc(day: str) -> tuple[str, str]:
    start = datetime.combine(date.fromisoformat(day), dtime.min, IST).astimezone(timezone.utc)
    return start.isoformat(), (start + timedelta(days=1)).isoformat()


def write_journal(day: str, cfg: dict, dst: Path) -> dict:
    if os.getenv("SESSION_JOURNAL", "1") == "0":
        return {"status": "skipped", "note": "SESSION_JOURNAL=0", "lines": 0}
    if not shutil.which("journalctl"):
        return {"status": "unavailable", "note": "journalctl not found", "lines": 0}
    start = datetime.combine(date.fromisoformat(day), dtime.min, IST)
    cmd = ["journalctl", "--no-pager", "-o", "json", "--since", f"@{int(start.timestamp())}",
           "--until", f"@{int((start + timedelta(days=1)).timestamp())}"]
    for unit in settings.get("journald", "units"):
        cmd += ["-u", unit]
    lines = redacted = 0
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace") as proc, \
            gzip.GzipFile(dst, "wb", mtime=0) as out:
        for line in proc.stdout:
            new, n = st.REDACT.subn(lambda m: m.group(1) + m.group(2) + "<redacted>", line.rstrip("\n"))
            redacted += n
            out.write((new + "\n").encode())
            lines += 1
        err = proc.stderr.read().strip()
    note = f"{lines} lines, {redacted} credential-like values redacted" + (f"; journalctl: {err[:200]}" if err else "")
    return {"status": "ok" if lines else "empty", "note": note, "lines": lines}


def write_ops_events(day: str, cfg: dict, dst: Path) -> dict:
    src = st.ops_db(cfg)   # T-567: orchestrator-observability.sqlite3 (older installs: the trading database)
    if not Path(src).is_file():
        return {"status": "missing", "rows": 0, "note": f"{src} not found"}
    lo, hi = day_bounds_utc(day)
    uri = "file:" + urllib.parse.quote(str(src)) + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=30)
    rows = 0
    try:
        conn.execute("PRAGMA busy_timeout=30000")
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='operational_events'").fetchone():
            return {"status": "missing", "rows": 0, "note": "no operational_events table"}
        with gzip.GzipFile(dst, "wb", mtime=0) as out:
            for row in conn.execute("SELECT event_id, timestamp, service, event, payload FROM operational_events "
                                    "WHERE timestamp >= ? AND timestamp < ? ORDER BY timestamp", (lo, hi)):
                out.write((json.dumps({"event_id": row[0], "timestamp": row[1], "service": row[2], "event": row[3],
                                       "payload": row[4]}, ensure_ascii=False) + "\n").encode())
                rows += 1
    finally:
        conn.close()
    return {"status": "ok" if rows else "empty", "rows": rows}


def scoreboard_reports_dir(cfg: dict) -> Path:
    """T-919: the folder the scoreboard job writes to, by the writers' rule in mia/replay_lab/paths.py reports_dir():
    MIA_REPORTS_DIR, else <MIA_BACKTEST_DATA_DIR>/reports, else <app_dir>/replay_lab/reports. replay_lab is not in
    the root-owned timer snapshot (/usr/local/lib/marketmind, scripts/install-suite.sh), so the rule is applied here
    and a test pins it to reports_dir(). The values are the services' (unit Environment= lines and /etc/mia env
    files, read by session_transfer.discover); one set in this process (a manual run) wins."""
    env = dict(cfg.get("reports_env") or {})
    env.update({k: os.environ[k] for k in st.REPORTS_KEYS if os.environ.get(k, "").strip()})
    explicit = (env.get("MIA_REPORTS_DIR") or "").strip()
    if explicit:
        return Path(explicit)
    data = (env.get("MIA_BACKTEST_DATA_DIR") or "").strip()
    if data:
        return Path(data) / "reports"
    return Path(cfg["app_dir"]) / "replay_lab" / "reports"


def copy_scoreboard(day: str, cfg: dict, dst: Path) -> list[str]:
    reports = scoreboard_reports_dir(cfg)
    found = sorted(p for p in reports.glob(f"scoreboard_{day}_*") if p.is_file() and not p.is_symlink())
    for p in found:
        dst.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dst / p.name)
    return [p.name for p in found]


def copy_settings(day: str, cfg: dict, dst: Path) -> list[str]:
    """R-091: the settings that were live that day (Orchestrator data folder), so post-market analysis can read them."""
    folder = Path(cfg["databases"]["orchestrator.sqlite3"]).parent
    found = [p for p in (folder / "settings_daily" / f"settings-{day}.json", folder / "settings_snapshot.json",
                         folder / "settings_snapshot.prev.json") if p.is_file() and not p.is_symlink()]
    for p in found:
        dst.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dst / p.name)
    return [p.name for p in found]


def study_evidence(cfg: dict) -> dict:
    """What the evening alert / outcome study will find inside this bundle's session export: the engine database
    (T-300 shadow outcomes) and the Orchestrator alert tables. Information for the manifest, never a completeness gate
    (an engine that never ran, or an Orchestrator without the alert-history table yet, is a legitimate session)."""
    out = {"engine_db": "present" if Path(cfg["databases"]["engine.sqlite3"]).is_file() else "missing",
           "alert_history_table": None, "alert_acks_table": False}
    src = Path(cfg["databases"]["orchestrator.sqlite3"])
    if not src.is_file():
        return out
    conn = sqlite3.connect("file:" + urllib.parse.quote(str(src)) + "?mode=ro", uri=True, timeout=30)
    try:
        conn.execute("PRAGMA busy_timeout=30000")
        out["alert_history_table"] = st.alert_history_table(conn)
        out["alert_acks_table"] = bool(conn.execute("SELECT 1 FROM sqlite_master WHERE name='alert_acks'").fetchone())
    except sqlite3.Error as exc:
        out["note"] = f"{type(exc).__name__}: {exc}"[:200]
    finally:
        conn.close()
    return out


def file_entries(stage: Path) -> list[dict]:
    return [{"path": p.relative_to(stage).as_posix(), "sha256": sha256_file(p), "bytes": p.stat().st_size}
            for p in sorted(stage.rglob("*")) if p.is_file() and p.name != "manifest.json"]


def verify_folder(folder: Path) -> list[str]:
    # T-489: one check shared with the Orchestrator's prune gate (raw Operations events wait for a verified bundle).
    return verify_bundle_folder(folder)


def chown_tree(path: Path, owner: str) -> None:
    if os.geteuid() != 0:
        return
    try:
        for p in [path, *path.rglob("*")]:
            shutil.chown(p, owner, owner)
    except (LookupError, OSError):
        pass


def mirror(folder: Path, day: str, rep: Reporter) -> dict:
    target_root = mirror_root()
    if target_root is None:
        return {"status": "not configured"}
    anchor = target_root
    while not anchor.exists() and anchor != anchor.parent:
        anchor = anchor.parent
    if target_root.parent.name == "MarketMind" and target_root.parent.parent.is_dir():
        try:                                   # 'auto': %LOCALAPPDATA% exists, so MarketMind/bundles may be created
            target_root.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
    if not target_root.parent.exists():
        msg = f"mirror {target_root} unavailable (is the Windows drive mounted in WSL?)"
        rep.warn(day, "mirror-unavailable", msg)
        return {"status": "unavailable", "note": msg}
    free = disk_free_gb(target_root)
    need = float(settings.get("archive", "mirror_min_free_gb"))
    if free is not None and free < need:
        rep.warn(day, "mirror-low-space", f"only {free:.1f} GB free at {target_root} (warn below {need:.0f} GB)")
    final = bundle_dir(target_root, day)
    tmp = final.with_name(final.name + ".incoming")
    try:
        shutil.rmtree(tmp, ignore_errors=True)
        final.parent.mkdir(parents=True, exist_ok=True)
        copy_plain(folder, tmp)
        bad = verify_folder(tmp)
        if bad:
            shutil.rmtree(tmp, ignore_errors=True)
            msg = "mirror copy failed verification: " + "; ".join(bad[:5])
            rep.warn(day, "mirror-failed", msg)
            return {"status": "failed", "note": msg}
        if final.exists():
            shutil.rmtree(final)
        os.replace(tmp, final)
    except OSError as exc:
        shutil.rmtree(tmp, ignore_errors=True)
        msg = f"mirror copy failed: {type(exc).__name__}: {exc}"
        rep.warn(day, "mirror-failed", msg)
        return {"status": "failed", "note": msg}
    return {"status": "verified", "path": str(final), "at": datetime.now(IST).isoformat(timespec="seconds")}


def copy_plain(src: Path, dst: Path) -> None:
    """Copy file contents only. /mnt/c (drvfs) refuses chmod/utime for root without the metadata mount option, which
    makes shutil.copytree fail; the manifest's sha256 is what proves the copy."""
    dst.mkdir(parents=True)
    for p in sorted(src.rglob("*")):
        target = dst / p.relative_to(src)
        if p.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif p.is_file() and not p.is_symlink():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, target)


def mirror_pending(rep: Reporter, root: Path | None = None, today: date | None = None) -> dict:
    """Off-VM mirror upkeep, done by every bundle run (also when the day's bundle was already complete):
    1. copy each local bundle inside archive.mirror_keep_days that has no verified mirror copy (backfill after the
       mirror was unreachable); 2. remove MIRROR copies older than mirror_keep_days, only while the local bundle of
       that day exists and verifies. Source evidence under archive.root is never deleted (only its mirror-status note
       is rewritten)."""
    root = Path(root or archive_root())
    target_root = mirror_root()
    out = {"mirrored": [], "failed": [], "removed_mirror_copies": [], "kept_mirror_copies": []}
    if target_root is None or not root.exists() or not (target_root.exists() or target_root.parent.exists()):
        return out                             # unreachable: the bundle run already warned once
    keep =int(settings.get("archive", "mirror_keep_days"))
    cutoff = ((today or datetime.now(IST).date()) - timedelta(days=keep)).isoformat()
    for b in list_bundles(root):
        have_copy = (bundle_dir(target_root, b["day"]) / "manifest.json").is_file()
        if b["day"] < cutoff or (b["mirror"] == "verified" and have_copy):
            continue
        folder = Path(b["path"])
        if verify_folder(folder):              # a bundle that does not verify locally is never mirrored
            continue
        result = mirror(folder, b["day"], rep)
        try:
            (folder / "mirror-status.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
        except OSError:
            pass
        (out["mirrored"] if result.get("status") == "verified" else out["failed"]).append(b["day"])
    if target_root.is_dir():
        for copy in sorted(target_root.glob("*/*/bundle-*")):
            m = re.fullmatch(r"bundle-(\d{4}-\d{2}-\d{2})", copy.name)
            if not m or not copy.is_dir() or m.group(1) >= cutoff:
                continue
            source = bundle_dir(root, m.group(1))
            if source.is_dir() and not verify_folder(source):
                shutil.rmtree(copy, ignore_errors=True)
                out["removed_mirror_copies"].append(m.group(1))
            else:                              # the mirror may hold the only good copy: keep it
                out["kept_mirror_copies"].append(m.group(1))
    return out


# ── run ──────────────────────────────────────────────────────────────────────
def default_day(now: datetime | None = None) -> str:
    """Latest NSE trading session whose close has passed (IST): weekends and NSE holidays are skipped by walking back
    to the last trading day (R-095). `now` is a test seam (T-332 clock drill); no calendar file = weekdays only."""
    import mm_policy
    conf = mm_policy.load_conf()
    now = (now or datetime.now(IST)).astimezone(IST)
    d = now.date()
    close = mm_policy.fo_close(d) or dtime(23, 59)   # T-360: F&O close of the day's schedule era; unknown -> not yet
    if not (mm_policy.is_trading_day(d, conf) and now.time() >= close):
        d -= timedelta(days=1)
    for _ in range(14):
        if mm_policy.is_trading_day(d, conf):
            break
        d -= timedelta(days=1)
    return d.isoformat()


def run(args) -> int:
    day = args.date or default_day()
    date.fromisoformat(day)
    root = archive_root()
    final = bundle_dir(root, day)
    rep = Reporter()
    try:
        old = read_manifest(final)
        if old and old.get("complete") and not args.force:
            print(f"bundle {day}: already complete at {final}; nothing to do (--force to rebuild)")
            upkeep = mirror_pending(rep, root)
            if upkeep["mirrored"] or upkeep["failed"]:
                print(f"mirror: copied {upkeep['mirrored'] or 'none'}; failed {upkeep['failed'] or 'none'}")
            return 0
        cfg = st.discover(day)
        required = list(settings.get("bundle", "required_jobs"))
        status = (batch_status(cfg, day, required) if args.no_wait else
                  wait_for_batches(cfg, day, required, float(args.wait_minutes if args.wait_minutes is not None
                                                             else settings.get("bundle", "wait_minutes"))))
        free = disk_free_gb(root)
        min_free = float(settings.get("archive", "min_free_gb"))
        if free is not None and free < min_free:
            rep.warn(day, "low-disk", f"only {free:.1f} GB free at {root} (warning below {min_free:.0f} GB). "
                     "Bundles are kept indefinitely: free space or move the archive root (config/logging.yaml).")
        root.mkdir(parents=True, exist_ok=True)
        incoming = root / f".incoming-{day}"
        shutil.rmtree(incoming, ignore_errors=True)
        incoming.mkdir(parents=True)
        reasons: list[str] = []
        try:
            host = re.sub(r"[^A-Za-z0-9._-]", "-", __import__("socket").gethostname())[:64] or "host"
            tgz = incoming / f"session-{host}-{day}.tgz"
            try:
                st.export(argparse.Namespace(date=day, file=str(tgz), force=True, slim=True))
            except SystemExit as exc:
                raise RuntimeError(f"session export failed (exit {exc.code})") from exc
            journal = write_journal(day, cfg, incoming / "journal.jsonl.gz")
            ops = write_ops_events(day, cfg, incoming / "ops_events.jsonl.gz")
            scoreboard = copy_scoreboard(day, cfg, incoming / "scoreboard")
            copy_settings(day, cfg, incoming / "settings")   # R-091: active settings of the day (not a completeness requirement)
            for job, s in status.items():
                if s != "SUCCESS":
                    reasons.append(f"batch job {job} for {day}: {s}")
            if journal["status"] in ("unavailable",) or journal["status"] == "skipped" and os.getenv("BUNDLE_STRICT"):
                reasons.append(f"journal: {journal['note']}")
            if not scoreboard:
                reasons.append("no scoreboard output for the session (outcome labels missing)")
            if ops["status"] == "missing":
                reasons.append(f"operations events: {ops.get('note')}")
            manifest = {"format": FORMAT, "session_date": day, "hostname": __import__("socket").gethostname(),
                        "created_at": datetime.now(IST).isoformat(timespec="seconds"),
                        "complete": not reasons, "incomplete_reasons": reasons, "batch_status": status,
                        "journal": journal, "operations_events": ops, "scoreboard_files": scoreboard,
                        "study_evidence": study_evidence(cfg),
                        "retention": "indefinite (never pruned; low disk only warns)",
                        "contains_personal_data": True, "files": file_entries(incoming)}
            (incoming / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
            bad = verify_folder(incoming)
            if bad:
                raise RuntimeError("bundle failed verification: " + "; ".join(bad[:5]))
            final.parent.mkdir(parents=True, exist_ok=True)
            previous = final.with_name(final.name + ".replaced")
            if final.exists():
                os.replace(final, previous)          # an incomplete bundle (or --force); kept until the new one is in
            os.replace(incoming, final)
            shutil.rmtree(previous, ignore_errors=True)
        except BaseException:
            shutil.rmtree(incoming, ignore_errors=True)
            raise
        if os.geteuid() == 0:                        # directories created by root must stay writable by the service user
            for d in (root, final.parent.parent, final.parent):
                try:
                    shutil.chown(d, cfg["owner"], cfg["owner"])
                except (LookupError, OSError):
                    pass
        mirror_status = mirror(final, day, rep)
        (final / "mirror-status.json").write_text(json.dumps(mirror_status, indent=1), encoding="utf-8")
        chown_tree(final, cfg["owner"])
        mirror_pending(rep, root)              # backfill bundles the mirror missed; trim old mirror copies
        total =sum(f["bytes"] for f in manifest["files"])
        rep.info("session_bundle_written", session=day, complete=manifest["complete"], bytes=total,
                 mirror=mirror_status.get("status"), reasons=len(reasons))
        print(f"bundle {day}: {final} ({total / 1048576:.1f} MiB, {len(manifest['files'])} files, "
              f"{'COMPLETE' if manifest['complete'] else 'INCOMPLETE'}; mirror: {mirror_status.get('status')})")
        for r in reasons:
            print(f"  [WARN] {r}")
        if reasons:
            print("  The next run (08:00 next morning, or `marketmind session bundle --date "
                  f"{day}`) replaces this bundle once the missing jobs have finished.")
        return 0
    finally:
        rep.close()


# ── list / status / verify ───────────────────────────────────────────────────
def list_bundles(root: Path | None = None) -> list[dict]:
    root = Path(root or archive_root())
    out = []
    for folder in sorted(root.glob("*/*/bundle-*")):
        m = re.fullmatch(r"bundle-(\d{4}-\d{2}-\d{2})", folder.name)
        if not m or not folder.is_dir():
            continue
        manifest = read_manifest(folder) or {}
        try:
            mirror_state = json.loads((folder / "mirror-status.json").read_text(encoding="utf-8")).get("status", "?")
        except (OSError, ValueError):
            mirror_state = "?"
        out.append({"day": m.group(1), "path": str(folder), "complete": bool(manifest.get("complete")),
                    "readable": bool(manifest), "files": len(manifest.get("files", [])),
                    "bytes": sum(f["bytes"] for f in manifest.get("files", [])),
                    "created_at": manifest.get("created_at", "?"), "mirror": mirror_state,
                    "reasons": manifest.get("incomplete_reasons", [])})
    return out


def print_bundles() -> None:
    root = archive_root()
    if not root.exists():
        return
    bundles = list_bundles(root)
    if not bundles:
        print(f"No session bundles yet in {root} (the first one is written after the next session).")
        return
    print(f"Session bundles in {root} (kept indefinitely):")
    print(f"  {'session':10s} {'state':10s} {'files':>5s} {'size':>8s}  {'mirror':12s} created")
    for b in bundles:
        state = "complete" if b["complete"] else ("INCOMPLETE" if b["readable"] else "UNREADABLE")
        print(f"  {b['day']:10s} {state:10s} {b['files']:5d} {b['bytes'] / 1048576:7.1f}M  {b['mirror']:12s} {b['created_at']}")
        for r in b["reasons"]:
            print(f"      - {r}")
    print()


def status(args) -> int:
    day = args.date or default_day()
    folder = bundle_dir(archive_root(), day)
    manifest = read_manifest(folder)
    print(json.dumps({"session": day, "exists": manifest is not None, "complete": bool(manifest and manifest.get("complete")),
                      "reasons": (manifest or {}).get("incomplete_reasons", []), "path": str(folder)}))
    return 0 if manifest and manifest.get("complete") else 3


def verify(args) -> int:
    root = archive_root()
    targets = list_bundles(root) if args.all or not args.date else [b for b in list_bundles(root) if b["day"] == args.date]
    if not targets:
        print("no bundle to verify")
        return 2
    rc = 0
    target_root = mirror_root()
    for b in targets:
        bad = verify_folder(Path(b["path"]))
        copy = bundle_dir(target_root, b["day"]) if target_root else None
        mirror_bad = verify_folder(copy) if copy is not None and copy.is_dir() else None
        mirror_text = "no mirror copy" if mirror_bad is None else ("mirror OK" if not mirror_bad else "mirror FAILED")
        print(f"{b['day']}: {'OK' if not bad else 'FAILED'} ({mirror_text})")
        for line in bad:
            print(f"   {line}")
        for line in mirror_bad or []:
            print(f"   mirror: {line}")
        rc = rc or (1 if bad or mirror_bad else 0)
    return rc


def main() -> None:
    ap = argparse.ArgumentParser(prog="marketmind session bundle", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    r = sub.add_parser("run")
    r.add_argument("--date"); r.add_argument("--force", action="store_true"); r.add_argument("--no-wait", action="store_true")
    r.add_argument("--wait-minutes", type=float)
    sub.add_parser("list")
    s = sub.add_parser("status"); s.add_argument("--date")
    v = sub.add_parser("verify"); v.add_argument("--date"); v.add_argument("--all", action="store_true")
    argv = sys.argv[1:]
    if not argv or argv[0] not in ("run", "list", "status", "verify", "-h", "--help"):
        argv = ["run", *argv]
    args = ap.parse_args(argv)
    try:
        if args.cmd == "run":
            sys.exit(run(args))
        if args.cmd == "list":
            print_bundles(); return
        sys.exit({"status": status, "verify": verify}[args.cmd](args))
    except PermissionError as exc:
        sys.exit(f"session bundle: {exc.filename or exc}: permission denied. Run as root: wsl -u root -- marketmind session {args.cmd}")


if __name__ == "__main__":
    main()
