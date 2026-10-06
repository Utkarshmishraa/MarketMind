"""Agent I (W2-I): boundary / malformed-input reproduction for the pure gate functions (read-only imports).

Prints one line per case: gate | case | result | FAIL-OPEN? (a case is FAIL-OPEN when an input that should block or be
unknown yields PASS / OK / no block). Run: PYTHONDONTWRITEBYTECODE=1 python gate_fuzz.py
"""
from __future__ import annotations

import math
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

MIA = Path(__file__).resolve().parents[5] / "mia"
sys.path.insert(0, str(MIA))

from orchestrator import reward_risk  # noqa: E402
from orchestrator.ideas import liquidity, risk_gate  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
CFG, _ = risk_gate.load_config()
NAN, INF = float("nan"), float("inf")
OUT = []


def report(gate, case, result, should_block):
    passed = result in ("PASS", "OK", None, "ALLOWED")
    flag = "FAIL-OPEN" if (should_block and passed) else ""
    OUT.append(f"{gate} | {case} | {result} | {flag}")


def subject(**kw):
    base = {"idea_id": "s", "event_type": "NEW_IDEA", "kind": "OPTION", "entry": 100.0, "stop": 80.0,
            "targets": [120.0, 130.0, 150.0], "contract": {"lot_size": 50, "underlying": "NIFTY"},
            "at": "2026-10-06T10:30:00+05:30"}
    base.update(kw)
    return base


def check(name, subj, ctx=None, cfg=None):
    return risk_gate._run(name, subj, ctx or {"day_ideas": [], "day_state": {"daily_loss_rupees": 0.0}},
                          cfg or CFG, (cfg or CFG)["idea_gate"])


# --- per_trade_risk (limit Rs 1,500, 1 lot) -------------------------------------------------------------
for label, kw, block in [
    ("normal 20 x 50 = 1000", {}, False),
    ("risk 40 x 50 = 2000 > 1500", {"stop": 60.0}, True),
    ("entry NaN", {"entry": NAN}, True),
    ("stop NaN", {"stop": NAN}, True),
    ("entry inf", {"entry": INF}, True),
    ("lot_size negative -50, risk 2000", {"stop": 60.0, "contract": {"lot_size": -50, "underlying": "NIFTY"}}, True),
    ("lot_size 0, risk unknown", {"stop": 60.0, "contract": {"lot_size": 0, "underlying": "NIFTY"}}, True),
    ("lot_size NaN", {"stop": 60.0, "contract": {"lot_size": NAN, "underlying": "NIFTY"}}, True),
    ("lot_size string '50'", {"stop": 60.0, "contract": {"lot_size": "50", "underlying": "NIFTY"}}, True),
    ("entry string '100'", {"entry": "100"}, True),
    ("stop on wrong side (stop 120 > entry 100), risk 20x50", {"stop": 120.0}, True),
]:
    report("per_trade_risk", label, check("per_trade_risk", subject(**kw))["status"], block)

cfg_lots0 = {**CFG, "idea_gate": {**CFG["idea_gate"], "lots": 0}}
report("per_trade_risk", "config idea_gate.lots = 0, risk 2000", check("per_trade_risk", subject(stop=60.0), cfg=cfg_lots0)["status"], True)
cfg_lotsneg = {**CFG, "idea_gate": {**CFG["idea_gate"], "lots": -1}}
report("per_trade_risk", "config idea_gate.lots = -1, risk 2000", check("per_trade_risk", subject(stop=60.0), cfg=cfg_lotsneg)["status"], True)
cfg_lim_nan = {**CFG, "trading": {**CFG["trading"], "max_risk_per_trade_rupees": NAN}}
report("per_trade_risk", "config limit NaN, risk 2000", check("per_trade_risk", subject(stop=60.0), cfg=cfg_lim_nan)["status"], True)
cfg_lim_inf = {**CFG, "trading": {**CFG["trading"], "max_risk_per_trade_rupees": INF}}
report("per_trade_risk", "config limit .inf (YAML .inf), risk 2000", check("per_trade_risk", subject(stop=60.0), cfg=cfg_lim_inf)["status"], True)

