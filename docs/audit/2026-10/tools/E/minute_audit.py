"""Agent E: audit nightly Kite minute-history JSON files (read-only). usage: python minute_audit.py <dir> [interval_label]"""
import json, sys, glob, os, collections, datetime as dt
d = sys.argv[1]
exp_per_day = int(sys.argv[2]) if len(sys.argv) > 2 else 375
tot = collections.Counter(); per_sym = {}; samples = collections.defaultdict(list)
day_counts = collections.defaultdict(collections.Counter)  # date -> {n_bars: n_symbols}
day_syms = collections.defaultdict(list)
for f in sorted(glob.glob(os.path.join(d, "*.json"))):
    j = json.load(open(f)); sym = j["symbol"]; kind = j.get("kind"); c = j["candles"]
    tot["files"] += 1; tot["bars"] += len(c)
    prev_ts = None; prev_close = None; by_day = collections.defaultdict(list)
    sc = collections.Counter()
    for row in c:
        ts, o, h, l, cl, v = row[:6]
        t = dt.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z")
        if ts[-5:] != "+0530": sc["tz_not_ist"] += 1
        if prev_ts is not None:
            if t == prev_ts: sc["dup_ts"] += 1
            elif t < prev_ts: sc["non_monotonic"] += 1
        by_day[t.date()].append(t)
        if min(o, h, l, cl) <= 0:
            sc["nonpositive_price"] += 1; samples["nonpositive"].append((sym, ts, o, h, l, cl, v))
        if h < max(o, cl) - 1e-9 or l > min(o, cl) + 1e-9 or h < l:
            sc["ohlc_inconsistent"] += 1; samples["ohlc"].append((sym, ts, o, h, l, cl))
        if v < 0: sc["neg_vol"] += 1
        if kind == "STOCK" and v == 0: sc["zero_vol_stock"] += 1
        tm = t.time()
        if not (dt.time(9, 15) <= tm < dt.time(15, 30)): sc["outside_session"] += 1; samples["outside"].append((sym, ts))
        if t.weekday() >= 5: sc["weekend_bar"] += 1; samples["weekend"].append((sym, ts))
        if prev_ts is not None and prev_ts.date() == t.date() and prev_close and cl > 0:
            jump = abs(o - prev_close) / prev_close * 100
            jc = abs(cl - prev_close) / prev_close * 100
            if jc > 5: sc["jump_gt5pct_1m"] += 1; samples["jump"].append((sym, ts, prev_close, cl))
            if o > 0 and abs(o - prev_close)/prev_close*100 > 5: sc["open_gap_gt5pct_in_session"] += 1
        # flat bar
        if o == h == l == cl: sc["flat_bar"] += 1
        prev_ts = t; prev_close = cl
    for day, ts_list in by_day.items():
        n = len(ts_list); day_counts[day][n] += 1
        if n != exp_per_day: day_syms[day].append((sym, n))
        mins = set(x.replace(second=0) for x in ts_list)
        # gaps
        s = sorted(mins)
        if s:
            full = (dt.datetime.combine(day, dt.time(15, 29), s[0].tzinfo) - dt.datetime.combine(day, dt.time(9, 15), s[0].tzinfo)).seconds // 60 + 1
            sc["missing_minutes"] += max(0, full - len(mins)); sc["sym_days"] += 1
            if len(mins) < full: sc["sym_days_with_gap"] += 1
    sc["sessions"] = len(by_day)
    per_sym[sym] = dict(sc)
    for k, v in sc.items():
        if k not in ("sessions",): tot[k] += v
print("TOTAL", dict(tot))
print("DAY BAR-COUNT DISTRIBUTION (n_bars: n_symbols)")
for day in sorted(day_counts): print(day, dict(day_counts[day].most_common(6)), "weekday", day.strftime("%a"))
for k, v in samples.items():
    print("SAMPLES", k, len(v)); [print("  ", x) for x in v[:12]]
print("SYMBOLS with issues:")
for s, sc in per_sym.items():
    bad = {k: v for k, v in sc.items() if k in ("nonpositive_price", "ohlc_inconsistent", "dup_ts", "non_monotonic", "neg_vol", "outside_session", "weekend_bar", "jump_gt5pct_1m", "tz_not_ist")}
    if bad: print(" ", s, bad)
