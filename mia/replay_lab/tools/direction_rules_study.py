"""T-1353 / T-1354 replay comparison: what the two default-off rules would have changed on recorded sessions.

* T-1353 direction arbiter (``config/ideas.yaml direction_arbiter.rule``): withdraw_older (the older opposite-side idea
  is withdrawn when the newer one posts, while it is still pending) and hold_newer (the newer side's entries are
  information only while the older side is live) against CURRENT (both stay live, label only).
* T-1354 intraday regime (``intraday_regime.hold_against``): an activation AGAINST the current NIFTY regime (the live
  classifier on 5-minute candles at the activation time) is information only, against CURRENT (routed).
Plus the regime the gate used (previous close) vs the intraday regime through each session.

Research only: reads file caches (never downloads, never writes a database, no Kite call), changes no config. The
staged engine is the only lane replayed (the intraday option and equity lanes are not), one lot per idea, candle fills
at the entry price, costs from config/costs.yaml, no idea budget; breadth is not cached, so the replayed regime has
breadth INSUFFICIENT (the live snapshot had it). REPLAY DATA, labelled as such in the report.

    python -m replay_lab.tools.direction_rules_study --data-dir /var/tmp/t1353data \\
        --sessions 2026-10-16 2026-10-19 2026-10-21 2026-10-22 --out /var/tmp/t1353.json
"""
from __future__ import annotations

import argparse
import copy
import json
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from replay_lab.baseline import wilson_interval

LABELLED = {"T1_BEFORE_STOP", "STOP_FIRST", "NEITHER"}
POST = ("IDEA", "NEW_IDEA")
SINCE = ("APPROACHING", "IDEA", "NEW_IDEA")   # the older side is live from its first notice (as the store)
END = {"TARGET_HIT", "STOP_HIT", "TRAILING_STOP_HIT", "TIME_EXIT", "EXPIRY_EXIT", "IDEA_EXPIRED", "IDEA_CANCELLED",
       "IDEA_WITHDRAWN"}
DIRECTION = {"CE": 1, "PE": -1}


def _at(value) -> datetime:
    return value if isinstance(value, datetime) else datetime.fromisoformat(str(value))


def load(days: list[date], data: Path) -> tuple[list[dict], dict[str, dict], dict]:
    """(idea timelines, {idea id: labelled trade}, {session: [(close time, regime)]}) from the cached sessions."""
    from replay_lab import staged_replay as sr
    from replay_lab.tools import catalogue
    from replay_lab.tools.promote import _payload
    from replay_lab.tools.scoreboard import PremiumBars, label_trades, load_configs, mia_trades
    sr.DATA, sr.HISTORY, sr.UNIVERSE = data, data / "history", data / "universe"
    sr.OPTION_MINUTES = data / "universe" / "options_minute"
    catalogue.CATALOGUE_DIR = data / "catalogue"
    catalogue._by_underlying.cache_clear()
    params = copy.deepcopy(sr.staged_defaults())   # the shipped staged config (every T-1342 / T-1350 candidate off)
    symbols = ["NIFTY 50"] + sorted(p.stem for p in (data / "universe" / "minute").glob("*.json")
                                    if p.stem in catalogue.option_underlyings())
    ideas, _ = sr.run(days, symbols, params, sr.OptionMinutes(min(days), max(days), fetch=False))
    payloads = [_payload(i) for i in ideas]
    sessions = {d.isoformat() for d in days}
    trades = mia_trades(payloads, sessions)
    label_trades(trades, PremiumBars(data), load_configs())
    by_id = {t["id"]: {"outcome": t["outcome"], "entered": t["entered"],
                       "net": (t["label"] or {}).get("net_rupees")} for t in trades}
    regimes = sr.intraday_regimes(days)
    lines = []
    for p in payloads:
        if str(p.get("opened_session")) not in sessions or p.get("kind") != "OPTION":
            continue
        events = sorted(p.get("events") or [], key=lambda e: _at(e["at"]))
        post = next((_at(e["at"]) for e in events if e["type"] in POST), None)
        since = next((_at(e["at"]) for e in events if e["type"] in SINCE), None)
        if since is None:
            continue
        act = next((_at(e["at"]) for e in events if e["type"] == "ACTIVATED"), None)
        end = next((_at(e["at"]) for e in events if e["type"] in END), None)
        opt = str((p.get("contract") or {}).get("option_type") or "")
        lines.append({"id": p["idea_id"], "session": str(p["opened_session"]), "symbol": p.get("symbol"),
                      "family": p.get("family"), "option_type": opt, "direction": DIRECTION.get(opt),
                      "label": (p.get("contract") or {}).get("label"), "post": post, "since": since, "act": act, "end": end,
                      "payload": {k: p.get(k) for k in ("kind", "side", "contract")},
                      **(by_id.get(p["idea_id"]) or {"outcome": None, "entered": False, "net": None})})
    lines.sort(key=lambda r: (r["session"], r["symbol"], r["since"], r["id"]))
    return lines, by_id, regimes


