"""T-3103 'Test a setup': the words of the Backtest tab. Pure: the lab's numbers in, what the page shows out; no file, no clock.

The form (every parameter of ``backtest.alert_filter`` with a plain label and one line of help), the validator's problems in
those words, and a finished run as the result page: a top line, a verdict, ranked cards, the warnings. The server words the
page so a test can read it, and the same run reads the same way forever (the view is saved with the run).

The verdict is THE proof verdict (``card_readiness.type_proof``), not a second rule. A setup has no backtest of its own, so
that rule answers "Not proven" whatever this sample shows; a good-looking sample never calls a setup good. RESEARCH ONLY:
nothing here changes an alert.
"""
from __future__ import annotations

from statistics import mean

from backtest import alert_filter as af

NO_CHANGE = "This does not change your alerts."
NOT_PROVEN, PROVEN = "Not proven", "Meets the proof rule"
KEEP_FOR_ONE_LINE = ("ideas", "priced", "sessions", "t1", "t2", "t3", "stopped", "winners", "mean_r", "median_r", "sum_r",
                     "ci95", "rs_per_lot", "rs_total", "stress_r", "stress_rs_per_lot")
PROOF_KEY = ("ALERT_FILTER_SETUP", "ANY", "ANY")   # no backtest row carries it: the rule's backtest check fails closed
IDEAS_SHOWN = 200          # the longest list the page draws; the count of the rest is said
NEAR_SHOWN = 40            # T-3129: the ideas that did not qualify, closest first, each with its chart

