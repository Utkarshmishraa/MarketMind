"""T-3186 (owner 7 Nov 2026: data lost in session is always filled from Kite history): the after-close chain's recovery of what
the capture check (data_quality.reconcile_day, ``reconcile/capture-<session>.json``) found missing.

    python -m backtest.tools.capture_recover --session 2026-11-06

No second history path: the F&O stocks and indices go through the nightly archive read (``fetch_minute_history.main``, which reads
only what is not complete) and the stream-only stocks through the T-3187 backfill's one-symbol read and its resumable ledger
``minute_history/backfill_ledger.json`` (``backfill_one``: caller replay-lab, the bulk lane, market-data's limiter). The bars go
into ``minute_history/minute``, which the replay reads first, labelled KITE_HISTORICAL. The collector's own files are never
written: it may still be flushing them, and a Kite bar must not look like a recorded one.

A minute the check calls lost is one Kite's archive already holds, so a normal loss costs NO read: it is only confirmed. Reads are
due only for a name the archive lacks that session, and for stream-only stocks that are absent or sat through an outage: at most
``MAX_READS_PER_RUN`` a run, about 13 % of the evening's 750 (UNCALIBRATED), the rest next pass (DEFERRED). Refused in the change
freeze. No Kite login: exit 77, the loop runs it again after the next login. T-3407 (live 12 Nov 2026: capture_recover DEFERRED 22 times
for NIFTYFPI, an F&O root with no NSE stock): a name whose history Kite does not serve, by Kite's own answer to tonight's read (not
in its NSE instrument list, or its history read answered without the lost minutes), is a named gap (KITE_GAP): recorded in the
capture file and the job ends done; only a read that did not answer is asked again. The outcome is written back into the capture file; what
stays unrecovered stays an alert (ideas.alerts.ops_facts). Never restarts anything; reads only from Kite, never an order."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import date, datetime
from pathlib import Path

import httpx

from backtest.kite_session import KiteSessionInvalid, exit_session_invalid
from backtest.tools import fetch_minute_history as archive
from backtest.tools.fetch_minute_history import IST, LEDGER_FILE, NON_FNO, BackfillJob, load_ledger, save_ledger
from shared.data_dirs import BACKTEST_DATA_DIR

MAX_READS_PER_RUN = 100
RECOVERED, PARTLY, WAITING, NOTHING = "RECOVERED", "PARTLY", "WAITING", "NOTHING_LOST"
KITE_GAP = "KITE_GAP"   # T-3407: all Kite serves is in; the named rest Kite has no history of (final, not retried)
# Kite's answer to a forced read (fetch_minute_history.main "forced") -> why the name is a final gap
GAP_WHY = {archive.NOT_IN_KITE: "not in Kite's NSE instrument list (no stock or index of that name), so Kite has no history of it",
           "READ": "Kite's history read answered without the lost minutes"}


def _safe(symbol: str) -> str:
    return symbol.replace(" ", "_").replace("/", "_")


def archive_minutes(data: Path, symbol: str, session: str) -> set[str]:
    """The minutes (HH:MM) the archive holds for ``symbol`` on ``session``; an unreadable file holds none."""
    try:
        stored = archive.read_stored(data / "minute_history" / "minute" / f"{_safe(symbol)}.json") or {}
    except (OSError, ValueError):
        return set()
    return {str(row[0])[11:16] for row in stored.get("candles") or [] if str(row[0])[:10] == session}


def unrecovered(data: Path, capture: dict) -> tuple[list[str], list[str]]:
    """(F&O stocks and indices the archive still lacks, those it now holds), from the check's absent and lost names."""
    session, missing, held = capture["session"], [], []
    for cls in ("indices", "stocks"):
        rows = capture.get(cls) or {}
        lost = rows.get("lost") or {}
        for symbol in rows.get("absent") or []:
            (held if archive_minutes(data, symbol, session) else missing).append(symbol)
        for symbol, minutes in lost.items():
            (missing if set(minutes) - archive_minutes(data, symbol, session) else held).append(symbol)
    return sorted(missing), sorted(held)


def stream_due(capture: dict) -> list[str]:
    stream = capture.get("stream_only") or {}
    return list(dict.fromkeys([*(stream.get("absent") or []), *(stream.get("in_outage") or [])]))


def _state(missing: list[str], left: list[str], nothing_lost: bool, stopped, gaps: dict | None = None) -> str:
    if nothing_lost:
        return NOTHING
    if missing:
        return WAITING if stopped else PARTLY
    if left:
        return WAITING
    return KITE_GAP if gaps else RECOVERED


def kite_gaps(missing: list[str], answer) -> dict[str, str]:
    """T-3407: {name: why} of the still-missing names Kite answered it has no history for (``answer``: the nightly read's
    return, its "forced" map). A name with no answer, or a read that failed, is not a gap: it is asked again."""
    forced = (answer or {}).get("forced") if isinstance(answer, dict) else None
    forced = forced if isinstance(forced, dict) else {}
    return {s: GAP_WHY[forced[s]] for s in missing if forced.get(s) in GAP_WHY}


