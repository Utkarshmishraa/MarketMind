"""W6: gross R (premium units, no costs) by days-to-expiry bucket and exit reason; own code. Usage: dte_split.py rows.jsonl"""
import json, sys, collections
from datetime import date
b = collections.defaultdict(list)
for l in open(sys.argv[1]):
    r = json.loads(l)
    if r.get("late_entry") or r["session"] >= "2026-07-01" or not r.get("risk_rupees"): continue
    d = (date.fromisoformat(r["expiry"]) - date.fromisoformat(r["session"])).days
    g = r["gross_rupees"] / r["risk_rupees"]
    k = "dte<=3" if d <= 3 else "dte4-7" if d <= 7 else "dte8+"
    b[(r["symbol"], k)].append(g); b[(r["symbol"], "exit=" + r["exit_reason"])].append(g)
for k in sorted(b): print(k, "n", len(b[k]), "grossR %+.3f" % (sum(b[k]) / len(b[k])))