# path -> (label, one line of help). A new parameter without words fails test_every_parameter_has_plain_words.
WORDS: dict[str, tuple[str, str]] = {
    "evaluate_at": ("Check the setup at", "The moment each idea is judged: when it entered, or when its first card appeared."),
    "timeframe_minutes": ("Candle length (minutes)", "The candle the crossover and volume are read on, and Supertrend from 15 minutes up."),
    "ema.average": ("Kind of average", "EMA, or DEMA, which follows price more closely. The crossover rule is the same for both."),
    "ema.fast": ("Fast average (candles)", "The shorter moving average in the crossover."),
    "ema.slow": ("Slow average (candles)", "The longer moving average; the fast one must cross it. Must be above the fast one."),
    "ema.cross_within_bars": ("Crossed within (candles)", "1 means on the last closed candle; more allows a recent cross."),
    "ema.only_that_candle": ("Only that candle after the cross", "On: pass only on the candle that number after the cross, as the search tested it. Off: any of those candles."),
    "ema.mode": ("Fresh cross or running trend", "A fresh cross within the candles above, or a trend already running with no age limit."),
    "ema.min_age_bars": ("Running for at least (candles)", "Only for a running trend: how long the fast average has already been on the idea's side. 0 means it may have just got there."),
    "hold.horizon": ("Plan to hold until", "The plan after entry. It does not change which ideas qualify, and results here still read the recorded same-day outcomes."),
    "hold.sessions": ("Up to (sessions)", "For the plan that holds for a number of sessions after the entry day."),
    "hold.stop_atr": ("Stop (candle ATRs)", "How far against the idea before the plan leaves. 0 means no stop. A gap can open beyond it: overnight the loss can be larger."),
    "hold.target_atr": ("Target (candle ATRs)", "How far with the idea before the plan leaves. 0 means no target."),
    "hold.add_on_strength.enabled": ("Add as price rises", "The plan adds to the position when price has moved the idea's way."),
    "hold.add_on_strength.after_atr": ("Add after (candle ATRs)", "How far the idea's way each add waits for."),
    "hold.add_on_strength.max_adds": ("Adds at most", "How many times the plan adds."),
    "volume.enabled": ("Need large volume", "The crossing candle must trade more than usual for that time of day."),
    "volume.index_volume": ("Volume rule for an index", "An index has no traded volume. Off leaves the rule out for index ideas; the other choice reads the near-month future's recorded volume."),
    "volume.min_ratio": ("Volume at least (times usual)", "1.5 means one and a half times the usual volume at that time of day."),
    "volume.profile_sessions": ("Usual volume from (days)", "How many earlier days set the usual volume."),
    "volume.profile_min_sessions": ("Fewest days for usual volume", "With fewer earlier days the idea reads as no data, never a pass."),
    "supertrend.min_timeframe_minutes": ("Supertrend candle at least (minutes)", "Read on the candle above or this one, whichever is longer. Never below 15: a 5 or 10 minute cross checks closed 15-minute candles."),
    "supertrend.settings": ("Supertrend settings", "One or more pairs of period and multiplier; each must agree with the idea."),
    "supertrend.require_green": ("Need Supertrend on the idea's side", "Green for a bought call or stock, red for a bought put."),
    "supertrend.require_flip": ("Need Supertrend to have just turned", "Turned to the idea's side recently, not only sitting there."),
    "supertrend.flip_within_bars": ("Turned within (candles)", "How recent the turn must be."),
    "supertrend.flip_scope": ("Which Supertrends must turn", "Every one listed, or at least one."),
    "extras.adx.enabled": ("Need trend strength (ADX)", "A crossover in a flat, choppy market is usually noise."),
    "extras.adx.period": ("ADX period (candles)", "The candles the trend strength is measured over."),
    "extras.adx.min": ("ADX at least", "Higher asks for a stronger trend."),
    "extras.adx.rising": ("ADX must be rising", "Trend strength higher than it was a few candles ago."),
    "extras.adx.rising_over_bars": ("Rising over (candles)", "Compared with the ADX this many candles back."),
    "extras.days_to_expiry.enabled": ("Only near an expiry", "Calendar days from the idea's day to its contract's expiry. A cash idea has no expiry, so it reads as no data."),
    "extras.days_to_expiry.min": ("Days to expiry from", "0 is expiry day."),
    "extras.days_to_expiry.max": ("Days to expiry to", "The last day counted."),
    "extras.days_to_expiry.unit": ("Counted in", "Calendar days, or trading sessions (the idea's day not counted, expiry day 0)."),
    "extras.gap.enabled": ("Need a gap at the open", "Today's first price against yesterday's close."),
    "extras.gap.side": ("Which gap", "With the idea means up for a buyer of a call; against is the opposite."),
    "extras.gap.min_pct": ("Gap at least (%)", "Smaller than this counts as no gap."),
    "extras.strength.enabled": ("Need it stronger than NIFTY", "Moved further than NIFTY since the open, the idea's way."),
    "extras.strength.min_pct": ("By at least", "Percent points more than NIFTY's move since the open; 0 is any amount more."),
    "extras.direction.enabled": ("Only one direction", "Breakouts are bought calls and stocks; breakdowns are bought puts."),
    "extras.direction.side": ("Direction", "The direction kept."),
    "extras.day_week_trend.enabled": ("Need the day and week trend", "Calls only when the closed day and closed week trends are both up, puts only when both are down."),
    "extras.day_week_trend.average": ("Day and week average", "The kind of average both lines use."),
    "extras.day_week_trend.fast": ("Day and week fast line", "Candles of the faster line, on closed day and week candles."),
    "extras.day_week_trend.slow": ("Day and week slow line", "Candles of the slower line, on closed day and week candles."),
    "extras.orb_reversal.enabled": ("Need an opening-range reversal", "The first close beyond the opening range, a close back inside, then this candle closes beyond the other side: the idea goes that way."),
    "extras.orb_reversal.range_minutes": ("Opening range (minutes)", "The session's first minutes whose high and low make the range; a whole number of candles."),
    "extras.who.enabled": ("Only one kind of symbol", "Keeps ideas on stocks only, or on the indexes named."),
    "extras.who.kind": ("Symbols", "The ideas kept."),
    "extras.vwap.enabled": ("Need price on the right side of VWAP", "Today's average traded price: buyers ahead of it, sellers behind."),
    "extras.rsi.enabled": ("Need momentum in a band (RSI)", "Strong enough to move, not already stretched; mirrored for a bought put."),
    "extras.rsi.period": ("RSI period (candles)", "The candles momentum is measured over."),
    "extras.rsi.min": ("RSI from", "The low end of the band."),
    "extras.rsi.max": ("RSI to", "The high end of the band."),
    "extras.time_window.enabled": ("Only inside a time window", "The review found entries from 14:30 worst and the first minutes noisy."),
    "extras.time_window.from_minutes_after_open": ("From (minutes after the open)", "30 means 09:45."),
    "extras.time_window.to_minutes_after_open": ("To (minutes after the open)", "315 means 14:30."),
    "extras.higher_timeframe.enabled": ("Need the larger trend behind it", "The longer candle's trend on the same side as the idea."),
    "extras.higher_timeframe.minutes": ("Larger candle (minutes)", "Must be longer than the candle above."),
    "extras.higher_timeframe.ema": ("Larger trend average (candles)", "Price must be on the idea's side of this average."),
    "extras.spread.enabled": ("Limit the option's spread", "A wide spread takes a large share of the plan's risk at entry."),
    "extras.spread.max_pct": ("Spread at most (%)", "Of the option's middle price at entry."),
    "extras.premium.enabled": ("Limit the cost of a lot", "A dear lot risks more per idea and needs a larger move to pay its costs."),
    "extras.premium.max_rupees_per_lot": ("Cost of a lot at most (₹)", "Premium times lot size."),
    "extras.nifty_day.enabled": ("Need a NIFTY day check", "NIFTY's move today against the idea's side, as the card's own check."),
    "extras.nifty_day.side": ("NIFTY day must be", "With the idea, or against it."),
    "extras.nifty_day.since_open_pct": ("NIFTY moved since the open at least (%)", "How far from the open counts as a direction."),
    "extras.nifty_day.m60_against_max_pct": ("Last hour against it at most (%)", "How far the last hour may have gone the other way."),
}
CHOICES = {"timeframe_minutes": [{"value": m, "label": f"{m} minutes"} for m in af.TIMEFRAMES],
           "volume.index_volume": [{"value": "off", "label": "off"}, {"value": "future", "label": "near-month future's volume"}],
           "ema.average": [{"value": a, "label": a} for a in af.AVERAGES],
           "ema.mode": [{"value": "cross", "label": "a fresh cross"}, {"value": "running", "label": "a running trend"}],
           "hold.horizon": [{"value": "same_day", "label": "the same day's close"}, {"value": "next_open", "label": "the next session's open"},
                            {"value": "next_close", "label": "the next session's close"}, {"value": "sessions", "label": "a number of sessions"},
                            {"value": "stop_target", "label": "the stop or target only"}],
           "supertrend.min_timeframe_minutes": [{"value": m, "label": f"{m} minutes"} for m in af.SUPERTREND_TIMEFRAMES],
           "evaluate_at": [{"value": "entry", "label": "the entry (else the first card)"}, {"value": "card", "label": "the first card"}],
           "supertrend.flip_scope": [{"value": "all", "label": "every one"}, {"value": "any", "label": "at least one"}],
           "extras.nifty_day.side": [{"value": "with", "label": "with the idea"}, {"value": "against", "label": "against the idea"}],
           "extras.gap.side": [{"value": "with", "label": "with the idea"}, {"value": "against", "label": "against the idea"}, {"value": "none", "label": "no gap"}],
           "extras.direction.side": [{"value": "breakout", "label": "breakout"}, {"value": "breakdown", "label": "breakdown"}],
           "extras.who.kind": [{"value": "stock", "label": "stocks"}, {"value": "index", "label": "any index"}, {"value": "NIFTY", "label": "NIFTY"},
                               {"value": "BANKNIFTY", "label": "BANKNIFTY"}, {"value": "NIFTY_BANKNIFTY", "label": "NIFTY and BANKNIFTY"},
                               {"value": "other_index", "label": "other indexes"}],
           "extras.days_to_expiry.unit": [{"value": "calendar", "label": "calendar days"}, {"value": "sessions", "label": "trading sessions"}]}