# --- risk_reward ------------------------------------------------------------------------------------------
for label, kw, block in [
    ("T2 exactly 1.5R (entry 100 stop 80 T2 130)", {}, False),
    ("targets on the WRONG side (below entry) 70/60/50", {"targets": [70.0, 60.0, 50.0]}, True),
    ("stop above entry (inverted) 120, T2 130 -> 1.5R abs", {"stop": 120.0, "targets": [110.0, 70.0]}, True),
    ("targets NaN", {"targets": [NAN, NAN]}, True),
    ("single target 1.6R, no T2 (fallback)", {"targets": [132.0]}, False),
    ("targets = string '130'", {"targets": ["120", "130"]}, True),
]:
    report("risk_reward", label, check("risk_reward", subject(**kw))["status"], block)

# --- daily_loss_remaining ---------------------------------------------------------------------------------
for label, state, block in [
    ("loss 0 (Tracker realistic: tracked_setups empty)", {"daily_loss_rupees": 0.0}, False),
    ("loss 2000, risk 1000 > remaining 500", {"daily_loss_rupees": 2000.0}, True),
    ("loss NaN", {"daily_loss_rupees": NAN}, True),
    ("loss negative -5000 (profit reported as negative loss)", {"daily_loss_rupees": -5000.0}, True),
    ("day_state None (Tracker down)", None, True),
]:
    ctx = {"day_ideas": [], "day_state": state}
    report("daily_loss_remaining", label, check("daily_loss_remaining", subject(), ctx)["status"], block)

# day_state_from_tracker validation
today = date(2026, 10, 6)
for label, body, block in [
    ("NaN loss accepted?", {"trade_date": "2026-10-06", "daily_loss_rupees": NAN}, True),
    ("inf loss accepted?", {"trade_date": "2026-10-06", "daily_loss_rupees": INF}, False),
    ("string loss '3000'", {"trade_date": "2026-10-06", "daily_loss_rupees": "3000"}, False),
    ("yesterday's body", {"trade_date": "2026-10-05", "daily_loss_rupees": 0.0}, False),
    ("missing trade_date", {"daily_loss_rupees": 0.0}, False),
]:
    st, why = risk_gate.day_state_from_tracker(body, today)
    report("day_state_from_tracker", label, "ACCEPTED" if st else f"REJECTED ({why})", False)
    if st is not None and isinstance(st.get("daily_loss_rupees"), float) and math.isnan(st["daily_loss_rupees"]):
        r = check("daily_loss_remaining", subject(), {"day_ideas": [], "day_state": st})["status"]
        report("daily_loss_remaining", "after accepting NaN tracker loss", r, True)

# --- time checks ------------------------------------------------------------------------------------------
for label, at, block in [
    ("14:45:00 exactly (cut-off)", "2026-10-06T14:45:00+05:30", False),
    ("14:45:59 (same minute, after cut-off)", "2026-10-06T14:45:59+05:30", True),
    ("naive timestamp 15:20 (no tz)", "2026-10-06T15:20:00", True),
    ("UTC 09:20Z = 14:50 IST", "2026-10-06T09:20:00+00:00", True),
    ("unparsable", "yesterday", True),
]:
    report("last_entry_time", label, check("last_entry_time", subject(at=at))["status"], block)
for label, at, block in [
    ("09:29:59 inside opening window", "2026-10-06T09:29:59+05:30", True),
    ("09:30:00", "2026-10-06T09:30:00+05:30", False),
    ("02:00 (pre-market, not a session time)", "2026-10-06T02:00:00+05:30", True),
    ("Sunday 11:00 (holiday)", "2026-10-04T11:00:00+05:30", True),
]:
    report("opening_window", label, check("opening_window", subject(at=at))["status"], block)
