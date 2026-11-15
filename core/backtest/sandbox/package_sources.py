"""T-3553 slice 2: the multi-leg packages of a replayed day, built from what that day really held, never from a file.

* **Strategy ideas** (T-3612): every ``STRATEGY_IDEA`` alert the Desk posted that session (the alerts table of the
  day's live record, read from its work copy). Decided at the alert's first fire (when the Desk showed it); legs =
  the idea's own legs (exchange:tradingsymbol, side, lots as the ratio); exit = the research template's ``exits``
  (config/multileg_research.yaml, the rule the idea was researched with).
* **Held strategies** (T-3525): every stored strategy of the owner's Tracker (strategy_instances + strategy_legs,
  from a read-only copy) whose first life event (ENTERED / PROPOSED / PAPER) fell on that IST session, not DISSOLVED.
  Decided at that event; exit = its family's template exits when the family is a research template, else held to
  expiry (HOLD_TO_EXPIRY).

**Point in time** (``checked``): every leg must be in that day's option master of its exchange
(backtest.sandbox.ports.ReplayCatalogue: the newest recorded NFO / BFO catalogue fetched on or before the session) and
not expired by the session; else the package is INCOMPLETE_LEG_DATA (NOT_LISTED_AT_SESSION, or NO_POINT_IN_TIME_MASTER
for an exchange the record holds no master of that day).
The lot is ``engine.session_lot`` (the lot NSE printed for that contract on or before the session, fo_lots.json), the
master's own lot where no file printed one; the tick is the master's, else ``scorecard.tick_of`` (labelled). A leg's
stated lot that differs is kept as ``stated_lot`` beside the point-in-time one, which is used.

Reads only; SIMULATED downstream; no Kite, no order.
"""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

from backtest.research import package_fill as pf
from shared.contracts.alert_types import STRATEGY_IDEA

IDEA, HELD = "STRATEGY_IDEA", "HELD_STRATEGY"
HOLD_TO_EXPIRY = {"target_pct": None, "target_of": None, "stop_pct": None, "time_stop_sessions": None}
NOT_LISTED, NO_MASTER = "NOT_LISTED_AT_SESSION", "NO_POINT_IN_TIME_MASTER"
FIRST_EVENTS = ("ENTERED", "PROPOSED", "PAPER")


def _when(value) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except ValueError:
        return None
    return at if at is not None and at.tzinfo is not None else None


def _ist_day(at: datetime) -> date:
    from shared.session import IST
    return at.astimezone(IST).date()


