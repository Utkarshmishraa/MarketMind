"""Multi-leg outcomes on RECORDED OPTION QUOTES (owner 16 Nov 2026: the certification path of the multi-leg Strategy
ideas). SIMULATED / PAPER, decision support only: MarketMind never places, modifies or cancels an order, and nothing
here builds one.

One engine, built on the existing multi-leg package model (no second fill or exit rule):

* **Books**: the quote tape (``quote_tape``: every option quote the app read, with its five-level depth) of each
  session, turned into ``execution.Quote`` order books at their RECEIVE time (``tape_quote``; no look-ahead). A tape
  line without depth is not a book (counted ``no_depth``), never a guess.
* **Entry** at the decision time: every leg at its own touch, a bought leg at the ask and a sold leg at the bid, walking
  the depth at the touch (``backtest.research.package_fill`` with ``limit_ticks`` 0: never the mid, never a bar close).
  The legs' books must be recorded within ``freshness_seconds`` of one common moment; else the structure is NOT FORMED
  and counted with the reason (a missing or stale leg quote is never filled from a model).
* **Exit** by the structure's own researched rule (config/multileg_research.yaml template ``exits``: target as a share
  of the max profit or the debit, stop as a share of the max loss, which for a debit structure is its debit (a credit
  structure's stop: buying it back costs ``exits.credit_stop_multiple`` times the credit received, capped by its max
  loss, owner 16 Nov 2026), time stop
  in sessions, expiry settled at the dated final settlement value) at each session close
  (``backtest.research.package_exit``), liquidated on that close's recorded books; a close the tape cannot price is
  noted and skipped (``skip_unsynced``).
* **Charges** per leg exactly once (``package_exit`` -> option_charges.round_trip on the dated schedule).
* **Stress cost model**: every leg pays ``stress_ticks_per_side`` extra ticks on each side it trades, once.
* **Margin**: the Kite basket margin the idea recorded when it was shown (a CALCULATION, read-only), else the max loss as
  a labelled ESTIMATE.

``summarise`` gives per structure and index: count, not formed, win rate, average and median net per lot set (base and
stress), worst loss, max drawdown, margin used, return on margin, days held. Settings: config/multileg_certification.yaml
``quote_record`` (UNCALIBRATED).

    python -m backtest.multileg_quotes replay --tapes <root> --ideas <ideas.json> --from 2026-11-12 --to 2026-11-16 \
        --out <report.md> [--json <rows.json>]

``--ideas``: the Strategy idea alerts to replay (a JSON list of {alert_id, session, first_fired_at, detail}; the paper
record reads them from the alert store itself, ideas.paper_multileg).
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from backtest.research import package_exit as px
from backtest.research import package_fill as pf
from backtest.research.execution import Quote
from shared.contracts import multileg_exits as mx

CONFIG = Path(__file__).resolve().parents[1] / "config" / "multileg_certification.yaml"
LABEL = ("SIMULATED on recorded option quotes (the quote tape): each leg at its own ask (bought) or bid (sold) with the "
         "recorded depth, exits by the researched template rule at session closes, charges once per leg, a stress cost "
         "model on top; paper, no order. Settings UNCALIBRATED (config/multileg_certification.yaml)")
FORMED, NOT_FORMED = "FORMED", "NOT_FORMED"
# The engine's own version on every row: a NOT_FORMED row of an older engine is walked again (owner 16 Nov 2026: q2
# reads a stream line's touch as a book, so ideas not formed on q1 may form now).
ENGINE = "quotes-2"
CLOSED = (px.TARGET, px.STOP, px.TIME, px.EXPIRY)
KITE_MARGIN = "KITE_BASKET_MARGIN"
ESTIMATE = "ESTIMATE: the max loss stands in for the margin (no Kite basket margin was recorded)"


class ConfigError(ValueError):
    """config/multileg_certification.yaml breaks a rule of its own header."""


def load_config(path: Path | None = None) -> dict:
    from config_cache import parse_yaml
    source = Path(path or CONFIG)
    cfg = parse_yaml(source.read_bytes(), str(source)) or {}
    q = cfg.get("quote_record") or {}
    if not (float(q.get("freshness_seconds", 0)) > 0 and float(q.get("window_seconds", 0)) > 0
            and int(q.get("limit_ticks", -1)) >= 0 and float(q.get("stress_ticks_per_side", -1)) >= 0):
        raise ConfigError("quote_record: freshness_seconds > 0, window_seconds > 0, limit_ticks >= 0 and "
                          "stress_ticks_per_side >= 0 are required")
    return cfg


def fill_cfg(cfg: dict) -> dict:
    """The package_fill / package_exit settings of the quote record: the freshness limit is the legs' sync skew, the
    leg order the package model's own (config/package_fill.yaml)."""
    q = cfg["quote_record"]
    return {"sync": {"max_skew_ms": float(q["freshness_seconds"]) * 1000, "window_seconds": float(q["window_seconds"])},
            "fill": {"limit_ticks": int(q["limit_ticks"]), "leg_order": pf.load_config()["fill"]["leg_order"]}}