def live_at(r: dict, t: datetime) -> bool:
    return r["since"] <= t and (r["end"] is None or r["end"] > t)


def pending_at(r: dict, t: datetime) -> bool:
    return live_at(r, t) and (r["act"] is None or r["act"] > t)


def arbiter(lines: list[dict]) -> dict:
    """Pairs (CURRENT label only) and the two rules, idea by idea, in post order per session and underlying."""
    groups: dict[tuple, list[dict]] = {}
    for r in lines:
        groups.setdefault((r["session"], r["symbol"]), []).append(r)
    pairs, withdrawn, held = [], {}, {}
    for (_, _), rows in groups.items():
        gone: dict[str, datetime] = {}   # withdraw_older: id -> withdrawal time
        for b in rows:
            if b["direction"] is None or b["post"] is None:   # only an IDEA / NEW_IDEA post triggers the arbiter
                continue
            others = [a for a in rows if a is not b and a["direction"] == -b["direction"]
                      and (a["since"], a["id"]) < (b["post"], b["id"]) and live_at(a, b["post"])]
            if not others:
                continue
            for a in others:
                pairs.append({"newer": b["id"], "older": a["id"], "session": b["session"], "symbol": b["symbol"],
                              "older_state": "PENDING" if pending_at(a, b["post"]) else "ACTIVE",
                              "newer_post": b["post"].isoformat(), "older_since": a["since"].isoformat()})
            if b["id"] not in gone:   # withdraw_older: the newer one must itself still be standing
                for a in others:
                    if a["id"] not in gone and pending_at(a, b["post"]):
                        gone[a["id"]] = b["post"]
                        withdrawn[a["id"]] = {"by": b["id"], "at": b["post"].isoformat()}
            top = max(others, key=lambda a: (a["since"], a["id"]))   # hold_newer: as the store (latest other)
            if b["act"] is not None and live_at(top, b["act"]):
                held[b["id"]] = {"while": top["id"], "act": b["act"].isoformat()}
    return {"pairs": pairs, "withdraw_older": withdrawn, "hold_newer": held}


def regime_at(regimes: dict, session: str, t: datetime) -> str | None:
    """The live snapshot at ``t``: the latest completed 5-minute bar closed at or before ``t``."""
    best = None
    for close, label in regimes.get(session) or []:
        if close <= t:
            best = label
        else:
            break
    return best


def intraday(lines: list[dict], regimes: dict) -> dict:
    from replay_lab import staged_replay as sr
    out = {"at_post": Counter(), "at_activation": Counter(), "held": {}, "regime_minutes": {}}
    for r in lines:
        if r["post"] is not None:
            native = regime_at(regimes, r["session"], r["post"])
            r["regime_post"], r["align_post"] = native, sr.regime_alignment(r["payload"], native)[1]
            out["at_post"][r["align_post"]] += 1
        if r["act"] is not None:
            native = regime_at(regimes, r["session"], r["act"])
            r["regime_act"], r["align_act"] = native, sr.regime_alignment(r["payload"], native)[1]
            out["at_activation"][r["align_act"]] += 1
            if r["align_act"] == "AGAINST":
                out["held"][r["id"]] = {"regime": native, "act": r["act"].isoformat()}
    for session, rows in regimes.items():
        out["regime_minutes"][session] = dict(Counter(label for _, label in rows))
    return out