def _has(conn, table: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def _whole(value) -> int | None:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return int(n) if n >= 1 and n == int(n) else None


def idea_packages(conn, session: date, templates: dict) -> list[dict]:
    """The session's Strategy idea alerts as raw packages (module docstring)."""
    if not _has(conn, "alerts"):
        return []
    out = []
    for r in conn.execute("SELECT alert_id, first_fired_at, fired_at, detail_json FROM alerts WHERE kind=? AND session=?"
                          " ORDER BY first_fired_at, alert_id", (STRATEGY_IDEA, session.isoformat())):
        try:
            idea = (json.loads(r["detail_json"] or "{}") or {}).get("idea") or {}
        except ValueError:
            idea = {}
        name = str(idea.get("template") or "")
        legs = [{"instrument_id": f"{leg.get('exchange') or 'NFO'}:{leg.get('tradingsymbol')}", "side": leg.get("side"),
                 "ratio": _whole(leg.get("lots")), "stated_lot": leg.get("lot_size"), "type": leg.get("type"),
                 "strike": leg.get("strike")} for leg in idea.get("legs") or []]
        out.append({"id": str(r["alert_id"]), "source": IDEA, "template": name or None,
                    "label": f"Strategy idea {name.replace('_', ' ').lower()} {idea.get('underlying') or ''}".strip(),
                    "at": _when(r["first_fired_at"] or r["fired_at"]), "units": 1, "underlying": idea.get("underlying"),
                    "expiry": idea.get("expiry"), "exits": (templates.get(name) or {}).get("exits"), "legs": legs})
    return out


def held_packages(conn, session: date, templates: dict) -> list[dict]:
    """The owner's stored strategies first recorded that session as raw packages (module docstring)."""
    if not (_has(conn, "strategy_instances") and _has(conn, "strategy_legs") and _has(conn, "strategy_events")):
        return []
    out = []
    for parent in conn.execute("SELECT * FROM strategy_instances ORDER BY created_at, strategy_id"):
        sid = parent["strategy_id"]
        events = [dict(e) for e in conn.execute("SELECT type, at FROM strategy_events WHERE strategy_id=? ORDER BY at",
                                                (sid,))]
        first = next((_when(e["at"]) for e in events if e["type"] in FIRST_EVENTS), None)
        if first is None or _ist_day(first) != session or any(e["type"] == "DISSOLVED" for e in events):
            continue
        family = str(parent["family"] or "").upper()
        rows = [dict(x) for x in conn.execute("SELECT * FROM strategy_legs WHERE strategy_id=? ORDER BY seq", (sid,))]
        legs = [{"instrument_id": f"{x.get('exchange') or 'NFO'}:{x.get('tradingsymbol')}" if x.get("tradingsymbol")
                 else None, "side": x.get("transaction_side"), "ratio": _whole(x.get("quantity_ratio") or 1),
                 "stated_lot": x.get("lot_size"), "type": x.get("option_right"), "strike": x.get("strike")}
                for x in rows]
        expiries = sorted({str(x["expiry"]) for x in rows if x.get("expiry")})
        out.append({"id": str(sid), "source": HELD, "template": family if family in templates else None,
                    "label": f"Held strategy {parent['underlying'] or ''} {family.replace('_', ' ').lower()}".strip(),
                    "at": first, "units": 1, "underlying": parent["underlying"],
                    "expiry": expiries[0] if expiries else None,
                    "exits": (templates.get(family) or {}).get("exits") or HOLD_TO_EXPIRY, "legs": legs})
    return out


def master_index(rows: list[dict]) -> dict[str, dict]:
    """``"<exchange>:<tradingsymbol>"`` -> its row of the day's option masters (ReplayCatalogue.nfo + .bfo)."""
    return {f"{r.get('exchange') or 'NFO'}:{r.get('tradingsymbol')}": r for r in rows or [] if r.get("tradingsymbol")}


def _lot(row: dict, session: date, model: dict, lots) -> tuple[float, str]:
    from backtest.core import engine
    master = _whole(row.get("lot_size"))
    expiry = date.fromisoformat(str(row["expiry"])[:10])
    got = engine.session_lot(str(row.get("name") or ""), session, expiry, model, master, lots)
    if got is not None:
        return float(got[0]), str(got[1])
    return float(master or 0), f"{row.get('exchange') or 'NFO'}_MASTER"


def checked(raw: dict, session: date, master: dict[str, dict], model: dict, lots) -> dict:
    """One raw package with its point-in-time legs (module docstring): ``legs`` (PackageLeg) and ``leg_info``, or
    ``leg_gaps`` naming every leg that fails (the package is then INCOMPLETE_LEG_DATA, never priced)."""
    from backtest.research.scorecard import tick_of
    legs, info, gaps = [], [], []
    held = {k.split(":", 1)[0] for k in master}   # the exchanges whose master the record holds that day
    for leg in raw["legs"]:
        key = leg.get("instrument_id")
        side, ratio = str(leg.get("side") or "").upper(), leg.get("ratio")
        if not key or side not in pf.SIGN or not ratio:
            gaps.append({"key": key or "?", "kind": NOT_LISTED, "why": "the leg does not state its contract, side or "
                                                                       "a whole lot ratio"})
            continue
        row = master.get(key)
        if row is None:
            kind = NOT_LISTED if key.split(":", 1)[0] in held else NO_MASTER
            why = (f"not in the option master of {session}" if kind == NOT_LISTED
                   else f"no recorded {key.split(':', 1)[0]} option master for {session}")
            gaps.append({"key": key, "kind": kind, "why": why})
            continue
        try:
            expiry = date.fromisoformat(str(row.get("expiry"))[:10])
        except ValueError:
            expiry = None
        if expiry is None or expiry < session:
            gaps.append({"key": key, "kind": NOT_LISTED, "why": f"expired or undated on {session}"})
            continue
        lot, lot_basis = _lot(row, session, model, lots)
        tick, tick_basis = tick_of(row.get("tradingsymbol"), row.get("name"), _num(row.get("tick_size")))
        if lot <= 0:
            gaps.append({"key": key, "kind": NOT_LISTED, "why": "no lot size known at the session"})
            continue
        legs.append(pf.PackageLeg(key, side, int(ratio), lot, tick))
        stated = _num(leg.get("stated_lot"))
        info.append({"key": key, "type": row.get("instrument_type") or leg.get("type"), "strike": _num(row.get("strike")),
                     "expiry": expiry.isoformat(), "underlying": row.get("name"), "lot": lot, "lot_basis": lot_basis,
                     "tick": tick, "tick_basis": tick_basis,
                     **({"stated_lot": stated} if stated is not None and stated != lot else {})})
    out = {**raw, "legs": legs, "leg_info": info}
    if gaps or not legs:
        out["leg_gaps"] = gaps or [{"key": "?", "kind": NOT_LISTED, "why": "the package has no legs"}]
    elif not 1 <= len(legs) <= 4:
        out["leg_gaps"] = [{"key": "?", "kind": NOT_LISTED, "why": "1-4 legs a package"}]
    return out


def _num(value) -> float | None:
    try:
        return None if value is None or value == "" else float(value)
    except (TypeError, ValueError):
        return None


def for_day(session: date, *, live_conn=None, tracker_conn=None, master_rows: list[dict], model: dict, lots,
            templates: dict) -> list[dict]:
    """Every package of the day (ideas, then held strategies), each checked point in time. A package with no decision
    time is dropped (nothing to replay it at)."""
    raw = [*(idea_packages(live_conn, session, templates) if live_conn is not None else []),
           *(held_packages(tracker_conn, session, templates) if tracker_conn is not None else [])]
    master = master_index(master_rows)
    return [checked(p, session, master, model, lots) for p in raw if p.get("at") is not None]


def load_templates() -> dict:
    """The research templates (config/multileg_research.yaml ``templates``): the exits ideas were researched with."""
    from backtest.core import multileg
    return dict(multileg.load_config().get("templates") or {})


def read_day(session: date, data_dir: Path, live_db: Path | None, tracker_db: Path | None, work: Path) -> list[dict]:
    """``for_day`` over the stores: the live record's work copy (already a copy) and a fresh copy of the Tracker store
    (the source is only read, SQLite's backup API), the day's recorded NFO and BFO option masters and the dated lots."""
    from backtest.core import engine, load_config
    from backtest.sandbox.ports import ReplayCatalogue
    from backtest.sandbox.run_day import _repository, copy_database
    model = engine.modelled_settings(load_config())
    catalogue = ReplayCatalogue(data_dir, session)
    common = {"master_rows": [*catalogue.nfo(), *catalogue.bfo()], "model": model,
              "lots": engine.model_lots(model), "templates": load_templates()}
    tracker_copy = None
    if tracker_db is not None and Path(tracker_db).is_file():
        tracker_copy = Path(work) / "tracker_work.sqlite3"
        tracker_copy.unlink(missing_ok=True)
        copy_database(Path(tracker_db), tracker_copy)
    from contextlib import ExitStack
    with ExitStack() as stack:
        live = stack.enter_context(_repository(live_db).connect()) if live_db is not None else None
        tracker = stack.enter_context(_repository(tracker_copy).connect()) if tracker_copy is not None else None
        return for_day(session, live_conn=live, tracker_conn=tracker, **common)
