"""Agent J: independent cost oracle on every labelled backtest row + the published 'baseline' blocks (read-only)."""
import json, statistics as st, collections
D = "/opt/marketmind/mia/replay_lab/data/backtest"
rows = [json.loads(l) for l in open(f"{D}/trades.jsonl")]
rows = [r for r in rows if r["outcome"] in ("T1_BEFORE_STOP", "STOP_FIRST", "NEITHER")]
# Zerodha option tariff as encoded independently here (zerodha.com/charges, not re-fetched: UNVERIFIED):
BRK, STT, NSE, SEBI, STAMP, GST, SLIP, TICK = 20.0, 0.15, 0.03553, 10.0, 0.003, 18.0, 0.5, 0.05
def cost(entry, exitp, q, slip_pct=SLIP, stt=STT):
    buy, sell = entry * q, exitp * q
    brk = 2 * BRK; s = sell * stt / 100; ex = (buy + sell) * NSE / 100; sb = (buy + sell) * SEBI / 1e7
    stamp = buy * STAMP / 100; gst = (brk + ex + sb + (buy + sell) * 0.01 / 1e7) * GST / 100
    slip = (max(entry * slip_pct / 100, TICK) + max(exitp * slip_pct / 100, TICK)) * q
    return brk + s + ex + sb + stamp + gst + (buy + sell) * 0.01 / 1e7, slip
diffs, share_slip, share_stat = [], [], []
by = collections.defaultdict(list)
for r in rows:
    q = r["lot_size"]; exitp = r["entry"] + r["gross_rupees"] / q
    stat, slip = cost(r["entry"], exitp, q)
    diffs.append(abs(stat + slip - r["cost_rupees"]))
    risk = (r["entry"] - r["stop"]) * q
    by[(r["layer"], r["family"])].append((stat / risk, slip / risk, (r["gross_rupees"]) / risk, r["entry"]))
print(f"rows {len(rows)}; |oracle cost - published cost| max {max(diffs):.2f} Rs, mean {st.mean(diffs):.3f} Rs; "
      f"rows within Rs 1: {sum(d < 1 for d in diffs)}")
for k, v in sorted(by.items()):
    print(k, f"n={len(v)} mean statutoryR {st.mean(x[0] for x in v):.3f} slippageR {st.mean(x[1] for x in v):.3f} "
          f"grossR {st.mean(x[2] for x in v):+.3f} median entry premium {st.median(x[3] for x in v):.2f}; "
          f"net R at zero slippage {st.mean(x[2]-x[0] for x in v):+.3f}; net R at 1%/side slippage {st.mean(x[2]-x[0]-2*x[1] for x in v):+.3f}")
s = json.load(open(f"{D}/stats.json"))
for g, L in s["universe"].items():
    for lk, P in L.items():
        for part in ("development", "holdout"):
            b = (P.get(part) or {}).get("baseline")
            if b: print("BASELINE", g, lk, part, json.dumps(b)[:400])