report("last_entry_time", "Sunday 11:00 (holiday) - no calendar check", check("last_entry_time", subject(at="2026-10-04T11:00:00+05:30"))["status"], True)

# --- trades_per_day / cooldown -------------------------------------------------------------------------------
def idea_with(idx, etype, at, notify=True):
    return {"idea_id": f"o{idx}", "kind": "OPTION", "notify": notify, "silent_events": [],
            "events": [{"event_id": f"e{idx}", "type": etype, "at": at}]}

five = [idea_with(i, "NEW_IDEA", f"2026-10-06T10:0{i}:00+05:30") for i in range(5)]
report("trades_per_day", "5 MIA cards earlier today (user took none)", check("trades_per_day", subject(), {"day_ideas": five})["status"], False)
report("trades_per_day", "5 earlier cards were EQUITY kind (other kind)", check("trades_per_day", subject(),
       {"day_ideas": [{**i, "kind": "EQUITY"} for i in five]})["status"], False)
report("trades_per_day", "5 earlier IDEA (watch->idea, never ACTIVATED)", check("trades_per_day", subject(),
       {"day_ideas": [idea_with(i, "IDEA", f"2026-10-06T10:0{i}:00+05:30") for i in range(5)]})["status"], False)
report("trades_per_day", "user took 6 personal trades (not visible to the gate)", check("trades_per_day", subject(), {"day_ideas": []})["status"], True)
stop = [idea_with(9, "STOP_HIT", "2026-10-06T10:20:00+05:30")]
report("cooldown_after_stop", "MIA idea stop 10 min earlier", check("cooldown_after_stop", subject(), {"day_ideas": stop})["status"], True)
report("cooldown_after_stop", "user's own personal stop 10 min earlier (not visible)", check("cooldown_after_stop", subject(), {"day_ideas": []})["status"], True)
report("cooldown_after_stop", "MIA idea TRAILING_STOP_HIT 5 min earlier (not in stop_events)", check("cooldown_after_stop", subject(),
       {"day_ideas": [idea_with(8, "TRAILING_STOP_HIT", "2026-10-06T10:25:00+05:30")]})["status"], True)

# --- fo_ban -----------------------------------------------------------------------------------------------
report("fo_ban", "banned stock, list loaded", check("fo_ban", subject(contract={"lot_size": 50, "underlying": "IDEA"}),
       {"ban": {"loaded": True, "symbols": {"IDEA"}, "date": "x"}})["status"], True)
report("fo_ban", "ban list not loaded", check("fo_ban", subject(contract={"lot_size": 50, "underlying": "IDEA"}),
       {"ban": {"loaded": False, "symbols": set(), "date": "x"}})["status"], True)
report("fo_ban", "contract has only 'name' (lower-case 'idea')", check("fo_ban", subject(contract={"lot_size": 50, "name": "idea"}),
       {"ban": {"loaded": True, "symbols": {"IDEA"}, "date": "x"}})["status"], True)

# --- verdict aggregation ------------------------------------------------------------------------------------
v = risk_gate.evaluate(subject(), {"day_ideas": [], "day_state": None, "ban": None}, CFG)
report("evaluate", "Tracker down + no ban store -> verdict", v["verdict"], True)
v = risk_gate.evaluate(subject(entry=10.0, stop=8.0, targets=[12.0, 13.0, 15.0]),
                       {"day_ideas": [], "day_state": {"daily_loss_rupees": 0.0},
                        "ban": {"loaded": True, "symbols": set(), "date": "x"},
                        "quote": {"bid": 15.0, "ask": 15.1, "ltp": 15.0, "volume": 10**7, "oi": 10**7}}, CFG)
pc = next(c for c in v["checks"] if c["name"] == "premium_chase")
report("evaluate", f"premium chased +50% WITH a quote supplied (premium_chase={pc['status']})", v["verdict"], True)
v = risk_gate.evaluate(subject(), {"day_ideas": [], "day_state": {"daily_loss_rupees": 0.0},
                                   "ban": {"loaded": True, "symbols": set(), "date": "x"}}, CFG)