# ── the books ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _touch(leg: dict, price: str, qty: str) -> tuple:
    p, q = leg.get(price), leg.get(qty)
    if isinstance(p, (int, float)) and isinstance(q, (int, float)) and p > 0 and q > 0:
        return ((float(p), int(q)),)
    return ()


def tape_quote(body: dict) -> Quote | None:
    """One taped quote body (TapeReplay.quotes_between: ``depth`` compact {"buy": [[price, qty, orders]], "sell": ...},
    ``replay.recorded_at``) as an order book at its receive time; None without a readable book or time.

    Owner 16 Nov 2026 (4 NIFTY Strategy ideas did not form although their legs were taped every minute): a contract the
    engine stream holds is answered from its WebSocket packet, which carries the TOUCH only (``leg`` bidprice / bidQty,
    askPrice / askQty, feed KITE_WEBSOCKET), no five-level depth. With no depth the touch and its recorded quantity are
    the book's one level: the fills here walk the touch only (``limit_ticks`` 0), so it is the same evidence. A line with
    neither depth nor both price and quantity at a side is no book (counted ``no_depth``), never a guess."""
    depth = body.get("depth") if isinstance(body.get("depth"), dict) else None
    try:
        at = datetime.fromisoformat(str((body.get("replay") or {}).get("recorded_at")))
    except ValueError:
        return None
    if at.tzinfo is None:
        return None

    def side(rows, reverse):
        out = [(float(r[0]), int(r[1])) for r in rows or [] if isinstance(r, (list, tuple)) and len(r) >= 2
               and isinstance(r[0], (int, float)) and isinstance(r[1], (int, float)) and r[0] > 0 and r[1] > 0]
        return tuple(sorted(out, reverse=reverse))
    bids, asks = (side(depth.get("buy"), True), side(depth.get("sell"), False)) if depth is not None else ((), ())
    if not bids and not asks:
        leg = body.get("leg") if isinstance(body.get("leg"), dict) else {}
        bids, asks = _touch(leg, "bidprice", "bidQty"), _touch(leg, "askPrice", "askQty")
    return Quote(at, bids, asks) if bids or asks else None


class TapeBooks:
    """The quote tape of each session (``<root>/<YYYY-MM-DD>/`` option_quotes + desk_quotes), read only, as order
    books. ``no_depth`` counts taped lines that carried no depth (not books)."""

    def __init__(self, roots) -> None:
        self.roots = [Path(r) for r in (roots or [])]
        self._days: dict[date, object] = {}
        self.no_depth: Counter = Counter()

    def replay(self, day: date):
        if day not in self._days:
            from quote_tape import TAPE_FILES, TapeReplay
            found = None
            for root in self.roots:
                files = [root / day.isoformat() / f for f in TAPE_FILES if (root / day.isoformat() / f).is_file()]
                if files:
                    found = TapeReplay(files)
                    break
            self._days[day] = found
        return self._days[day]

    def books_at(self, day: date, start: datetime, end: datetime, keys: list[str]) -> dict | None:
        """{key: [Quote]} of ``keys`` ("NFO:<tradingsymbol>") received from ``start`` to ``end``; None when no tape of
        ``day`` is held."""
        tape = self.replay(day)
        if tape is None:
            return None
        out = {}
        for key in keys:
            books = []
            for body in tape.quotes_between(key.split(":", 1)[-1], start, end):
                q = tape_quote(body)
                if q is None:
                    self.no_depth[key] += 1
                else:
                    books.append(q)
            out[key] = books
        return out


# ── the structures ────────────────────────────────────────────────────────────────────────────────────────────────
def _when(value) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except ValueError:
        return None
    return at if at is not None and at.tzinfo is not None else None


