"""X: (1) does any NIFTY futures series exist in replay data; (2) is NIFTY's official close (day bar) the 15:29 1m close
post-CAS; (3) which NIFTY post-CAS 15:15-15:28 bars are not flat."""
import json, glob, os, collections
D = "/opt/marketmind/mia/replay_lab/data"
hits = [p for p in glob.glob(D + "/**/*", recursive=True) if "FUT" in os.path.basename(p).upper() and "NIFTY" in os.path.basename(p).upper()]
print("files with NIFTY+FUT in name:", len(hits), hits[:10])
for p in glob.glob(D + "/**/*.json", recursive=True)[:0]: pass
m = json.load(open(D + "/minute_history/minute/NIFTY_50.json"))["candles"]
dayp = [p for p in (D + "/minute_history/day/NIFTY_50.json", D + "/history/NIFTY_50_day.json", D + "/universe/day/NIFTY_50.json") if os.path.exists(p)]
print("day files:", dayp)
by = collections.defaultdict(list)
for r in m: by[r[0][:10]].append(r)
if dayp:
    day = {r[0][:10]: r for r in json.load(open(dayp[0]))["candles"]}
    for regime, sel in (("PRE", lambda d: d < "2026-08-03"), ("POST", lambda d: d >= "2026-08-03")):
        g1529 = []; g1514 = []
        for d in sorted(by):
            if not sel(d) or d not in day: continue
            last = by[d][-1]; b1514 = [r for r in by[d] if r[0][11:16] == "15:14"]
            g1529.append(abs(day[d][4] / last[4] - 1) * 100)
            if b1514: g1514.append(abs(day[d][4] / b1514[0][4] - 1) * 100)
        g1529.sort(); g1514.sort()
        print(regime, "n", len(g1529), "|dayclose-last1m| % median", round(g1529[len(g1529)//2], 4), "max", round(g1529[-1], 4),
              "exact(<0.001%)", sum(x < 0.001 for x in g1529), "| vs 15:14 close median", round(g1514[len(g1514)//2], 4))
nf = [(d, r[0][11:16]) for d in by if d >= "2026-08-03" for r in by[d] if "15:15" <= r[0][11:16] <= "15:28" and not (r[1] == r[2] == r[3] == r[4])]
print("NIFTY post-CAS non-flat 15:15-15:28 bars:", len(nf), collections.Counter(x[0] for x in nf))
# signal-engine FUT config
for p in glob.glob("/opt/marketmind/mia/config/signal_engine.yaml"):
    for line in open(p):
        if "index_volume" in line or "FUT" in line: print("signal_engine.yaml:", line.rstrip())