pc = next(c for c in v["checks"] if c["name"] == "premium_chase")
report("evaluate", f"production context (no quote key): premium_chase={pc['status']}", v["verdict"], False)
v = risk_gate.evaluate(subject(), {}, {})
report("evaluate", "risk.yaml unreadable ({})", v["verdict"], True)
v = risk_gate.evaluate(subject(kind="OPTION_STOCK"), {}, CFG)
report("evaluate", "unknown kind", v["verdict"], True)
v = risk_gate.evaluate(subject(event_type="ACTIVATED_LATE"), {}, CFG)
report("evaluate", "unlisted entry event type (e.g. new event name)", v["verdict"], True)

# --- liquidity.build_quote --------------------------------------------------------------------------------
NOW = datetime(2026, 10, 6, 5, 0, tzinfo=timezone.utc)
LIM = CFG["option_quality"]
C = {"tradingsymbol": "X26OCT100CE", "option_type": "CE", "lot_size": 100, "strike": 100}


def chain(leg=None, source="KITE_LIVE", ts="2026-10-06T04:59:30+00:00"):
    base = {"tradingsymbol": "X26OCT100CE", "bidprice": 9.95, "askPrice": 10.0, "lastPrice": 10.0,
            "totalTradedVolume": 1_000_000, "openInterest": 1_000_000}
    base.update(leg or {})
    return {"symbol": "X", "source": source, "timestamp": ts, "strikes": [{"strikePrice": 100.0, "CE": base}]}


for label, ch, contract, block in [
    ("good quote", chain(), C, False),
    ("timestamp 10 min in the FUTURE", chain(ts="2026-10-06T05:10:00+00:00"), C, True),
    ("timestamp 1 day in the future", chain(ts="2026-10-07T05:00:00+00:00"), C, True),
    ("naive timestamp", chain(ts="2026-10-06T10:29:30"), C, True),
    ("stale 61 s", chain(ts="2026-10-06T04:58:59+00:00"), C, True),
    ("bid NaN", chain({"bidprice": NAN}), C, True),
    ("ask == bid (zero spread, locked)", chain({"bidprice": 10.0, "askPrice": 10.0}), C, False),
    ("bid 0.05 ask 10 (99% spread)", chain({"bidprice": 0.05}), C, True),
    ("volume 0", chain({"totalTradedVolume": 0}), C, True),
    ("volume negative", chain({"totalTradedVolume": -1}), C, True),
    ("ltp 3x the mid (stale last trade)", chain({"lastPrice": 30.0}), C, True),
    ("source FYERS_LIVE (remote, not Kite)", chain(source="FYERS_LIVE"), C, False),
    ("source DEMO", chain(source="DEMO"), C, True),
    ("contract lot_size string '100'", chain(), {**C, "lot_size": "100"}, True),
]:
    q = liquidity.build_quote(ch, contract, LIM, now=NOW)
    report("liquidity", label, q["verdict"], block)
q = liquidity.build_quote(chain({"bidprice": 1.0, "askPrice": 100.0}), C, {}, now=NOW)
report("liquidity", "option_quality limits missing (config unreadable), spread 196%", q["verdict"], True)
report("liquidity.block_reason", "quote block missing (None)", liquidity.block_reason(None), True)
report("liquidity.block_reason", "quote block {} (empty)", liquidity.block_reason({}), True)

# --- reward_risk.measure ------------------------------------------------------------------------------------
m = reward_risk.measure(100, 80, [70, 60], "t2")
report("reward_risk.measure", "targets below entry for a long: abs() makes them reward", f"{m['status']} {m['value']}", True)

print("\n".join(OUT))
print(f"\nFAIL-OPEN count: {sum(1 for o in OUT if o.endswith('FAIL-OPEN'))} of {len(OUT)} cases")
