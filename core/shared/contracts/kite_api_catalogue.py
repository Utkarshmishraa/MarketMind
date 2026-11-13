"""T-3418 (owner 12 Nov 2026): the one reader of core/config/kite_api_catalogue.yaml, the list of every Kite Connect v3
API with what MarketMind does with it (used / helpful / future / never, where, rate class, source).

Read by the ideas service (the owner's Kite API card and the on / off switches, ideas.runtime_switches) and by
market-data (which reader a switch stops). Data only: nothing here calls Kite, and a ``future`` row (an order, GTT,
alert or position change) never has a switch or a test (load refuses it)."""
from __future__ import annotations

from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "kite_api_catalogue.yaml"
STATUSES = ("used", "helpful", "future", "never")
SWITCH_PREFIX = "kite."      # runtime switch name kite.<row id> (ideas.runtime_switches)
SWITCHED_OFF = "KITE_READ_SWITCHED_OFF"   # market-data's fixed answer code when the owner switched a reader off
# T-3551: how many legs one basket-margin or strategy charges calculation takes (market-data's two routes and their
# callers): 1 (a single leg: Kite's basket answer is the one order's margin) to 50 (an account's whole open book for the
# portfolio risk read). Kite Connect v3 "Margin calculation" (https://kite.trade/docs/connect/v3/margins/, retrieved
# 2026-11-14) states no limit on the orders of one basket; 50 is an ARCHITECT bound on one request's size, not a Kite rule.
CALCULATION_LEGS = (1, 50)


def load(path: Path | str | None = None) -> dict:
    """The catalogue: {retrieved, docs, future_line, groups, endpoints}. ValueError for a row the rules refuse."""
    from config_cache import load_yaml
    cfg = load_yaml(path or CONFIG_PATH) or {}
    groups = {g["id"] for g in cfg.get("groups") or []}
    seen = set()
    for row in cfg.get("endpoints") or []:
        rid = row.get("id")
        if not rid or rid in seen:
            raise ValueError(f"kite_api_catalogue: missing or repeated id {rid!r}")
        seen.add(rid)
        if row.get("status") not in STATUSES or row.get("group") not in groups:
            raise ValueError(f"kite_api_catalogue: {rid}: bad status or group")
        if not row.get("inputs") or not row.get("fields"):   # owner 23:15: every row carries its documentation
            raise ValueError(f"kite_api_catalogue: {rid}: missing inputs or fields")
        if (row.get("switch") or row.get("test")) and row.get("status") not in ("used", "helpful"):
            raise ValueError(f"kite_api_catalogue: {rid}: only a read can have a switch or a test")
        if row.get("always_on") and (row.get("switch") or row.get("switch_of") or row.get("status") != "used"):
            raise ValueError(f"kite_api_catalogue: {rid}: an API the app needs is used and never switched")
        if row.get("method") not in ("GET",) and (row.get("switch") or row.get("test")) and row.get("id") not in (
                "basket_margin", "charges"):   # the two read-only CALCULATIONS (market_data/kite_calculations.py)
            raise ValueError(f"kite_api_catalogue: {rid}: a switch or test needs a read")
    return cfg


def switch_ids(cfg: dict | None = None) -> list[str]:
    """The row ids that carry an owner on / off switch (each a read that has a reader)."""
    return [r["id"] for r in (cfg or load()).get("endpoints") or [] if r.get("switch")]


def testable_ids(cfg: dict | None = None) -> list[str]:
    """The row ids whose Test button makes one read-only call through the existing reader."""
    return [r["id"] for r in (cfg or load()).get("endpoints") or [] if r.get("test")]
