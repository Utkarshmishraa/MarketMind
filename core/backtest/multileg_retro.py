"""The multi-leg Strategy ideas REPLAYED FROM RECORDED QUOTES (owner 16 Nov 2026 night: "see if you can expedite it").
SIMULATED / PAPER, decision support only: MarketMind never places, modifies or cancels an order, and nothing here builds
one.

For every recorded session with a quote tape the LIVE proposer runs as it runs at a bar close
(ideas.ideas.strategy_ideas.live.run_close, the same propose / attach / card / post code, one idea per family and
session), over the session's recorded inputs only, each cut at the decision instant:

* the chain: the NFO option master the catalogue job recorded BEFORE the session's open (catalogue/snapshots
  nfo_options_<UTC stamp>.json fetched before the open; never one fetched after the decision);
* the spot: the index's last 1-minute bar CLOSED by the decision (minute_history/minute <index>.json);
* the trend side: the live classifier (ideas.nifty_context_source.regime_dict on ideas.indicators.compute_snapshot) on
  NIFTY 5-minute bars resampled from the recorded 1-minute bars closed by the decision, read through
  intraday_regime.current as live reads its snapshot (LABELLED: the live snapshots of those days were not kept);
* the quotes: the newest taped body of each leg RECEIVED at or before the decision (quote_tape.TapeReplay.quote_at); a
  body with any value dated after the decision (shared.contracts.known_before.leaks) is refused and counted;
* not read (said in the report): the Kite basket margin (the engine's max-loss ESTIMATE stands in), events, the Room.

Each posted idea goes to a scratch alert store, then through the one outcome engine (backtest.multileg_quotes.run_all:
each leg at its own recorded ask or bid, the paper exits, charges once per leg, the stress cost model). The rows are the
set "replayed from recorded quotes": written ONLY to the paper ledger's ``paper_multileg_replayed`` table
(ideas.paper_multileg.store_replayed), never mixed into the forward record; the certification rule counts them up to
its cap (multileg_certify.counted_replayed).

    python -m backtest.multileg_retro run --data <root> --from 2026-10-16 --to 2026-11-13 --out <report.md> \
        [--json <rows.json>] [--ledger <paper ledger sqlite>] [--exit-tapes <extra tape roots for the exits>]

``<root>`` holds ``live_sessions/<YYYY-MM-DD>/`` tapes, ``catalogue/snapshots``, ``minute_history/minute`` and ``minute_history/day`` (a restore
of the replay-data volume). What it does to confidence: the ideas were never shown live (no owner reaction, no live
latency) and the tapes hold only contracts the app happened to read, so a family's legs may be missing on a day; the
certification rule therefore counts at most half of its required sessions and trades from this set.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from backtest import multileg_quotes as mq

LABEL = ("REPLAYED FROM RECORDED QUOTES (SIMULATED): the live Strategy idea proposer on past sessions' quote tapes, "
         "every input cut at the decision instant; paper, no order; never mixed into the forward paper record")
INDICES = ("NIFTY", "BANKNIFTY")   # the NFO index chains the record holds bars for (SENSEX: no BFO master recorded)


def spot_file(underlying: str) -> str | None:
    """The recorded bar file name of an index (kite_names.index_spot_name, as the recorder names it: spaces -> _)."""
    from shared.contracts.kite_names import index_spot_name
    return index_spot_name(underlying).replace(" ", "_") if underlying in INDICES else None


QUOTE_SKIP = ("expiry", "expiryDate")   # contract terms, not observations (known_before skip)


def snapshot_before(root: Path, session_open: datetime) -> Path | None:
    """The newest NFO option master fetched strictly before ``session_open`` (catalogue/snapshots)."""
    best = None
    for path in sorted((root / "catalogue" / "snapshots").glob("nfo_options_*.json")):
        stamp = path.stem.rsplit("_", 1)[-1]
        try:
            fetched = datetime.strptime(stamp[:15], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if fetched < session_open:
            best = path
    return best


def contracts_of(path: Path, underlyings) -> dict:
    """{underlying: [Contract]} of one recorded option master."""
    from shared.contracts.option_contract import Contract
    rows = json.loads(path.read_text(encoding="utf-8")).get("rows") or []
    out: dict = {u: [] for u in underlyings}
    for r in rows:
        name = str(r.get("name") or "")
        if name not in out or r.get("option_type") not in ("CE", "PE"):
            continue
        try:
            out[name].append(Contract(str(r["tradingsymbol"]), int(r.get("instrument_token") or 0), name,
                                      date.fromisoformat(str(r["expiry"])[:10]), float(r["strike"]), r["option_type"],
                                      int(r["lot_size"]), float(r["tick_size"]) if r.get("tick_size") else None, "NFO"))
        except (KeyError, TypeError, ValueError):
            continue
    return out


class Bars:
    """Recorded 1-minute index bars, served cut at a decision instant."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._held: dict = {}

    def minute(self, underlying: str) -> list:
        if underlying not in self._held:
            from ideas.candles import parse_zerodha_candles
            name = spot_file(underlying)
            path = self.root / "minute_history" / "minute" / f"{name}.json" if name else None
            rows = json.loads(path.read_text(encoding="utf-8")).get("candles") or [] if path and path.is_file() else []
            far = datetime.max.replace(tzinfo=timezone.utc)
            self._held[underlying] = sorted(parse_zerodha_candles(rows, "1m", 1, now=far), key=lambda c: c.open_time)
        return self._held[underlying]

    def closed(self, underlying: str, at: datetime, days: int = 14) -> list:
        first = at - timedelta(days=days)
        return [c for c in self.minute(underlying) if c.close_time <= at and c.open_time >= first]

    def spot(self, underlying: str, at: datetime) -> float | None:
        from shared.session import IST
        bars = [c for c in self.closed(underlying, at, 1) if c.open_time.astimezone(IST).date() == at.astimezone(IST).date()]
        return float(bars[-1].close) if bars else None

    def direction(self, at: datetime, schedule) -> tuple[int | None, str]:
        """(+1 / -1 / 0 / None, words) from the live classifier on NIFTY 5-minute bars closed by ``at``."""
        from ideas import regime_vocab
        from ideas.bar_source import resample
        from ideas.ideas import intraday_regime
        from ideas.indicators import compute_snapshot
        from ideas.nifty_context_source import regime_dict
        from shared.session import IST
        bars = resample(self.closed("NIFTY", at), "5m", at)
        day = at.astimezone(IST).date()
        open_at = schedule.at(day, schedule.open_time(day, "FO", any_day=True))
        tech = compute_snapshot(bars, "NIFTY", session_candles=[c for c in bars if open_at and c.open_time >= open_at])
        if tech is None:
            return None, "no NIFTY 5-minute bars closed by then"
        snap = regime_vocab.evidence_regime(regime_dict(tech), at.isoformat())
        got = intraday_regime.current(snap, at, intraday_regime.settings())
        return got.get("direction"), f"{snap.get('native') or snap.get('canonical')} (recomputed on recorded bars)"


