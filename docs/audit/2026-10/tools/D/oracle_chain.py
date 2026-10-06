"""Agent D oracle: independent recomputation of OI measures from the recorded Kite chain fixture (evidence/insight-reference/compare-2026-10-04T223355/kite/chain.json at c2a4309). Read-only."""
import json, subprocess, sys
RAW = subprocess.check_output(["git", "show", "c2a4309:evidence/insight-reference/compare-2026-10-04T223355/kite/chain.json"])
d = json.loads(RAW)
rows = d["strikes"]; lot = d["lot_size"]; spot = d["spot_price"]; atm = d["atm_strike"]
print("spot", spot, "atm", atm, "lot", lot, "expiry", d["expiry"], "source", d["source"], "ts", d["timestamp"], "n strikes", len(rows))
# 1 units check
bad = [(r["strikePrice"], s, r[s]["openInterest"]) for r in rows for s in ("CE", "PE") if r[s]["openInterest"] is not None and r[s]["openInterest"] % lot]
print("OI values not divisible by lot size:", len(bad), bad[:3])
vbad = [(r["strikePrice"], s) for r in rows for s in ("CE", "PE") if r[s]["totalTradedVolume"] and r[s]["totalTradedVolume"] % lot]
print("volume values not divisible by lot:", len(vbad))
tot_ce = sum(r["CE"]["openInterest"] for r in rows); tot_pe = sum(r["PE"]["openInterest"] for r in rows)
print("sum CE OI", tot_ce, "sum PE OI", tot_pe, "PCR(window)", round(tot_pe / tot_ce, 3), "reported", d["pcr"])
def pcr_win(n, step=50):
    near = [r for r in rows if abs(r["strikePrice"] - atm) <= n * step]
    return round(sum(r["PE"]["openInterest"] for r in near) / sum(r["CE"]["openInterest"] for r in near), 3)
print("PCR by half-width in strikes:", {n: pcr_win(n) for n in (2, 5, 10, 15, 20)})
def maxpain(rs):
    ks = [r["strikePrice"] for r in rs]
    pain = {k: sum(r["CE"]["openInterest"] * max(0, k - r["strikePrice"]) + r["PE"]["openInterest"] * max(0, r["strikePrice"] - k) for r in rs) for k in ks}
    return min(ks, key=lambda k: (pain[k], k)), pain
print("max pain full window", maxpain(rows)[0], "reported", d["max_pain"])
for n in (5, 10, 15, 20):
    sub = [r for r in rows if abs(r["strikePrice"] - atm) <= n * 50]
    print(" max pain with ATM+-%d strikes:" % n, maxpain(sub)[0])
# window-edge effect on walls
pe = sorted(((r["PE"]["openInterest"], r["strikePrice"]) for r in rows), reverse=True)[:4]
ce = sorted(((r["CE"]["openInterest"], r["strikePrice"]) for r in rows), reverse=True)[:4]
print("top PE OI strikes", pe); print("top CE OI strikes", ce)
print("window edges:", rows[0]["strikePrice"], rows[-1]["strikePrice"])
# OI share of top strike / total
print("PE wall share of window PE OI %.1f%%; CE wall share %.1f%%" % (pe[0][0] / tot_pe * 100, ce[0][0] / tot_ce * 100))
# flow sign circularity on real fixture: classify each contract on given pChange and oi change
READ = {("CE","LONG_BUILDUP"):1,("CE","SHORT_BUILDUP"):-1,("CE","SHORT_COVERING"):1,("CE","LONG_UNWINDING"):-1,("PE","LONG_BUILDUP"):-1,("PE","SHORT_BUILDUP"):1,("PE","SHORT_COVERING"):-1,("PE","LONG_UNWINDING"):1}
def bu(p, o):
    if not p or not o: return None
    return ("LONG_BUILDUP" if p > 0 else "SHORT_BUILDUP") if o > 0 else ("SHORT_COVERING" if p > 0 else "LONG_UNWINDING")
bull = bear = 0.0; n=0
for r in rows:
    if abs(r["strikePrice"] - atm) > 5 * 50: continue
    for s in ("CE", "PE"):
        c = r[s]; b = bu(c["change"], c["changeinOpenInterest"])
        if b:
            v = abs(c["changeinOpenInterest"]) * c["lastPrice"]; n += 1
            if READ[(s, b)] > 0: bull += v
            else: bear += v
print("fixture ATM+-5 flow: classified", n, "bullish Rs Cr %.2f bearish Rs Cr %.2f" % (bull / 1e7, bear / 1e7))
print("day change in NIFTY (fixture) spot vs prev close implied by CE/PE pChange signs; sample ATM CE change", [ (r['strikePrice'], r['CE']['change'], r['PE']['change']) for r in rows if r['strikePrice']==atm])

# ---- window re-centering artifact: when ATM moves one step the +-20 window drops the far strike on one edge
lo, hi = rows[0], rows[-1]
print("\nre-centering: dropping the lower edge strike %g removes CE %d / PE %d units = %.2f%% of window CE OI, %.2f%% of window PE OI" % (
    lo["strikePrice"], lo["CE"]["openInterest"], lo["PE"]["openInterest"], lo["CE"]["openInterest"] / tot_ce * 100, lo["PE"]["openInterest"] / tot_pe * 100))
print("             dropping the upper edge strike %g removes CE %d / PE %d units = %.2f%% of CE, %.2f%% of PE" % (
    hi["strikePrice"], hi["CE"]["openInterest"], hi["PE"]["openInterest"], hi["CE"]["openInterest"] / tot_ce * 100, hi["PE"]["openInterest"] / tot_pe * 100))
print("edge-strike OI (PE) profile lowest 4 strikes:", [(r["strikePrice"], r["PE"]["openInterest"]) for r in rows[:4]])
# ITM/OTM semantics for strike-level 'PCR' / writer_bias
for r in rows:
    k = r["strikePrice"]
    if k in (22000.0, 22800.0, 23000.0):
        print("strike", k, "CE OI", r["CE"]["openInterest"], "PE OI", r["PE"]["openInterest"], "strike_pcr", round(r["PE"]["openInterest"] / r["CE"]["openInterest"], 2), "(CE is %s, PE is %s)" % ("ITM" if k < spot else "OTM", "ITM" if k > spot else "OTM"))
