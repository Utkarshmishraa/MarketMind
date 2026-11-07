"""T-3200 (owner 7 Nov 2026: "he just need 5-10 suggestion a day"): what the chosen level of the alert filter really sends, and whether results-day and GIFT facts help. RESEARCH, EXPLORATORY, read-only on an after-close copy; no Kite, no live store, no order.

``backtest.tools.alert_noise_search`` read its ladder only on alerts with a recorded premium and a quote on the tape; an unknown quote failed. Live, the route asks for a quote and almost every contract has a price. So this read counts every accepted signal:
  * PRICED, as the search reads it: an unknown quote fails.
  * EVERY SIGNAL, UNKNOWN PASSES: signals the route refused only for no recorded premium come back with the contract it chose, and any unknown quote passes. The top of the range.
  * EVERY SIGNAL, EXPECTED: an unknown quote passes with the measured share of known quotes that pass the same liquidity switches, drawn per signal (``DRAWS`` seeded draws). A contract the recording never held is likely thinner than one it held, so read this as high.
An unpriced signal has no exit: it holds its stock and side for its row's median measured hold. Its result does not exist, so result figures stay on priced alerts.

Options to keep 5-10 a day, each a value of the live table or a rising bar by the confidence label, are listed with their figures; nothing is switched on here, and no cap: a first-come cap fills by the morning (the read gives the time of the 10th alert).

    python -m backtest.tools.alert_filter_read --data <copy> --work <dir> --out <report.txt> [--cpus 12] [--record]

``--work`` is the search's: its tables and the route's answers are reused when present. MM_GIFT_BARS names a GIFT bar folder for the sessions the store has no read for.
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import pickle
from datetime import date, datetime
from pathlib import Path

import numpy as np

from backtest.tools import alert_noise_search as s
from ideas.alerts import alert_confidence, alert_filter as live
from ideas.ideas.series import IST

DRAWS = 200
LIQUID_FACTS = ("half_spread", "oi_lots", "depth_lots", "volume_lots")
# Declared before any figure is read. A switch passes only if, on the later sessions, it raises BOTH managed R and first-target rate on BOTH streams, keeps at least 30 alerts on each, and beats random picks at 5 % on one stream at least.
SWITCH_TESTS = (("results", "not near results"), ("results", "near results"), ("gift", "GIFT read with"), ("gift", "GIFT read not against"), ("gift", "GIFT gap with by 0.3 % or more"),
                ("gift", "GIFT gap not against by 0.3 % or more"), ("gift", "GIFT gap small, within 0.3 %"))
MIN_LATER = 30
STRICTER = (("volume_ratio", "volume >= 2 x usual"), ("volume_ratio", "volume >= 3 x usual"), ("strength", "stronger than NIFTY by 0.5 %"), ("strength", "stronger than NIFTY by 1 %"), ("nifty_side", "NIFTY today with >= 0.5 %"),
            ("spread", "half-spread <= 2 %"), ("spread", "half-spread <= 1.5 %"), ("oi", "OI >= 500 lots"), ("close_pos", "closes in the top 30 % of the candle"), ("time", "09:30-11:30"), ("who", "stock only"))
RISING_BARS = (((5, 15.0), (8, 20.0)), ((5, 20.0), (8, 25.0)), ((3, 15.0), (6, 20.0), (8, 25.0)))   # (alerts already today, the label's low end it takes after that, %)


def level_e() -> dict:
    """The level as it is in the live file."""
    raw = json.loads(json.dumps(_alerts_block()))
    return {"pick": raw.get("pick", "first"), "cap": raw.get("max_open_per_side", 0), "switches": dict(raw["switches"])}


def _alerts_block() -> dict:
    from config_cache import load_yaml
    return load_yaml(Path(s.__file__).resolve().parents[2] / "config" / "alerts.yaml")["alert_filter"]


def masks_for(t: dict, cand: dict) -> dict:
    """``switch_values``, with the candidate's row value also in a sample too small to list that row (a row the sample does not hold: "not row X" keeps everything)."""
    masks = s.switch_values(t)
    value = cand["switches"].get("row")
    if value and value not in masks.get("row", {}):
        (_fact, op, want), = live.conditions_of("row", value)
        masks.setdefault("row", {})[value] = live.OPS[op](t["family"], want)
    return masks