def quote_reader(tape, at: datetime, refused: Counter):
    """The lane's quote read on the tape at ``at``: {tradingsymbol: (body, None)} of each leg's newest body received at
    or before ``at``; a body with a value dated after ``at`` is refused (counted)."""
    from shared.contracts.known_before import leaks

    async def read(payloads: list[dict]) -> dict:
        out = {}
        for p in payloads or []:
            name = str((p or {}).get("tradingsymbol") or "").upper()
            body = tape.quote_at(name, at, relabel=False) if tape is not None and name else None
            if body is None:
                out[name] = (None, "no recorded quote by then")
                continue
            if leaks({k: v for k, v in body.items() if k != "replay"}, at, skip=QUOTE_SKIP):
                refused[name] += 1
                out[name] = (None, "the recorded quote is dated after the decision")
                continue
            out[name] = (body, None)
        return out
    return read


async def replay_session(day: date, *, root: Path, store, bars: Bars, cfg: dict, templates: dict, model: dict,
                         schedule, refused: Counter) -> dict:
    """Run the live proposer at every grid close of ``day``; returns {day, closes, posted, skipped, why}."""
    from quote_tape import TAPE_FILES, TapeReplay
    from ideas.ideas.strategy_ideas import live
    files = [root / "live_sessions" / day.isoformat() / f for f in TAPE_FILES
             if (root / "live_sessions" / day.isoformat() / f).is_file()]
    if not files:
        return {"day": day.isoformat(), "why": "no quote tape recorded"}
    open_t = schedule.open_time(day, "FO", any_day=True)
    session_open = schedule.at(day, open_t)
    master = snapshot_before(root, session_open)
    if master is None:
        return {"day": day.isoformat(), "why": "no option master recorded before the open"}
    contracts = contracts_of(master, cfg.get("underlyings") or [])
    tape = TapeReplay(files)
    every = int(cfg.get("every_minutes") or 15)
    close_at = schedule.at(day, schedule.close_time(day, "FO", any_day=True))
    posted, skipped, closes, at = [], Counter(), 0, session_open
    while at <= close_at:
        at += timedelta(minutes=1)
        grid = live.due(at, every, schedule)
        if grid is None or grid != at:
            continue
        closes += 1
        direction, _words = bars.direction(grid, schedule)

        async def spots(u: str, grid=grid) -> float | None:
            return bars.spot(u, grid)

        async def margin(_legs) -> dict:
            return {"state": "not_read", "reason": "a replay reads no Kite margin"}

        async def events(_u, _e) -> dict:
            return {"state": "UNAVAILABLE", "detail": "not read in a replay"}

        async def room() -> dict:
            return {}
        out = await live.run_close(grid, contracts=contracts, spots=spots, quote_reader=quote_reader(tape, grid, refused),
                                   margin=margin, events=events, room=room, direction=direction, research=None,
                                   connect=store.connect, cfg=cfg, templates=templates, rate=model["risk_free_rate"],
                                   stale_after=model["quote_stale_seconds"], schedule=schedule, model=model)
        posted += out["posted"]
        for s in out["skipped"]:
            skipped[f"{s.get('template') or '-'} {s.get('underlying')}: {str(s.get('reason'))[:70]}"] += 1
    return {"day": day.isoformat(), "closes": closes, "posted": posted, "skipped": dict(skipped.most_common(8)),
            "master": master.name, "unlisted": [u for u, cs in contracts.items() if not cs]}


