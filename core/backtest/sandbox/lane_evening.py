"""Would the options lane's rules help choose the evening list? (owner 10 Nov 2026: "why aren't our rules applied when the
evening list of 12 picks is chosen"). SIMULATED / RESEARCH; reads copies, changes no list.

For each recorded session T, the evening ranking of the session before it is rebuilt with the live ranker
(ideas.tomorrow_watchlist.rank, every candidate kept, not just the top 12; events not checked) on the decisions store's
stored daily closes, so the stored list is its first 12 (checked against the stored lists where they exist). Each
candidate side (CE above the day's high, PE below its low) is scored at that evening close, no look-ahead, with the
lane's components on two series: the daily bars and the 15-minute bars up to the close (ADX(14) >= 20 with the DI on its
side, EMA 9 over 20, Supertrend(10, 3), Fisher(10) rising, breakout: the close beyond the previous day's level), plus
NIFTY: its change that day on the side ("market", the lane's own component) and its regime for the next session
(the gate's regime_daily, as of that close) fitting the side. Pre-qualified = at least 3 of [adx, breakout, ema, market]
on the daily bars (the live lane rule's shape).

Next-session outcome of every candidate side (the underlying, all candidates): triggered = a 5-minute close beyond its
level (the lane's pick_candle_minutes), and the move from that close to the session's last close on the side's way.
For the listed picks the lane replay also gives the option outcome (₹ after costs, T1, R) of each list trigger.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path

LIVE_FOUR = ("adx", "breakout", "ema", "market")
_MINUTES: dict = {}   # one read of each name's 1-minute bars per run


def series_parts(highs: list, lows: list, closes: list, d: int) -> dict:
    """The lane's components on one bar series (oldest first, closed bars only) for a side ``d`` (+1 CE, -1 PE)."""
    from backtest import alert_filter as af
    from backtest import oscillators as osc
    from shared.contracts import indicators as ind

    def last(values):
        return values[-1] if values and values[-1] is not None else None
    out = {}
    strength = last(ind.adx(highs, lows, closes, 14))
    plus, minus = (last(x) for x in osc.dmi(highs, lows, closes, 14))
    out["adx"] = strength is not None and plus is not None and minus is not None and strength >= 20 \
        and d * (plus - minus) > 0
    fast, slow = last(af.average_line("EMA", closes, 9)), last(af.average_line("EMA", closes, 20))
    out["ema"] = fast is not None and slow is not None and d * (fast - slow) > 0
    way = last(ind.supertrend(highs, lows, closes, 10, 3.0)[1])
    out["supertrend"] = way == d
    line = osc.fisher(highs, lows, 10)
    out["fisher"] = len(line) >= 2 and line[-1] is not None and line[-2] is not None and d * (line[-1] - line[-2]) > 0
    out["breakout"] = len(closes) >= 2 and d * (closes[-1] - (highs[-2] if d > 0 else lows[-2])) > 0
    return out


def evening_rows(store, data_dir: Path, target: date, built_from: date, params: dict, cfg, regime: str) -> list[dict]:
    """Every candidate side of the evening ranking built from ``built_from`` for ``target``, scored at that close."""
    from backtest.core import load_config
    from backtest.core.data import Cache, resample
    from ideas import tomorrow_watchlist as tw
    keys = tw.universe(tw._stored_keys(store, built_from), fno(data_dir, built_from))
    bars = {k: store.daily_bars(k) for k in keys}
    ranked = tw.rank(bars, built_from, events_by_name={}, params=params, cfg=replace(cfg, top_n=10_000))
    nifty = [b for b in bars.get("NIFTY_50") or [] if b.session <= built_from]
    nifty_change = (nifty[-1].close - nifty[-2].close) / nifty[-2].close * 100 if len(nifty) >= 2 else 0.0
    cache = Cache(Path(data_dir), load_config())
    out = []
    for p in ranked["picks"]:
        key = p["daily_key"]
        daily = [b for b in bars[key] if b.session <= built_from]
        name = key.replace("_", " ") if key in tw.KEY_TO_ROOT else key   # NIFTY_50 -> the cache's "NIFTY 50"
        if name not in _MINUTES:
            _MINUTES[name] = cache.bars("minute", name)
        minute = [b for b in _MINUTES[name] if b.ts.date() <= target]
        fifteen = [b for b in resample([b for b in minute if b.ts.date() <= built_from], 15)]
        nxt = [b for b in minute if b.ts.date() == target]
        for t in p["types"]:
            if t["kind"] != "OPTION":
                continue
            d = 1 if "(CE)" in t["words"] else -1   # candidate_types: CE above the day's high, PE below its low
            day_parts = series_parts([b.high for b in daily], [b.low for b in daily], [b.close for b in daily], d)
            m15 = series_parts([b.high for b in fifteen], [b.low for b in fifteen], [b.close for b in fifteen], d)
            market = d * nifty_change > 0
            fit = {"uptrend": d > 0, "downtrend": d < 0}.get(regime, False)
            row = {"target": target.isoformat(), "built_from": built_from.isoformat(), "symbol": tw.display_name(key),
                   "side": "CE" if d > 0 else "PE", "rank": p.get("rank"), "order": ranked["picks"].index(p) + 1,
                   "score": p["score"], "level": t["level"], "regime": regime, "regime_fit": fit, "market": market,
                   **{f"d_{k}": v for k, v in day_parts.items()}, **{f"m15_{k}": v for k, v in m15.items()}}
            row["d_agree"] = sum(1 for c in LIVE_FOUR if (market if c == "market" else day_parts[c]))
            row["m15_agree"] = sum(1 for c in LIVE_FOUR if (market if c == "market" else m15[c]))
            row["prequal"] = row["d_agree"] >= 3
            row.update(next_day(nxt, t["level"], d, int(params["option_lane"]["pick_candle_minutes"])))
            out.append(row)
    return out


