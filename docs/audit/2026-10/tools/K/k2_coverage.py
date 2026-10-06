"""Agent K: session coverage of replay data files (read-only)."""
import json, collections, os, glob
D = "/opt/marketmind/mia/replay_lab/data"
def sessions(path):
    try:
        c = json.load(open(path))["candles"]
    except Exception as e:
        return None
    return collections.Counter(x[0][:10] for x in c)
for sub in ("universe/day", "universe/15minute", "universe/5minute", "universe/minute", "universe/options",
            "universe/options_minute", "minute_history/minute"):
    files = sorted(glob.glob(f"{D}/{sub}/*.json"))
    last = collections.Counter(); has = collections.Counter()
    for f in files:
        s = sessions(f)
        if not s: continue
        last[max(s)] += 1
        for d in ("2026-09-30", "2026-10-01", "2026-10-05"):
            if d in s: has[d] += 1
    print(sub, len(files), "last-session:", dict(last.most_common(4)), "has:", dict(has))
for f in sorted(glob.glob(f"{D}/catalogue/*.json")):
    j = json.load(open(f))
    print("catalogue", os.path.basename(f), {k: j[k] for k in j if k != "rows"} if isinstance(j, dict) else type(j), "rows", len(j.get("rows", [])) if isinstance(j, dict) else "")
