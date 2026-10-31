"""Adapter between the engine's closed 5m bars and strategy_lab (master prompt 6.4 / 8.5).

Runs every enabled research strategy on each closed 5-minute bar, writes every decision to the research ledger
(state/engine.sqlite3) and returns the CANDIDATE signals to deliver: at most one per strategy, symbol and direction
per session, always observe-only (gateway.RESEARCH_FAMILIES). Independent of ``rules.enabled`` (the EMA44 family).
A failure here is counted and never stops the engine.
"""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime
from typing import Optional

from strategy_lab import load_specs
from strategy_lab.ledger import ResearchLedger
from strategy_lab.products import product_views
from strategy_lab.strategies import Bar5, BarView, Decision, evaluate_bar

from .types import Bar, Condition, MarketContext, Signal, Snapshot

log = logging.getLogger(__name__)


def view_from(ctx: MarketContext, kind: Optional[str], snaps: tuple[Snapshot, ...], trend15: Optional[Snapshot],
              session_day) -> BarView:
    today = tuple(Bar5(b.ts_open, b.o, b.h, b.l, b.c, b.v) for b in ctx.bars5 if b.ts_open.date() == session_day)
    last = snaps[-1] if snaps else None
    t15 = ({"close": trend15.close, "ema21": trend15.ema21, "ema44": trend15.ema44} if trend15 is not None else None)
    return BarView(symbol=ctx.symbol, kind=kind, bars=today,
                   atr=last.atr14 if last else None, ema9=last.ema9 if last else None,
                   ema21=last.ema21 if last else None, ema44=last.ema44 if last else None,
                   rsi=last.rsi14 if last else None, vol_mean=last.vol_ma20_prev if last else None,
                   trend15=t15, ema21_history=tuple(s.ema21 for s in snaps),
                   warm=bool(last.warm) if last else False, gap_open=ctx.gap_open, volume_known=ctx.volume_known)


def to_signal(d: Decision, token: int, bar: Bar, fingerprint: str, products: dict) -> Signal:
    side = "CE" if d.direction == "LONG" else "PE"
    sid = hashlib.sha256(f"{d.strategy_id}|{d.symbol}|{side}|{d.at.date()}|{bar.ts_open.isoformat()}".encode())
    conditions = tuple(Condition(id=f"{d.strategy_id.lower()}_{i}", label=text, ok=True, value=None, threshold=None)
                       for i, text in enumerate(d.reasons[:6]))
    return Signal(signal_id=sid.hexdigest()[:16], symbol=d.symbol, token=token, side=side,
                  session=d.at.date().isoformat(), trigger_bar=bar, trigger_close=d.trigger,
                  invalidation=d.invalidation, pdc=None, conditions=conditions, config_hash=fingerprint,
                  data_quality={**d.data_quality, "products": products, "stage": d.stage, "version": d.version,
                                "targets": list(d.targets)},
                  family=d.strategy_id)


class ResearchLab:
    def __init__(self, connect, specs_path=None):
        self.specs, self.settings = load_specs(specs_path)
        self.ledger = ResearchLedger(connect)
        self.stats = {"decisions": 0, "candidates": 0, "rejected": 0, "errors": 0, "last_error": None}

    def on_5m(self, ctx: MarketContext, kind: Optional[str], token: int, snaps: tuple[Snapshot, ...],
              trend15: Optional[Snapshot], close: datetime, emit_ok: bool) -> list[Signal]:
        try:
            view = view_from(ctx, kind, snaps, trend15, close.date())
            out = []
            for d in evaluate_bar(self.specs, view, close):
                spec = self.specs[d.strategy_id]
                products = product_views(d.symbol, kind, d.direction, spec.horizon, spec.products,
                                         self.settings["option_indices"])
                deliver = (d.status == "CANDIDATE" and emit_ok and d.invalidation is not None
                           and self.ledger.first_today(d.strategy_id, d.symbol, d.direction, close.date().isoformat()))
                new = self.ledger.record(d, spec.fingerprint, products, "OBSERVE" if deliver else None)
                self.stats["decisions"] += 1
                self.stats["candidates" if d.status == "CANDIDATE" else "rejected"] += 1
                if deliver and new:
                    out.append(to_signal(d, token, ctx.bar5, spec.fingerprint, products))
            return out
        except Exception as exc:  # research never stops collection or the EMA44 family
            self.stats["errors"] += 1
            self.stats["last_error"] = type(exc).__name__
            log.warning("research_failed symbol=%s error=%s", ctx.symbol, type(exc).__name__)
            return []

    def status(self) -> dict:
        return {"strategies": {sid: {"version": s.version, "stage": s.stage, "enabled": s.enabled,
                                     "actionable": s.actionable, "products": list(s.products)}
                               for sid, s in self.specs.items()}, **self.stats}