def unpriced_events(routed: list[dict]) -> list[dict]:
    """Signals the route refused only because no premium was recorded, with the contract it chose. One per signal; the id says so."""
    out = []
    for part in routed:
        for r in part["results"]:
            contract = r.get("contract")
            if r.get("status") == "blocked" and r.get("reason") == "NO_PREMIUM" and contract and contract.get("tradingsymbol"):
                direction = 1 if r["side"] == "CE" else -1
                out.append({"id": f"unpriced:{r['family']}:{r['symbol']}:{r['close']}", "session": part["session"], "symbol": r["symbol"], "family": r["family"], "side": r["side"], "direction": direction, "is_index": r["symbol"] in s.INDEX_SPOT_NAMES,
                            "at": r["at"], "tradingsymbol": contract["tradingsymbol"], "lot": contract.get("lot") or 0, "premium": math.nan, "expiry": contract.get("expiry"), "risk": math.nan, "t1_r": math.nan, "t1": math.nan,
                            "r2": math.nan, "rs2": math.nan, "r3": math.nan, "rs3": math.nan, "exit_at": None, "complete": True, "fallback_spread": None})
    return out


def median_holds(events: list[dict]) -> dict[str, float]:
    by: dict[str, list[float]] = collections.defaultdict(list)
    for e in events:
        if e.get("exit_at"):
            by[e["family"]].append(e["exit_at"] - e["at"])
    every = [x for v in by.values() for x in v]
    return {"*": float(np.median(every)) if every else 3600.0, **{k: float(np.median(v)) for k, v in by.items()}}


def with_unknown(t: dict, masks: dict, cand: dict, draw: np.ndarray | None = None) -> np.ndarray:
    """The events a candidate lets through when a liquidity switch's unknown fact passes: every one (``draw`` None), or the ones ``draw`` marks. Everything else as the live rule reads it."""
    keep = np.ones(t["n"], dtype=bool)
    with np.errstate(invalid="ignore"):
        for name, value in cand["switches"].items():
            conditions = live.conditions_of(name, value)
            mask = masks[name][value].copy()
            if name in live.LIQUIDITY:
                unknown = np.zeros(t["n"], dtype=bool)
                for fact, _op, _want in conditions:
                    unknown |= np.isnan(t[fact])
                mask |= unknown if draw is None else (unknown & draw)
            keep &= mask
    order = s.orders_of(t)[cand["pick"]]
    return s.hard_pass(order[keep[order]], t["at"], t["exit"], t["pair"], t["contract"], t["day"], t["is_long"], t["n_pairs"], t["n_contracts"], int(cand["cap"]))


def liquid_share(t: dict, masks: dict, cand: dict) -> float:
    """Of the events with every liquidity fact known that pass the other switches, the share that passes the liquidity switches."""
    other, liquid = np.ones(t["n"], dtype=bool), np.ones(t["n"], dtype=bool)
    known = np.ones(t["n"], dtype=bool)
    for name, value in cand["switches"].items():
        if name in live.LIQUIDITY:
            liquid &= masks[name][value]
            for fact, _op, _want in live.conditions_of(name, value):
                known &= ~np.isnan(t[fact])
        else:
            other &= masks[name][value]
    base = other & known
    return float((liquid & base).sum() / base.sum()) if base.any() else 0.0


