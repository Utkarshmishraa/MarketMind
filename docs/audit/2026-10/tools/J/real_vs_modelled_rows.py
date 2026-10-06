"""Agent J: same (symbol, session, family) traded in REAL_OPTION and MODELLED layers: do they agree? (read-only)"""
import json, statistics as st, collections
D = "/opt/marketmind/mia/replay_lab/data/backtest"
rows = [json.loads(l) for l in open(f"{D}/trades.jsonl")]
rows = [r for r in rows if r["outcome"] in ("T1_BEFORE_STOP", "STOP_FIRST", "NEITHER")]
real = {(r["symbol"], r["session"], r["family"]): r for r in rows if r["layer"] == "REAL_OPTION"}
print("REAL_OPTION sessions:", sorted({r["session"] for r in real.values()}))
for lk in ("MODELLED|minute", "MODELLED|5minute"):
    mod = {(r["symbol"], r["session"], r["family"]): r for r in rows if f"{r['layer']}|{r['interval']}" == lk}
    common = sorted(set(real) & set(mod))
    agree = sum(real[k]["outcome"] == mod[k]["outcome"] for k in common)
    same_contract = sum(real[k]["contract"].split("~")[0][:len(real[k]["contract"])] == mod[k]["contract"].split("~")[0] for k in common)
    same_strike = sum(real[k]["strike"] == mod[k]["strike"] and real[k]["expiry"] == mod[k]["expiry"] for k in common)
    pr = [mod[k]["entry"] / real[k]["entry"] for k in common if real[k]["entry"]]
    gR = lambda r: r["gross_rupees"] / ((r["entry"] - r["stop"]) * r["lot_size"])  # noqa: E731
    print(f"{lk}: real keys {len(real)} modelled keys in real sessions {sum(1 for k in mod if k[1] in {x[1] for x in real})} "
          f"common {len(common)}; same strike+expiry {same_strike}; outcome agree {agree}/{len(common)}; "
          f"median modelled/real entry premium {st.median(pr) if pr else float('nan'):.3f} (p10 {sorted(pr)[len(pr)//10] if pr else 0:.3f}, p90 {sorted(pr)[9*len(pr)//10] if pr else 0:.3f}); "
          f"mean gross R real {st.mean(gR(real[k]) for k in common):+.3f} vs modelled {st.mean(gR(mod[k]) for k in common):+.3f}")
    conf = collections.Counter((real[k]["outcome"], mod[k]["outcome"]) for k in common)
    print("  (real, modelled) outcome pairs:", dict(conf))
    ms = [r for r in mod.values() if r["session"] in {x[1] for x in real}]
    by = collections.defaultdict(list)
    for r in ms: by[(r["family"])].append(gR(r))
    print("  modelled gross R on the REAL sessions, all modelled rows:", {k: (len(v), round(st.mean(v), 3)) for k, v in by.items()})
