"""Paper capital scenarios (owner, 19 Nov 2026): what the stored paper ledger would have made on 1, 2, 3, 4 and 5 lakh.

PAPER / SIMULATED, decision support only: nothing here approves, sizes, blocks or places a trade; no alert, gate or order
reads it (D-006). It replays the ledger's own priced rows (ideas/paper_ledger.py: one lot per idea at the card's entry,
stop and targets, after the paper cost basis of that session, slippage included) in time order on a capital:

* position size, fixed-fraction risk: risk budget = risk_per_trade_pct of the capital; one lot risks stop distance x lot
  size; lots = floor(budget / risk of one lot), minimum 0 (an idea whose one lot risks more than the budget is not taken:
  NOT_AFFORDABLE_RISK). A stock (cash) paper trade is sized in whole shares the same way;
* cash: premium x lot size of what is taken must fit the cash not already in open positions (NOT_AFFORDABLE_CASH);
* heat cap: the open risk of all taken positions stays at or under heat_cap_pct of the capital (HEAT_CAP);
* daily loss limit: once the booked loss of an IST day reaches daily_loss_limit_pct, no new entry that day (DAILY_LOSS_LIMIT);
* overlapping ideas compete: entries go in entry-time order, a position frees its cash and risk at its exit time.
The same replay also runs as "one lot per idea" (the lot, whatever it risks, when the cash is there; no risk rules) so the
owner sees what buying one lot of everything would have done.

Per-lot rupees are scaled by the lots taken (costs are inside them; the flat per-order brokerage scales too, a small
overstatement of cost, never a flattering one). Rows with no rupee figure (still open, written options whose margin is not
recorded, unpriced stocks) are counted and named, never guessed. Lot sizes are the ones recorded on each ledger row (the
Kite contract facts of that day, R-068); the dated NSE lots file cross-checks the instrument table.

The values (config/paper_capital.yaml) are an owner choice (capitals, risk per trade) and UNCALIBRATED (heat cap, daily
loss limit): they are shown with the result.
"""
from __future__ import annotations

import heapq
import re
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

from config_cache import load_yaml   # one parse per file content: a card's sizing reads the settings on every list refresh
from ideas import clock as clk
from ideas.paper_ledger import LABEL, LIVE, PaperLedger, equity_notional, equity_quantity
from ideas.paper_scores import catalogue_lot   # the one ideas module allowed to read the backtest package (owners.yaml, T-3004)
from shared.contracts.money import rupees
from shared.contracts.numeric import to_float

SCHEMA = "paper_capital/1"
CONFIG_FILE = Path(__file__).resolve().parents[1] / "config" / "paper_capital.yaml"
STRICT, ONE_LOT = "RISK_BUDGET", "ONE_LOT"

STILL_OPEN = "STILL_OPEN"
NOT_PRICED = "NOT_PRICED"
NO_STOP_DISTANCE = "NO_STOP_DISTANCE"
WRITTEN_NOT_MODELLED = "WRITTEN_NOT_MODELLED"
LOT_SIZE_UNKNOWN = "LOT_SIZE_UNKNOWN"
NOT_AFFORDABLE_RISK = "NOT_AFFORDABLE_RISK"
NOT_AFFORDABLE_CASH = "NOT_AFFORDABLE_CASH"
HEAT_CAP = "HEAT_CAP"
DAILY_LOSS_LIMIT = "DAILY_LOSS_LIMIT"
REASONS = {
    STILL_OPEN: "still open: no result yet",
    NOT_PRICED: "no rupee figure after costs",
    NO_STOP_DISTANCE: "no valid stop distance",
    WRITTEN_NOT_MODELLED: "written option: margin not recorded",
    LOT_SIZE_UNKNOWN: "lot size not known",
    NOT_AFFORDABLE_RISK: "not affordable: one lot risks more than the risk budget",
    NOT_AFFORDABLE_CASH: "not affordable: one lot costs more than the free cash",
    HEAT_CAP: "heat cap: too much risk already open",
    DAILY_LOSS_LIMIT: "daily loss limit reached",
}
SHARES = re.compile(r"(\d+) shares")
SESSION_NOTE = ("PAPER / SIMULATED: the stored paper ledger replayed on this capital, in time order, one lot per idea scaled "
                "by the lots the rules allow. Costs and the measured slippage are inside every per-lot figure. Not an order, "
                "not a promise: a short history of one rising-and-falling market.")


