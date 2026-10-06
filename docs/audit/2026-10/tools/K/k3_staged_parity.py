"""Agent K / k3: staged engine (R2) on REAL data: whole-day replay path vs a minute-by-minute live walk, and
parity against the LIVE 5 Oct 2026 store. Read-only: production code imported, nothing written except stdout.

Run (WSL root, cwd /opt/marketmind/mia):  .venv/bin/python <this file>

For each (session, symbol, side) it computes, with production functions (orchestrator.ideas.staged):
  REPLAY  : find_watch(full day); at = find_breakout_at(full day) only if no watch (exactly simulate_staged:332-333)
  LIVE    : at every minute clock m (bars closed by m), same calls on the prefix; the first 'at' / watch seen is what
            live would emit (live keeps the first stored event: ideas are re-simulated but events are append-only)
  CAUSAL  : like LIVE but find_breakout_at only sees COMPLETE 5-minute buckets (fixes F-002)
Instrumentation: every bar list handed to the functions is a TrackedBars list recording the max bar END time the
function iterated; for LIVE/CAUSAL it must be <= the clock (future-read check).
"""
from __future__ import annotations

import collections
import json
import sqlite3
import sys
from datetime import date, datetime, time, timedelta

sys.path.insert(0, "/opt/marketmind/mia")
from orchestrator.ideas.equity import daily_contexts  # noqa: E402
from orchestrator.ideas.params import load_params  # noqa: E402
from orchestrator.ideas.series import IST, bars_from_kite  # noqa: E402
from orchestrator.ideas import staged as S  # noqa: E402
from replay_lab.tools.catalogue import option_underlyings  # noqa: E402

D = "/opt/marketmind/mia/replay_lab/data"
SESSIONS = [date.fromisoformat(x) for x in (sys.argv[1:] or ["2026-09-30", "2026-10-01", "2026-10-05"])]
OUT = "/tmp/k3_rows_" + "_".join(x.isoformat() for x in SESSIONS) + ".json"


class TrackedBars(list):
    """list of Bars that records the latest bar end time any consumer iterated or indexed."""
    max_end = None

    def _note(self, bar):
        end = bar.ts + timedelta(minutes=1)
        if TrackedBars.max_end is None or end > TrackedBars.max_end:
            TrackedBars.max_end = end

    def __iter__(self):
        for bar in list.__iter__(self):
            self._note(bar)
            yield bar

    def __getitem__(self, i):
        out = list.__getitem__(self, i)
        if isinstance(out, list):
            for b in out:
                self._note(b)
            return TrackedBars(out)
        self._note(out)
        return out


def load(path):
    try:
        return bars_from_kite(json.load(open(path))["candles"])
    except FileNotFoundError:
        return []


def minutes_for(symbol):
    name = "NIFTY_50" if symbol == "NIFTY 50" else symbol
    return load(f"{D}/minute_history/minute/{name}.json") or load(f"{D}/universe/minute/{symbol}.json")


def daily_for(symbol):
    if symbol == "NIFTY 50":
        return load(f"{D}/minute_history/day/NIFTY_50.json") or load(f"{D}/history/NIFTY_50_day.json")
    return load(f"{D}/universe/day/{symbol}.json")