def sessions_with_tapes(root: Path, start: date, end: date, schedule) -> list[date]:
    out = []
    for folder in sorted((root / "live_sessions").glob("????-??-??")):
        try:
            day = date.fromisoformat(folder.name)
        except ValueError:
            continue
        if start <= day <= end and schedule.is_trading_day(day):
            out.append(day)
    return out


def run(root: Path, start: date, end: date, *, exit_roots=(), ledger=None, work: Path | None = None) -> dict:
    """Replay every taped session in [start, end], walk each idea with the engine; returns {sessions, rows, cells}."""
    import shared.session
    from backtest.core import multileg
    from ideas.ideas.store import IdeaStore
    from ideas.ideas.strategy_ideas import live
    from ideas.paper_multileg import store_replayed, strategy_alerts
    from option_charges import load_costs
    from shared.contracts import strategy_math as sm
    sched = shared.session.load()
    cfg = live.load_config()
    templates = live.load_templates()
    model = sm.load_config()
    work = Path(work or tempfile.mkdtemp(prefix="multileg-retro-"))
    store = IdeaStore(work / "retro-alerts.sqlite3", "REPLAY")
    store.initialize()
    bars, refused, days = Bars(root), Counter(), []
    for day in sessions_with_tapes(root, start, end, sched):
        days.append(asyncio.run(replay_session(day, root=root, store=store, bars=bars, cfg=cfg, templates=templates,
                                               model=model, schedule=sched, refused=refused)))
    with store.connect() as conn:
        alerts = strategy_alerts(conn, [d["day"] for d in days])
    mcfg = mq.load_config()
    books = mq.TapeBooks([root / "live_sessions", *[Path(r) for r in exit_roots]])
    last = max([end, *[date.fromisoformat(p.name) for r in exit_roots for p in Path(r).glob("????-??-??")]])
    until = sched.at(last, sched.close_time(last, "FO", any_day=True))
    closes = day_closes(root)
    rows = mq.run_all(alerts, books=books, until=until, costs=load_costs(), cfg=mcfg,
                      templates=dict(multileg.load_config().get("templates") or {}), schedule=sched,
                      settle_close=lambda spot, d: closes.get((spot.split(":", 1)[-1], d)))
    for r in rows:
        r["provenance"] = "REPLAYED"
        r["label"] = LABEL
    if ledger is not None:
        store_replayed(ledger, rows, {a["alert_id"]: a["session"] for a in alerts}, datetime.now(timezone.utc).isoformat())
    return {"sessions": days, "alerts": len(alerts), "rows": rows, "cells": mq.summarise(rows),
            "refused_quotes": sum(refused.values()), "no_depth": sum(books.no_depth.values()), "until": until.isoformat()}


