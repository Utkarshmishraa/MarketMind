"""T-3611 step 7: the runner of the news and macro EVENT STUDIES (backtest.research.event_study). RESEARCH ONLY: no Kite
call, no idea, no alert, no order; nothing here is read by the live pipeline.

It wires the stores into the pre-registered study (backtest/studies/t3611_event_studies_preregistration.json):

* snapshots: for every stored NIFTY 50 5-minute bar start of each session AFTER the registered day (forward only, like the
  research library's forward record: no development history exists, news history starts with live capture), one read of
  the AI news store's known-before answer (GET {AIAD_URL}/v1/news/known_before?at=T; the reports first seen by T as they
  were then). The answers are kept in ``snapshots.jsonl`` beside the output, so a re-run reads a moment once;
* releases: market_events RELEASE_PUBLISHED rows (the issuer's announcement as first seen: known_at);
* bars: the backtest store's 5-minute bars of the event's instrument (rr.Data);
* the session calendar: shared.session.next_session.

Output under the replay data root: ``backtest/event_studies/latest.json``; each group x window is one try in the runtime
trial ledger per study version. Thin rows are expected for months: every try below the pre-registered minimum is
INSUFFICIENT with its sample size.

    python -m backtest.event_studies check     # the pre-registration and its tries (no data read)
    python -m backtest.event_studies run
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import os
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from backtest.research import event_study as es

_log = logging.getLogger(__name__)   # routed through shared.observability by the service setup
OUT = Path("backtest") / "event_studies"
READ_LIMIT = 2000             # the store's own per-read cap (aiad.news.history.MAX_ITEMS); a full read is counted truncated
READ_TIMEOUT_S = 10


def snapshot_times(bars: list, registered: str) -> list[datetime]:
    """Each bar start of the forward sessions (the NIFTY 50 clock)."""
    return [b.ts for b in bars if b.session.isoformat() > registered]


def _reader():
    import httpx
    from shared.contracts.aiad_client import client_token
    token = client_token()
    if not token:
        raise RuntimeError("no AI client token: the news store cannot be read")
    base = os.getenv("AIAD_URL", "http://127.0.0.1:8766").strip().rstrip("/")
    client = httpx.Client(timeout=READ_TIMEOUT_S)

    def read(at: datetime, lookback_hours: int) -> dict:
        r = client.get(f"{base}/v1/news/known_before", headers={"Authorization": f"Bearer {token}"},
                       params={"at": at.astimezone(UTC).isoformat(), "lookback_hours": lookback_hours, "limit": READ_LIMIT})
        r.raise_for_status()
        return r.json()
    return read


def registered_end(registered: str) -> datetime:
    """The end of the registered day (IST): an item first seen by then is never a unit."""
    from market_events.store import IST
    return datetime.combine(date.fromisoformat(registered) + timedelta(days=1), datetime.min.time(), IST)


def snapshots(times: list[datetime], read, cache: Path, since: datetime) -> list[tuple[datetime, dict]]:
    """[(T, the store's answer at T)], each answer restricted to items first seen since the previous snapshot (the
    first one: since ``since``, the end of the registered day); the unit's first sight is all the study needs. Answers
    are cached by T in ``cache`` (append-only)."""
    kept: dict[str, dict] = {}
    if cache.is_file():
        for line in cache.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            kept[row["at"]] = row["body"]
    out, new, prev = [], [], since
    for t in times:
        key = t.isoformat()
        if key not in kept:
            hours = max(1, math.ceil((t - prev).total_seconds() / 3600) + 1)
            body = read(t, min(hours, 24 * 30))
            body = {**body, "limit": READ_LIMIT}
            kept[key] = body
            new.append({"at": key, "body": body})
        body = kept[key]
        items = [it for it in body.get("items") or [] if (es.parse_when(it.get("first_seen_at")) or t) > prev]
        out.append((t, {**body, "items": items}))
        prev = t
    if new:
        cache.parent.mkdir(parents=True, exist_ok=True)
        with cache.open("a", encoding="utf-8", newline="\n") as fh:
            for row in new:
                fh.write(json.dumps(row, sort_keys=True, default=str) + "\n")
    return out


def run(root: Path) -> dict:
    import shared.session
    from backtest import research_rules as rr
    from backtest import trial_ledger
    from backtest.research import search_correction as sc
    from market_events.store import events_between
    from shared.contracts.session_date import ist_today
    prereg_bytes = es.PREREGISTRATION.read_bytes()
    prereg = json.loads(prereg_bytes)
    data = rr.Data.load(root)
    clock = data.cache.bars("5minute", es.INDEX)
    times = snapshot_times(clock, prereg["registered"])
    out_dir = Path(root) / OUT
    snaps = snapshots(times, _reader(), out_dir / "snapshots.jsonl", registered_end(prereg["registered"])) if times else []
    releases = events_between(times[0].date(), times[-1].date(), event_types=["RELEASE_PUBLISHED"]) if times else []
    memo: dict[str, list] = {}

    def bars_of(symbol: str) -> list:
        if symbol not in memo:
            memo[symbol] = data.cache.bars("5minute", symbol)
        return memo[symbol]

    cfg = sc.settings()
    body = es.study(snaps, releases, bars_of, prereg, shared.session.next_session,
                    search_fn=lambda daily: sc.reality_check(daily, reps=int(cfg["bootstrap_reps"]), seed=int(cfg["seed"]),
                                                             mean_block=cfg["mean_block"], alpha=float(cfg["alpha"]),
                                                             max_seconds=cfg.get("max_seconds"), min_reps=int(cfg["min_reps"]),
                                                             min_sessions=int(cfg["min_sessions"])))
    version = es.version(prereg_bytes)
    today = ist_today().isoformat()
    added = trial_ledger.register(es.trial_rows(prereg, version, today), trial_ledger.ledger_path(root))
    body.update({"version": version, "evaluated_at": today, "tries_registered": len(es.tries(prereg)), "tries_added": added,
                 "first_session": times[0].date().isoformat() if times else None,
                 "last_session": times[-1].date().isoformat() if times else None})
    path = out_dir / "latest.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body, indent=1, default=str), encoding="utf-8", newline="\n")
    _log.info("event_studies units=%d snapshots=%d version=%s tries_added=%d", body["counts"]["units"], len(snaps), version, added)
    return body


def view(root: Path | None = None) -> dict:
    """T-3611 step 8: what an instrument's side card shows of the last run (``latest.json``): per group its units and, per
    window, the grade row (INSUFFICIENT with its sample size, or the graded mean excess, t and grade). Read only;
    UNAVAILABLE with the reason when the night has not run. Information only, RESEARCH, NOT CERTIFIED."""
    if root is None:
        from backtest.core import data_root, load_config
        root = data_root(load_config())
    path = Path(root) / OUT / "latest.json" if root is not None else None
    try:
        body = json.loads(path.read_text(encoding="utf-8")) if path is not None else None
    except (OSError, ValueError):
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("groups"), dict):
        return {"state": "UNAVAILABLE", "reason": "the event studies have not run yet (nightly job event_studies)"}
    keep = ("grade", "n", "sessions", "mean_excess", "t", "why")
    groups = {g: {"kind": row.get("kind"), "units": row.get("units"),
                  "windows": {w: {k: (cell.get("grade") or {}).get(k) for k in keep}
                              for w, cell in (row.get("windows") or {}).items()}}
              for g, row in body["groups"].items()}
    return {"state": "OK", "label": body.get("label"), "status": body.get("status"), "version": body.get("version"),
            "evaluated_at": body.get("evaluated_at"), "first_session": body.get("first_session"),
            "last_session": body.get("last_session"), "units": (body.get("counts") or {}).get("units"), "groups": groups}


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - process entry; run() and event_study carry the logic
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    sub.add_parser("run")
    args = parser.parse_args(argv)
    prereg = es.load_preregistration()
    if args.cmd == "check":
        print(f"{prereg['id']} registered {prereg['registered']}: {len(es.tries(prereg))} tries, version {es.version()}")
        return 0
    from backtest.core import data_root, load_config
    root = data_root(load_config())
    if root is None:
        print("no replay data root found", file=sys.stderr)
        return 2
    body = run(root)
    graded = sum(1 for g in body["groups"].values() for w in g["windows"].values()
                 if (w.get("grade") or {}).get("grade") not in (None, es.INSUFFICIENT))
    print(f"event studies: {body['counts']['units']} units, {graded} of {body['tries_registered']} tries graded, "
          f"version {body['version']}, {body['tries_added']} tries added", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
