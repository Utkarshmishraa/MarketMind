"""Agent K / k5: (A) signal_engine replay_report (R4): determinism + truncation (future-read) test on real minute
history; (B) Orchestrator Day replay (R5): replay_day on the 5 Oct NIFTY 5m bars vs the LIVE decisions recorded that
day (regime / ema_200 parity, C-001). Read-only.
"""
from __future__ import annotations

import collections
import hashlib
import json
import sqlite3
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

sys.path.insert(0, "/opt/marketmind/mia")
from signal_engine.config import load_config  # noqa: E402
from signal_engine.replay_report import run_symbol, _digest  # noqa: E402
from signal_engine.rules import to_ist  # noqa: E402
from signal_engine.warmup import load_minute_history  # noqa: E402

MH = Path("/opt/marketmind/mia/replay_lab/data/minute_history/minute")
EVAL = ["2026-09-30", "2026-10-01", "2026-10-05"]
CUTS = ["10:00", "11:30", "13:00", "14:25"]


def sig_key(s):
    return (s["signal_id"], s["side"], s["close_ts"], round(s["entry"], 4), round(s["invalidation"], 4))


def part_a():
    cfg = load_config(None)
    symbols = ["NIFTY_50", "NIFTY_BANK", "RELIANCE", "HDFCBANK", "ICICIBANK", "AXISBANK", "TATASTEEL", "INFY",
               "APLAPOLLO", "SHRIRAMFIN", "LT", "BHARTIARTL", "M&M", "SBIN", "TCS", "ADANIENT"]
    total_sig = det_fail = trunc_runs = trunc_diff = 0
    diffs = []
    for sym in symbols:
        f = MH / f"{sym}.json"
        if not f.exists():
            continue
        bars = load_minute_history(f, date(2100, 1, 1))
        ev = set(EVAL)
        r1 = run_symbol(sym, bars, cfg, ev)
        r2 = run_symbol(sym, bars, cfg, ev)
        if _digest(r1) != _digest(r2):
            det_fail += 1
        total_sig += len(r1.signals)
        full = {sig_key(s) for s in r1.signals}
        for S in EVAL:
            for cut in CUTS:
                from signal_engine.bars import IST as SIST
                T = datetime.combine(date.fromisoformat(S), time.fromisoformat(cut), tzinfo=SIST)
                part = [b for b in bars if to_ist(b.ts_open) + timedelta(minutes=1) <= T]
                rt = run_symbol(sym, part, cfg, ev)
                trunc_runs += 1
                want = {k for k in full if datetime.fromisoformat(k[2]) <= T}
                got = {k for k in (sig_key(s) for s in rt.signals) if datetime.fromisoformat(k[2]) <= T}
                if want != got:
                    trunc_diff += 1
                    diffs.append((sym, S, cut, sorted(want - got)[:3], sorted(got - want)[:3]))
    print(f"(A) signal_engine replay: symbols={len(symbols)} signals={total_sig} determinism_failures={det_fail} "
          f"truncation_runs={trunc_runs} truncation_mismatches={trunc_diff}")
    for d in diffs[:10]:
        print("   ", d)


def part_b():
    from orchestrator.replay import ReplayBar, ReplayRequest, replay_day
    from orchestrator.ideas.series import bars_from_kite
    raw = bars_from_kite(json.load(open(MH / "NIFTY_50.json"))["candles"])
    # 1m -> 5m (09:15 anchored), last 14 days before + the session, like fetch_replay_session
    S = date(2026, 10, 5)
    start = datetime.combine(S - timedelta(days=14), time(9, 15)).replace(tzinfo=raw[0].ts.tzinfo)
    buckets = collections.OrderedDict()
    for b in raw:
        if b.ts < start or b.session > S:
            continue
        k = b.ts.replace(minute=b.ts.minute // 5 * 5, second=0)
        buckets.setdefault(k, []).append(b)
    bars = []
    for k, g in buckets.items():
        if len(g) != 5:
            continue
        bars.append(ReplayBar(open_time=k, close_time=k + timedelta(minutes=5), open=g[0].open, high=max(x.high for x in g),
                              low=min(x.low for x in g), close=g[-1].close, volume=int(sum(x.volume for x in g))))
    c = sqlite3.connect("file:/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3?mode=ro", uri=True)
    rows = c.execute("select id, created_at, decision, payload_json from decisions where created_at >= '2026-10-05T03:45' "
                     "and created_at <= '2026-10-05T10:00' order by created_at").fetchall()
    rec = []
    sample_keys = None
    for rid, created, dec, payload in rows:
        p = json.loads(payload)
        if sample_keys is None:
            sample_keys = sorted(p)[:40]
        rec.append({"decision_id": rid, "decision": dec, "created_at": created, "reasons": [], "p": p})
    print("(B) live decisions 5 Oct in session:", len(rec), "payload keys sample:", sample_keys)
    out = replay_day(ReplayRequest(session_date=S, candles=bars), [{k: v for k, v in r.items() if k != "p"} for r in rec])
    out2 = replay_day(ReplayRequest(session_date=S, candles=bars), [{k: v for k, v in r.items() if k != "p"} for r in rec])
    print("    Day replay deterministic:", json.dumps(out, sort_keys=True, default=str) == json.dumps(out2, sort_keys=True, default=str),
          "rows", len(out["timeline"]), "report_id", out["report_id"][:12])

    def find(d, keys):
        for k in keys:
            if isinstance(d, dict) and k in d:
                d = d[k]
            else:
                return None
        return d
    # live regime / ema_200 per decision vs replay at the latest closed bar
    tl = {r["timestamp"]: r for r in out["timeline"]}
    stamps = sorted(tl)
    agree = disagree = ema_n = 0
    ema_diff = []
    examples = []
    for r in rec:
        p = r["p"]
        live_regime = (find(p, ["analysis", "regime", "regime"]) or find(p, ["regime", "regime"]) or find(p, ["regime"]))
        live_ema = (find(p, ["analysis", "technical", "ema_200"]) or find(p, ["technical", "ema_200"]))
        live_ts = (find(p, ["analysis", "technical", "timestamp"]) or find(p, ["technical", "timestamp"]))
        if not live_regime or not live_ts:
            continue
        # live technical timestamp = open of last closed 5m bar; replay row keyed by close time
        try:
            key = (datetime.fromisoformat(live_ts) + timedelta(minutes=5)).isoformat()
        except Exception:
            continue
        row = tl.get(key)
        if row is None:
            continue
        lr = live_regime if isinstance(live_regime, str) else str(live_regime)
        if lr == row["regime"]:
            agree += 1
        else:
            disagree += 1
            if len(examples) < 8:
                examples.append((r["created_at"], key, lr, row["regime"]))
    print(f"    regime parity live-decision vs Day replay at same bar: agree={agree} disagree={disagree}")
    for e in examples:
        print("     ", e)


if __name__ == "__main__":
    part_a()
    try:
        part_b()
    except Exception as exc:  # report, do not hide
        import traceback
        traceback.print_exc()
