"""Agent K / k4: R1 replay_lab.replay_ideas (equity 15m + intraday option 5m) on REAL data.
(a) determinism: run twice, hash the ideas; (b) parity with the LIVE store and the REPLAY store for 5 Oct 2026;
(c) prefix / live-walk future-read test for simulate_equity and simulate_options.
Read-only: persist=False, fetch_missing=False, report directory redirected to /tmp.
"""
from __future__ import annotations

import asyncio
import collections
import hashlib
import json
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, "/opt/marketmind/mia")
import replay_lab.replay_ideas as RI  # noqa: E402
from orchestrator.ideas.simulate import by_session, simulate_equity, simulate_options  # noqa: E402
from orchestrator.ideas.equity import daily_contexts  # noqa: E402
from orchestrator.ideas.params import load_params  # noqa: E402
from orchestrator.ideas.series import IST  # noqa: E402
from replay_lab.tools.catalogue import load_contracts, option_underlyings  # noqa: E402

RI.REPORTS = Path("/tmp/k4_reports")
CAPTURE = {}
_orig_validate = RI.validate


def _cap(ideas, notes, *a, **k):
    CAPTURE["ideas"], CAPTURE["notes"] = list(ideas), list(notes)
    return _orig_validate(ideas, notes, *a, **k)


RI.validate = _cap


def canon(ideas):
    out = []
    for i in sorted(ideas, key=lambda x: x.idea_id):
        out.append([i.idea_id, i.kind, i.symbol, i.side, i.family, i.status, i.notify,
                    [[e.event_id, e.type, e.at.isoformat(), round(e.price, 4)] for e in i.events]])
    return out


def run_once(sessions):
    report = asyncio.run(RI.run(sessions, fetch_missing=False, persist=False))
    ideas = CAPTURE["ideas"]
    blob = json.dumps(canon(ideas), sort_keys=True).encode()
    rep = {k: v for k, v in report.items() if k != "generated_at"}
    return ideas, hashlib.sha256(blob).hexdigest(), hashlib.sha256(json.dumps(rep, sort_keys=True, default=str).encode()).hexdigest(), report


