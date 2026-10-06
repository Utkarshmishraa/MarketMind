"""X: independent CAS re-derivation on a random sample (read-only).
10 random STOCK files + 5 indices from minute_history; per day: last bar time, bar count, 15:15-15:28 flatness,
volume sum vs universe/day volume; close vs day close, split pre/post 2026-08-03."""
import json, glob, os, random, collections, statistics as st
D = "/opt/marketmind/mia/replay_lab/data"
files = sorted(glob.glob(D + "/minute_history/minute/*.json"))
meta = []
for f in files:
    with open(f) as fh:
        j = json.load(fh)
    meta.append((f, j["kind"], j["symbol"]))
random.seed(20261006)
stocks = random.sample([m for m in meta if m[1] == "STOCK"], 10)
idx_pref = ["NIFTY 50", "NIFTY BANK", "NIFTY FIN SERVICE", "NIFTY PHARMA", "NIFTY METAL"]
idxs = [m for m in meta if m[1] == "INDEX" and m[2] in idx_pref]
print("kinds:", collections.Counter(m[1] for m in meta))
for f, kind, sym in stocks + idxs:
    j = json.load(open(f)); by = collections.defaultdict(list)
    for r in j["candles"]:
        by[r[0][:10]].append(r)
    dayp = D + "/universe/day/" + os.path.basename(f)
    day = {}
    if os.path.exists(dayp):
        day = {r[0][:10]: r for r in json.load(open(dayp))["candles"]}
    out = {}
    for regime, sel in (("PRE", lambda d: d < "2026-08-03"), ("POST", lambda d: d >= "2026-08-03")):
        ds = [d for d in by if sel(d)]
        if not ds:
            continue
        last = collections.Counter(by[d][-1][0][11:16] for d in ds)
        nb = collections.Counter(len(by[d]) for d in ds)
        flat = sum(1 for d in ds for r in by[d] if "15:15" <= r[0][11:16] <= "15:28" and r[1] == r[2] == r[3] == r[4])
        vz = sum(1 for d in ds for r in by[d] if r[5] == 0)
        vr = []; cr = []
        for d in ds:
            if d in day and day[d][5]:
                vr.append(sum(r[5] for r in by[d]) / day[d][5])
                cr.append(abs(day[d][4] / by[d][-1][4] - 1) * 100)
        out[regime] = dict(days=len(ds), last_bar=dict(last), bars=dict(nb), flat_1515_1528=flat, zero_vol_bars=vz,
                           vol_sum_over_dayvol_median=round(st.median(vr), 4) if vr else None,
                           close_gap_pct_median=round(st.median(cr), 4) if cr else None,
                           close_gap_gt03=round(sum(c > 0.3 for c in cr) / len(cr), 3) if cr else None)
    print(kind, sym, json.dumps(out))
