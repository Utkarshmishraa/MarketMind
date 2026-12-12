"""Offline comparison of legacy and causal quote selection for recorded option ideas."""
import sqlite3, json, collections, datetime as dt, os, re, bisect, statistics as st
import argparse, gzip
from pathlib import Path
from option_charges import load_costs, backtest_costs, schedule_for_trade, trade_net
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("ideas", type=Path)
parser.add_argument("database", type=Path)
parser.add_argument("sessions", type=Path)
parser.add_argument("--capital", type=float, default=100_000)
parser.add_argument("--trade-risk", type=float, default=0.005)
parser.add_argument("--open-risk", type=float, default=0.02)
parser.add_argument("--daily-loss", type=float, default=0.02)
parser.add_argument("--daily-count", type=int)
args = parser.parse_args()
if min(args.capital, args.trade_risk, args.open_risk, args.daily_loss) <= 0:
    parser.error("capital and risk fractions must be positive")
base = backtest_costs(load_costs())
I = {i['id']: i for i in json.load(args.ideas.open(encoding='utf8')) if i['kind'] == 'OPTION' and i['tsym'] and i['lot']}
c = sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)
def when(s):
    d = dt.datetime.fromisoformat(str(s).replace(' ', 'T')); return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
ex = {}
for iid, at in c.execute("select idea_id,at from idea_events where mode='LIVE' and type in ('STOP_HIT','TRAILING_STOP_HIT','TIME_EXIT','TARGET_HIT','TARGET_3_HIT','EXPIRY_EXIT') and coalesce(void_reason,'')='' order by at"):
    ex[iid] = when(at)
need = collections.defaultdict(set); T = {}
for iid, at, pj in c.execute("select idea_id,entry_at,payload_json from ideas where mode='LIVE' and entry_at is not null"):
    if iid in I and iid in ex:
        t0, t1 = when(at), ex[iid]; T[iid] = (t0, t1, bool(json.loads(pj).get('notify')))
        need[t0.astimezone(dt.timezone(dt.timedelta(hours=5, minutes=30))).date().isoformat()].add(I[iid]['tsym'])
        need[t1.astimezone(dt.timezone(dt.timedelta(hours=5, minutes=30))).date().isoformat()].add(I[iid]['tsym'])
Q = collections.defaultdict(list)
SYM = re.compile(r'"tradingsymbol":"([^"]+)"'); BID = re.compile(r'"bidprice":([\d.]+)'); ASK = re.compile(r'"askPrice":([\d.]+)'); REC = re.compile(r'^\{"r":"([^"]+)"')
for day, syms in sorted(need.items()):
    for f in ('option_quotes.ndjson', 'desk_quotes.ndjson'):
        p = args.sessions / day / f
        if not p.exists():
            p = p.with_suffix(p.suffix + ".gz")
        if not p.exists(): continue
        reader = gzip.open if p.suffix == ".gz" else open
        with reader(p, "rt", encoding="utf8") as fh:
            for line in fh:
                m = SYM.search(line)
                if not m or m[1] not in syms: continue
                b, a, r = BID.search(line), ASK.search(line), REC.match(line)
                if b and a and r and float(b[1]) > 0 and float(a[1]) >= float(b[1]):
                    Q[(day, m[1])].append((dt.datetime.fromisoformat(r[1]), float(b[1]), float(a[1])))
for v in Q.values(): v.sort()
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
def quote(sym, t):
    v = Q.get((t.astimezone(IST).date().isoformat(), sym))
    if not v: return None
    i = bisect.bisect_left(v, (t,))
    cand = [x for x in v[max(0, i-1):i+2] if abs((x[0]-t).total_seconds()) <= 120]
    after = [x for x in cand if x[0] >= t]
    return (after or cand or [None])[0]
def causal_quote(sym, decision):
    quotes = Q.get((decision.astimezone(IST).date().isoformat(), sym), ())
    i = bisect.bisect_left(quotes, (decision,))
    if i < len(quotes) and (quotes[i][0] - decision).total_seconds() <= 120:
        return quotes[i]
    return None

def summarize(rows):
    daily = collections.defaultdict(list)
    for day, value in rows:
        daily[day].append(value)
    means = [st.mean(values) for values in daily.values()]
    return dict(n=len(rows), days=len(means),
                trade_mean=st.mean(value for _, value in rows) if rows else None,
                daily_mean=st.mean(means) if means else None,
                daily_se=st.stdev(means) / len(means)**0.5 if len(means) > 1 else None)

def initial_stop(payload, events):
    values = [(payload.get("exit_state") or {}).get("initial_stop")]
    values.extend(d.get("stop") for kind, d in events if kind in ("NEW_IDEA", "ACTIVATED"))
    values.extend(d.get("previous_stop") for kind, d in events if kind == "STOP_TRAILED")
    if not any(kind.startswith(("STOP_TO_COST", "STOP_TRAILED", "TARGET")) for kind, _ in events):
        values.append(payload.get("stop"))
    return next((v for v in values if isinstance(v, (float, int)) and v > 0), None)