def package_of(alert: dict, templates: dict, exits_cfg: dict | None = None) -> dict:
    """One Strategy idea alert ({alert_id, session, first_fired_at | fired_at, detail: {idea}}) as a package: its legs as
    the idea listed them (contract, side, lots, lot size, strike, expiry from the live instrument master of that
    session), decided at the idea's pricing time (its legs' quotes; else the alert's first fire), the researched exits of
    its template (a credit structure's stop as ``exits_cfg`` credit_stop_multiple times the credit, owner 16 Nov 2026:
    shared.contracts.multileg_exits) and the Kite basket margin it recorded."""
    from backtest.research.scorecard import tick_of
    detail = alert.get("detail") if isinstance(alert.get("detail"), dict) else {}
    idea = detail.get("idea") if isinstance(detail.get("idea"), dict) else {}
    name = str(idea.get("template") or "")
    legs, info = [], []
    for leg in idea.get("legs") or []:
        key = f"{leg.get('exchange') or 'NFO'}:{leg.get('tradingsymbol')}"
        ratio = leg.get("lots")
        tick, _basis = tick_of(leg.get("tradingsymbol"), idea.get("underlying"), None)
        legs.append(pf.PackageLeg(key, str(leg.get("side") or "").upper(), int(float(ratio or 1)),
                                  float(leg.get("lot_size") or 0), tick))
        info.append({"key": key, "type": leg.get("type"), "strike": leg.get("strike"), "expiry": idea.get("expiry"),
                     "underlying": idea.get("underlying"), "lot": leg.get("lot_size"), "tick": tick})
    margin = idea.get("margin") if isinstance(idea.get("margin"), dict) else {}
    return {"id": str(alert.get("alert_id")), "template": name or None, "underlying": idea.get("underlying"),
            "session": alert.get("session"), "at": _when(idea.get("priced_at")) or _when(alert.get("first_fired_at")
                                                                                        or alert.get("fired_at")),
            "units": 1, "legs": legs, "leg_info": info, "expiry": idea.get("expiry"),
            "exits": mx.paper_exits((templates.get(name) or {}).get("exits"), idea.get("net"), exits_cfg),
            "net": idea.get("net"),
            "margin": float(margin["final"]) if margin.get("state") == "ok" and margin.get("final") else None}


def stress_cost(legs: list[pf.PackageLeg], units: int, ticks: float, sides: int) -> float:
    """The stress model's extra cost in rupees: ``ticks`` ticks on each of ``sides`` traded sides of every leg."""
    return round(sum(leg.ratio * units * leg.lot_size * leg.tick * float(ticks) * sides for leg in legs), 2)


def run_package(pkg: dict, *, books_at: Callable, closes: list, settle: Callable, costs: dict | None, cfg: dict) -> dict:
    """One structure from its decision time to its exit (module docstring). ``books_at(day, start, end, keys)`` ->
    {key: [Quote]} or None; ``closes``: (session, close instant) from the entry day, cut at the last close the record
    may read (the paper run's day); ``settle(day)`` -> (value, basis) or None."""
    from shared.session import IST
    head = {"id": pkg["id"], "template": pkg.get("template"), "underlying": pkg.get("underlying"),
            "decided_at": pkg["at"].isoformat() if pkg.get("at") else None, "label": "SIMULATED", "engine": ENGINE}
    if pkg.get("at") is None or not pkg.get("legs") or any(leg.side not in pf.SIGN or leg.lot_size <= 0
                                                             for leg in pkg["legs"]):
        return {**head, "state": NOT_FORMED, "reason": "the idea states no decision time or a complete set of legs"}
    fc, q = fill_cfg(cfg), cfg["quote_record"]
    at = pkg["at"]
    day = at.astimezone(IST).date()
    keys = [leg.key for leg in pkg["legs"]]
    skew = timedelta(milliseconds=fc["sync"]["max_skew_ms"])
    books = books_at(day, at - skew, at + timedelta(seconds=fc["sync"]["window_seconds"]), keys)
    if books is None:
        return {**head, "state": NOT_FORMED, "reason": f"no quote tape recorded on {day}"}
    entry = pf.replay(pkg["legs"], books, at, int(pkg.get("units", 1)), fc)
    if entry.get("state") == pf.INCOMPLETE:
        return {**head, "state": NOT_FORMED, "reason": f"no quote within {q['freshness_seconds']} s: {entry['reason']}"}
    if entry["state"] != pf.FILLED:
        return {**head, "state": NOT_FORMED, "reason": "the depth at the touch could not fill one lot set "
                                                       f"({entry['state'].replace('_', ' ').lower()})"}
    entry_at = datetime.fromisoformat(entry["at"])
    out = px.exit_package(entry, pkg["legs"], pkg["leg_info"], pkg.get("exits"), entry_day=day, entry_at=entry_at,
                          closes=closes, books_at=lambda d, s, e: books_at(d, s, e, keys), settle=settle, costs=costs,
                          cfg=fc, skip_unsynced=True)
    row = {**head, "state": FORMED, "entered_at": entry["at"], "entry_skew_ms": entry["skew_ms"],
           "entry_net_per_unit": entry["net_per_unit"], "entry_legs": entry["legs"], **out}
    margin, basis = pkg.get("margin"), KITE_MARGIN
    if margin is None and isinstance(out.get("max_loss"), (int, float)):
        margin, basis = float(out["max_loss"]), ESTIMATE
    row.update({"margin": margin, "margin_basis": basis if margin is not None else "UNKNOWN"})
    if out.get("outcome") in CLOSED and isinstance(out.get("net"), (int, float)):
        sides = 1 if out["outcome"] == px.EXPIRY else 2
        extra = stress_cost(pkg["legs"], int(out["units"]), q["stress_ticks_per_side"], sides)
        row.update({"stress_cost": extra, "net_stress": round(out["net"] - extra, 2),
                    "return_on_margin": round((out["net"] - extra) / margin, 6) if margin else None})
    return row