def next_day(minute: list, level: float, d: int, every: int) -> dict:
    """Triggered on the first ``every``-minute close beyond ``level`` on the side, and the move from that close to the
    session's last close, in % on the side's way (positive = with the pick)."""
    from backtest.core.data import resample
    if not minute:
        return {"triggered": None, "move_pct": None, "trigger_at": None}
    for b in resample(minute, every):
        if d * (b.close - level) > 0:
            move = d * (minute[-1].close - b.close) / b.close * 100
            return {"triggered": True, "move_pct": round(move, 3), "trigger_at": b.ts.isoformat()}
    return {"triggered": False, "move_pct": None, "trigger_at": None}


def fno(data_dir: Path, session: date) -> set[str] | None:
    """The F&O underlyings of the recorded option catalogue of ``session`` (None: no catalogue, every name ranked)."""
    from backtest.sandbox.ports import ReplayCatalogue
    names = {str(r.get("name") or "").upper() for r in ReplayCatalogue(Path(data_dir), session).nfo()}
    names.discard("")
    return names or None


def new_order(rows: list[dict]) -> list[dict]:
    """The proposed evening order: the existing score plus the daily pre-qualification count and the regime fit (each
    agreeing component +1, a fit +1, a regime against the side -1). No weight tuned: plain counts."""
    def key(r):
        against = r["regime"] in ("uptrend", "downtrend") and not r["regime_fit"]
        return -(r["score"] + r["d_agree"] + (1 if r["regime_fit"] else -1 if against else 0)), r["order"]
    return sorted(rows, key=key)


def regime_order(rows: list[dict]) -> list[dict]:
    """The existing score plus the regime fit alone (+1 fits, -1 against, 0 sideways or unknown)."""
    def key(r):
        against = r["regime"] in ("uptrend", "downtrend") and not r["regime_fit"]
        return -(r["score"] + (1 if r["regime_fit"] else -1 if against else 0)), r["order"]
    return sorted(rows, key=key)


def top(rows: list[dict], n: int, order=None) -> list[dict]:
    """The first ``n`` names (both sides of a name stay together, as on the list) in ``order`` (default: existing)."""
    ranked = order(rows) if order else sorted(rows, key=lambda r: r["order"])
    names, out = [], []
    for r in ranked:
        if r["symbol"] not in names:
            if len(names) == n:
                continue
            names.append(r["symbol"])
        out.append(r)
    return out


def outcome(rows: list[dict]) -> dict:
    """Candidate sides, the share that triggered, and of those the share that moved its way and the average move."""
    trig = [r for r in rows if r.get("triggered")]
    known = [r for r in rows if r.get("triggered") is not None]
    moves = [r["move_pct"] for r in trig if r["move_pct"] is not None]
    return {"sides": len(rows), "triggered": len(trig), "trig_share": round(len(trig) / len(known), 3) if known else None,
            "with": round(sum(1 for m in moves if m > 0) / len(moves), 3) if moves else None,
            "avg_move": round(sum(moves) / len(moves), 3) if moves else None}


def _pct(v) -> str:
    return "-" if v is None else f"{v * 100:.0f} %"


def _signed(v, unit: str = "", digits: int = 2) -> str:
    return "-" if v is None else f"{v:+,.{digits}f}{unit}"


def _o(s: dict) -> str:
    return f"{s['sides']} | {s['triggered']} ({_pct(s['trig_share'])}) | {_pct(s['with'])} | {_signed(s['avg_move'], ' %')}"


OHEAD = ("| Group | Candidate sides | Triggered next day (share) | Of those, moved its way by the close | Average move after "
         "the trigger |\n|---|---|---|---|---|")


