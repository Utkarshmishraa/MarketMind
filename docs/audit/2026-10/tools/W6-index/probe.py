"""W6 probe (read-only): index data coverage in the replay cache, using the COMMITTED c2a4309 snapshot of mia."""
import sys, os, collections, glob, json
sys.path.insert(0, os.environ["W6_MIA"])
from replay_lab.backtest import load_config, data_root
from replay_lab.backtest.data import Cache, nse_symbol
config = load_config(); root = data_root(config); cache = Cache(root, config)
print("root", root)
und = cache.underlyings(); print("underlyings", len(und), [u for u in und if not u.isalpha() or u.startswith(("NIFTY","BANK","FIN","MIDCP"))])
cat = cache.contracts()
for u in ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"):
    sym = nse_symbol(u, config)
    print("==", u, sym, "lot", cat.get(u, [None])[0].lot_size if cat.get(u) else None, "contracts", len(cat.get(u, [])))
    for kind in ("day", "5minute", "minute"):
        b = cache.bars(kind, sym)
        if not b: print("  ", kind, "NONE"); continue
        ses = sorted({x.session for x in b}); per = collections.Counter(x.session.year for x in b)
        sesy = collections.Counter(s.year for s in ses)
        print("  ", kind, len(b), "bars", len(ses), "sessions", ses[0], ses[-1], "sessions/yr", dict(sorted(sesy.items())))
        if kind != "day":
            vol0 = sum(1 for x in b if not x.volume); print("     zero-volume bars", vol0)
            bps = collections.Counter(len([x for x in b if x.session == s]) for s in ses[-60:]); print("     bars/session last60", dict(bps))
    print("   paths", [str(p) for p in cache.existing_paths("5minute", sym)][:3])
# real option minute files for index underlyings
d = os.path.join(root, "backtest", "options_minute")
for base in [d, os.path.join(root, "universe", "options_minute"), os.path.join(root, "history")]:
    if not os.path.isdir(base): print("no dir", base); continue
    names = os.listdir(base)
    for pfx in ("NIFTY2", "NIFTY1", "BANKNIFTY", "FINNIFTY"):
        sel = [n for n in names if n.startswith(pfx)]
        print(base, pfx, len(sel), sel[:3])
