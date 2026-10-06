"""Agent D: does the build-up/flow direction depend on the sign of the OI change? Uses production code extracted at c2a4309
(path passed in env MIA_C2 = dir containing mia/insight_data). Throwaway; imports production read-only."""
import os, sys, itertools, math
sys.path.insert(0, os.path.join(os.environ["MIA_C2"], "mia"))
from datetime import datetime, timedelta, timezone
from insight_data import signals as sg
from insight_data.options import bs_price, buildup, IST
from insight_data.signals import READING, side_change

# ---- A. exhaustive truth table on UNDERLYING direction (delta signs: CE price moves with spot, PE against)
print("A. Direction by (underlying move, CE OI sign, PE OI sign) via READING")
out = {}
for u, ce_oi, pe_oi in itertools.product((+1, -1), (+1, -1), (+1, -1)):
    ce_b = buildup(u, ce_oi); pe_b = buildup(-u, pe_oi)
    d = (READING[("CE", ce_b)][0], READING[("PE", pe_b)][0])
    out[(u, ce_oi, pe_oi)] = d
    print(f" spot {'UP' if u>0 else 'DOWN'} | CE OI {'+' if ce_oi>0 else '-'} -> {ce_b:15s} dir {d[0]:+d} | PE OI {'+' if pe_oi>0 else '-'} -> {pe_b:15s} dir {d[1]:+d}")
assert all(d == (u, u) for (u, _, _), d in out.items())
print(" RESULT: all 8 combinations give direction == sign(spot move) for both legs; OI sign never changes the direction.\n")

# ---- B. same with theta only (spot flat, premiums decay): what direction does the flow report?
S, T, iv = 24000.0, 2 / 365, 0.14
def px(k, call, t): return bs_price(S, k, t, iv, call)
print("B. Flat spot, 1 trading day theta, ATM+-5 strikes, OI change = +X lots on every strike both sides (neutral writing both sides)")
ce_flow = pe_flow = 0.0
for k in range(24000 - 250, 24000 + 300, 50):
    for call in (True, False):
        p0, p1 = px(k, call, T), px(k, call, T - 1 / 365)
        b = buildup(p1 - p0, +10000)
        side = "CE" if call else "PE"
        v = abs(10000) * p1
        if READING[(side, b)][0] > 0: pe_flow += v
        else: ce_flow += v
        # note: prints omitted for brevity
print(f" bullish flow {pe_flow/1e7:.2f} Cr vs bearish {ce_flow/1e7:.2f} Cr from SYMMETRIC OI additions and zero spot move: dominance {(pe_flow-ce_flow)/(pe_flow+ce_flow):+.3f}")

# ---- C. materiality: classification of noise
print("\nC. No materiality threshold: 1-unit OI change and 1-tick price move are classified")
print(" buildup(+0.05, +1) =", buildup(0.05, 1), "| buildup(-0.05, -1) =", buildup(-0.05, -1), "| side_change on LTP 100->100.05, OI 1000000->1000001:",
      side_change({"ltp": 100, "oi": 1000000}, {"ltp": 100.05, "oi": 1000001})["buildup"])

# ---- D. confluence: an arbitrary vote lattice. How many distinct scores / sensitivity to one component?
cfg = sg.load_config()
def mk(vals):
    ids = ["pcr_oi","pcr_volume","writer_pressure","buildup_flow","underlying_alphatrend","underlying_trenddir","option_trend","wall_position","max_pain_gravity"]
    return [sg._comp(i, next(g for g, m in sg.GROUPS.items() if i in m), i, 0, v, "") for i, v in zip(ids, vals)]
scores = {}
for vals in itertools.product((-1, 0, 1), repeat=9):
    s = sg.combine(mk(vals), cfg)["score"]; scores[s] = scores.get(s, 0) + 1
print(f"\nD. 3^9 = {3**9} vote combinations map to {len(scores)} distinct scores in [{min(scores)}, {max(scores)}]")
# price-derived votes: alphatrend, trenddir, option_trend; plus buildup_flow (price-driven per A)
pd = {"buildup_flow","underlying_alphatrend","underlying_trenddir","option_trend"}
w = cfg["confluence_weights"]; cw = cfg["component_weights"]
pos_w = w["positioning"] / (w["positioning"] + w["price_action"] + w["wall_proximity"])
print(f" share of directional score weight from components that are price-direction functions: ", end="")
tot = 0
for g, comps in sg.GROUPS.items():
    gw = w[g] / (w["positioning"] + w["price_action"] + w["wall_proximity"]); ws = sum(cw[c] for c in comps)
    for c in comps:
        if c in pd: tot += gw * cw[c] / ws
print(f"{tot*100:.1f}%")
# certainty
print(" certainty_pct = |score-50|*2: e.g. score 65 ->", abs(65-50)*2, "% 'market_certainty_pct' (not a probability)")
