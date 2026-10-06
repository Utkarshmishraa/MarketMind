"""W6 exploratory (post-hoc, NOT a pre-registered test): net R for entries with >= 4 calendar days to expiry.
Reuses analyse.py's cost/cluster code by import. Usage: dte4_net.py <out_dir> variant..."""
import sys, os, json
from datetime import date
sys.argv, args = [sys.argv[0], "x", "y"], sys.argv[1:]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import importlib.util
spec = importlib.util.spec_from_file_location("A", os.path.join(os.path.dirname(os.path.abspath(__file__)), "analyse.py"))
src = open(spec.origin).read().split("out_dir, summary_path, variants")[0]
A = {}; exec(src, A)
out, variants = args[0], args[1:]
for v in variants:
    rows = [r for r in A["load"](f"{out}/w6_{v}.jsonl") if r["session"] < "2026-07-01"]
    for sym in ("NIFTY", "BANKNIFTY", "BOTH"):
        rs = [r for r in rows if (sym == "BOTH" or r["symbol"] == sym) and (date.fromisoformat(r["expiry"]) - date.fromisoformat(r["session"])).days >= 4]
        b = A["block"](rs); s0 = A["block"](rs, 0.1)
        print(v, sym, "dte>=4 n", b["n"], "gross", b["gross_R"], b["gross_ci95"], "net@0.5%", b["net_R"], b["net_ci95"], "net@0.1%", s0["net_R"], s0["net_ci95"], "p@0.1%", s0["p_net_gt0"], "BEslip%", b["breakeven_slip_pct_per_side"])
