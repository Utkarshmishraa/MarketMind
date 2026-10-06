"""Agent J: row-level reproducibility of the published MODELLED|5minute rows by the c2a4309 re-run, sessions >= 2026-08-03
(well past the harness warm-up cut at 2026-07-01)."""
import json, collections
T = "/mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/J"
P = "/opt/marketmind/mia/replay_lab/data/backtest/trades.jsonl"
k = lambda r: (r["symbol"], r["session"], r["family"], r["entry_at"])  # noqa: E731
ok = lambda r: r["outcome"] in ("T1_BEFORE_STOP", "STOP_FIRST", "NEITHER") and "2026-08-03" <= r["session"] <= "2026-10-01"  # noqa: E731
pub = {k(r): r for r in map(json.loads, open(P)) if r["layer"] == "MODELLED" and r["interval"] == "5minute" and ok(r)}
rer = {k(r): r for r in map(json.loads, (l for l in open(f"{T}/out_baseline_win.jsonl") if l.strip())) if ok(r)}
c = set(pub) & set(rer)
diff = collections.Counter()
for x in c:
    a, b = pub[x], rer[x]
    for f in ("contract", "lot_size", "entry", "stop", "t1", "outcome", "net_rupees", "iv"):
        if a.get(f) != b.get(f):
            diff[f] += 1
print(f"published {len(pub)} rerun {len(rer)} common {len(c)} pub-only {len(set(pub)-set(rer))} rerun-only {len(set(rer)-set(pub))}")
print("fields differing on common rows:", dict(diff))
ex = [x for x in c if pub[x]["net_rupees"] != rer[x]["net_rupees"]][:5]
for x in ex:
    print(x, {f: (pub[x].get(f), rer[x].get(f)) for f in ("contract", "lot_size", "entry", "stop", "t1", "iv", "outcome", "net_rupees")})
po = collections.Counter(x[0] for x in set(pub) - set(rer)); print("pub-only by symbol (top):", po.most_common(8))