payloads = {iid: json.loads(raw) for iid, raw in c.execute(
    "SELECT idea_id,payload_json FROM ideas WHERE mode='LIVE' AND kind='OPTION'") if iid in T}
events = collections.defaultdict(list)
for iid, kind, raw in c.execute(
    "SELECT idea_id,type,detail_json FROM idea_events WHERE mode='LIVE' AND coalesce(void_reason,'')='' ORDER BY at,event_id"
):
    if iid in T:
        events[iid].append((kind, json.loads(raw or "{}")))
c.close()
fills = {}

def replay(select, causal=False):
    scored, coverage = {}, collections.Counter()
    for iid, (start, end, notified) in T.items():
        idea = I[iid]
        if causal and end <= start:
            coverage["invalid_decision_order"] += 1
            continue
        entry, exit_ = select(idea["tsym"], start), select(idea["tsym"], end)
        if entry is None or exit_ is None:
            coverage["no_entry" if entry is None else "no_exit"] += 1
            continue
        if causal and exit_[0] <= entry[0]:
            coverage["invalid_quote_order"] += 1
            continue
        basis = schedule_for_trade(base, start.astimezone(IST).date(), end.astimezone(IST).date())[0]
        result = trade_net(entry[2], exit_[1], int(idea["lot"]), basis, entry_quoted=True,
                           exit_quoted=True, symbol=idea["tsym"])
        if result["net_rupees"] is None:
            coverage["unpriced_costs"] += 1
            continue
        if causal:
            stop = initial_stop(payloads.get(iid, {}), events[iid])
            lot = int(idea["lot"])
            risk = None
            if stop is not None and stop < entry[2]:
                stopped = trade_net(entry[2], stop, lot,
                                    schedule_for_trade(base, start.astimezone(IST).date(), start.astimezone(IST).date())[0],
                                    entry_quoted=True, symbol=idea["tsym"])
                if stopped["net_rupees"] is not None:
                    risk = -stopped["net_rupees"]
            fills[iid] = (entry[0], exit_[0], entry[2] * lot, risk, result["net_rupees"])
        scored[iid] = (idea["day"], result["net_rupees"] / (entry[2] * idea["lot"]) * 100)
    return scored, dict(coverage)

legacy, legacy_missing = replay(quote)
causal, causal_missing = replay(causal_quote, causal=True)
paired = legacy.keys() & causal.keys()
def constrained_fills():
    held, taken = [], []
    refused, daily_net, count = collections.Counter(), collections.Counter(), collections.Counter()
    for iid, (start, end, outlay, risk, pnl) in sorted(fills.items(), key=lambda item: (item[1][0], item[0])):
        day = start.astimezone(IST).date()
        still_held = []
        for pos in held:
            if pos[0] < start:
                daily_net[pos[0].astimezone(IST).date()] += pos[3]
            else:
                still_held.append(pos)
        held = still_held
        if risk is None:
            reason = "initial_risk_unavailable"
        elif risk > args.capital * args.trade_risk:
            reason = "per_trade_risk"
        elif outlay + sum(pos[1] for pos in held) > args.capital:
            reason = "capital"
        elif risk + sum(pos[2] for pos in held) > args.capital * args.open_risk:
            reason = "open_risk"
        elif daily_net[day] <= -args.capital * args.daily_loss:
            reason = "daily_loss"
        elif args.daily_count is not None and count[day] >= args.daily_count:
            reason = "daily_count"
        else:
            held.append((end, outlay, risk, pnl))
            taken.append(iid)
            count[day] += 1
            continue
        refused[reason] += 1
    return taken, dict(refused)

taken, refused = constrained_fills()
def arm(ids):
    ids = list(ids)
    return {**summarize([causal[i] for i in ids]), "net_rupees": sum(fills[i][4] for i in ids)}

assert len(taken) + sum(refused.values()) == len(fills) == len(causal)
assert set(taken) <= causal.keys()
print(json.dumps({"eligible": len(T),
                  "personal_limits": {"capital": args.capital, "trade_risk": args.trade_risk,
                                      "open_risk": args.open_risk, "daily_loss": args.daily_loss,
                                      "daily_count": args.daily_count},
                  "restricted": arm(taken), "unrestricted": arm(causal),
                  "restricted_first_refusal": refused, "legacy": summarize(legacy.values()),
                  "causal": summarize(causal.values()), "legacy_missing": legacy_missing,
                  "causal_missing": causal_missing,
                  "matched_legacy": summarize([legacy[i] for i in paired]),
                  "matched_causal": summarize([causal[i] for i in paired]),
                  "matched_change": summarize([(causal[i][0], causal[i][1] - legacy[i][1]) for i in paired])},
                 indent=2))
