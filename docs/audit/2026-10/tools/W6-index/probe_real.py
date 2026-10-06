"""W6 probe 2 (read-only): how much REAL index-option minute data exists in the replay cache (sessions, contracts,
expiries), and which chain-snapshot archives exist under /opt/marketmind (file counts only, contents not read)."""
import json, os, glob, gzip, collections
from datetime import datetime, timezone, timedelta
IST = timezone(timedelta(hours=5, minutes=30))
root = "/opt/marketmind/mia/replay_lab/data"
files = []
for pat in ("backtest/options_minute/*", "universe/options_minute/*", "history/*_minute.json"):
    files += glob.glob(os.path.join(root, pat))
per_root = collections.defaultdict(lambda: {"contracts": set(), "sessions": set()})
for f in files:
    name = os.path.basename(f).replace("_minute.json", "").replace(".json", "")
    und = "BANKNIFTY" if name.startswith("BANKNIFTY") else "FINNIFTY" if name.startswith("FINNIFTY") else \
          "MIDCPNIFTY" if name.startswith("MIDCPNIFTY") else "NIFTY" if name.startswith("NIFTY") else None
    if not und or not (name.endswith("CE") or name.endswith("PE")):
        continue
    try:
        if os.path.isdir(f):
            rows = []
            for p in glob.glob(os.path.join(f, "*.json.gz")):
                rows += json.load(gzip.open(p)).get("candles", [])
        else:
            d = json.load(open(f)); rows = d.get("candles", d if isinstance(d, list) else [])
    except Exception as e:
        print("unreadable", f, e); continue
    ses = {str(r[0])[:10] for r in rows}
    per_root[und]["contracts"].add(name); per_root[und]["sessions"] |= ses
for u, d in per_root.items():
    s = sorted(d["sessions"])
    print(u, "contracts", len(d["contracts"]), "sessions", len(s), s[:1], s[-1:], sorted(d["contracts"])[:4])
for pat in ("/opt/marketmind/**/*chain*", "/opt/marketmind/**/*option_chain*", "/opt/marketmind/**/archive*"):
    hits = glob.glob(pat, recursive=True)
    print(pat, len(hits), hits[:6])
