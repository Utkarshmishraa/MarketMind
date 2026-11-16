"""The STOP of a multi-leg structure in the paper record and on the Strategy idea card (owner 16 Nov 2026 night). One
formula, read by the quote-tape exit (backtest.research.package_exit through backtest.multileg_quotes) and by the card
(ideas.ideas.strategy_ideas.card), so the line a person reads is the rule the record applies. Pure; no I/O but ``load``.

* CREDIT structure (``net`` CREDIT: credit spreads, the iron condor): exit when buying the structure back costs
  ``credit_stop_multiple`` (N) times the credit received C. The loss at that point is (N - 1) x C, capped by the
  structure's max loss: ``stop_loss`` = min((N - 1) x C, max loss). The card says "received Rs C, exit if it costs Rs N x C
  to close".
* DEBIT structure: the researched template's ``stop_pct`` of the max loss (for a debit structure the max loss is the debit
  paid D): exit when it is worth D - stop or less.

config/multileg_certification.yaml ``exits`` (UNCALIBRATED; settings registry rules.multileg_paper_exits). Decision
support only: nothing here places, modifies or cancels an order.
"""
from __future__ import annotations

from pathlib import Path

CONFIG = Path(__file__).resolve().parents[2] / "config" / "multileg_certification.yaml"
CREDIT, DEBIT = "CREDIT", "DEBIT"
CREDIT_MULTIPLE = "CREDIT_MULTIPLE"   # the stop basis of a credit structure
SHARE_OF_DEBIT = "SHARE_OF_DEBIT"     # the stop basis of a debit structure


def load(path: Path | None = None) -> dict:
    """The ``exits`` block ({credit_stop_multiple}); a multiple must be above 1 (else no credit stop is applied: the
    template's own stop stays, said by ``basis``)."""
    from config_cache import load_yaml
    raw = load_yaml(path or CONFIG) or {}
    block = raw.get("exits") if isinstance(raw, dict) else None
    return dict(block) if isinstance(block, dict) else {}


def multiple_of(cfg: dict | None) -> float | None:
    try:
        n = float((cfg or {}).get("credit_stop_multiple"))
    except (TypeError, ValueError):
        return None
    return n if n > 1 else None


def paper_exits(template_exits: dict | None, net: str | None, cfg: dict | None) -> dict:
    """The exits the paper record applies to one structure: the template's, with a credit structure's stop replaced by
    the credit multiple (``stop_credit_multiple``) when one is configured."""
    out = dict(template_exits or {})
    n = multiple_of(cfg)
    if str(net or "").upper() == CREDIT and n is not None:
        out["stop_credit_multiple"] = n
    return out


def stop_loss(exits: dict | None, net_premium: float | None, max_loss) -> float | None:
    """The loss in rupees at which the stop fires (positive), or None (no stop). ``net_premium``: the payoff's net
    premium of the whole structure (strategy_math.payoff: above 0 a debit paid, below 0 a credit received)."""
    exits = exits or {}
    bound = float(max_loss) if isinstance(max_loss, (int, float)) else None
    n = exits.get("stop_credit_multiple")
    if n is not None and net_premium is not None and float(net_premium) < 0:
        credit = -float(net_premium)
        loss = (float(n) - 1.0) * credit
        return round(min(loss, bound), 2) if bound is not None else round(loss, 2)
    if exits.get("stop_pct") is not None and bound is not None:
        return round(float(exits["stop_pct"]) / 100 * bound, 2)
    return None


def stop_terms(exits: dict | None, net: str | None, net_rupees, max_loss) -> dict | None:
    """The stop in a person's terms: {basis, paid_or_received, exit_at (the cost to close of a credit structure, the
    value of a debit one), loss, capped}; None when the structure has no stop."""
    try:
        amount = abs(float(net_rupees))
    except (TypeError, ValueError):
        return None
    credit = str(net or "").upper() == CREDIT
    loss = stop_loss(exits, -amount if credit else amount, max_loss)
    if loss is None:
        return None
    if credit and (exits or {}).get("stop_credit_multiple") is not None:
        n = float(exits["stop_credit_multiple"])
        capped = isinstance(max_loss, (int, float)) and (n - 1.0) * amount > float(max_loss)
        return {"basis": CREDIT_MULTIPLE, "multiple": n, "received": round(amount, 2),
                "exit_at": round(amount + loss, 2), "loss": loss, "capped": bool(capped)}
    return {"basis": SHARE_OF_DEBIT if not credit else "SHARE_OF_MAX_LOSS", "paid": round(amount, 2),
            "exit_at": round(amount - loss, 2) if not credit else round(amount + loss, 2), "loss": loss, "capped": False}