def closes_until(entry_day: date, expiry: date, index: bool, until: datetime | None, schedule=None) -> list:
    """(session, contract close) from the entry day to the expiry (shared.session, the one owner), the closes after
    ``until`` dropped (they have not happened yet)."""
    from backtest.sandbox.package_replay import closes_to_expiry
    return [c for c in closes_to_expiry(entry_day, expiry, index, schedule) if until is None or c[1] <= until]


def run_all(alerts: list[dict], *, books: TapeBooks, until: datetime | None, settle_close: Callable, costs: dict | None,
            cfg: dict, templates: dict, schedule=None) -> list[dict]:
    """Every alert's structure through ``run_package``. ``settle_close(spot_id, day)`` -> the index's stored day close
    (package_exit.settlement_value's official closing value) or None."""
    from shared.session import IST
    rows = []
    exits_cfg = cfg.get("exits") if isinstance(cfg.get("exits"), dict) else {}
    for alert in alerts:
        pkg = package_of(alert, templates, exits_cfg)
        try:
            expiry = date.fromisoformat(str(pkg.get("expiry")))
        except ValueError:
            rows.append({"id": pkg["id"], "template": pkg.get("template"), "underlying": pkg.get("underlying"),
                         "state": NOT_FORMED, "reason": "the idea states no expiry", "label": "SIMULATED",
                         "engine": ENGINE})
            continue
        underlying = str(pkg.get("underlying") or "")
        exchange = "BSE" if pkg["legs"] and pkg["legs"][0].key.startswith(("BFO:", "BSE:")) else "NSE"
        how = px.settlement_of(underlying, expiry, exchange)
        entry_day = pkg["at"].astimezone(IST).date() if pkg.get("at") else expiry
        closes = closes_until(entry_day, expiry, how["index"], until, schedule)
        rows.append(run_package(pkg, books_at=books.books_at, closes=closes,
                                settle=lambda d, how=how: px.settlement_value(how, settle_close(how["spot"], d), None),
                                costs=costs, cfg=cfg))
    return rows


# ── the table ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _max_drawdown(nets: list[float]) -> float:
    peak = cum = dd = 0.0
    for x in nets:
        cum += x
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
    return round(dd, 2)


def summarise(rows: list[dict]) -> list[dict]:
    """One row per structure and index (template, underlying), in that order (module docstring). Money in rupees per
    lot set (one unit of the template's lots)."""
    cells: dict[tuple, list[dict]] = {}
    for r in rows:
        cells.setdefault((str(r.get("template")), str(r.get("underlying"))), []).append(r)
    out = []
    for (template, underlying), group in sorted(cells.items()):
        closed = sorted((r for r in group if r.get("outcome") in CLOSED and isinstance(r.get("net_stress"), (int, float))),
                        key=lambda r: (str(r.get("exit_day")), str(r.get("decided_at"))))
        base = [r["net"] for r in closed]
        stress = [r["net_stress"] for r in closed]
        margins = [r["margin"] for r in closed if r.get("margin")]
        rom = [r["return_on_margin"] for r in closed if r.get("return_on_margin") is not None]
        row = {"template": template, "underlying": underlying, "label": "SIMULATED", "shown": len(group),
               "not_formed": sum(1 for r in group if r.get("state") == NOT_FORMED),
               "open": sum(1 for r in group if r.get("state") == FORMED and r.get("outcome") not in CLOSED),
               "n": len(closed), "sessions": len({str(r.get("decided_at"))[:10] for r in closed}),
               "not_formed_reasons": dict(Counter(str(r.get("reason"))[:80] for r in group
                                                  if r.get("state") == NOT_FORMED).most_common(3))}
        if closed:
            row.update({"win_rate": round(sum(1 for x in stress if x > 0) / len(stress), 4),
                        "avg_net": round(statistics.fmean(base), 2), "median_net": round(statistics.median(base), 2),
                        "avg_net_stress": round(statistics.fmean(stress), 2),
                        "median_net_stress": round(statistics.median(stress), 2),
                        "total_net_stress": round(sum(stress), 2), "worst_loss": round(min(stress), 2),
                        "max_drawdown": _max_drawdown(stress),
                        "margin_used": round(statistics.fmean(margins), 2) if margins else None,
                        "margin_estimated": sum(1 for r in closed if r.get("margin_basis") == ESTIMATE),
                        "return_on_margin": round(statistics.fmean(rom), 6) if rom else None,
                        "days_held": round(statistics.fmean(r["sessions_held"] for r in closed), 2)})
        out.append(row)
    return out