def _plain(capture: dict, recovery: dict) -> str:
    base = str(capture.get("plain") or "").split(" Recovery:")[0]
    state = recovery["state"]
    if state == NOTHING:
        return base
    if state == RECOVERED:
        return f"{base} Recovery: Kite's bars for all of it are in the minute archive, which the replay reads."
    if state == KITE_GAP:
        gaps = recovery["gaps"]
        named = "; ".join(f"{s}: {why}" for s, why in sorted(gaps.items()))
        return (f"{base} Recovery: everything Kite serves is in the minute archive; {len(gaps)} name"
                f"{'' if len(gaps) == 1 else 's'} cannot be recovered ({named}). Those minutes stay missing in replays.")
    return (f"{base} Recovery: not recovered yet, {len(recovery['not_recovered'])} names"
            f"{' still to read' if recovery['stream_left'] else ''}; tried again after the next pass or login.")


async def recover(data: Path, session: str, *, client_factory=None, clock=None, nightly=None) -> dict:
    """Returns the recovery block, also written into the capture file. Raises KiteSessionInvalid with what was done saved."""
    clock = clock or (lambda: datetime.now(IST))
    path = data / "reconcile" / f"capture-{session}.json"
    try:
        capture = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"state": NOTHING, "reads": 0, "not_recovered": [], "stream_left": [], "stopped": None, "report": False}
    day = date.fromisoformat(session)
    missing, _held = unrecovered(data, capture)
    due = stream_due(capture)
    nothing_lost = capture.get("verdict") in ("COMPLETE", "UNVERIFIED") and not missing and not due
    stopped = archive.freeze_note(clock()) if (missing or due) else None
    reads, left, gaps = 0, list(due), {}
    ledger_path = data / "minute_history" / LEDGER_FILE
    ledger = load_ledger(ledger_path)
    try:
        if not stopped and missing:   # the nightly read: complete files cost nothing, a missing one is read and merged
            # owner 10 Nov 2026: the lost names are read whatever their archive file says (force), so a name the
            # archive skipped as covered, or one outside today's F&O list, is still read from Kite
            answer = await (nightly or archive.main)(day, day, 500, client_factory=client_factory, force=frozenset(missing))
            missing, _held = unrecovered(data, capture)
            gaps = kite_gaps(missing, answer)
            missing = [s for s in missing if s not in gaps]
        if not stopped and due:
            jobs = [BackfillJob(NON_FNO, symbol, (session,)) for symbol in due]
            factory = client_factory or (lambda: httpx.AsyncClient(timeout=90))
            async with factory() as client:
                tokens = await archive.live_tokens(client, jobs)
                for job in jobs:
                    prior = ledger["rows"].get(job.key) or {}
                    now = clock()
                    stopped = archive.freeze_note(now)
                    if stopped or reads >= MAX_READS_PER_RUN:
                        break
                    if not archive.row_settled(prior, job, now):
                        row = await archive.backfill_one(client, None, job, data, tokens.get(job.symbol), day, now)
                        reads += 1
                        archive.ledger_row(ledger, job, now.isoformat(timespec="seconds"), row)
                        if row["outcome"] in archive.RETRY_OUTCOMES:
                            continue
                    left.remove(job.symbol)
    finally:
        if due:
            save_ledger(ledger_path, ledger)
        recovery = {"state": _state(missing, left, nothing_lost, stopped, gaps), "reads": reads, "not_recovered": missing,
                    "gaps": gaps, "stream_left": left, "stopped": stopped, "source": "KITE_HISTORICAL",
                    "at": clock().isoformat(timespec="seconds")}
        capture["recovery"] = recovery
        capture["plain"] = _plain(capture, recovery)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(capture), encoding="utf-8")
        tmp.replace(path)
    return {**recovery, "report": True}


def main(argv=None) -> int:  # pragma: no cover - process entry; recover() carries the logic
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--session", required=True)
    args = parser.parse_args(argv)
    try:
        out = asyncio.run(recover(Path(BACKTEST_DATA_DIR), args.session))
    except KiteSessionInvalid as exc:
        exit_session_invalid(exc)
    from shared.contracts.batch_result import report
    waiting = bool(out["stopped"] or out["stream_left"] or out["not_recovered"])
    gaps = f"; no Kite history: {', '.join(sorted(out.get('gaps') or {}))}" if out.get("gaps") else ""
    report(out["reads"], out["reads"], None if waiting else 0, detail=f"{out['state']}: {out['reads']} Kite reads{gaps}",
           deferred=waiting)
    print(json.dumps({k: v for k, v in out.items() if k != "report"}), flush=True)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