def summarise(rows: list[dict]) -> dict:
    labelled = [r for r in rows if r.get("entered") and r.get("outcome") in LABELLED and r.get("net") is not None]
    t1 = sum(r["outcome"] == "T1_BEFORE_STOP" for r in labelled)
    net = round(sum(r["net"] for r in labelled), 2)
    return {"ideas": len(rows), "activated": sum(1 for r in rows if r.get("entered")), "labelled": len(labelled),
            "t1": t1, "t1_rate": round(t1 / len(labelled), 4) if labelled else None,
            "t1_wilson95": wilson_interval(t1, len(labelled)), "net_rupees": net,
            "net_per_trade": round(net / len(labelled), 2) if labelled else None, "small_sample": len(labelled) < 30}


def compare(lines: list[dict], removed: set[str]) -> dict:
    """CURRENT vs the rule: the trades the rule removes (their CURRENT paper outcome) and those it keeps."""
    by_session: dict[str, dict] = {}
    for session in sorted({r["session"] for r in lines}):
        rows = [r for r in lines if r["session"] == session]
        by_session[session] = {"current": summarise(rows), "removed": summarise([r for r in rows if r["id"] in removed]),
                               "rule": summarise([r for r in rows if r["id"] not in removed])}
    return {"all": {"current": summarise(lines), "removed": summarise([r for r in lines if r["id"] in removed]),
                    "rule": summarise([r for r in lines if r["id"] not in removed])}, "by_session": by_session}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--sessions", nargs="+", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    days = [date.fromisoformat(s) for s in args.sessions]
    lines, _, regimes = load(days, Path(args.data_dir))
    arb = arbiter(lines)
    reg = intraday(lines, regimes)
    from replay_lab.selection import load_config as selection_config
    from replay_lab.selection.regime import before, trend
    from replay_lab import staged_replay as sr
    nifty, selection = sr.underlying_daily("NIFTY 50"), selection_config()
    daily = {d.isoformat(): trend(before(nifty, d), selection)["trend"] for d in days}
    pair_ids = {p["newer"] for p in arb["pairs"]} | {p["older"] for p in arb["pairs"]}
    report = {
        "label": "REPLAY DATA (staged lane only; candle fills; one lot; costs config/costs.yaml)",
        "sessions": args.sessions, "ideas": len(lines),
        "families": dict(Counter(r["family"] for r in lines)),
        "arbiter": {"pairs": len(arb["pairs"]), "ideas_in_pairs": len(pair_ids),
                    "pairs_by_session": dict(Counter(p["session"] for p in arb["pairs"])),
                    "older_state": dict(Counter(p["older_state"] for p in arb["pairs"])),
                    "label_only_ideas": summarise([r for r in lines if r["id"] in pair_ids]),
                    "withdraw_older": compare(lines, set(arb["withdraw_older"])),
                    "hold_newer": compare(lines, set(arb["hold_newer"])),
                    "withdrawn": arb["withdraw_older"], "held": arb["hold_newer"], "pair_rows": arb["pairs"]},
        "intraday_regime": {"gate_daily_trend_previous_close": daily, "intraday_bars": reg["regime_minutes"],
                            "alignment_at_post": dict(reg["at_post"]),
                            "alignment_at_activation": dict(reg["at_activation"]),
                            "by_alignment_at_activation": {a: summarise([r for r in lines if r.get("align_act") == a])
                                                           for a in ("AGAINST", "WITH", "NEUTRAL", "UNKNOWN")},
                            "hold_against": compare(lines, set(reg["held"])), "held": reg["held"]},
        "trades": [{k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in r.items() if k != "payload"}
                   for r in lines]}
    Path(args.out).write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("sessions", "ideas", "families")}))
    a = report["arbiter"]
    print("pairs", a["pairs"], a["pairs_by_session"], a["older_state"])
    for rule in ("withdraw_older", "hold_newer"):
        print(rule, json.dumps(a[rule]["all"]))
    i = report["intraday_regime"]
    print("daily", i["gate_daily_trend_previous_close"])
    print("at activation", i["alignment_at_activation"])
    print("hold_against", json.dumps(i["hold_against"]["all"]))


if __name__ == "__main__":
    main()