def main():
    sessions = [date(2026, 10, 1), date(2026, 10, 5)]
    a, ha, ra, rep = run_once(sessions)
    b, hb, rb, _ = run_once(sessions)
    print("R1 determinism: ideas", len(a), len(b), "ideas-hash equal:", ha == hb, "report(sans generated_at) equal:", ra == rb)
    print("R1 notes:", rep["notes"], "option_history_fetch:", rep.get("option_history_fetch"))
    print("R1 config_version", rep["config_version"], "algorithm_version", rep["algorithm_version"])

    # ---- parity on 5 Oct against LIVE and REPLAY stores ----
    mine = {i.idea_id: i for i in a if i.opened_session == date(2026, 10, 5)}
    for label, path in (("LIVE", "/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3"),
                        ("REPLAY-STORE", "/opt/marketmind/mia/replay_lab/data/replay.sqlite3")):
        c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        stored = {}
        for iid, fam, sym, side, payload in c.execute(
                "select idea_id, family, symbol, side, payload_json from ideas where opened_session='2026-10-05' "
                "and family not like 'STAGED%'"):
            stored[iid] = (fam, sym, side, json.loads(payload))
        first = {}
        for iid, typ, at, price in c.execute(
                "select idea_id, type, at, price from idea_events where type='NEW_IDEA' and at like '2026-10-05%'"):
            first[iid] = (at, price)
        only_store = sorted(set(stored) - set(mine))
        only_mine = sorted(set(mine) - set(stored))
        common = set(stored) & set(mine)
        diff_entry = []
        for iid in common:
            e = next((x for x in mine[iid].events if x.type == "NEW_IDEA"), None)
            if e and iid in first and (e.at.isoformat() != first[iid][0] or abs(e.price - first[iid][1]) > 1e-6):
                diff_entry.append((mine[iid].symbol, mine[iid].family, first[iid], (e.at.isoformat(), e.price)))
        print(f"== parity 5 Oct vs {label}: store={len(stored)} replay(now)={len(mine)} common={len(common)} "
              f"store_only={len(only_store)} replay_only={len(only_mine)} common_entry_differs={len(diff_entry)}")
        for iid in only_store[:15]:
            f, s, sd, p = stored[iid]
            print("   STORE_ONLY", f, s, sd, p.get("entry_at"), p.get("entry"), p.get("status"))
        for iid in only_mine[:15]:
            i = mine[iid]
            print("   REPLAY_ONLY", i.family, i.symbol, i.side, i.entry_at.isoformat(), i.entry, i.status)
        for d in diff_entry[:10]:
            print("   ENTRY_DIFF", d)
        # lifecycle outcome difference on common ideas
        st = collections.Counter()
        for iid in common:
            st[(stored[iid][3].get("status"), mine[iid].status)] += 1
        print("   status(store, replay-now) on common:", dict(st))

    # ---- prefix and live-walk test (equity 15m), 1 Oct and 5 Oct ----
    params = load_params()
    U = RI.UNIVERSE
    universe = RI.members()
    problems, walk_only, replay_only, checked = [], [], [], 0
    symbols = sorted({i.symbol for i in a if i.kind == "EQUITY"})
    for symbol in symbols:
        daily = RI._load(U / "day" / f"{symbol}.json")
        intraday15 = RI._load(U / "15minute" / f"{symbol}.json")
        for S in sessions:
            sess_bars = [b for b in intraday15 if b.session == S]
            prior15 = [b for b in intraday15 if b.session < S][-26 * 5:]
            warm = sorted({b.session for b in prior15})[-5:]
            prior15 = [b for b in prior15 if b.session in warm]
            daily_pit = [b for b in daily if b.session < S]          # point-in-time daily: no bar of S or later
            full = simulate_equity(symbol, daily, prior15 + sess_bars, 15, warm + [S], params)
            full_ev = {(i.idea_id, e.type, e.at, round(e.price, 4)) for i in full for e in i.events if e.at.astimezone(IST).date() == S}
            seen = set()
            for n in range(1, len(sess_bars) + 1):
                clock = sess_bars[n - 1].ts + timedelta(minutes=15)
                part = simulate_equity(symbol, daily_pit, prior15 + sess_bars[:n], 15, warm + [S], params)
                for i in part:
                    for e in i.events:
                        if e.at.astimezone(IST).date() == S:
                            if e.at > clock:
                                problems.append((symbol, str(S), e.type, e.at.isoformat(), "stamped after clock", clock.isoformat()))
                            seen.add((i.idea_id, e.type, e.at, round(e.price, 4)))
            checked += 1
            # closing events at 15:30 use the day bar of S (known after the close): exclude from comparison
            def core(s):
                return {x for x in s if x[2].astimezone(IST).strftime("%H:%M") != "15:30"}
            for x in core(seen) - core(full_ev):
                walk_only.append((symbol, str(S), x[1], x[2].astimezone(IST).strftime("%H:%M"), x[3]))
            for x in core(full_ev) - core(seen):
                replay_only.append((symbol, str(S), x[1], x[2].astimezone(IST).strftime("%H:%M"), x[3]))
    print(f"== equity live-walk (15m clock) symbol-sessions={checked} future-stamps={len(problems)} "
          f"walk_only={len(walk_only)} replay_only={len(replay_only)}")
    for p in (problems[:5] + walk_only[:15] + replay_only[:15]):
        print("   ", p)

    # ---- options (5m) live-walk on symbols with an intraday option idea ----
    fno = option_underlyings()
    opt_syms = sorted({i.symbol for i in a if i.kind == "OPTION"} & fno)
    o_walk_only, o_replay_only, o_future = [], [], []
    for symbol in opt_syms:
        daily = RI._load(U / "day" / f"{symbol}.json")
        five = RI._load(U / "5minute" / f"{symbol}.json")
        contracts = load_contracts(symbol)
        cached = {c.tradingsymbol for c in contracts if (U / "options" / f"{c.tradingsymbol}.json").exists()}
        obars = RI.option_bars(cached, contracts)
        for S in sessions:
            sb = [b for b in five if b.session == S]
            prior = [b for b in five if b.session < S]
            warm = sorted({b.session for b in prior})[-5:]
            prior = [b for b in prior if b.session in warm]
            full = simulate_options(symbol, daily, prior + sb, warm + [S], contracts, obars, params)
            full_ev = {(i.idea_id, e.type, e.at, round(e.price, 4)) for i in full for e in i.events if e.at.astimezone(IST).date() == S}
            daily_pit = [b for b in daily if b.session < S]
            seen = set()
            for n in range(1, len(sb) + 1):
                clock = sb[n - 1].ts + timedelta(minutes=5)
                ob = {k: [b for b in v if b.ts + timedelta(minutes=5) <= clock] for k, v in obars.items()}
                part = simulate_options(symbol, daily_pit, prior + sb[:n], warm + [S], contracts, ob, params)
                for i in part:
                    for e in i.events:
                        if e.at.astimezone(IST).date() == S:
                            if e.at > clock:
                                o_future.append((symbol, str(S), e.type, e.at.isoformat(), clock.isoformat()))
                            seen.add((i.idea_id, e.type, e.at, round(e.price, 4)))
            for x in seen - full_ev:
                o_walk_only.append((symbol, str(S), x[1], x[2].astimezone(IST).strftime("%H:%M"), x[3]))
            for x in full_ev - seen:
                o_replay_only.append((symbol, str(S), x[1], x[2].astimezone(IST).strftime("%H:%M"), x[3]))
    print(f"== options live-walk (5m clock) symbols={len(opt_syms)} future-stamps={len(o_future)} "
          f"walk_only={len(o_walk_only)} replay_only={len(o_replay_only)}")
    for p in (o_future[:5] + o_walk_only[:15] + o_replay_only[:15]):
        print("   ", p)


if __name__ == "__main__":
    main()
