"""Agent K / k7: Day replay (R5) vs LIVE NIFTY pipeline on 5 Oct 2026, per 5m bar: regime label and EMA200.
LIVE side = decision_evidence analysis.technical / analysis.regime (one sample per distinct technical timestamp).
REPLAY side = orchestrator.replay.replay_day on Kite minute history aggregated to 5m (same 14-day lookback). Read-only."""
import sys, json, sqlite3, collections
from datetime import date, datetime, time, timedelta
sys.path.insert(0, "/opt/marketmind/mia")
from orchestrator.replay import ReplayBar, ReplayRequest, replay_day
from orchestrator.indicators import compute_snapshot
from orchestrator.candles import Candle
from orchestrator.ideas.series import bars_from_kite
S = date(2026, 10, 5)
SHIFT = int(sys.argv[1]) if len(sys.argv) > 1 else 0
raw = bars_from_kite(json.load(open("/opt/marketmind/mia/replay_lab/data/minute_history/minute/NIFTY_50.json"))["candles"])
start = datetime.combine(S - timedelta(days=14), time(9, 15)).replace(tzinfo=raw[0].ts.tzinfo)
b = collections.OrderedDict()
for x in raw:
    if start <= x.ts and x.session <= S:
        b.setdefault(x.ts.replace(minute=x.ts.minute // 5 * 5, second=0), []).append(x)
bars = [ReplayBar(open_time=k, close_time=k + timedelta(minutes=5), open=g[0].open, high=max(y.high for y in g),
                  low=min(y.low for y in g), close=g[-1].close, volume=int(sum(y.volume for y in g))) for k, g in b.items() if len(g) == 5]
out = replay_day(ReplayRequest(session_date=S, candles=bars), [])
tl = {datetime.fromisoformat(r["timestamp"]): r for r in out["timeline"]}
# replay EMA200 per bar (prefix) and a 300-bar-window version (live construction)
cand = [Candle(x.open_time, x.close_time, x.open, x.high, x.low, x.close, x.volume, True, "5m") for x in bars]
ema_prefix, ema_300 = {}, {}
for i, cdl in enumerate(cand):
    if cdl.open_time.date() != S and cdl.open_time.astimezone(tl and next(iter(tl)).tzinfo).date() != S:
        continue
    sess = [c for c in cand[:i+1] if c.open_time.astimezone(next(iter(tl)).tzinfo).date() == S]
    t1 = compute_snapshot(cand[:i+1], "NIFTY", session_candles=sess)
    t2 = compute_snapshot(cand[max(0, i-299):i+1], "NIFTY", session_candles=sess)
    ema_prefix[cdl.close_time] = t1.ema_200 if t1 else None
    ema_300[cdl.close_time] = t2.ema_200 if t2 else None
c = sqlite3.connect("file:/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3?mode=ro", uri=True)
live = {}
for (p,) in c.execute("select payload_json from decision_evidence where created_at >= '2026-10-05T03:45' and created_at <= '2026-10-05T10:05'"):
    a = (json.loads(p).get("analysis") or {})
    t = (a.get("technical") or {})
    r = (a.get("regime") or {})
    if not t.get("timestamp"):
        continue
    close = datetime.fromisoformat(t["timestamp"]) + timedelta(minutes=SHIFT)
    live.setdefault(close, (r.get("regime"), t.get("ema_200"), t.get("close"), t.get("candle_count")))
agree = dis = 0; ex = []; d_live_rep = []; d_live_300 = []; close_diff = 0; flips = 0
for close, (lreg, lema, lclose, n) in sorted(live.items()):
    row = tl.get(close)
    if row is None:
        continue
    if lreg == row["regime"]:
        agree += 1
    else:
        dis += 1
        if len(ex) < 10:
            ex.append((close.isoformat(), "live", lreg, "replay", row["regime"], "candles", n))
    if lclose is not None and abs(lclose - row["spot"]) > 0.01:
        close_diff += 1
    if lema is not None and ema_prefix.get(close) is not None:
        d_live_rep.append(abs(lema - ema_prefix[close]))
        if ema_300.get(close) is not None:
            d_live_300.append(abs(lema - ema_300[close]))
        if (lclose or row["spot"]) and ((row["spot"] > lema) != (row["spot"] > ema_prefix[close])):
            flips += 1
def st(v):
    v = sorted(v); return {"n": len(v), "max": round(v[-1], 2), "median": round(v[len(v)//2], 2)} if v else None
print(f"bars compared={agree+dis} regime agree={agree} disagree={dis} live-close!=replay-close={close_diff}")
print("EMA200 |live - replay(prefix)|:", st(d_live_rep), " |live - replay(300-window)|:", st(d_live_300), " close>EMA200 flips:", flips)
for e in ex: print("  ", e)
print("Day replay deterministic report_id", out["report_id"][:12], "rows", len(out["timeline"]))