def expected_count(t: dict, masks: dict, cand: dict, share: float, seed: int = 11, draws: int = DRAWS) -> dict:
    """The mean alerts a day over seeded draws: each signal's unknown liquidity passes with the measured share."""
    rng = np.random.default_rng(seed)
    n_days = len(t["days"])
    per_day = np.zeros((draws, n_days))
    tenth = []
    for k in range(draws):
        chosen = with_unknown(t, masks, cand, rng.random(t["n"]) < share)
        per_day[k] = np.bincount(t["day"][chosen], minlength=n_days)
        if k == 0:
            tenth = _tenth_times(t, chosen)
    return {"per_session": per_day.mean(0).round(1).tolist(), "a_day": float(per_day.mean()), "tenth_alert": tenth, "low": float(per_day.mean(1).min()), "high": float(per_day.mean(1).max())}


def _tenth_times(t: dict, chosen: np.ndarray) -> list[str]:
    out = []
    for day in range(len(t["days"])):
        at = np.sort(t["at"][chosen[t["day"][chosen] == day]])
        if len(at) >= 10:
            out.append(datetime.fromtimestamp(float(at[9]), IST).strftime("%H:%M"))
    return out


def count_row(t: dict, chosen: np.ndarray, choose: int) -> str:
    n = len(t["days"])
    day = t["day"][chosen]
    return f"{(day < choose).sum() / max(choose, 1):6.1f} / {(day >= choose).sum() / max(n - choose, 1):6.1f} / {len(chosen) / max(n, 1):6.1f}"


def _read_row(name: str, t: dict, chosen: np.ndarray, choose: int) -> dict:
    later = s.read_candidate(t, chosen, (choose, len(t["days"])))
    early = s.read_candidate(t, chosen, (0, choose))
    control = s.random_control(t, chosen, (choose, len(t["days"])))
    return {"sample": name, "choose_n": early["n"], "later_n": later["n"], "later_day": later.get("alerts_day"), "later_t1": later.get("t1_pct"), "later_r": later.get("managed_r"), "later_rs": later.get("rs_a_lot"), "later_win": later.get("managed_win_pct"),
            "choose_t1": early.get("t1_pct"), "choose_r": early.get("managed_r"), "long": later.get("long"), "short": later.get("short"), "control": control}


def _row_text(r: dict) -> str:
    p = (r["control"] or {}).get("p_r")
    return f"{r['sample']:12} choose n {r['choose_n']:4} T1 {r['choose_t1']} R {r['choose_r']}; later n {r['later_n']:4} a day {r['later_day']} T1 {r['later_t1']} win {r['later_win']} R {r['later_r']} Rs {r['later_rs']} calls/puts {r['long']}/{r['short']} random p {p}"


def switch_passes(base: dict, tried: dict) -> bool:
    """The declared rule, on the later sessions only (``SWITCH_TESTS``)."""
    ok = True
    p_values = []
    for name in ("recorded", "my_strategy"):
        b, t = base[name], tried[name]
        if t["later_n"] < MIN_LATER or t["later_r"] is None or b["later_r"] is None or t["later_r"] <= b["later_r"] or (t["later_t1"] or 0) <= (b["later_t1"] or 0):
            ok = False
        p_values.append((t["control"] or {}).get("p_r"))
    return ok and any(p is not None and p < 0.05 for p in p_values)


def label_lows(t: dict, table: dict | None, tier: str) -> np.ndarray:
    """The confidence label's low end, %, for each event; NaN when it says too few."""
    out = np.full(t["n"], math.nan)
    for i in range(t["n"]):
        said = alert_confidence.label(table, str(t["family"][i]), tier, t["is_index"][i] > 0, "CE" if t["is_long"][i] > 0 else "PE")
        band = said.get("band")
        if band:
            out[i] = float(band[0])
    return out


def rising_bar(t: dict, chosen: np.ndarray, lows: np.ndarray, steps: tuple) -> np.ndarray:
    """In time order: after N alerts today only an alert whose label's low end reaches the step passes. A label that says too few fails a raised bar. Never a first-come cap: a strong alert still passes late."""
    count: dict[int, int] = collections.defaultdict(int)
    keep = []
    for i in chosen[np.argsort(t["at"][chosen], kind="stable")].tolist():
        day = int(t["day"][i])
        bar = max((need for after, need in steps if count[day] >= after), default=None)
        if bar is not None and not lows[i] >= bar:
            continue
        count[day] += 1
        keep.append(i)
    return np.array(keep, dtype=np.int64)