def section(rows: list[dict], lane: list[dict], tuning: list[str], other: list[str], stored: dict, live_rule) -> list[str]:
    """The evening-list part of the review file. ``lane``: the matrix rows (the lane triggers' option outcomes);
    ``stored``: {target session: [stored pick symbols]}; ``live_rule``: the lane's live qualification rule."""
    from backtest.sandbox.lane_matrix import stats
    out = ["## The evening list: would the lane's rules help choose it?", "",
           "Rebuilt per recorded day with the live ranker (ideas.tomorrow_watchlist.rank, every candidate kept; events "
           "not checked) on the decisions store's daily closes, and scored at that evening close (no look-ahead): daily "
           "and 15-minute ADX(14) >= 20 with the DI on the side, EMA 9/20, Supertrend(10, 3), Fisher(10), breakout = the "
           "close beyond the previous day's level, market = NIFTY's change that day on the side, regime = NIFTY's regime "
           "at the evening close (the same live classifier as above). Pre-qualified = at least 3 of [ADX, breakout, EMA, "
           "market] on the daily bars. Next-day outcome on the underlying (all candidates): a 5-minute close beyond the "
           "level (the lane's trigger) and the move from that close to the session close on the side's way (no costs: "
           "the share, not the option).", "",
           "| Session | Built from | NIFTY regime at the evening close | Candidate sides | Rebuilt top 12 = stored list |",
           "|---|---|---|---|---|"]
    for t in tuning + other:
        mine = [r for r in rows if r["target"] == t]
        names = list(dict.fromkeys(r["symbol"] for r in sorted(mine, key=lambda r: r["order"])))
        same = f"{len(set(names[:12]) & set(stored[t]))} of {len(stored[t])}" if t in stored else "no stored list"
        out.append(f"| {t}{' (tuning)' if t in tuning else ''} | {mine[0]['built_from'] if mine else '-'} | "
                   f"{mine[0]['regime'] if mine else '-'} | {len(mine)} | {same} |")
    out.append("")
    for words, days in (("out-of-sample", other), ("tuning days", tuning)):
        pool = [r for r in rows if r["target"] in days]
        listed = [r for d in days for r in top([x for x in pool if x["target"] == d], 12)]
        proposed = [r for d in days for r in top([x for x in pool if x["target"] == d], 12, new_order)]
        fit = [r for r in pool if r["regime"] in ("uptrend", "downtrend")]
        out += [f"### Evening score vs the next day, {words}", "", OHEAD,
                f"| every candidate | {_o(outcome(pool))} |",
                f"| pre-qualified (daily 3 of 4) | {_o(outcome([r for r in pool if r['prequal']]))} |",
                f"| not pre-qualified | {_o(outcome([r for r in pool if not r['prequal']]))} |",
                f"| 15-minute 3 of 4 | {_o(outcome([r for r in pool if r['m15_agree'] >= 3]))} |",
                f"| 15-minute under 3 | {_o(outcome([r for r in pool if r['m15_agree'] < 3]))} |",
                f"| regime fits the side | {_o(outcome([r for r in fit if r['regime_fit']]))} |",
                f"| regime against the side | {_o(outcome([r for r in fit if not r['regime_fit']]))} |",
                f"| today's top 12, pre-qualified | {_o(outcome([r for r in listed if r['prequal']]))} |",
                f"| today's top 12, not pre-qualified | {_o(outcome([r for r in listed if not r['prequal']]))} |",
                f"| today's top 12 (the list) | {_o(outcome(listed))} |",
                f"| proposed top 12 (score + daily agreement + regime fit) | {_o(outcome(proposed))} |",
                f"| proposed top 12 (score + regime fit only) | "
                f"{_o(outcome([r for d in days for r in top([x for x in pool if x['target'] == d], 12, regime_order)]))} |",
                ""]
    lane_list = [r for r in lane if r.get("source") == "watchlist"]
    key = {(r["target"], r["symbol"], r["side"]): r for r in rows}
    days = sorted({r["session"] for r in lane_list}) or ["-"]
    out += ["### The listed picks the lane alerted on (option outcome, 1 lot after costs)", "",
            f"{len(lane_list)} list alerts in the replays: the lane watches the stored list, and only "
            f"{', '.join(sorted(stored)) or 'none of these days'} have a stored list in this backup.", "",
            "| Group | Alerts | Qualified at the trigger (live rule) | ₹ total | ₹ an alert | Win (T1) | Avg R |",
            "|---|---|---|---|---|---|---|"]
    for words, pick in (("pre-qualified in the evening", True), ("not pre-qualified", False),
                        ("not in the rebuilt ranking", None)):
        mine = [r for r in lane_list if (key.get((r["session"], r["symbol"], r["side"])) or {}).get("prequal") is pick]
        s = stats(mine, days)
        out.append(f"| {words} | {len(mine)} | {sum(1 for r in mine if live_rule.passes(r))} | {s['total']:,.0f} | "
                   f"{_signed(s['per_alert'], '', 0)} | {_pct(s['win'])} | {_signed(s['avg_r'])} |")
    out.append("")
    return out