GROUPS = (("When and which candle", ("evaluate_at", "timeframe_minutes")),
          ("Moving average crossover", ("ema.average", "ema.fast", "ema.slow", "ema.mode", "ema.cross_within_bars",
                                        "ema.only_that_candle", "ema.min_age_bars")),
          ("Plan after entry", ("hold.horizon", "hold.sessions", "hold.stop_atr", "hold.target_atr", "hold.add_on_strength.enabled",
                                "hold.add_on_strength.after_atr", "hold.add_on_strength.max_adds")),
          ("Volume", ("volume.enabled", "volume.index_volume", "volume.min_ratio", "volume.profile_sessions", "volume.profile_min_sessions")),
          ("Supertrend", ("supertrend.settings", "supertrend.min_timeframe_minutes", "supertrend.require_green", "supertrend.require_flip",
                          "supertrend.flip_within_bars", "supertrend.flip_scope")),
          *((title, tuple(f"extras.{name}.{key}" for key in af.DEFAULT_CONFIG["extras"][name])) for title, name in (
              ("Extra: trend strength", "adx"), ("Extra: VWAP", "vwap"), ("Extra: momentum", "rsi"), ("Extra: time window", "time_window"),
              ("Extra: larger trend", "higher_timeframe"), ("Extra: option spread", "spread"), ("Extra: cost of a lot", "premium"),
              ("Extra: NIFTY day", "nifty_day"), ("Extra: days to expiry", "days_to_expiry"), ("Extra: gap at the open", "gap"),
              ("Extra: stronger than NIFTY", "strength"), ("Extra: one direction", "direction"), ("Extra: one kind of symbol", "who"), ("Extra: day and week trend", "day_week_trend"),
              ("Extra: opening-range reversal", "orb_reversal"))))
