"""W6 oracle (T-376): hand computation of Zerodha charges on an intraday NSE option round trip, compared with the
COMMITTED production functions (read-only import from a `git archive HEAD` copy passed as argv[1]).

Rates are typed here from the published tariff, NOT read from costs.yaml:
  https://zerodha.com/charges  (F&O options tab, fetched 6 Oct 2026):
    brokerage Rs 20 per executed order; STT 0.15 % of premium, sell side; NSE txn 0.03553 % of premium;
    SEBI Rs 10 / crore; stamp 0.003 % buy side; IPFT Rs 0.01 / crore (+GST); GST 18 % on brokerage+SEBI+txn(+IPFT).
Contract-note rounding: each charge rounded to paise here (Zerodha rounds STT to the rupee per contract note:
  https://support.zerodha.com/category/account-opening/resident-individual/ri-charges/articles/how-is-the-securities-transaction-tax-stt-calculated
  marked UNVERIFIED in the report). Sample values are synthetic (not the user's trades).
Usage: python charges_oracle.py <path-to-HEAD-copy>/mia
"""
import sys
from decimal import ROUND_HALF_UP, Decimal as D

sys.path.insert(0, sys.argv[1])
from replay_lab.outcomes import costs_for, load_costs  # noqa: E402
from trade_tracker.personal_trades import PersonalTracker  # noqa: E402

P = Decimal = D
CRORE = D(10) ** 7


def r2(x):
    return x.quantize(D("0.01"), rounding=ROUND_HALF_UP)


def oracle(buys, sells):
    """buys/sells: list of orders, each (qty, price). One executed order each."""
    bv = sum(D(q) * D(str(p)) for q, p in buys)
    sv = sum(D(q) * D(str(p)) for q, p in sells)
    turnover = bv + sv
    brokerage = D(20) * (len(buys) + len(sells))
    stt = sv * D("0.15") / 100
    txn = turnover * D("0.03553") / 100
    sebi = turnover * D(10) / CRORE
    ipft = turnover * D("0.01") / CRORE
    stamp = bv * D("0.003") / 100
    gst = (brokerage + txn + sebi + ipft) * D(18) / 100
    parts = dict(brokerage=brokerage, stt=stt, exchange=txn, sebi=sebi, ipft=ipft, stamp=stamp, gst=gst)
    parts = {k: r2(v) for k, v in parts.items()}
    parts["total"] = sum(parts.values())
    parts["gross"] = r2(sv - bv)
    return parts


cfg = load_costs()
print("costs.yaml version", cfg["config_version"])
LOT = 65  # sample lot size (synthetic)
cases = {
    "A one buy order, one sell order: 1 lot 100 -> 120": ([(LOT, 100)], [(LOT, 120)]),
    "B 2 lots, bought in 1 order, sold in 2 orders (partial exit) 100 -> 110/130": ([(2 * LOT, 100)], [(LOT, 110), (LOT, 130)]),
    "C scale-in 2 orders 100/90, exit 1 order 115 (2 lots)": ([(LOT, 100), (LOT, 90)], [(2 * LOT, 115)]),
    "D cheap option 1 lot 8.00 -> 9.00": ([(LOT, 8)], [(LOT, 9)]),
}
for name, (buys, sells) in cases.items():
    o = oracle(buys, sells)
    qty = sum(q for q, _ in buys)
    entry = float(sum(D(q) * D(str(p)) for q, p in buys) / qty)
    exit_ = float(sum(D(q) * D(str(p)) for q, p in sells) / qty)
    prod = costs_for(entry, exit_, LOT, qty // LOT, cfg)
    # the Tracker's committed per-leg cost (what the Personal trades page subtracts for "net")
    leg = {"kind": "OPTION", "side": "BUY", "realised": float(o["gross"]), "entry_price": entry, "exit_price": exit_,
           "closed_quantity": qty, "lot_size": LOT}
    tracker_cost = PersonalTracker._leg_costs(leg, cfg)
    print(f"\n{name}")
    print("  oracle  ", {k: str(v) for k, v in o.items()})
    print("  costs_for statutory_and_broker", prod["statutory_and_broker"], "slippage", prod["slippage"],
          "total", prod["total"])
    print(f"  Tracker _leg_costs (used for net) = {tracker_cost}")
    print(f"  diff statutory vs oracle = {prod['statutory_and_broker'] - float(o['total']):+.2f} ;"
          f" Tracker cost - oracle = {tracker_cost - float(o['total']):+.2f}")
    print(f"  net: oracle {float(o['gross'] - o['total']):.2f} vs Tracker {float(o['gross']) - tracker_cost:.2f}")
