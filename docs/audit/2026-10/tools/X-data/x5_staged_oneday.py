"""X: independent re-derivation of K-011 on ONE date (default 2026-10-01). Read-only; imports deployed production
staged functions. Replay = simulate_staged:332-333 on the whole day. Live = brute-force walk, every minute clock,
prefix of closed 1m bars, first stage = first watch or (if no watch yet) first breakout. No skipping heuristics.
Also: staged.py source hash of the deployed copy so it can be compared with c2a4309."""
import sys, json, hashlib, collections
from datetime import date, timedelta
sys.path.insert(0, "/opt/marketmind/mia")
from orchestrator.ideas.equity import daily_contexts
from orchestrator.ideas.params import load_params
from orchestrator.ideas.series import bars_from_kite
from orchestrator.ideas import staged as S
from replay_lab.tools.catalogue import option_underlyings
print("deployed staged.py sha256", hashlib.sha256(open(S.__file__, "rb").read()).hexdigest()[:16])
D = "/opt/marketmind/mia/replay_lab/data"
SESSION = date.fromisoformat(sys.argv[1] if len(sys.argv) > 1 else "2026-10-01")
def load(p):
    try: return bars_from_kite(json.load(open(p))["candles"])
    except FileNotFoundError: return []
sp = load_params()["staged"]
cats = collections.Counter(); ex = collections.defaultdict(list); n_rows = 0
for sym in sorted(option_underlyings()):
    minutes = load(f"{D}/minute_history/minute/{sym}.json") or load(f"{D}/universe/minute/{sym}.json")
    daily = load(f"{D}/universe/day/{sym}.json")
    if not minutes or not daily: continue
    prev = [c for c in daily_contexts(sym, daily) if c.session < SESSION]
    bars = [b for b in minutes if b.session == SESSION]
    if not prev or not bars: continue
    prev = prev[-1]
    for side in ("CE", "PE"):
        st = S.find_watch(sym, prev, bars, side, sp)
        at = None if st else S.find_breakout_at(prev, bars, side, sp)
        replay = ("WATCH", st.watch_at) if st else ("AT", at[0]) if at else None
        live = None
        for n in range(1, len(bars) + 1):
            clock = bars[n - 1].ts + timedelta(minutes=1)
            pre = bars[:n]
            s2 = S.find_watch(sym, prev, pre, side, sp)
            if s2: live = ("WATCH", s2.watch_at, clock); break
            a2 = S.find_breakout_at(prev, pre, side, sp)
            if a2: live = ("AT", a2[0], clock); break
        if replay is None and live is None: continue
        n_rows += 1
        if replay and live and replay[0] == live[0] and replay[1] == live[1]: k = "SAME"
        else: k = f"replay_{replay[0] if replay else 'NONE'}__live_{live[0] if live else 'NONE'}"
        if live and live[0] == "AT" and live[1] > live[2]: k += "+future_stamp"
        cats[k] += 1
        if k != "SAME": ex[k].append((sym, side, replay and replay[1].strftime("%H:%M"), live and live[1].strftime("%H:%M"), live and live[2].strftime("%H:%M")))
print("session", SESSION, "rows with any first stage", n_rows)
for k, v in sorted(cats.items()): print(" ", k, v)
for k, v in ex.items(): print("##", k, v[:8])
