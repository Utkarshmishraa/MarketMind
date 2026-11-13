"""What changed overnight and what waits for the owner (owner 7 Nov 2026 nightly loop: "a morning ready line saying what
changed and what is waiting for approval"; T-3203). Read-only; the chain summary (jobs.chain) carries the line.

``snapshot`` reads, for one session, the night's own outputs (never a live store write, never Kite):

* the paper priority list (backtest.research.priority, ``priority.json`` in the scorecard folder): the families listed;
* the alert confidence table (ideas.alert_confidence_job, ``alert_confidence.json`` beside the paper ledger): each
  bucket's range where it has the sample;
* the lane's session scorecard (backtest.research.scorecard, ``<session>.json``): the headline counts and stress result;
* the research loop's night (the paper ledger's ``research_loop`` row of the session): its candidate changes;
* the lane challenger (backtest.research.challenger): its verdict.

``line`` compares it with the previous night's snapshot (kept in that night's chain summary, so no other state file)
and says it in one short sentence, without ticket numbers or internal codes.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

CONFIDENCE_FILE = "alert_confidence.json"   # ideas.alerts.alert_confidence.TABLE_NAME, beside the paper ledger
MAX_NAMES = 3


def _json(path: Path) -> dict | None:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _research_candidates(ledger: Path | None, session: str) -> int | None:
    """The research loop's candidate changes of ``session`` (None when its night is not stored)."""
    if ledger is None or not Path(ledger).is_file():
        return None
    from backtest.research.scorecard import ReadOnly
    with ReadOnly(ledger).connect() as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_loop'").fetchone():
            return None
        row = conn.execute("SELECT body_json FROM research_loop WHERE session=?", (session,)).fetchone()
    if row is None:
        return None
    try:
        return len(json.loads(row[0]).get("candidates") or [])
    except (TypeError, ValueError, AttributeError):
        return None


def snapshot(session: str, scorecard_dir: Path | None = None, ledger: Path | None = None) -> dict:
    """The night's outputs for ``session``; a missing piece is None (said in the line, never guessed)."""
    from backtest.research import challenger, priority
    folder_text = scorecard_dir or os.getenv("MIA_SCORECARD_DIR")
    folder = Path(folder_text) if folder_text else None
    ledger_env = os.getenv("MIA_PAPER_LEDGER_DB")
    ledger = Path(ledger) if ledger else (Path(ledger_env) if ledger_env else None)
    out: dict = {"session": session}
    plist = _json(folder / priority.FILE_NAME) if folder else None
    out["priority"] = ({"session": plist.get("session"), "listed": [e.get("family") for e in plist.get("listed") or []]}
                       if plist else None)
    table = _json(ledger.with_name(CONFIDENCE_FILE)) if ledger else None
    out["confidence"] = ({"as_of": table.get("as_of"),
                          "bands": {k: list(b["band"]) for k, b in (table.get("buckets") or {}).items()
                                    if isinstance(b, dict) and b.get("enough") and b.get("band")}}
                         if table else None)
    card = _json(folder / f"{session}.json") if folder else None
    t = (card or {}).get("totals") or {}
    out["scorecard"] = ({"alerts": t.get("alerts"), "t1": t.get("t1"), "stopped": t.get("stopped"), "open": t.get("open"),
                         "stress": (t.get("stress") or {}).get("net")} if card else None)
    try:
        out["research_candidates"] = _research_candidates(ledger, session)
    except Exception:  # noqa: BLE001 - an unreadable ledger is said as "not stored", never fails the summary
        out["research_candidates"] = None
    ch = challenger.read(folder, session) if folder else None
    out["challenger"] = ({"verdict": ch.get("verdict"), "words": (ch.get("challenger") or {}).get("words"),
                          "tries": (ch.get("trials") or {}).get("running_total")} if ch else None)   # T-3496
    return out


def _name(family: str) -> str:
    words = str(family).replace("_", " ").lower()
    return "My" + words[2:] if words.startswith("my ") else words


def _names(families: list[str]) -> str:
    shown = ", ".join(_name(f) for f in families[:MAX_NAMES])
    return shown + (f" and {len(families) - MAX_NAMES} more" if len(families) > MAX_NAMES else "")


def _mid(band) -> float:
    return (float(band[0]) + float(band[1])) / 2


def changes(now: dict, before: dict | None) -> list[str]:
    """Pure: what changed overnight, in plain words."""
    from backtest.research import challenger
    session, before = now["session"], before or {}
    parts = []
    p, q = now.get("priority"), before.get("priority")
    if not p or p.get("session") != session:
        parts.append("priority list not rebuilt")
    elif q is None:
        parts.append(f"priority list: {len(p['listed'])} listed" + (f" ({_names(p['listed'])})" if p["listed"] else ""))
    else:
        up = [f for f in p["listed"] if f not in q["listed"]]
        down = [f for f in q["listed"] if f not in p["listed"]]
        if up or down:
            parts.append("priority list" + (f" promoted {_names(up)}" if up else "")
                         + (";" if up and down else "") + (f" dropped {_names(down)}" if down else ""))
        else:
            parts.append(f"priority list unchanged ({len(p['listed'])} listed)")
    c, d = now.get("confidence"), before.get("confidence")
    if not c or c.get("as_of") != session:
        parts.append("confidence not refreshed")
    elif d is None:
        parts.append(f"confidence ranges for {len(c['bands'])} alert groups")
    else:
        old = d.get("bands") or {}
        moved = {k: v for k, v in c["bands"].items() if k not in old or list(old[k]) != list(v)}
        if moved:
            up = sum(1 for k, v in moved.items() if k in old and _mid(v) > _mid(old[k]))
            down = sum(1 for k, v in moved.items() if k in old and _mid(v) < _mid(old[k]))
            new = sum(1 for k in moved if k not in old)
            bits = [f"{n} {w}" for n, w in ((up, "up"), (down, "down"), (new, "new")) if n]
            parts.append(f"confidence moved for {len(moved)} alert group{'s' if len(moved) != 1 else ''}"
                         + (f" ({', '.join(bits)})" if bits else ""))
        else:
            parts.append("confidence unchanged")
    s = now.get("scorecard")
    if not s:
        parts.append("no lane scorecard")
    else:
        parts.append(f"lane: {s.get('alerts') or 0} alerts, {s.get('t1') or 0} hit target, {s.get('stopped') or 0} "
                     f"stopped, {s.get('open') or 0} open"
                     + (f", {challenger.rupees(s['stress'])} under stress" if s.get("stress") is not None else ""))
    return parts


def waiting(now: dict) -> str:
    """Pure: what waits for the owner's approval."""
    from backtest.research.challenger import WAITS_FOR_OWNER
    items = []
    n = now.get("research_candidates")
    if n:
        items.append(f"{n} research change{'s' if n != 1 else ''}")
    ch = now.get("challenger") or {}
    if ch.get("verdict") in WAITS_FOR_OWNER:
        items.append("1 lane challenger")
    return f"Waiting for your approval: {', '.join(items)}." if items else "Nothing waits for your approval."


def line(now: dict, before: dict | None) -> str:
    """The one morning ready line."""
    return f"Overnight: {'; '.join(changes(now, before))}. {waiting(now)}"