def report(store: s.Store, tables: dict, routed: list[dict], mine_events: list[dict], work: Path, cpus: int) -> tuple[str, int]:
    cand = level_e()
    choose = s.CHOOSE_SESSIONS
    L = [s.LABEL, "", f"LEVEL READ, {cand['switches']}, pick {cand['pick']}. The search's E read pick tightest; live decides one idea at a time, so first in is what runs."]
    masks = {k: masks_for(t, cand) for k, t in tables.items()}
    orders = {k: s.orders_of(t) for k, t in tables.items()}
    tries = 0

    # 1. the count
    L += ["", "1. ALERTS A DAY, choosing sessions / later sessions / all 16, both streams together"]
    both = tables["both"]
    priced = s.run_candidate(both, masks["both"], orders["both"], cand)
    tightest = s.run_candidate(both, masks["both"], orders["both"], {**cand, "pick": "tightest"})
    L.append(f"  priced, unknown quote fails (the search's read), first in:   {count_row(both, priced, choose)}")
    L.append(f"  priced, unknown quote fails, pick tightest (the search's E): {count_row(both, tightest, choose)}")
    route = collections.Counter(r["status"] if r["status"] != "blocked" else r["reason"] for part in routed for r in part["results"])
    L.append(f"  route answers: {dict(route)}")
    holds = median_holds(mine_events)
    extra = unpriced_events(routed)
    for e in extra:
        e["exit_at"] = e["at"] + holds.get(e["family"], holds["*"])
    sessions = sorted({e["session"] for e in mine_events} | {e["session"] for e in extra})
    wanted = {e["tradingsymbol"] for e in extra} | {e["tradingsymbol"] for e in mine_events}
    tape = s.load_tapes(store, work, cpus, sessions, wanted)
    extra_table = s.build_table(store, extra, sessions, cpus, tape)
    everything = s.merged_table(both, extra_table)
    everything_masks = masks_for(everything, cand)
    top = with_unknown(everything, everything_masks, cand)
    share = liquid_share(everything, everything_masks, cand)
    expected = expected_count(everything, everything_masks, cand, share)
    L.append(f"  every signal ({len(extra)} unpriced added), unknown quote passes: {count_row(everything, top, choose)}")
    L.append(f"  known quotes passing level E's liquidity switches: {share * 100:.0f} %")
    L.append(f"  every signal, expected, unknown passes with that share: all {expected['a_day']:.1f} a day; by session {expected['per_session']}")
    L.append(f"  days holding a 10th alert, and when it came: {expected['tenth_alert']}")
    calls = int((everything['is_long'][top] > 0).sum())
    L.append(f"  of the top of the range: calls {calls}, puts {len(top) - calls}")

    # 2. the options to keep 5-10
    L += ["", "2. OPTIONS FOR 5-10 A DAY (nothing switched on). Count = expected, every signal; result = priced alerts only, later sessions, each stream alone"]
    table = alert_confidence.read_table(None)
    tier = _alerts_block().get("rung") or alert_confidence.ALL_TIERS
    for name, value in STRICTER:
        trial = {**cand, "switches": {**cand["switches"], name: value}}
        tries += 1
        got = expected_count(everything, everything_masks, trial, liquid_share(everything, everything_masks, trial), draws=60)
        reads = [_read_row(k, tables[k], s.run_candidate(tables[k], masks[k], orders[k], trial), choose) for k in ("recorded", "my_strategy")]
        L.append(f"  {value:42} expected {got['a_day']:5.1f} a day (later {np.mean(got['per_session'][choose:]):5.1f})")
        L += [f"      {_row_text(r)}" for r in reads]
    lows_all = label_lows(everything, table, tier)
    L.append(f"  Confidence label held for {int(np.isfinite(lows_all).sum())} of {everything['n']} signals (tier {tier}); the rest say too few and fail a raised bar.")
    seed_draw = np.random.default_rng(11).random(everything["n"]) < share
    base_chosen = with_unknown(everything, everything_masks, cand, seed_draw)
    for steps in RISING_BARS:
        tries += 1
        kept = rising_bar(everything, base_chosen, lows_all, steps)
        n_days = len(everything["days"])
        later = (everything["day"][kept] >= choose).sum() / max(n_days - choose, 1)
        priced_kept = kept[np.isfinite(everything["r3"][kept])]
        read = s.read_candidate(everything, priced_kept, (choose, n_days))
        L.append(f"  rising bar {steps}: {len(kept) / n_days:5.1f} a day (later {later:5.1f}); priced later n {read['n']} T1 {read.get('t1_pct')} R {read.get('managed_r')} Rs {read.get('rs_a_lot')}")

    # 3. results and GIFT
    L += ["", "3. RESULTS-DAY AND GIFT SWITCHES on level E. Declared before reading: a switch passes only if, on the later sessions, it raises managed R and first-target rate on both streams, keeps at least "
          f"{MIN_LATER} alerts on each, and beats random picks at 5 % on one. Otherwise level E stays as it stands."]
    gift = store.gift_reads()
    days = both["days"]
    L.append(f"  GIFT read held on {sum(1 for d in days if d in gift)} of {len(days)} sessions, later sessions {sum(1 for d in days[choose:] if d in gift)} of {len(days) - choose}: { {d: gift.get(d) for d in days[choose:]} }")
    res = store.results_days()
    L.append(f"  results dates stored: {sum(len(v) for v in res.values())} on {len(res)} stocks. A stock with no stored date reads no results, as the search has always read it; live it reads unknown when the calendar is stale.")
    base = {k: _read_row(k, tables[k], s.run_candidate(tables[k], masks[k], orders[k], cand), choose) for k in ("recorded", "my_strategy")}
    L += [f"  level E as it stands  {_row_text(r)}" for r in base.values()]
    verdicts = {}
    for name, value in SWITCH_TESTS:
        tries += 1
        trial = {**cand, "switches": {**cand["switches"], name: value}}
        rows = {k: _read_row(k, tables[k], s.run_candidate(tables[k], masks[k], orders[k], trial), choose) for k in ("recorded", "my_strategy")}
        verdicts[value] = switch_passes(base, rows)
        L.append(f"  + {value}: {'PASSES' if verdicts[value] else 'does not pass'}")
        L += [f"      {_row_text(r)}" for r in rows.values()]
    L += ["", f"Tries in this read: {tries}, on top of the search's 2,412,622. Any promoted value carries that total."]
    return "\n".join(L) + "\n", tries


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cpus", type=int, default=12)
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args(argv)
    args.work.mkdir(parents=True, exist_ok=True)
    store = s.Store(args.data)
    tables = s.build_samples(store, args.work, args.cpus, set())
    routed = pickle.loads((args.work / "routed.pkl").read_bytes())
    mine = pickle.loads((args.work / "events_mine.pkl").read_bytes())
    text, tries = report(store, tables, routed, mine, args.work, args.cpus)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    if args.record:
        from backtest import trial_ledger
        from shared.contracts.session_date import ist_today
        trial_ledger.append_jsonl(Path(trial_ledger.__file__).resolve().parent / "research_searches.jsonl",
                                  [{"ticket": s.TICKET, "study": "backtest.tools.alert_filter_read", "exploratory": True, "evaluated_at": ist_today().isoformat(), "combinations_tried": tries,
                                    "note": "level E: stricter values, rising bars, results and GIFT switches; on top of the alert filter search's total"}])
    print("wrote", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