def first_stage(prev, bars, side, params, index, causal=False):
    setup = S.find_watch("X", prev, bars, side, params)
    at = None
    if setup is None and not index:
        src = bars
        if causal:  # drop the forming 5-minute bucket
            last_end = bars[-1].ts + timedelta(minutes=1)
            src = ([b for b in bars if b.ts.replace(minute=b.ts.minute // 5 * 5) + timedelta(minutes=5) <= last_end])
        at = S.find_breakout_at(prev, src, side, params) if src else None
    return setup, at


def main():
    params = load_params()
    sp = params["staged"]
    print("config_version(now)", params.get("config_version"), "staged params", {k: sp[k] for k in ("earliest", "latest_watch", "watch_hold_minutes", "at_volume_ratio", "gap_level")})
    fno = option_underlyings()
    symbols = ["NIFTY 50"] + sorted(fno)
    rows = []
    future_reads = 0
    for symbol in symbols:
        minutes = minutes_for(symbol)
        daily = daily_for(symbol)
        if not minutes or not daily:
            continue
        ctxs = daily_contexts(symbol, daily)
        print("progress", symbol, file=sys.stderr, flush=True)
        index = symbol == "NIFTY 50"
        for session in SESSIONS:
            prev = [c for c in ctxs if c.session < session]
            bars = [b for b in minutes if b.session == session]
            if not prev or not bars:
                continue
            prev = prev[-1]
            for side in ("CE", "PE"):
                setup, at = first_stage(prev, TrackedBars(bars), side, sp, index)
                replay = ("WATCH", setup.watch_at, setup.spot_at_watch) if setup else ("AT", at[0], at[1]) if at else None
                live = causal = None
                watch_at = setup.watch_at if setup else None
                for n in range(1, len(bars) + 1):
                    clock = bars[n - 1].ts + timedelta(minutes=1)          # pass right after minute n closed
                    if watch_at is not None and clock < watch_at and n % 10:
                        # find_watch is prefix-monotonic (first qualifying bar); before watch_at only 'at' can fire
                        a2 = None if index else S.find_breakout_at(prev, bars[:n], side, sp)
                        if a2 and live is None:
                            live = ("AT", a2[0], a2[1], clock)
                        if causal is None and not index:
                            ends = clock
                            src = [b for b in bars[:n] if b.ts.replace(minute=b.ts.minute // 5 * 5) + timedelta(minutes=5) <= ends]
                            a3 = S.find_breakout_at(prev, src, side, sp) if src else None
                            if a3:
                                causal = ("AT", a3[0], a3[1], clock)
                        if live and causal:
                            break
                        continue
                    instrument = n % 10 == 0
                    prefix = TrackedBars(bars[:n]) if instrument else bars[:n]
                    TrackedBars.max_end = None
                    if live is None:
                        s2, a2 = first_stage(prev, prefix, side, sp, index)
                        if instrument and TrackedBars.max_end and TrackedBars.max_end > clock:
                            future_reads += 1
                        if s2:
                            live = ("WATCH", s2.watch_at, s2.spot_at_watch, clock)
                        elif a2:
                            live = ("AT", a2[0], a2[1], clock)
                    if causal is None:
                        s3, a3 = first_stage(prev, prefix, side, sp, index, causal=True)
                        if s3:
                            causal = ("WATCH", s3.watch_at, s3.spot_at_watch, clock)
                        elif a3:
                            causal = ("AT", a3[0], a3[1], clock)
                    if live and causal:
                        break
                if replay is None and live is None and causal is None:
                    continue
                rows.append({"session": session.isoformat(), "symbol": symbol, "side": side,
                             "replay": replay, "live": live, "causal": causal})
    def fmt(x):
        return None if x is None else [x[0], x[1].astimezone(IST).strftime("%H:%M"), round(x[2], 2)] + ([x[3].astimezone(IST).strftime("%H:%M")] if len(x) > 3 else [])
    cats = collections.Counter()
    detail = collections.defaultdict(list)
    for r in rows:
        rp, lv, ca = r["replay"], r["live"], r["causal"]
        key = []
        if (rp and rp[0]) != (lv and lv[0]) or (rp and lv and rp[1] != lv[1]):
            key.append(f"REPLAY_{rp[0] if rp else 'NONE'}_vs_LIVE_{lv[0] if lv else 'NONE'}")
        else:
            key.append("REPLAY==LIVE")
        if lv and lv[0] == "AT" and lv[1] > lv[3]:
            key.append("LIVE_AT_STAMPED_IN_FUTURE(F-002)")
        if lv and ca and (lv[0], lv[1]) != (ca[0], ca[1]):
            key.append("LIVE!=CAUSAL")
        if lv and not ca:
            key.append("LIVE_ONLY_vs_CAUSAL")
        k = " & ".join(key)
        cats[(r["session"], k)] += 1
        if k != "REPLAY==LIVE":
            detail[k].append({**r, "replay": fmt(rp), "live": fmt(lv), "causal": fmt(ca)})
    print("future reads by live/causal walk (max bar end > clock):", future_reads)
    print("rows with any stage:", len(rows))
    for (s, k), n in sorted(cats.items()):
        print(f"  {s}  {k}: {n}")
    for k, items in detail.items():
        print("##", k, len(items))
        for it in items[:12]:
            print("   ", json.dumps(it, default=str))
    json.dump({"rows": [{**r, "replay": fmt(r["replay"]), "live": fmt(r["live"]), "causal": fmt(r["causal"])} for r in rows]},
              open(OUT, "w"), default=str)

    # ---- parity with the LIVE store, 5 Oct 2026 ----
    c = sqlite3.connect("file:/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3?mode=ro", uri=True)
    live_ev = collections.defaultdict(dict)
    for sym, fam, typ, at, price, det, void, eid in c.execute(
            "select i.symbol, i.family, e.type, e.at, e.price, e.detail_json, e.void_reason, e.event_id from idea_events e "
            "join ideas i using(idea_id) where e.mode='LIVE' and i.opened_session='2026-10-05' and i.family like 'STAGED%' "
            "and e.type in ('WATCHLIST','IDEA') order by e.at"):
        d = json.loads(det or "{}")
        side = "CE" if fam == "STAGED_BREAKOUT" else "PE"
        sym = "NIFTY 50" if sym == "NIFTY" else sym
        key = (sym, side)
        if typ == "WATCHLIST" and "WATCH" not in live_ev[key]:
            live_ev[key]["WATCH"] = (at[11:16], d.get("spot"), eid)
        if typ == "IDEA" and d.get("condition") == "at" and d.get("cycle", 1) == 1 and "AT" not in live_ev[key]:
            live_ev[key]["AT"] = (at[11:16], price, eid)
    recv = dict(c.execute("select event_id, received_at from notification_inbox where event_at like '2026-10-05%'").fetchall())
    ours = {(r["symbol"], r["side"]): r for r in rows if r["session"] == "2026-10-05"}
    par = collections.Counter()
    examples = collections.defaultdict(list)
    for key in sorted(set(live_ev) | set(ours)):
        L = live_ev.get(key, {})
        R = ours.get(key)
        rep = fmt(R["replay"]) if R and R["replay"] else None
        walk = fmt(R["live"]) if R and R["live"] else None
        stored = ("WATCH", *L["WATCH"]) if "WATCH" in L else ("AT", *L["AT"]) if "AT" in L else None
        if stored is None and rep is None:
            continue
        both = "AT" in L and "WATCH" in L
        if stored and rep and stored[0] == rep[0] and stored[1] == rep[1]:
            cls = "MATCH_REPLAY"
        elif stored and walk and stored[0] == walk[0] and stored[1] == walk[1]:
            cls = "MATCH_LIVE_WALK_ONLY"
        elif stored and not rep:
            cls = "LIVE_ONLY"
        elif rep and not stored:
            cls = "REPLAY_ONLY"
        else:
            cls = "BOTH_DIFFER"
        if both:
            cls += "+LIVE_HAS_AT_AND_WATCH"
        par[cls] += 1
        r_at = recv.get(stored[3]) if stored else None
        examples[cls].append({"key": key, "live_store": stored[:3] if stored else None, "received_at": r_at,
                              "replay": rep, "live_walk": walk})
    print("== 5 Oct parity live store vs replay (first stage per symbol/side):", dict(par))
    for cls, items in examples.items():
        print("##", cls, len(items))
        for it in items[:10]:
            print("   ", json.dumps(it, default=str))


if __name__ == "__main__":
    main()