def day_closes(root: Path) -> dict:
    """{(index spot name, day): the recorded Kite DAY candle's close} (minute_history/day), the official closing value
    package_exit settles an index option at; a day with no stored candle settles nothing (the structure stays open)."""
    from shared.contracts.kite_names import index_spot_name
    out = {}
    for u in INDICES:
        name = spot_file(u)
        path = root / "minute_history" / "day" / f"{name}.json"
        rows = json.loads(path.read_text(encoding="utf-8")).get("candles") or [] if path.is_file() else []
        for row in rows:
            try:
                out[(index_spot_name(u), date.fromisoformat(str(row[0])[:10]))] = float(row[4])
            except (TypeError, ValueError, IndexError):
                continue
    return out


def report_lines(body: dict, start: date, end: date) -> list[str]:
    rows = body["rows"]
    outcomes = Counter(str(r.get("outcome") or r.get("state")) for r in rows)
    lines = [f"# Multi-leg Strategy ideas replayed from recorded quotes, {start} to {end}", "", f"{LABEL}.", "",
             f"Sessions with tapes: {len(body['sessions'])}; Strategy ideas formed by the proposer: {body['alerts']}; "
             f"outcomes: {dict(outcomes)}; quotes refused as dated after the decision: {body['refused_quotes']}; "
             f"taped lines without a book: {body['no_depth']}; closes read up to {body['until'][:16]}.", "",
             *mq.table_lines(body["cells"]), "", "## Per session", ""]
    for d in body["sessions"]:
        if d.get("why"):
            lines.append(f"- {d['day']}: {d['why']}")
            continue
        names = Counter(f"{p['template']} {p['underlying']}" for p in d["posted"])
        lines.append(f"- {d['day']}: {len(d['posted'])} ideas ({', '.join(sorted(names)) or 'none'}); master "
                     f"{d['master']}" + (f"; no chain: {', '.join(d['unlisted'])}" if d.get("unlisted") else ""))
        for why, n in (d.get("skipped") or {}).items():
            lines.append(f"  - not proposed x{n}: {why}")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["run"])
    parser.add_argument("--data", required=True)
    parser.add_argument("--from", dest="start", required=True)
    parser.add_argument("--to", dest="end", required=True)
    parser.add_argument("--exit-tapes", nargs="*", default=[])
    parser.add_argument("--ledger", help="paper ledger sqlite: write the rows into paper_multileg_replayed")
    parser.add_argument("--work", help="scratch folder for the replay's alert store")
    parser.add_argument("--out")
    parser.add_argument("--json")
    args = parser.parse_args(argv)
    start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    ledger = None
    if args.ledger:
        from ideas.paper_ledger import PaperLedger
        ledger = PaperLedger(Path(args.ledger))
    body = run(Path(args.data), start, end, exit_roots=args.exit_tapes, ledger=ledger,
               work=Path(args.work) if args.work else None)
    text = "\n".join(report_lines(body, start, end)) + "\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    if args.json:
        Path(args.json).write_text(json.dumps({"cells": body["cells"], "rows": body["rows"],
                                               "sessions": body["sessions"]}, indent=1, default=str), encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