def _money(x) -> str:
    return "-" if x is None else f"{x:+,.0f}"


def _plain(x) -> str:
    return "-" if x is None else f"{x:,.0f}"


def table_lines(cells: list[dict]) -> list[str]:
    """The Markdown table of ``summarise`` (stress-cost figures, rupees per lot set)."""
    head = ["| Structure | Index | Shown | Not formed | Open | Closed | Win rate | Avg net | Median net | Worst | "
            "Max DD | Margin | Return on margin | Days held |", "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for c in cells:
        pct = lambda v: "-" if v is None else f"{100 * v:.1f} %"  # noqa: E731
        head.append(f"| {c['template']} | {c['underlying']} | {c['shown']} | {c['not_formed']} | {c['open']} | {c['n']} | "
                    f"{pct(c.get('win_rate'))} | {_money(c.get('avg_net_stress'))} | {_money(c.get('median_net_stress'))} | "
                    f"{_money(c.get('worst_loss'))} | {_money(c.get('max_drawdown'))} | "
                    f"{_plain(c.get('margin_used'))} | "
                    f"{pct(c.get('return_on_margin'))} | {c.get('days_held', '-')} |")
    return head


# ── command line ──────────────────────────────────────────────────────────────────────────────────────────────────
def _no_close(_spot: str, _day: date) -> float | None:
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["replay"])
    parser.add_argument("--tapes", nargs="+", required=True, help="quote tape roots (<root>/<YYYY-MM-DD>/...)")
    parser.add_argument("--ideas", required=True, help="JSON list of Strategy idea alerts {alert_id, session, detail}")
    parser.add_argument("--from", dest="start", required=True)
    parser.add_argument("--to", dest="end", required=True)
    parser.add_argument("--out", help="Markdown report path")
    parser.add_argument("--json", help="rows and table as JSON")
    args = parser.parse_args(argv)
    import shared.session
    from backtest.core import multileg
    from option_charges import load_costs
    start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    alerts = [a for a in json.loads(Path(args.ideas).read_text(encoding="utf-8"))
              if start.isoformat() <= str(a.get("session")) <= end.isoformat()]
    sched = shared.session.load()
    until = sched.at(end, sched.close_time(end, "FO", any_day=True))
    cfg = load_config()
    books = TapeBooks(args.tapes)
    rows = run_all(alerts, books=books, until=until, settle_close=_no_close, costs=load_costs(), cfg=cfg,
                   templates=dict(multileg.load_config().get("templates") or {}), schedule=sched)
    cells = summarise(rows)
    lines = [f"# Multi-leg replay on recorded quotes, {start} to {end}", "", f"{LABEL}.", "",
             f"Strategy ideas replayed: {len(alerts)}; taped lines without depth skipped: {sum(books.no_depth.values())}.",
             "Figures after charges and the stress cost model, rupees per lot set; closes after "
             f"{until:%d %b %H:%M} not read (an unfinished structure is Open).", "", *table_lines(cells), ""]
    for c in cells:
        if c["not_formed_reasons"]:
            lines.append(f"- {c['template']} {c['underlying']} not formed: " + "; ".join(
                f"{k} ({v})" for k, v in c["not_formed_reasons"].items()))
    text = "\n".join(lines) + "\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    if args.json:
        Path(args.json).write_text(json.dumps({"cells": cells, "rows": rows}, indent=1, default=str), encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
