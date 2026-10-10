"""Rank the universe's setups at a session close into top BUY / SELL opportunities (pure, no I/O)."""
from __future__ import annotations

from bisect import bisect_left
from datetime import date, timedelta
from typing import Callable

from orchestrator.ideas.equity import DailyContext, find_setups, flash_levels
from orchestrator.ideas.lifecycle import HORIZONS
from orchestrator.ideas.options import Contract, choose_contract
from orchestrator.ideas.simulate import contract_payload


def next_weekday(day: date) -> date:
    following = day + timedelta(days=1)
    while following.weekday() >= 5:
        following += timedelta(days=1)
    return following


def rank_universe(contexts: dict[str, DailyContext], members: dict[str, dict], params: dict,
                  contracts_for: Callable[[str], list[Contract]]) -> dict:
    returns = sorted(c.ret20 for c in contexts.values() if c.ret20 is not None)

    def percentile(value: float | None) -> float:
        if value is None or not returns:
            return 0.5
        return bisect_left(returns, value) / max(len(returns) - 1, 1)

    candidates = []
    for symbol, ctx in contexts.items():
        for setup in find_setups(ctx, params):
            rs = percentile(ctx.ret20)
            score = round(0.85 * setup.score + 15 * (rs if setup.side == "BUY" else 1 - rs), 1)
            target, stop = flash_levels(setup.side, setup.trigger, ctx, params)
            contracts = contracts_for(symbol)
            contract = (choose_contract(contracts, setup.trigger, "CE" if setup.side == "BUY" else "PE",
                                        next_weekday(ctx.session), params) if contracts else None)
            member = members.get(symbol, {})
            candidates.append({
                "symbol": symbol, "company": member.get("company"), "industry": member.get("industry"),
                "side": setup.side, "family": setup.family, "status": "APPROACHING", "as_of": ctx.session.isoformat(),
                "close": round(ctx.close, 2), "trigger": setup.trigger,
                "distance_pct": round(abs(setup.trigger - ctx.close) / ctx.close * 100, 2),
                "distance_atr": setup.distance_atr, "score": score, "relative_strength_pct": round(rs * 100),
                "volume_ratio": round(ctx.volume_ratio, 2) if ctx.volume_ratio else None,
                "rsi": round(ctx.rsi, 1) if ctx.rsi is not None else None,
                "reasons": list(setup.reasons), "horizon": HORIZONS["INTRADAY" if setup.side == "SELL" else "FLASH"],   # T-514
                "levels_if_triggered": {"entry": setup.trigger, "target": target, "stop": stop},
                "invalidation": stop, "fno": bool(contracts),
                "contract_to_watch": contract_payload(contract) if contract else None,
                "instrument_note": None if contracts else "Cash equity — no listed options; equity idea only",
            })
    ranked = {}
    top_n = params["ranking"]["top_n"]
    for side in ("BUY", "SELL"):
        rows = sorted((c for c in candidates if c["side"] == side), key=lambda c: (-c["score"], c["distance_atr"]))
        for rank, row in enumerate(rows, 1):
            row["rank"] = rank
        ranked[side.lower()] = rows
    return {"buy": ranked["buy"][:top_n], "sell": ranked["sell"][:top_n],
            "all_candidates": {"buy": len(ranked["buy"]), "sell": len(ranked["sell"])},
            "watchlist": [c["symbol"] for c in ranked["buy"] + ranked["sell"]]}