GROUP_WORDS = {"extras.time_window": "Time window", "supertrend": "Supertrend", "ema": "Moving average crossover"}
DATE_WORDS = {"date_from": "From date", "date_to": "To date"}
CONDITION_WORDS = {"ema_cross": "Moving average crossover", "ema_trend": "Trend already running", "volume": "Large volume", "adx": "Trend strength (ADX)", "vwap": "Side of VWAP",
                   "rsi": "Momentum band (RSI)", "time_window": "Time window", "higher_timeframe": "Larger trend", "spread": "Option spread",
                   "premium": "Cost of a lot", "nifty_day": "NIFTY day", "days_to_expiry": "Days to expiry", "gap": "Gap at the open",
                   "strength": "Stronger than NIFTY", "direction": "Direction", "who": "Kind of symbol", "day_week_trend": "Day and week trend", "orb_reversal": "Opening-range reversal", "bars": "Candles of that day held", "time": "Idea time recorded",
                   "supertrend_flip_any": "A Supertrend turned"}
EXIT_WORDS = {"STOP_HIT": "Stopped", "NO_MORE_BARS": "Still open at the last recorded price"}
FILL_WORDS = {"FALLBACK": "entry price modelled (card price plus slippage)", "ALERT_QUOTE": "entry at the recorded quote",
              "TAPE": "entry from the recorded price tape"}
SOURCE_WORDS = {"LEDGER": "paper result as recorded", "REWALK": "still open on paper: walked forward on recorded prices"}


def label_of(path: str) -> str:
    if path in WORDS:
        return WORDS[path][0]
    return DATE_WORDS.get(path) or GROUP_WORDS.get(path) or "This setting"


def form_fields() -> list[dict]:
    """The form, from the engine's own lists: DEFAULT_CONFIG for the shape, RANGES for limits, SWITCHES for on and off."""
    def field(path: str) -> dict:
        label, help_text = WORDS[path]
        out = {"path": path, "label": label, "help": help_text}
        if path in af.SWITCHES:
            return {**out, "kind": "switch"}
        if path in CHOICES:
            return {**out, "kind": "choice", "choices": CHOICES[path]}
        if path in af.RANGES:
            kind, low, high = af.RANGES[path]
            return {**out, "kind": "number", "whole": kind is int, "min": low, "max": high}
        return {**out, "kind": "pairs"}

    def needs(path: str) -> str | None:
        head, _, _ = path.rpartition(".")
        if path.startswith("supertrend.flip"):
            return "supertrend.require_flip"
        switch = f"{head}.enabled"
        return switch if switch in af.SWITCHES and path != switch else None

    return [{"title": title, "fields": [{**field(p), "needs": needs(p)} for p in paths]} for title, paths in GROUPS]