def settings(path: Path = CONFIG_FILE) -> dict:
    """config/paper_capital.yaml ``paper_capital``; a missing or invalid value raises (never a silent default)."""
    cfg = (load_yaml(path) or {}).get("paper_capital") or {}
    scenarios = [float(x) for x in cfg.get("scenarios_rupees") or []]
    if not scenarios or any(x <= 0 for x in scenarios):
        raise ValueError("paper_capital.scenarios_rupees must list capitals above 0")
    out = {"scenarios_rupees": scenarios, "default_rupees": float(cfg.get("default_rupees") or scenarios[0])}
    for key in ("risk_per_trade_pct", "heat_cap_pct", "daily_loss_limit_pct", "sessions", "month_sessions"):
        value = to_float(cfg.get(key))
        if value is None or value <= 0:
            raise ValueError(f"paper_capital.{key} is missing or not above 0")
        out[key] = value
    if out["risk_per_trade_pct"] > 1:
        raise ValueError("paper_capital.risk_per_trade_pct above 1 % is refused (the owner's range is 0.25-0.5 %)")
    return out


def risk_budget_rupees(capital: float, cfg: dict) -> float:
    """The most one trade may risk on ``capital``: risk_per_trade_pct of it (the replay's and the card's one budget)."""
    return capital * cfg["risk_per_trade_pct"] / 100


