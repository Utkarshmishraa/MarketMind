"""The chronological portfolio simulator (MM-MVP-020 to 022). SIMULATED.

Alerts are taken in time order: a position opens at its alert minute and stays open until its exit bar has closed
(exit minute + 1). Alerts of the same minute compete; the allocation ``policy`` orders them:

* ``first``        first qualified (alert time, then the replay's order);
* ``score``        the highest qualification score (components agreeing at the trigger);
* ``net_per_risk`` the best expected net per risk, known at the alert: (T1 - entry fill) x lot - charges, over the
                   planned loss at the stop (costs and stop slippage included) - no look-ahead;
* ``liquidity``    the narrowest measured half-spread first;
* ``correlation``  the alert sharing its sector / index group and side with the fewest open positions first.

Then each alert must pass, in this order (the first failure is its refusal reason): data (an alert the execution model
could not judge is ``unjudged``, not refused; one whose recorded offers could not fill a lot is ``not_filled``), the
open-position ``cap``, ``max_per_underlying``, ``max_per_sector`` and the size: lots = floor(risk budget / planned loss of 1 lot at the stop including costs and stop slippage); 0 lots =
refused. No risk budget = 1 lot each (the matrix's view). The risk budget is a scenario input of a simulation, never a
personal limit or a gate (D-006: personal limits are advisory).

Tracked: capital deployed (entry fill x quantity: peak and the average over every F&O session minute), premium
at risk (the planned stop losses of the open positions), planned against realised loss of the stopped trades (gaps and
slippage), refusals with reasons, concurrency (minutes with k positions open) and exposure by sector, index group and
underlying. The result after costs and the one drawdown (research.metrics) come from the taken trades.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

from backtest.research import execution, metrics

POLICIES = ("first", "score", "net_per_risk", "liquidity", "correlation")


def session_minutes(day: str) -> list[datetime]:
    """Every 1-minute bar open of the F&O session of ``day`` (shared.session: the one session owner)."""
    import shared.session
    from datetime import date
    sched, d = shared.session.load(), date.fromisoformat(day)
    first, last = sched.open_time(d, "FO"), sched.last_bar_open(d, "FO")
    if first is None or last is None:
        return []
    start, end = sched.at(d, first), sched.at(d, last)
    return [start + timedelta(minutes=k) for k in range(int((end - start).total_seconds() // 60) + 1)]


@dataclass(frozen=True)
class Config:
    cap: int | None = None
    policy: str = "first"
    max_per_sector: int | None = None
    max_per_underlying: int | None = None
    risk_budget: float | None = None
    name: str = ""

    def words(self) -> str:
        parts = [f"cap {self.cap}" if self.cap else "no cap", self.policy]
        if self.max_per_underlying:
            parts.append(f"max {self.max_per_underlying} per underlying")
        if self.max_per_sector:
            parts.append(f"max {self.max_per_sector} per sector")
        parts.append(f"risk ₹{self.risk_budget:,.0f} a trade" if self.risk_budget else "1 lot each")
        return self.name or ", ".join(parts)


def _t(stamp) -> datetime:
    return stamp if isinstance(stamp, datetime) else datetime.fromisoformat(str(stamp))


def _decision(t: dict) -> datetime:
    return _t(t["fired_at"]).replace(second=0, microsecond=0)


def _release(t: dict) -> datetime:
    return _t(t["exit_at"]) + timedelta(minutes=1)


def _order(policy: str, pool: list[tuple[int, dict]], held: list[dict]) -> tuple[int, dict]:
    if policy == "first":
        return min(pool, key=lambda p: (p[1]["fired_at"], p[0]))
    if policy == "score":
        return min(pool, key=lambda p: (-(p[1].get("score") or 0), p[1]["fired_at"], p[0]))
    if policy == "net_per_risk":
        return min(pool, key=lambda p: (-(p[1]["reward_r"] if p[1].get("reward_r") is not None else float("-inf")),
                                        p[1]["fired_at"], p[0]))
    if policy == "liquidity":
        return min(pool, key=lambda p: (p[1]["half_spread"] if p[1].get("half_spread") is not None else float("inf"),
                                        p[1]["fired_at"], p[0]))
    if policy == "correlation":
        def overlap(t):
            return sum(1 for h in held if h["side"] == t["side"] and
                       (h.get("sector") == t.get("sector") or h.get("index_group") == t.get("index_group")))
        return min(pool, key=lambda p: (overlap(p[1]), p[1]["fired_at"], p[0]))
    raise ValueError(f"unknown allocation policy {policy!r}")


def simulate(trades: list[dict], days: list[str], cfg: Config, costs_of) -> dict:
    """Run ``trades`` (execution.simulate outcomes with session, fired_at, symbol, side, contract, sector, index_group,
    score) through ``cfg`` on ``days``. ``costs_of(session)`` -> the dated costs dict."""
    taken, refused, unjudged, not_filled = [], Counter(), 0, 0
    peak_open, peak_cap, peak_risk = 0, 0.0, 0.0
    cap_minutes, concurrency, minutes = 0.0, Counter(), 0
    exposure_peak = {"sector": Counter(), "index_group": Counter(), "underlying": Counter()}
    planned_stop = realised_stop = 0.0
    stopped = 0
    for day in days:
        costs = costs_of(day)
        mine = [(i, t) for i, t in enumerate(trades) if t["session"] == day]
        by_minute: dict[datetime, list] = defaultdict(list)
        for i, t in mine:
            if t["result"] == execution.UNAVAILABLE:
                unjudged += 1
                continue
            if t["result"] == execution.NO_FILL:
                not_filled += 1
                continue
            by_minute[_decision(t)].append((i, t))
        held: list[dict] = []
        day_taken: list[dict] = []
        for minute in sorted(by_minute):
            held = [h for h in held if _release(h) > minute]
            pool = list(by_minute[minute])
            while pool:
                pick = _order(cfg.policy, pool, held)
                pool.remove(pick)
                t = pick[1]
                reason = None
                if cfg.cap is not None and len(held) >= cfg.cap:
                    reason = "open-position cap"
                elif cfg.max_per_underlying and sum(1 for h in held if h["symbol"] == t["symbol"]) \
                        >= cfg.max_per_underlying:
                    reason = "underlying limit"
                elif cfg.max_per_sector and sum(1 for h in held if h.get("sector") == t.get("sector")) \
                        >= cfg.max_per_sector:
                    reason = "sector limit"
                lots = 1
                if reason is None and cfg.risk_budget:
                    one = t.get("loss_per_lot")
                    lots = int(cfg.risk_budget // one) if one and one > 0 else 0
                    if lots < 1:
                        reason = "risk budget below the loss of one lot"
                if reason:
                    refused[reason] += 1
                    continue
                if lots == 1:   # the trade's own 1-lot figures
                    net, risk = t.get("net"), t.get("loss_per_lot")
                else:
                    net = execution.net_for(t, lots, costs, t.get("contract"))
                    risk = execution.loss_for(t, lots, costs, t.get("contract"))
                pos = {**t, "lots": lots, "net": net, "risk": risk,
                       "capital": float(t["entry_fill"]) * float(t["lot"]) * lots}
                held.append(pos)
                day_taken.append(pos)
                peak_open = max(peak_open, len(held))
                peak_cap = max(peak_cap, sum(h["capital"] for h in held))
                peak_risk = max(peak_risk, sum(h["risk"] or 0.0 for h in held))
                for group, key in (("sector", "sector"), ("index_group", "index_group"), ("underlying", "symbol")):
                    counts = Counter(h.get(key) for h in held)
                    for g, n in counts.items():
                        exposure_peak[group][g] = max(exposure_peak[group][g], n)
                if t["result"] == execution.STOP and net is not None and risk is not None:
                    stopped += 1
                    planned_stop += risk
                    realised_stop += -net
        taken += day_taken
        grid = session_minutes(day)
        minutes += len(grid)
        for at in grid:
            open_now = [h for h in day_taken if _decision(h) <= at < _release(h)]
            concurrency[len(open_now)] += 1
            cap_minutes += sum(h["capital"] for h in open_now)
    s = metrics.summary(taken, days)
    return {"config": cfg.words(), "cap": cfg.cap, "policy": cfg.policy, "taken": len(taken),
            "refused": sum(refused.values()), "refused_by": dict(refused), "unjudged": unjudged, "not_filled": not_filled, **s,
            "lots": sum(t["lots"] for t in taken), "peak_open": peak_open, "peak_capital": round(peak_cap, 0),
            "avg_capital": round(cap_minutes / minutes, 0) if minutes else 0, "peak_risk": round(peak_risk, 0),
            "stopped": stopped, "planned_stop_loss": round(planned_stop, 2), "realised_stop_loss": round(realised_stop, 2),
            "concurrency": dict(sorted(concurrency.items())),
            "exposure_peak": {g: dict(c.most_common(5)) for g, c in exposure_peak.items()}, "trades": taken}


TOPS = (0, 3, 5, 8, 20)   # the upper ends of the concurrency bands: 0, 1-3, 4-5, 6-8, 9-20, then over 20


def concurrency_share(result: dict) -> str:
    """The share of session minutes with 0, 1-3, 4-5, 6-8, 9-20 and over 20 positions open, in words."""
    total = sum(result["concurrency"].values()) or 1
    out, low = [], 0
    for top in (*TOPS, None):
        n = sum(v for k, v in result["concurrency"].items() if k >= low and (top is None or k <= top))
        words = f"over {low - 1}" if top is None else (str(low) if low == top else f"{low}-{top}")
        out.append(f"{words}: {n / total * 100:.0f} %")
        low = (top or 0) + 1
    return ", ".join(out)