def problems_in_words(problems: list[str]) -> list[dict]:
    """The validator's texts with plain labels in place of its setting names: {path, label, text}."""
    names = sorted((*WORDS, *GROUP_WORDS, *DATE_WORDS), key=len, reverse=True)
    out = []
    for problem in problems:
        path, _, text = problem.partition(": ")
        for name in names:
            text = text.replace(name, label_of(name).lower())
        out.append({"path": path, "label": label_of(path), "text": text})
    return out


def condition_label(key: str) -> str:
    """Plain words of one condition key; a Supertrend key carries its settings (supertrend_7_3_green)."""
    if key in CONDITION_WORDS:
        return CONDITION_WORDS[key]
    parts = key.split("_")
    if parts[0] == "supertrend" and len(parts) == 4:
        return f"Supertrend ({parts[1]}, {parts[2]}) {'on the idea side' if parts[3] == 'green' else 'turned'}"
    return "Another condition"


def exit_words(code: str | None) -> str | None:
    if not code:
        return None
    if code in EXIT_WORDS:
        return EXIT_WORDS[code]
    return code.replace("_", " ").capitalize()


def one_line(group: dict | None) -> dict:
    return {k: (group or {}).get(k) for k in KEEP_FOR_ONE_LINE} | {"ideas": (group or {}).get("ideas", 0), "priced": (group or {}).get("priced", 0)}


def verdict_of(qualifying: list[dict], proof_cfg: dict | None) -> dict:
    """THE proof verdict on the qualifying ideas with a result. ``proof_cfg``: card_readiness.settings; None = unreadable,
    which fails closed. No backtest row tests a setup, so the rule's backtest check holds "Not proven" today."""
    from ideas.ideas.card_readiness import type_proof
    priced = [q for q in qualifying if q.get("net_r") is not None and q.get("net_rs") is not None]
    if proof_cfg is None:
        return {"word": NOT_PROVEN, "proven": False, "why": "The proof rule's settings could not be read, so nothing counts as proven."}
    sessions: dict[str, list[float]] = {}
    for q in priced:
        sessions.setdefault(q["session"], []).append(q["net_rs"])
    record = {"n": len(priced), "sessions": sessions,
              "mean_net_rupees": round(mean(q["net_rs"] for q in priced), 2) if priced else None,
              "mean_net_r": round(mean(q["net_r"] for q in priced), 4) if priced else None}
    proof = type_proof(PROOF_KEY, {PROOF_KEY: record}, [], proof_cfg)
    if proof["proven"]:
        return {"word": PROVEN, "proven": True, "why": proof["line"]}
    why = _sentence(str(proof["why"]).partition(": ")[2])
    return {"word": NOT_PROVEN, "proven": False, "why": why if "backtest" in why else f"{why} A setup also has no backtest of its own yet."}


def _sentence(text: str) -> str:
    return f"{text[:1].upper()}{text[1:]}."


def _hhmm(text) -> str | None:
    return str(text)[11:16] if text else None


def idea_row(q: dict) -> dict:
    """One qualifying idea. Never entered = no result; entered without a recorded price says so; a price basis is named."""
    has_result = q.get("net_r") is not None
    if has_result:
        note = "; ".join(w for w in (SOURCE_WORDS.get(q.get("source")), FILL_WORDS.get(q.get("fill_basis"))) if w)
        outcome = exit_words(q.get("exit"))
    else:
        note = "" if not q.get("entered") else "no recorded price for this option"
        outcome = "No result: never entered" if not q.get("entered") else "No result: entered, not priced"
    return {"id": q["id"], "session": q["session"], "time": _hhmm(q.get("at")), "idea": q["idea"], "side": q["side"], "entered": bool(q.get("entered")),
            "has_result": has_result, "outcome": outcome, "targets": q.get("hits"), "net_r": q.get("net_r"), "net_rs": q.get("net_rs"),
            "modelled_entry": q.get("fill_basis") == "FALLBACK", "note": note}


