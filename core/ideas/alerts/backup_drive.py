"""T-3353 (owner 12 Nov 2026: "E: drive must hold a backup at all times"): the external backup drive missing as ONE alert
of the one alert service per outage.

The host watchdog checks the drive root of data-volumes.json ``after_close.external_copy`` every run and writes
``external_drive`` (attached, missing_since, checked_at) into ``<MARKETMIND_STATE_DIR>/storage.json``
(deploy/docker/watchdog.external_drive_state). On every monitor worker pass this producer reports a missing drive as one
BACKUP_DRIVE_MISSING alert (alerts.yaml tiers.data: ACTION whatever you hold); the subject carries ``missing_since``, so
one outage is one alert and a later outage is a new one. The drive back resolves it. A storage file that is missing,
unreadable or older than WATCHDOG_STALE_SECONDS changes nothing. Nothing here copies, mounts or touches an order.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from ideas.alerts import service
from ideas.alerts.model import NOTIFYING, RESOLVE, Fact, parse_time
from ideas.clock import ist_hhmm
from ideas.service_restart import WATCHDOG_STALE_SECONDS
from shared.contracts.alert_types import BACKUP_DRIVE_MISSING

PRODUCER = "backup_drive"
SEVERITY = "action"
CATEGORY = "DATA"
STORAGE_FILE = "storage.json"
VIEW_KEYS = ("drive", "target", "missing_since", "what")


def read_drive(state_dir: Path | None) -> dict | None:
    """storage.json ``external_drive`` (None when the file or the block is not there)."""
    if state_dir is None:
        return None
    try:
        body = json.loads((state_dir / STORAGE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    drive = body.get("external_drive") if isinstance(body, dict) else None
    return drive if isinstance(drive, dict) else None


def title_of(drive: dict) -> str:
    since = ist_hhmm(parse_time(drive.get("missing_since")))
    letter = str(drive.get("drive") or "The backup drive")
    return (f"Backup drive {letter} is not attached{f' since {since}' if since else ''}: "
            "no backup copy can reach it until you plug it in")


def drive_view(detail: dict) -> dict:
    """The compact ``drive`` block of a feed row (the alert box's second line)."""
    return {k: detail.get(k) for k in VIEW_KEYS}


def report_drive_in(conn, drive: dict | None, now: datetime, bus=None) -> dict:
    """One alert per outage while the watchdog's fresh check says not attached; resolved once it is attached."""
    checked = parse_time((drive or {}).get("checked_at"))
    if checked is None or (now - checked).total_seconds() > WATCHDOG_STALE_SECONDS:
        return {"skipped": "no fresh drive check from the watchdog"}
    out = {"fired": 0, "resolved": 0}
    subject = None
    if drive.get("attached") is False:
        since = drive.get("missing_since")
        subject = f"backup-drive:{drive.get('drive')}#{since}"
        detail = {"drive": drive.get("drive"), "target": drive.get("target"), "missing_since": since,
                  "what": "Every backup copy to the external drive waits until it is attached again."}
        fact = Fact(kind=BACKUP_DRIVE_MISSING, subject=subject, severity=SEVERITY, producer=PRODUCER,
                    producer_ref=f"{BACKUP_DRIVE_MISSING}:{since}", at=parse_time(since) or now, category=CATEGORY,
                    title=title_of(drive)[:200], detail=detail, data_as_of=checked, data_source="watchdog")
        if service.report_in(conn, fact, now, bus)["decision"] in NOTIFYING:
            out["fired"] += 1
    for row in service.read(conn, open_only=True, now=now, limit=5000):
        if row.get("producer") != PRODUCER or row["subject"] == subject:
            continue
        cleared = Fact(kind=row["kind"], subject=row["subject"], severity=SEVERITY, producer=PRODUCER, producer_ref="",
                       at=parse_time(row.get("first_fired_at")) or now, status="cleared")
        if service.report_in(conn, cleared, now, bus)["decision"] == RESOLVE:
            out["resolved"] += 1
    return out
