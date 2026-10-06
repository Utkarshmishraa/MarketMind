"""Agent D: Athena MaxPainEngine (mia/athena/app/ai/src/engines/max_pain.py @c2a4309) payoff direction check vs textbook."""
strikes = [100, 110, 120, 130, 140]
# calls concentrated at 140 (far OTM from 120), puts at 100: classic corridor, true max pain should sit near the middle
oi = {("CE", 100): 10, ("CE", 110): 10, ("CE", 120): 50, ("CE", 130): 80, ("CE", 140): 200,
      ("PE", 100): 200, ("PE", 110): 80, ("PE", 120): 50, ("PE", 130): 10, ("PE", 140): 10}
def textbook(c):   # intrinsic value paid to option HOLDERS if settlement = c
    return sum(o * (max(0, c - k) if t == "CE" else max(0, k - c)) for (t, k), o in oi.items())
def athena(c):     # code as written: PE -> max(0, c - k); CE -> max(0, k - c)
    return sum(o * (max(0, c - k) if t == "PE" else max(0, k - c)) for (t, k), o in oi.items())
tb = min(strikes, key=lambda c: (textbook(c), c)); at = min(strikes, key=lambda c: (athena(c), c))
print("textbook max pain:", tb, {c: textbook(c) for c in strikes})
print("athena engine    :", at, {c: athena(c) for c in strikes})

# identity: athena(c) = textbook(c) - c*(sum CE OI - sum PE OI) + const  => biased toward higher strikes when call OI > put OI
import json, subprocess
d = json.loads(subprocess.check_output(["git", "show", "c2a4309:evidence/insight-reference/compare-2026-10-04T223355/kite/chain.json"]))
rows = d["strikes"]; ks = [r["strikePrice"] for r in rows]
tb = lambda c: sum(r["CE"]["openInterest"] * max(0, c - r["strikePrice"]) + r["PE"]["openInterest"] * max(0, r["strikePrice"] - c) for r in rows)
at = lambda c: sum(r["PE"]["openInterest"] * max(0, c - r["strikePrice"]) + r["CE"]["openInterest"] * max(0, r["strikePrice"] - c) for r in rows)
print("recorded Kite NIFTY chain (1 Oct 2026): textbook max pain", min(ks, key=lambda c: (tb(c), c)), "| Athena-engine formula", min(ks, key=lambda c: (at(c), c)))