def ranked_ideas(qualifying: list[dict]) -> list[dict]:
    """Best result first, then the ideas with none."""
    return sorted((idea_row(q) for q in qualifying), key=lambda r: (not r["has_result"], -(r["net_r"] or 0), r["session"]))


def closest_misses(ideas: list[dict] | None) -> list[dict]:
    """T-3129: the ideas that did not qualify, those stopped by the fewest rules first, those with a result before the rest,
    each naming what stopped it, so a failed idea can be opened and checked too."""
    missed = [q for q in ideas or [] if q.get("verdict") == af.FAILS]
    ranked = sorted(missed, key=lambda q: (len(q.get("failed") or []), q.get("net_r") is None, q["session"], q["id"]))
    return [{**idea_row(q), "stopped_by": [condition_label(k) for k in q.get("failed") or []]} for q in ranked[:NEAR_SHOWN]]


def listed_ids(saved: dict) -> list[str]:
    """Every idea the saved page lists: the ones that open a chart."""
    rows = [*saved["ideas"], *saved.get("near", []), *saved["winners"]["rows"]]
    return list(dict.fromkeys(r["id"] for r in rows if r.get("id")))


def condition_rows(counts: dict) -> list[dict]:
    """Which condition stopped most ideas first."""
    rows = [{"label": condition_label(key), "stopped": c["fail"], "alone": c["only_failure"], "passed": c["pass"], "no_data": c["no data"]}
            for key, c in counts.items()]
    return sorted(rows, key=lambda r: (-r["stopped"], -r["no_data"], r["label"]))


def winner_rows(day: dict | None) -> list[dict]:
    rows = []
    for w in (day or {}).get("winners") or []:
        conditions = w.get("conditions") or {}
        stopped = [condition_label(k) for k, c in conditions.items() if c["state"] == af.FAIL]
        unknown = [condition_label(k) for k, c in conditions.items() if c["state"] == af.NO_DATA]
        rows.append({"id": w.get("id"), "idea": w["idea"], "caught": w["verdict"] == af.QUALIFIES, "time": _hhmm(w.get("at")), "net_r": w.get("net_r"), "net_rs": w.get("net_rs"),
                     "stopped_by": stopped, "no_data": unknown})
    return rows


def _settings_words(s: dict) -> str:
    sts = " and ".join(f"{p},{m:g}" for p, m in s["supertrends"])
    return f"slow average {s['slow']}, volume {s['min_ratio']:g} times, crossed within {s['cross_within']}, Supertrend {sts}"


def grid_rows(grid: list[dict] | None, config: dict) -> list[dict]:
    """The nearby settings, highest average first. The page says the top row is the luckiest of the tries, not the best."""
    rows = []
    for g in grid or []:
        s, rec = g["settings"], g["recorded"]
        rows.append({"settings": _settings_words(s), "qualify": g["qualify"], "priced": rec.get("priced") or 0, "mean_r": rec.get("mean_r"), "ci95": rec.get("ci95"),
                     "stress_r": rec.get("stress_r"), "rs_total": rec.get("rs_total"), "without_day_mean_r": g["without_report_day"].get("mean_r"),
                     "random_share": (g.get("random") or {}).get("share_at_least"), "winners_caught": len(g.get("winners_caught") or []),
                     "yours": (s["slow"] == config["ema"]["slow"] and s["min_ratio"] == config["volume"]["min_ratio"]
                               and s["cross_within"] == config["ema"]["cross_within_bars"]
                               and [list(x) for x in s["supertrends"]] == [list(x) for x in config["supertrend"]["settings"]])})
    return sorted(rows, key=lambda r: (r["mean_r"] is None, -(r["mean_r"] or 0)))


