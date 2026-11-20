"""T-3517 (owner 15 Nov 2026): the portfolio stress report on top of the T-3528 portfolio risk read. INFORMATION ONLY
(D-006): nothing here gates, approves, sizes, blocks or alerts, and nothing places, modifies or cancels an order.

Pure helpers over the read's own parts (trades.portfolio_risk.assess calls them):

* ``move_rows``: what all open legs change together for each index move of the stress grid (the reference index moves
  m %, the others by their 60-session beta; where a beta is unknown, every underlying by the same m %, said so), at the
  IV now and with each IV shift;
* ``drivers``: which open legs make the worst concurrent change (each leg alone repriced at its underlying's move in
  that scenario; Black-Scholes values add, so the legs sum to the book's change);
* ``margin_after``: margin now (Kite's basket calculation, summed over accounts) against the funds needed after the
  worst move. Kite's calculator prices only the market now, so the margin AT the moved price is unknown, never guessed;
  the funds needed are margin now plus the modelled loss, labelled MODELLED;
* ``events``: the scheduled events before each underlying's nearest expiry with their modelled gap (shared.contracts
  .event_risk over the ideas event read). A read that failed is said unavailable, never "no event".

Unknown inputs stay unknown (None with the reason), never 0.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from shared.contracts import event_risk as er
from shared.contracts import strategy_math as sm
from shared.contracts.kite_names import is_index, short_contract
from shared.contracts.kite_session import account_meta
from trades.personal_rules import _fmt_rupees

MARGIN_AFTER_UNKNOWN = ("Kite's margin calculator prices the market now only: the margin at the moved price is not "
                        "modelled")


def _key(move: float) -> float:
    return round(float(move), 6)


def move_rows(stress: dict, moves: list[float], shifts: list[float]) -> list[dict]:
    """One row per index move: the book's change at the IV now and at each IV shift (correlated, else together)."""
    by = {(s["kind"], _key(s["move_pct"]), _key(s["iv_shift_points"])): s["change"]
          for s in stress.get("scenarios") or []}
    rows = []
    for m in moves:
        corr = by.get(("correlated", _key(m), 0.0))
        kind = "correlated" if corr is not None else "together"
        rows.append({"move_pct": m, "basis": "the others by their beta" if kind == "correlated" else
                     "every underlying by the same %", "change": by.get((kind, _key(m), 0.0)),
                     "iv": [{"iv_shift_points": sh, "change": by.get((kind, _key(m), _key(sh)))}
                            for sh in shifts if sh]})
    return rows


def _move_of(scenario: dict, beta: dict) -> tuple[float | None, float, bool]:
    """(the underlying's move %, IV shift, after one session) in one combined scenario."""
    if scenario["kind"] == "gap":
        gb = beta["gap"]["beta"]
        return (None if gb is None else gb * scenario["gap_pct"]), 0.0, True
    shift = float(scenario.get("iv_shift_points") or 0.0)
    if scenario["kind"] == "correlated":
        return (None if beta["beta"] is None else beta["beta"] * scenario["move_pct"]), shift, False
    return float(scenario["move_pct"]), shift, False


def drivers(unders: dict[str, dict], by_id: dict[str, dict], betas: dict[str, dict], scenario: dict | None,
            now: datetime, *, cfg: dict, schedule=None) -> list[dict]:
    """Each open leg's change in the worst scenario, the biggest loss first. Empty when there is no worst scenario."""
    if not scenario:
        return []
    out = []
    for leg_id, v in by_id.items():
        row = unders.get(v["underlying"]) or {}
        if "_quote" not in row:
            continue
        move, shift, gap = _move_of(scenario, betas[v["underlying"]])
        if move is None:
            continue
        got = sm.stress([v["leg"]], row["_quote"], now, index=is_index(v["underlying"]), underlying_kind=row["_kind"],
                        moves_pct=[] if gap else [move], iv_shifts_points=[shift] if shift else [],
                        gaps_pct=[move] if gap else [], schedule=schedule, cfg=cfg)
        if got.get("unavailable"):
            continue
        if gap:
            change = next(g["change"] for g in got["gaps"] if _key(g["gap_pct"]) == _key(move))
        else:
            change = next(g["change"] for g in got["grid"] if _key(g["move_pct"]) == _key(move)
                          and _key(g["iv_shift_points"]) == _key(shift))
        out.append({"id": leg_id, "name": v["name"], "underlying": v["underlying"], "move_pct": round(move, 4),
                    "change": round(change, 2)})
    return sorted(out, key=lambda d: d["change"])


