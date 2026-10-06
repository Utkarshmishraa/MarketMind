"""Agent A oracle: re-derive the 44-EMA engine's cost-in-R from the published T-301 numbers.
Inputs are the figures printed in docs/reviews/2026-10/13-engine-validation.md (off, 1R, development):
gross R -0.077, cost R 0.491, net Rs/trade -206, notional Rs 100,000, equity_intraday tariff of costs.yaml.
"""
N = 100_000.0
def cost(slip_pct_side, nse=0.00297):
    brk = 2 * min(0.0003 * N, 20.0)
    stt = 0.00025 * N
    txn = nse / 100 * 2 * N
    sebi = 10e-7 * 2 * N
    stamp = 0.00003 * N
    gst = 0.18 * (brk + txn + sebi)
    slip = slip_pct_side / 100 * 2 * N
    return brk + stt + txn + sebi + stamp + gst + slip

c = cost(0.05)
print(f"round-trip cost at 0.05%/side slippage: Rs {c:.1f} = {100*c/N:.3f}% of notional")
r_rupees = 206 / 0.567   # net Rs per trade / net R
print(f"implied R (stop distance) from net Rs/net R: Rs {r_rupees:.0f} = {100*r_rupees/N:.3f}% of price")
print(f"implied cost R = {c / r_rupees:.3f} (report says 0.491)")
for slip in (0.0, 0.02, 0.05):
    cr = cost(slip) / r_rupees
    print(f"slippage {slip}%/side: cost R {cr:.3f}; net R with gross -0.077 = {-0.077 - cr:.3f}")
print("gross R needed to break even at 0.05% slippage:", round(c / r_rupees, 3))
print("win rate needed at +1R/-1R pure bracket: p* = (1 + c)/2 =", round((1 + c / r_rupees) / 2, 3))