def _r(value) -> str:
    return "unknown" if value is None else f"{'+' if value > 0 else '−' if value < 0 else ''}{abs(value):.2f} R"


def warnings_of(result: dict, reading: dict, ideas: list[dict], tries: dict, winners_day: str, enough: int | None) -> list[str]:
    """What must be read before the numbers, most serious first, in plain words. ``enough``: the proof rule's fewest ideas
    (None when unreadable: the warning stays)."""
    line = reading["as_recorded"]["all"]["qualifies"]
    priced = sum(1 for r in ideas if r["has_result"])
    out = [f"Exploratory: this kind of setup was chosen after seeing {winners_day}, so these days are the ones it was chosen on. Nothing here is proof.",
           "Paper fills on real recorded option prices, not your trades.",
           f"Try number {tries['total']} of this setup: more tries mean more chance of a lucky result."]
    if enough is None or priced < enough:
        out.insert(0, f"Only {priced} idea{'' if priced == 1 else 's'} with a result: too few to trust.")
    ci = line.get("ci95")
    if line.get("priced") and ci is None:
        out.append("One trading day only: no range of likely averages can be worked out.")
    elif ci and ci[0] <= 0 <= ci[1]:
        out.append(f"Resampling whole trading days, the average could be anywhere from {_r(ci[0])} to {_r(ci[1])}: it could be a loss or a gain.")
    elif ci:
        out.append(f"Resampling whole trading days, the average could be anywhere from {_r(ci[0])} to {_r(ci[1])}.")
    fills = reading.get("fill_basis_qualifying") or {}
    if fills.get("FALLBACK"):
        out.append(f"{fills['FALLBACK']} entry price{'' if fills['FALLBACK'] == 1 else 's'} modelled: the card price plus slippage, no recorded quote.")
    if reading.get("unpriced_qualifying_entered"):
        out.append(f"{reading['unpriced_qualifying_entered']} qualifying idea(s) entered but have no recorded price, so no result.")
    if reading.get("qualifying_not_entered"):
        out.append(f"{reading['qualifying_not_entered']} qualifying option idea(s) never entered, so no result.")
    if result["counts"].get("attached_not_evaluable"):
        out.append(f"{result['counts']['attached_not_evaluable']} ideas attached to a live idea could not be tested: their details are not stored.")
    own = sum(n for source, n in (result.get("bars_source_by_idea") or {}).items() if source not in ("KITE", "KITE_MINUTE_ARCHIVE"))
    if own:
        out.append(f"{own} ideas were judged on our own recording or had no candles for that day, not on exchange history.")
    return out


def page(result: dict, tries: dict, *, proof_cfg: dict | None, reading_name: str, winners_day: str, name: str | None = None) -> dict:
    """The saved result page of one finished run. ``tries``: {total, added}."""
    reading = result["readings"][reading_name]
    qualifying = reading["qualifying"]
    ideas = ranked_ideas(qualifying)
    total, with_result = result["counts"]["ideas"], sum(1 for r in ideas if r["has_result"])
    recorded, robust = reading["as_recorded"], reading["robustness"]["recorded"]
    groups = recorded["all"]
    return {
        "name": name, "from": result["from"], "to": result["to"], "sessions": len(result["sessions"]), "config": result["config"],
        "top_line": f"{len(qualifying)} of {total} ideas qualified; {with_result} {'has' if with_result == 1 else 'have'} a result",
        "verdict": verdict_of(qualifying, proof_cfg), "does_not_change_alerts": NO_CHANGE, "tries": tries,
        "warnings": warnings_of(result, reading, ideas, tries, winners_day, (proof_cfg or {}).get("type_proof_min_ideas")),
        "groups": [{"key": k, "label": label, **one_line(groups.get(k))} for k, label in (
            ("qualifies", "Qualified"), ("fails", "Did not qualify"), ("no_data", "No data to judge"), ("all", "All option ideas"))],
        "todays_rules": one_line(reading["todays_rules"]["all"]["qualifies"]), "stocks": one_line(reading["stocks_as_recorded"]),
        "sides": [{"key": k, "label": label, **one_line(recorded[k]["qualifies"])} for k, label in (("CE", "Calls (CE)"), ("PE", "Puts (PE)"))],
        "kinds": [{"key": k, "label": label, **one_line(recorded[k]["qualifies"])} for k, label in (("index", "Index options"), ("stock", "Stock options"))],
        "robust": {"best_day": robust.get("best_day"), "without_best_day": one_line(robust.get("without_best_day")),
                   "without_best_idea": one_line(robust.get("without_best_idea")), "without_chosen_day": one_line(robust.get("without_report_day")),
                   "chosen_day": winners_day},
        "random": reading.get("random_as_recorded"), "conditions": condition_rows(reading["conditions"]),
        "ideas": ideas[:IDEAS_SHOWN], "ideas_not_shown": max(0, len(ideas) - IDEAS_SHOWN), "near": closest_misses(result.get("ideas")), "charts": False,
        "winners": {"day": winners_day, "in_range": bool(result.get("day")), "rows": winner_rows(result.get("day"))},
        "nearby": grid_rows(result.get("grid"), result["config"]),
    }