def margin_after(margins: dict[str, dict], worst: dict | None) -> dict:
    """Margin now (all accounts) against the funds needed after the worst move; unknown stays unknown.
    T-3811 (live 19 Nov, Account A: "margin now not read (primary: ...)"): an account whose margin is not read is
    named by its served name (the block's ``account``, kite_session.account_meta), never by its internal id."""
    blocks = list(margins.values())
    who = lambda acc, m: (m.get("account") or {}).get("label") or account_meta(acc)["label"]   # noqa: E731
    not_ok = [f"{who(acc, m)}: {m.get('reason') or m.get('state') or 'not read'}" for acc, m in margins.items()
              if m.get("state") != "ok" or m.get("margin") is None]
    now = None if not blocks or not_ok else round(sum(float(m["margin"]) for m in blocks), 2)
    loss = None if worst is None else float(worst["loss"])
    return {"label": "MODELLED", "now": now,
            "now_reason": None if now is not None else ("; ".join(not_ok) or "no open leg"),
            "after_move": None, "after_reason": MARGIN_AFTER_UNKNOWN,
            "worst_loss": loss, "funds_needed": None if now is None or loss is None else round(now + loss, 2),
            "basis": "margin now plus the worst modelled loss (a loss comes out of your funds); " + sm.MARGIN_NOTE}


def _opened(pos: dict) -> datetime | None:
    try:
        value = pos.get("opened_at") or pos.get("first_seen")
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except ValueError:
        return None


def events(unders: dict[str, dict], by_id: dict[str, dict], inputs: dict | None, now: datetime, *, cfg: dict,
           schedule=None) -> list[dict]:
    """Per underlying: the event context from now to its legs' nearest expiry (shared.contracts.event_risk)."""
    out = []
    for root, row in unders.items():
        legs = [v for v in by_id.values() if v["underlying"] == root]
        expiries = [v["leg"].expiry for v in legs if v["leg"].expiry is not None]
        expiry: date | None = min(expiries) if expiries else None
        if inputs is None:
            mine = {"reason": "the event read is not connected"}
        else:
            mine = (inputs.get("symbols") or {}).get(root) or {
                "reason": inputs.get("reason") or f"no event read for {root}"}
        opened = [t for t in (_opened(v["pos"]) for v in legs) if t is not None]
        ctx = er.context(what=f"{root} book", underlying=root, legs=row.get("_legs") or [v["leg"] for v in legs],
                         quote=row.get("_quote"), now=now, index=is_index(root),
                         entry_at=min(opened) if opened else None, expiry=expiry, inputs=mine, cfg=cfg, schedule=schedule,
                         iv_now=er.near_atm_iv(row.get("_marked")))
        out.append({"underlying": root, "expiry": expiry.isoformat() if expiry else None, "state": ctx["state"],
                    "reason": ctx["reason"], "scheduled": [{"line": s["line"], "date": s.get("date"),
                                                            "gap_pct": s["gap_pct"], "gap_basis": s["gap_basis"],
                                                            "scenario": s["scenario"]} for s in ctx["scheduled"]],
                    "lines": ctx["lines"], "unread": ctx.get("unread") or []})
    return out


def lines(view: dict) -> list[dict]:
    """The stress report's plain lines (merged with the portfolio risk lines, ranked act / watch / info there)."""
    found: list[dict] = []
    drv = view.get("drivers") or []
    worst = (view.get("stress") or {}).get("worst")
    losing = [d for d in drv if d["change"] < 0]
    if worst and losing:
        top = losing[0]
        found.append({"rank": "watch", "text": f"Worst case driven most by {short_contract(top['name'])} "
                                               f"({_fmt_rupees(top['change'])} of {_fmt_rupees(worst['change'])})"})
    margin = view.get("margin_after") or {}
    if margin.get("funds_needed") is not None:
        found.append({"rank": "info", "text": f"Margin now {_fmt_rupees(margin['now'], signed=False)}; after the worst "
                                              f"move about {_fmt_rupees(margin['funds_needed'], signed=False)} needed "
                                              "(margin now plus its loss; the new margin itself is not modelled)"})
    elif margin.get("now_reason") and view.get("margin"):
        found.append({"rank": "info", "text": f"Margin after the move unknown: margin now not read "
                                              f"({margin['now_reason']})"})
    for ev in view.get("events") or []:
        if ev["state"] != "ok":
            found.append({"rank": "watch", "text": f"Events before {ev['underlying']} expiry unknown: {ev['reason']}"})
            continue
        for s in ev["scheduled"]:
            found.append({"rank": "watch", "text": f"{ev['underlying']}: {s['line']}"})
        if not ev["scheduled"] and ev["lines"]:
            found.append({"rank": "info", "text": f"{ev['underlying']}: {ev['lines'][0]}"})
    return found


def report(view: dict, unders: dict[str, dict], by_id: dict[str, dict], betas: dict[str, dict], now: datetime, *,
           moves: list[float], shifts: list[float], event_inputs: dict | None, cfg: dict,
           schedule=None) -> dict[str, Any]:
    """The stress report parts added to the portfolio risk view."""
    worst = (view.get("stress") or {}).get("worst")
    return {"moves": move_rows(view["stress"], moves, shifts),
            "drivers": drivers(unders, by_id, betas, (worst or {}).get("scenario"), now, cfg=cfg, schedule=schedule),
            "margin_after": margin_after(view.get("margin") or {}, worst),
            "events": events(unders, by_id, event_inputs, now, cfg=cfg, schedule=schedule)}