def lots_by_risk(budget: float, risk_per_lot: float) -> int:
    """Whole lots whose stop risk fits the budget (minimum 0): floor(budget / risk of one lot). The one sizing formula."""
    return int(budget // risk_per_lot)


def lots_by_cash(cash: float, cost_per_lot: float) -> int:
    """Whole lots the cash pays for (minimum 0)."""
    return int(cash // cost_per_lot)


def _capital_words(capital: float) -> str:
    return f"{capital / 100000:g} lakh" if capital >= 100000 and capital % 10000 == 0 else rupees(capital)


CARD_LABEL = ("SIMULATED / UNCALIBRATED: the paper capital of the owner's choice (config/paper_capital.yaml) and its risk per "
              "trade; a fact about this card, never advice, an approval or an order")


def card_sizing(risk_per_lot, cost_per_lot, *, unit: str = "lot", cfg: dict | None = None, capital: float | None = None) -> dict | None:
    """What the paper capital would do with ONE card: the lots its risk budget allows at the stop and whether the capital pays
    for them, from the same functions as the replay (risk_budget_rupees, lots_by_risk, lots_by_cash; no second formula).

    ``risk_per_lot``: the rupees one lot (or share) risks at the stop (stop distance x lot size); ``cost_per_lot``: what it
    costs to buy (premium x lot size). None when the risk is not a positive number. Pure; PAPER / SIMULATED, advisory (D-006)."""
    risk, cost = to_float(risk_per_lot), to_float(cost_per_lot)
    if risk is None or risk <= 0:
        return None
    cfg = cfg or settings()
    capital = float(capital if capital is not None else cfg["default_rupees"])
    budget = risk_budget_rupees(capital, cfg)
    by_risk = lots_by_risk(budget, risk)
    by_cash = lots_by_cash(capital, cost) if cost is not None and cost > 0 else None
    lots = by_risk if by_cash is None else min(by_risk, by_cash)
    pct = cfg["risk_per_trade_pct"]
    need = max(risk / (pct / 100), cost or 0.0)   # the capital whose risk budget pays for one lot (and whose cash buys it)
    who = _capital_words(capital)
    if lots >= 1:
        status = "FITS"
        text = (f"One {unit} risks {rupees(risk)} at the stop; at {who} and {pct:g} % risk that is {lots} {unit}{'' if lots == 1 else 's'}"
                f"{' (the capital pays for fewer than the risk allows)' if by_cash is not None and by_cash < by_risk else ''}.")
    else:
        status = NOT_AFFORDABLE_CASH if by_risk >= 1 else NOT_AFFORDABLE_RISK
        text = f"One {unit} risks {rupees(risk)} at the stop; not affordable at {who}: needs about {rupees(round(need, -3) if need >= 10000 else need)}."
    return {"label": CARD_LABEL, "basis": "PAPER", "simulated": True, "calibration": "UNCALIBRATED", "status": status,
            "capital_rupees": capital, "risk_per_trade_pct": pct, "risk_budget_rupees": round(budget, 2),
            "risk_per_lot": round(risk, 2), "cost_per_lot": None if cost is None else round(cost, 2), "unit": unit,
            "lots_by_risk": by_risk, "lots_by_cash": by_cash, "lots": lots, "needs_about_rupees": round(need, 2),
            "text": text}


def _unit(row: dict) -> dict | None:
    """The sizing unit of one priced ledger row: a lot of an option, a share of a stock. None: no lot size / quantity."""
    entry = to_float(row.get("entry_fill"))
    risk_points = to_float(row.get("risk_points"))
    net = to_float(row.get("net_rupees_1_lot"))
    if entry is None or entry <= 0 or not risk_points or risk_points <= 0 or net is None:
        return None
    if row.get("kind") == "EQUITY":
        match = SHARES.search(str(row.get("cost_basis") or ""))
        qty = int(match.group(1)) if match else equity_quantity(entry, equity_notional())
        if not qty:
            return None
        return {"size": 1, "ledger_units": qty, "name": "shares", "cost": entry, "risk": risk_points, "net": net / qty,
                "ledger_cost": entry * qty}
    lot = to_float(row.get("lot_size"))
    if not lot or lot <= 0:
        return None
    return {"size": 1, "ledger_units": 1, "name": "lots", "cost": entry * lot, "risk": risk_points * lot, "net": net,
            "ledger_cost": entry * lot}


def _classify(row: dict) -> tuple[dict | None, str | None]:
    """(sized row, None) for a row the replay can size, else (None, reason it is counted but not replayed)."""
    if row.get("status") != "CLOSED":
        return None, STILL_OPEN
    if str(row.get("side") or "BUY").upper() != "BUY":
        return None, WRITTEN_NOT_MODELLED
    if to_float(row.get("net_rupees_1_lot")) is None:
        return None, NOT_PRICED
    if to_float(row.get("entry_fill")) is None or not to_float(row.get("risk_points")):
        return None, NO_STOP_DISTANCE
    entered, left = clk.parse_aware(row.get("entry_at")), clk.parse_aware(row.get("exit_at"))
    if entered is None or left is None or left < entered:
        return None, NOT_PRICED
    unit = _unit(row)
    if unit is None:
        return None, LOT_SIZE_UNKNOWN
    return {**unit, "at": entered, "out": left, "id": str(row.get("idea_id")), "family": row.get("family") or "UNKNOWN",
            "symbol": row.get("symbol"), "kind": row.get("kind"), "session": row.get("session")}, None


def _ist_day(moment) -> str:
    return moment.astimezone(clk.IST).date().isoformat()


def _drawdown(path: list[float], start: float) -> float:
    peak, worst = start, 0.0
    for value in path:
        peak = max(peak, value)
        if peak > 0:
            worst = max(worst, (peak - value) / peak)
    return round(worst * 100, 2)


def _stats(capital: float, taken: list[dict], skipped: Counter, ideas: int, path_events: list[tuple]) -> dict:
    """One block: ideas, taken, skipped by reason, lots, net rupees, return, max drawdown, worst day. ``path_events`` are
    (exit time, rupees) of this block's taken positions."""
    events = sorted(path_events, key=lambda e: e[0])
    value, path, days = capital, [], defaultdict(float)
    for at, rupees in events:
        value += rupees
        path.append(value)
        days[_ist_day(at)] += rupees
    net = sum(r for _, r in events)
    positive = sum(pnl for _, pnl in events if pnl > 0)
    negative = -sum(pnl for _, pnl in events if pnl < 0)
    worst = min(days.items(), key=lambda kv: kv[1]) if days else None
    return {"ideas": ideas, "taken": len(taken), "skipped": dict(sorted(skipped.items())),
            "skipped_total": sum(skipped.values()),
            "lots": sum(t["lots"] for t in taken if t["name"] == "lots"),
            "shares": sum(t["lots"] for t in taken if t["name"] == "shares"),
            "net_rupees": round(net, 2), "return_pct": round(net / capital * 100, 2),
            "profit_factor": round(positive / negative, 4) if negative else None,
            "max_drawdown_pct": _drawdown(path, capital),
            "worst_day": ({"session": worst[0], "rupees": round(worst[1], 2), "pct": round(worst[1] / capital * 100, 2)}
                          if worst and worst[1] < 0 else None),
            "wins": sum(1 for _, r in events if r > 0)}


def replay(rows: list[dict], capital: float, cfg: dict, rule: str = STRICT) -> dict:
    """The rows of the window replayed on ``capital`` under ``rule`` (RISK_BUDGET or ONE_LOT). Pure: no clock, no I/O."""
    budget = risk_budget_rupees(capital, cfg)
    heat_cap = capital * cfg["heat_cap_pct"] / 100
    day_limit = capital * cfg["daily_loss_limit_pct"] / 100
    sized, counted = [], []
    for row in rows:
        unit, reason = _classify(row)
        (sized if unit else counted).append(unit or (row, reason))
    sized.sort(key=lambda u: (u["at"], u["id"]))
    skips: dict[str, Counter] = defaultdict(Counter)
    ideas: Counter = Counter()
    taken: dict[str, list[dict]] = defaultdict(list)
    events: dict[str, list[tuple]] = defaultdict(list)
    for row, reason in counted:
        family = row.get("family") or "UNKNOWN"
        ideas[family] += 1
        skips[family][reason] += 1
    realised = open_cost = open_risk = 0.0
    day_pnl: dict[str, float] = defaultdict(float)
    heap: list[tuple] = []

    def release(until=None) -> None:
        nonlocal realised, open_cost, open_risk
        while heap and (until is None or heap[0][0] <= until):
            at, _seq, pos = heapq.heappop(heap)
            pnl = pos["net"] * pos["lots"]
            realised += pnl
            open_cost -= pos["cost"] * pos["lots"]
            open_risk -= pos["risk"] * pos["lots"]
            day_pnl[_ist_day(at)] += pnl
            events[pos["family"]].append((at, pnl))

    for seq, u in enumerate(sized):
        family = u["family"]
        ideas[family] += 1
        release(u["at"])
        cash = capital + realised - open_cost
        if rule == STRICT and day_pnl[_ist_day(u["at"])] <= -day_limit:
            skips[family][DAILY_LOSS_LIMIT] += 1
            continue
        if rule == STRICT:
            lots = lots_by_risk(budget, u["risk"])
            if lots < 1:
                skips[family][NOT_AFFORDABLE_RISK] += 1
                continue
        else:
            lots = u["ledger_units"] if u["name"] == "shares" else 1
        fit = lots_by_cash(cash, u["cost"])
        if fit < 1:
            skips[family][NOT_AFFORDABLE_CASH] += 1
            continue
        lots = min(lots, fit)
        if rule == STRICT:
            room = int(max(heat_cap - open_risk, 0) // u["risk"])
            if room < 1:
                skips[family][HEAT_CAP] += 1
                continue
            lots = min(lots, room)
        pos = {**u, "lots": lots}
        taken[family].append(pos)
        open_cost += u["cost"] * lots
        open_risk += u["risk"] * lots
        heapq.heappush(heap, (u["out"], seq, pos))
    release()
    families = []
    every = sorted(set(ideas) | set(taken))
    for family in every:
        block = _stats(capital, taken[family], skips[family], ideas[family], events[family])
        families.append({"family": family, **block})
    families.sort(key=lambda f: (-f["net_rupees"], f["family"]))
    all_taken = [t for fam in taken.values() for t in fam]
    all_skips = sum((c for c in skips.values()), Counter())
    total = _stats(capital, all_taken, all_skips, sum(ideas.values()), [e for ev in events.values() for e in ev])
    return {"rule": rule, "total": total, "families": families}


def window(conn, sessions: int) -> tuple[list[str], list[dict]]:
    """(the newest ``sessions`` sessions that hold LIVE ledger rows, their LIVE rows), read only."""
    names = [r[0] for r in conn.execute("SELECT DISTINCT session FROM paper_ledger WHERE provenance = ? ORDER BY session DESC "
                                        "LIMIT ?", (LIVE, int(sessions)))]
    if not names:
        return [], []
    marks = ",".join("?" for _ in names)
    cur = conn.execute(f"SELECT * FROM paper_ledger WHERE provenance = ? AND session IN ({marks}) ORDER BY session, entry_at, "
                       "idea_id", (LIVE, *names))
    return sorted(names), [dict(r) for r in cur]


def instruments(rows: list[dict], capitals: list[float], cfg: dict, limit: int = 30) -> list[dict]:
    """Per underlying (option BUY ideas with a figure): the lot, what one lot costs and risks (medians), the capital where
    one lot fits the risk budget, and for each capital how many of its ideas pass the size test (one lot within the risk
    budget and the cash). Facts from the ledger rows; the lot is the recorded contract lot, cross-checked."""
    by: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        unit, _ = _classify(row)
        if unit and unit["name"] == "lots":
            by[str(unit["symbol"])].append({**unit, "recorded_lot": to_float(row.get("lot_size"))})
    pct = cfg["risk_per_trade_pct"] / 100
    out = []
    for symbol, items in by.items():
        risks, costs = [u["risk"] for u in items], [u["cost"] for u in items]
        latest = max(items, key=lambda u: u["at"])
        cat, source = catalogue_lot(symbol, latest["session"])
        out.append({"symbol": symbol, "ideas": len(items), "lot_size": latest["recorded_lot"],
                    "catalogue_lot": cat, "catalogue_source": source,
                    "lot_check": None if cat is None else ("same" if cat == latest["recorded_lot"] else "differs"),
                    "one_lot_cost_rupees": round(median(costs)), "one_lot_risk_rupees": round(median(risks)),
                    "capital_for_one_lot_rupees": round(median(risks) / pct),
                    "net_rupees_1_lot": round(sum(u["net"] for u in items), 2),
                    "pass_by_capital": {str(int(c)): sum(1 for u in items if u["risk"] <= c * pct and u["cost"] <= c)
                                        for c in capitals}})
    out.sort(key=lambda r: (-r["ideas"], r["symbol"]))
    return out[:limit]


def family_names(families: list[str]) -> dict[str, str]:
    """{family: plain name}: the family register's labels and the My strategy setups' names, else the name derived from the
    id (never a bare register id on screen). A file that cannot be read gives none of its names."""
    from ideas.ideas.paper_today import derived_name
    names: dict[str, str] = {}
    try:
        from ideas import family_evidence   # not the Desk view: that would pull the market client into the engine path
        names.update({f: str(v["label"]) for f, v in family_evidence.load_basis()["families"].items()
                      if isinstance(v, dict) and v.get("label")})
        from ideas.ideas import my_strategies
        names.update({s.family: s.name for s in my_strategies.parse_file().strategies if s.name})
    except Exception:   # an unreadable file: its families take the derived name
        pass
    return {f: names.get(f) or derived_name(f) for f in families}


def _pullback_shortlist(rows: list[dict], limit: int) -> list[dict]:
    """Choose recorded candidates by entry time before the replay inspects their outcomes."""
    by_session = defaultdict(list)
    for row in rows:
        if (row.get("kind"), row.get("family"), row.get("regime_label"), row.get("side")) != (
            "EQUITY", "PULLBACK", "TREND_UP", "BUY"
        ):
            continue
        entered = clk.parse_aware(row.get("entry_at"))
        if entered is not None:
            by_session[row["session"]].append((entered, str(row["idea_id"]), row))
    return [row for candidates in by_session.values()
            for _, _, row in sorted(candidates, key=lambda item: item[:2])[:limit]]


def view(ledger: PaperLedger, capital: float | None = None) -> dict:
    """GET /api/ideas/paper-capital body: the chosen capital in full (families, reasons) and the table of every scenario."""
    cfg = settings()
    capital = float(capital if capital is not None else cfg["default_rupees"])
    base = {"schema": SCHEMA, "label": LABEL, "basis": "PAPER", "simulated": True, "decision_support_only": True,
            "orders": "none: a paper replay never places, modifies or cancels an order", "note": SESSION_NOTE,
            "reasons": REASONS}
    if not ledger.exists():
        return {**base, "status": "UNAVAILABLE", "reason": "the paper ledger has not been built yet (nightly batch job paper_ledger)"}
    with ledger.read() as conn:
        names, rows = window(conn, int(cfg["sessions"]))
    if not rows:
        return {**base, "status": "UNAVAILABLE", "reason": "the paper ledger holds no live rows yet"}
    capitals = cfg["scenarios_rupees"]
    chosen = replay(rows, capital, cfg)
    candidate_limit = 3
    pullback = replay(_pullback_shortlist(rows, candidate_limit), capital, cfg)["total"]
    month = cfg["month_sessions"] / len(names)
    table, chosen_one = [], None
    for c in capitals:
        strict, one = (chosen if c == capital else replay(rows, c, cfg)), replay(rows, c, cfg, ONE_LOT)
        chosen_one = one if c == capital else chosen_one
        t, o = strict["total"], one["total"]
        table.append({"capital_rupees": c, "risk_budget_rupees": round(c * cfg["risk_per_trade_pct"] / 100, 2),
                      "risk_budget": {**t, "net_rupees_per_month": round(t["net_rupees"] * month, 2),
                                      "taken_per_session": round(t["taken"] / len(names), 2)},
                      "one_lot_each": {**o, "net_rupees_per_month": round(o["net_rupees"] * month, 2),
                                       "taken_per_session": round(o["taken"] / len(names), 2)}})
    return {**base, "status": "OK", "capital_rupees": capital,
            "rules": {"risk_per_trade_pct": cfg["risk_per_trade_pct"], "risk_budget_rupees": round(capital * cfg["risk_per_trade_pct"] / 100, 2),
                      "heat_cap_pct": cfg["heat_cap_pct"], "daily_loss_limit_pct": cfg["daily_loss_limit_pct"],
                      "heat_and_daily_limit_status": "UNCALIBRATED: no exchange, SEBI or broker source sets them; advisory, never a gate",
                      "risk_per_trade_status": "owner choice (0.25-0.5 %, settings registry ops.backtest_sizing)",
                      "sizing": "lots = floor(risk budget / (stop distance x lot size)), minimum 0; stocks in whole shares",
                      "order": "ideas are taken in entry-time order and compete for cash and open risk"},
            "sessions": {"from": names[0], "to": names[-1], "count": len(names)},
            "total": chosen["total"], "families": chosen["families"],
            "pullback_comparison": {
                "status": "EXPLORATORY",
                "method": "First rising-market equity pullback candidates per session by recorded entry time",
                "max_candidates_per_session": candidate_limit,
                "baseline": chosen["total"], "shortlist": pullback,
                "limitations": ("Previously examined paper rows. Simulated entries can precede alerts, so these figures do not "
                                "measure results you could execute after an alert. The replay skips still-open positions and "
                                "drawdown uses booked exits."),
            },
            "family_names": family_names([f["family"] for f in chosen["families"]]),
            "one_lot_each": (chosen_one or replay(rows, capital, cfg, ONE_LOT))["total"],   # T-4260: not replayed twice
            "scenarios": table, "scenario_rupees": capitals,
            "instruments": instruments(rows, capitals, cfg),
            "slippage": "the paper cost basis of each session (config/paper_ledger.yaml cost_bases: measured friction table, "
                        "stop overrun, index market-order excess), already inside every per-lot figure"}