def _flat(config: dict, prefix: str = "") -> dict:
    out = {}
    for key, value in config.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            out.update(_flat(value, path + "."))
        elif path != "calibration":
            out[path] = value
    return out


def value_words(path: str, value) -> str:
    if value is None:
        return "Not in that run"
    if isinstance(value, bool):
        return "On" if value else "Off"
    if path == "supertrend.settings":
        return " and ".join(f"{p},{m:g}" for p, m in value)
    for choice in CHOICES.get(path, ()):
        if choice["value"] == value:
            return choice["label"]
    return f"{value:g}" if isinstance(value, (int, float)) else str(value)


COMPARE_ROWS = (("ideas", "Ideas with a result", "priced", "count"), ("t1", "Reached target 1", "t1", "count"), ("t2", "Reached target 2", "t2", "count"),
                ("t3", "Reached target 3", "t3", "count"), ("stopped", "Stopped before a target", "stopped", "count"),
                ("mean_r", "Net per trade (R)", "mean_r", "r"), ("rs", "Net per trade (₹, one lot)", "rs_per_lot", "rupees"),
                ("stress_r", "After realistic spread (R)", "stress_r", "r"), ("stress_rs", "After realistic spread (₹, one lot)", "stress_rs_per_lot", "rupees"))


def compare(a: dict, b: dict) -> dict:
    """Two saved result pages side by side: what differs in the setup, and each figure of its qualified ideas."""
    flat_a, flat_b = _flat(a["config"]), _flat(b["config"])
    changed = [{"label": label_of(p), "a": value_words(p, flat_a.get(p)), "b": value_words(p, flat_b.get(p))}
               for p in dict.fromkeys((*flat_a, *flat_b)) if flat_a.get(p) != flat_b.get(p)]
    if (a["from"], a["to"]) != (b["from"], b["to"]):
        changed.append({"label": "Dates", "a": f"{a['from']} to {a['to']}", "b": f"{b['from']} to {b['to']}"})
    line = lambda view: next(g for g in view["groups"] if g["key"] == "qualifies")   # noqa: E731
    robust = lambda view: view["robust"]["without_best_day"]   # noqa: E731
    figures = [{"label": "Top line", "a": a["top_line"], "b": b["top_line"], "kind": "text"},
               *({"label": label, "a": line(a).get(key), "b": line(b).get(key), "kind": kind} for _, label, key, kind in COMPARE_ROWS),
               {"label": "Net per trade without the best day (R)", "a": robust(a).get("mean_r"), "b": robust(b).get("mean_r"), "kind": "r"},
               {"label": "Tries so far when it ran", "a": a["tries"]["total"], "b": b["tries"]["total"], "kind": "count"},
               {"label": "Verdict", "a": a["verdict"]["word"], "b": b["verdict"]["word"], "kind": "text"}]
    return {"changed": changed, "same_setup": not changed, "figures": figures, "note": "Two tries on the same past days: a better figure may be luck."}
