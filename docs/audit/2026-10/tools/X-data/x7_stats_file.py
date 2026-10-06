"""X: stats.json provenance now (read-only): mtime, generated_at, split key; any other stats*.json; CAS share of trades."""
import json, os, glob, time, collections
D = "/opt/marketmind/mia/replay_lab/data/backtest"
for p in sorted(glob.glob(D + "/stats*.json") + glob.glob(D + "/**/stats*.json", recursive=True)):
    s = json.load(open(p))
    print(p, "mtime", time.strftime("%Y-%m-%d %H:%M:%S %z", time.localtime(os.path.getmtime(p))), "generated_at", s.get("generated_at"),
          "split" in s, s.get("split"), "costs", s.get("costs_version"), "config", s.get("config_version"))
tp = D + "/trades.jsonl"
if os.path.exists(tp):
    print("trades.jsonl mtime", time.ctime(os.path.getmtime(tp)))
    pre = post = late = 0
    for line in open(tp):
        r = json.loads(line)
        if r["session"] < "2026-08-03": pre += 1
        else:
            post += 1
            ft = (r.get("first_touch_at") or "")[11:16]
            if ft and ft >= "15:15": late += 1
    print("trades pre-CAS", pre, "post-CAS", post, "post-CAS resolved at/after 15:15", late)
