"""T-3805 (owner 17 Nov 2026 07:55 on the rebuild's jobs log: "it says unknown alot"): what a backtest run prints.

The log the owner reads (`docker logs marketmind-prod-jobs`, the Logs page) is a few plain lines (owner 15 Nov: every
log the owner reads is user-understandable, raw detail in a debug file): when the run finished and how long it took, how
many trades it replayed, each family's grade AS THE RESEARCH PAGE SHOWS IT, a layer with trades only in the holdout said
once, and what could not be tested: per kind of trade (stocks, options on modelled prices, options on recorded
prices) with the period it was tested on and one line per reason with its count, in words, and the stock-days a rule
does not apply to (outside the F&O list, no index volume) counted apart, never as a data gap. Everything else (the per-group DEV /
HOLD rows, the per-cell gate rows, the raw NOT_EVALUATED codes, the compute line) goes to the run's detail file
``<data root>/backtest/run-detail.txt`` beside stats.json and trades.jsonl.

The grade is never computed here: after the gate cache is written the page's own answer is read
(ideas.backtest_summary page build -> ideas.backtest_view_parts.families_tab, with backtest.research_rules.view()), so the
log and the Research page give the same word for the same build. The owner's words split the page's NO EDGE by why
(owner 8 Nov: PROVEN / small edge / no edge, plus "too few trades to say"); the grade word itself is the page's.

Report only: nothing here changes a trade, a cell, a stored result or a verdict (gate_store.NOT_RESULT_INPUTS lists this
file, so its wording never moves the backtest version).
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from shared.contracts.money import rupees

DETAIL_FILE = "run-detail.txt"   # beside the stats file (backtest.yaml data.stats_file)

# the replay's NOT_EVALUATED reason codes (backtest.core.engine NOT_EVALUATED_REASONS) in the owner's words
REASON_WORDS = {
    "NO_POINT_IN_TIME_UNIVERSE": "no list of tradable stocks was saved for that day",
    "NO_POINT_IN_TIME_CATALOGUE": "no list of option contracts was saved for that day",
    "NOT_LISTED_AT_SESSION": "not in F&O on that day",
    "FO_MEMBER_NO_BARS": "in F&O that day, but its prices were never kept",
    "LOT_NOT_KNOWN": "lot size not known for that day",
    "NO_VOLUME_HISTORY": "no volume history (index prices carry no volume)",
    "PREVIOUS_SESSION_MISSING": "the previous day's prices are missing",
    "NO_POINT_IN_TIME_FO_LIST": "no F&O list covers that day",
    "NO_REPLAY_BARS": "the stock's prices for that day were never kept",
    "CONTRACT_NOT_CAPTURED": "the option the rule picked was never recorded",
    "NO_OPTION_BARS_CAPTURED": "no option prices were ever recorded for it",
    # counted apart, never in the could-not-be-tested total (APART_WORDS says them)
    "BEFORE_LAYER_DATA": "before recorded option prices start",
    "BEFORE_HISTORY_FROM": "before the first day any backtest tests",
}
# T-3806 review S4: the sessions counted apart from "could not be tested" (engine.APART), so the totals reconcile
APART_WORDS = {"before_layer_data": "before recorded option prices start (tested on modelled prices instead)",
               "before_history_from": "before the first day any backtest tests"}


def backfill_line(lane: dict | None) -> str:
    """T-3806 review: the night fetch's backfill lane in one plain line, always: done, stopped at its budget, off, or
    not reached (the regular fetch did not finish, so the lane never started)."""
    if not lane:
        return "backfill: not reached (the regular fetch did not finish)"
    if lane.get("status") == "OFF":
        return "backfill: off"
    n = int(lane.get("requests") or 0)
    said = "COMPLETE" if lane.get("status") == "COMPLETE" else "STOPPED at its budget (continues next night)"
    return f"backfill: {said}, {n:,} request{'s' if n != 1 else ''}"


def apart_counts(summary: dict) -> dict[str, int]:
    """{block: symbol-sessions} of the blocks counted apart (all layers together)."""
    return {key: sum(int(b.get("symbol_sessions") or 0) for b in (summary.get(key) or {}).values()) for key in APART_WORDS}


def apart_line(summary: dict) -> str:
    """The raw line (detail file): the counts kept apart, by block and layer, plus late-starting option captures."""
    parts = []
    for key in APART_WORDS:
        for layer, block in sorted((summary.get(key) or {}).items()):
            late = block.get("late_start") or []
            parts.append(f"{key} {layer} {int(block['symbol_sessions'])} symbol-sessions across {int(block['symbols'])} "
                         f"symbols until {block['until']}" + (f", {len(late)} late start(s): "
                                                             + ", ".join(f"{r['symbol']} after {r['data_from_after']}"
                                                                         for r in late) if late else ""))
    return ("counted apart (never tested, never a pass): " + ("; ".join(parts) if parts else "none")
            + ". These reconcile per layer and per reason, not on the grand total: for REAL_OPTION the earlier catalogue "
              "reasons (NO_POINT_IN_TIME_CATALOGUE, NOT_LISTED_AT_SESSION) = the same reasons now + BEFORE_LAYER_DATA + "
              "BEFORE_HISTORY_FROM + NO_OPTION_BARS_CAPTURED; other layers and reasons changed for their own causes "
              "(dated lots, fetched bars)")
OTHER_REASON = "another reason (named in the detail file)"

LAYER_WORDS = {"REAL_OPTION": "options on recorded prices", "MODELLED": "options on modelled prices", "EQUITY": "stocks"}
INTERVAL_WORDS = {"minute": "1-min bars", "day": "daily bars"}

# The Research page's display names (core/web/lib/plain-words.js familyName over ui-core/plain-words.js CODES); the
# Python images carry no web folder, so the family entries of CODES are kept here and
# backtest/tests/test_t3805_run_report.py fails when they differ from the web map.
FAMILY_WORDS = {
    "STAGED_BREAKOUT": "staged breakout", "STAGED_BREAKDOWN": "staged breakdown",
    "REPLAY_BREAKOUT": "breakout (replayed days)", "REPLAY_BREAKDOWN": "breakdown (replayed days)",
    "INTRADAY_44EMA_PULLBACK": "44 EMA pullback (intraday)", "S01_ORB": "opening range breakout",
    "INDEX_PLAN": "index plan", "POSITIONAL_FOLLOWUP": "positional follow-up",
}
_INDEX = {"nifty": "NIFTY", "banknifty": "BANKNIFTY", "finnifty": "FINNIFTY", "midcpnifty": "MIDCPNIFTY",
          "sensex": "SENSEX", "niftynxt50": "NIFTYNXT50"}
_SIDE = {"ce": "call", "pe": "put"}
_UPPER = {"dema", "ema", "vwap", "adx", "rsi"}


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:] if s else s


def family_name(key: Any) -> str:
    """The Research page's name of a family key (familyName in core/web/lib/plain-words.js, the same steps)."""
    raw = str(key or "").strip()
    if not raw:
        return ""
    core = FAMILY_WORDS.get(raw) or FAMILY_WORDS.get(raw.upper())
    if core:
        return _cap(core)
    words = [w.lower() for w in re.split(r"[\s_-]+", raw.replace("·", " ")) if w]
    trial = bool(words) and words[0] == "trial"
    if trial:
        words = words[1:]
    if words and re.fullmatch(r"s\d{2}", words[0]):
        words = words[1:]
    index = _INDEX[words.pop(0)] if words and words[0] in _INDEX else ""
    side = _SIDE[words.pop()] if words and words[-1] in _SIDE else ""
    out = []
    for w in words:
        if m := re.fullmatch(r"st(\d+)", w):
            out.append(f"Supertrend {m.group(1)} min")
        elif m := re.fullmatch(r"orb(\d+)", w):
            out.append(f"{m.group(1)}-min opening range")
        else:
            out.append({"gapdown": "gap-down", "gapup": "gap-up", "go": "follow-through", "vol": "volatility",
                        "my": "My"}.get(w, w.upper() if w in _UPPER else w))
    body = re.sub(r"\b(\d+) (\d+) (\d+)\b", r"\1 / \2 / \3", " ".join(out), count=1)
    name = " ".join(p for p in (index, _cap(body)) if p)
    return f"{name}{', ' + side if side else ''}{' (trial)' if trial else ''}".strip()


def layer_words(key: str) -> str:
    """'MODELLED|5minute' -> 'options on modelled prices, 5-min bars'."""
    layer, _, interval = str(key).partition("|")
    words = LAYER_WORDS.get(layer, layer.lower().replace("_", " "))
    if interval:
        m = re.fullmatch(r"(\d+)minute", interval)
        words += ", " + (f"{m.group(1)}-min bars" if m else INTERVAL_WORDS.get(interval, interval))
    return words


def duration_words(seconds: float) -> str:
    s = max(0, int(round(seconds)))
    if s < 60:
        return f"{s} s"
    h, m = divmod(s // 60, 60)
    return f"{h} h {m} min" if h else f"{m} min"


# ── the detail file's text (moved here from cli.py so its wording never moves the backtest version) ────────────────
def not_evaluated_line(summary: dict) -> str:
    """The raw line (detail file): how many symbol-sessions were NOT_EVALUATED, by reason code."""
    if not summary.get("symbol_sessions"):
        return "not evaluated: 0 symbol-sessions"
    reasons = ", ".join(f"{code} {n}" for code, n in sorted(summary["by_reason"].items()))
    return (f"not evaluated (no point-in-time catalogue/universe, never a pass): {summary['symbol_sessions']} "
            f"symbol-sessions across {summary['symbols']} symbols ({reasons})")


def not_tested_line(summary: dict) -> str:
    """The same count in one plain line (the job result): '2,160,718 stock-days could not be tested (10 reasons)'."""
    total = int(summary.get("symbol_sessions") or 0)
    if not total:
        apart = "".join(f"; {n:,} {APART_WORDS[key]}" for key, n in apart_counts(summary).items() if n)
        return "every stock-day could be tested" + apart
    n = len(summary.get("by_reason") or {})
    apart = apart_counts(summary)
    extra = "".join(f"; {n_apart:,} {APART_WORDS[key]}" for key, n_apart in apart.items() if n_apart)
    return f"{total:,} stock-days could not be tested ({n} reason{'s' if n != 1 else ''}, in the run detail file){extra}"


# 18 Nov 2026 review (T-3805): reasons that are no data gap. A stock outside the F&O list that day has no option to test,
# and the 44 EMA rule needs volume an index never has: the rule does not apply, so these are said apart from the gaps.
NOT_A_GAP = ("NOT_LISTED_AT_SESSION", "NO_VOLUME_HISTORY")
NOT_A_GAP_WORDS = {"NOT_LISTED_AT_SESSION": "not in F&O on that day (outside the F&O list, no option to test)",
                   "NO_VOLUME_HISTORY": "the 44 EMA rule needs volume, and index prices carry none"}
LAYER_ORDER = ("EQUITY", "MODELLED", "REAL_OPTION")
FO_HISTORY_FILE = Path(__file__).resolve().parents[1] / "data" / "fo_list_monthly.json"   # engine.fo_member's history


def fo_history_span(path: Path = FO_HISTORY_FILE) -> tuple[str, str] | None:
    """(first, last) day the dated NSE F&O history covers, from the file's ``history.coverage`` (never hard-coded);
    None when the file or its history cannot be read."""
    try:
        coverage = (json.loads(Path(path).read_text(encoding="utf-8")).get("history") or {}).get("coverage") or {}
    except (OSError, ValueError):
        return None
    spans = [c for c in coverage.values() if isinstance(c, dict) and c.get("first") and c.get("last")]
    return (min(str(c["first"]) for c in spans), max(str(c["last"]) for c in spans)) if spans else None


def plain_day(iso: str) -> str:
    """'2016-06-01' -> '1 Jun 2016'."""
    d = datetime.strptime(str(iso)[:10], "%Y-%m-%d")
    return f"{d.day} {d:%b %Y}"


def reason_words(code: str, fo_span: tuple[str, str] | None) -> str:
    """The owner's words of a reason; the F&O-list gap names the span the dated F&O history covers (from its file)."""
    said = REASON_WORDS.get(code, OTHER_REASON)
    if code == "NO_POINT_IN_TIME_FO_LIST" and fo_span:
        said += (f" (the dated NSE F&O list covers {plain_day(fo_span[0])} to {plain_day(fo_span[1])}; a day it has "
                 "no file for, or a stock it marks unsure that day, is not tested)")
    return said


def tested_period(stats: dict | None, layer: str) -> tuple[str, str] | None:
    """(first, last) session a layer was tested on: its earliest development start to its latest holdout end, over
    its intervals (stats.json ``layers``)."""
    days = [str(part[end]) for key, block in ((stats or {}).get("layers") or {}).items()
            if str(key).partition("|")[0] == layer
            for part in (block.get(name) or {} for name in ("development", "embargo", "holdout"))
            for end in ("from", "to") if part.get(end)]
    return (min(days), max(days)) if days else None


def _by_layer(summary: dict) -> dict[str, dict[str, int]]:
    """{layer: {reason: stock-days}} from the summary's rows; a summary without rows as one unnamed layer."""
    rows = summary.get("rows")
    if not rows:
        return {"": {code: int(n) for code, n in (summary.get("by_reason") or {}).items()}}
    out: dict[str, dict[str, int]] = {}
    for r in rows:
        layer = out.setdefault(str(r.get("layer") or ""), {})
        layer[r["reason_code"]] = layer.get(r["reason_code"], 0) + int(r.get("sessions") or 0)
    return out


def _layer_order(layer: str) -> tuple:
    return (LAYER_ORDER.index(layer) if layer in LAYER_ORDER else len(LAYER_ORDER), layer)


def not_tested_lines(summary: dict, stats: dict | None = None,
                     fo_span: "tuple[str, str] | None | Callable[[], tuple[str, str] | None]" = fo_history_span
                     ) -> list[str]:
    """Owner log: the stock-days a data gap kept out, per kind (stocks, options on modelled prices, options on recorded
    prices) with the period that kind was tested on and one line per reason in words, largest first; then the
    stock-days the rules do not apply to (outside the F&O list, no index volume), counted apart and never as a gap; then
    the blocks kept apart (before the data starts)."""
    total = int(summary.get("symbol_sessions") or 0)
    if not total:
        return ["Could not be tested: nothing (every stock-day the rules asked for had its data)."] + apart_lines(summary)
    span = fo_span() if callable(fo_span) else fo_span
    layers = _by_layer(summary)
    gaps = {layer: {c: n for c, n in reasons.items() if c not in NOT_A_GAP} for layer, reasons in layers.items()}
    lines = [f"Could not be tested, data missing: {sum(sum(g.values()) for g in gaps.values()):,} stock-days:"]
    for layer in sorted(layers, key=_layer_order):
        indent = "    " if layer else "  "   # a summary without rows has no kinds: its reasons only
        if layer:
            period = tested_period(stats, layer)
            when = f" (tested {plain_day(period[0])} to {plain_day(period[1])})" if period else ""
            lines.append(f"  {_cap(LAYER_WORDS.get(layer, layer.lower().replace('_', ' ')))}{when}: "
                         f"{sum(gaps[layer].values()):,} stock-days")
        words: dict[str, int] = {}
        for code, n in gaps[layer].items():
            said = reason_words(code, span)
            words[said] = words.get(said, 0) + n
        lines += [f"{indent}{said}: {n:,}" for said, n in sorted(words.items(), key=lambda kv: (-kv[1], kv[0]))]
    apart = {code: sum(reasons.get(code, 0) for reasons in layers.values()) for code in NOT_A_GAP}
    if any(apart.values()):
        lines.append(f"Counted apart, the rule does not apply (not a data gap): {sum(apart.values()):,} stock-days:")
        lines += [f"  {NOT_A_GAP_WORDS[code]}: {n:,}" for code, n in sorted(apart.items(), key=lambda kv: -kv[1]) if n]
    lines += apart_lines(summary)
    return lines


def apart_lines(summary: dict) -> list[str]:
    """Owner log: the stock-days counted apart, said once each with its count (review S4)."""
    return [f"Not counted above, {APART_WORDS[key]}: {n:,} stock-days." for key, n in apart_counts(summary).items() if n]


def _fmt(s: dict | None) -> str:
    # T-1596: trades whose holding window has not closed are counted beside n, never inside it
    still_open = f"  (+{s['still_open']} still open)" if s and s.get("still_open") else ""
    if not s or not s.get("n"):
        return "n=0" + still_open
    t = s.get("avg_time_to_t1_minutes")
    return (f"n={s['n']:<5}{still_open} T1 {s['t1_rate'] * 100:5.1f}%  exp {rupees(s['expectancy_rupees']):>10}  "
            f"total {rupees(s['total_rupees']):>12}  worst {rupees(s['worst_trade_rupees']):>10}  "
            f"worst day {rupees(s['worst_day_rupees']):>10}  maxDD {rupees(s['max_drawdown_rupees']):>11}  "
            f"T1 in {t if t is not None else '-'} min  {s['from']}..{s['to']} ({s['sessions']} sessions)")


def horizon_text(stats: dict) -> str:
    """T-1838: the labelling horizons the stats were built with: option layers use validation.yaml labelling, the stock
    layer each idea's own holding period (T-1581)."""
    same_day = sorted(f for f, h in (stats.get("label_horizons") or {}).items() if h == "SAME_DAY_PLAN_EXIT")
    text = f"option horizon {stats.get('horizon_sessions')} sessions"
    if same_day:   # T-2735: the families labelled as their cards are traded (flat by the plan exit)
        text = f"same day by the plan exit for {', '.join(same_day)}; other {text}"
    equity = stats.get("equity_horizon_sessions") or {}
    if equity:
        text += ", stock horizon " + " / ".join(f"{k.lower()} {v}" for k, v in equity.items()) + " sessions"
    return text


def _development_text(stats: dict, period: dict) -> str:
    """T-3569: a layer whose sessions all fall after the one calendar holdout start has no development span; said why."""
    dev = period["development"]
    if dev.get("sessions"):
        return f"development {dev['from']}..{dev['to']} ({dev['sessions']} sessions)"
    start = ((stats.get("split") or {}).get("holdout") or {}).get("from")
    return (f"no development span (the layer's first session {period['holdout']['from']} is after the holdout start "
            f"{start or '?'}: every trade is holdout, nothing to tune on)")


def holdout_only_layers(stats: dict) -> list[str]:
    """The layers with trades but no development span (T-3569), in the stats' order."""
    return [k for k, p in (stats.get("layers") or {}).items()
            if p.get("trades") and not (p.get("development") or {}).get("sessions")]


def report(stats: dict, symbol: str | None = None) -> str:
    """The stored statistics as a table (`cli report`, and the run's detail file). A layer with no development span is
    said once in its layer line, never on each row (T-3805)."""
    lines = [f"backtest stats generated {stats.get('generated_at')} (config {stats.get('config_version')}, "
             f"costs {stats.get('costs_version')}, {horizon_text(stats)}, "
             f"{stats.get('lots')} lot, holdout {stats.get('holdout_fraction')})"]
    layers = stats.get("layers") or {}
    for key, period in layers.items():
        lines.append(f"  layer {key}: {period['trades']} trades; {_development_text(stats, period)}, holdout "
                     f"{period['holdout']['from']}..{period['holdout']['to']} ({period['holdout']['sessions']})")
    source = ((stats.get("symbols") or {}).get(symbol) or {}) if symbol else stats.get("universe") or {}
    lines.append(f"\n{'symbol ' + symbol if symbol else 'universe'} (rupees per 1 lot after costs):")
    for group in sorted(source):
        for key, split in sorted(source[group].items()):
            lines.append(f"  {group:<26} {key:<20} DEV  {_fmt(split.get('development'))}")
            lines.append(f"  {'':<26} {'':<20} HOLD {_fmt(split.get('holdout'))}")
    if not symbol:
        lines.append("\nby NIFTY daily trend (development):")
        for group, labels in sorted((stats.get("regime") or {}).items()):
            for label, by_layer in sorted(labels.items()):
                for key, split in sorted(by_layer.items()):
                    lines.append(f"  {group:<26} {label:<11} {key:<18} {_fmt(split.get('development'))}")
        from backtest.core import metrics_pack   # T-3715: the stored metrics pack in words (`cli report`)
        lines.extend(metrics_pack.lines(stats.get("metrics")))
    return "\n".join(lines)


def gate_report(result: dict, regime_rows: list[dict], version: str, path: Path) -> str:
    """The gate cache's cells (detail file). Each family's grade is the Research page's, in the run's grade table; a
    cell row carries its figures only, never a blanket status (T-3805: every cell read [UNPROVEN])."""
    cells = result["cells"]
    lines = [f"\ngate cache {path} (config_version {version}, as of {result['as_of'] or 'all completed horizons'}): "
             f"{len(cells)} cells, {result['trials']} symbol cells (trials), {result['trades_used']} development "
             f"trades, {len(regime_rows)} regime sessions, walk-forward month folds {result['folds'] or 'none'}"]
    by_scope: dict[str, int] = {}
    for c in cells:
        by_scope[c["scope"]] = by_scope.get(c["scope"], 0) + 1
    lines.append("  cells by scope: " + ", ".join(f"{k} {v}" for k, v in sorted(by_scope.items())))
    lines.append("  universe cells (development, rupees per trade after costs; each family's grade: the grade table):")
    for c in (c for c in cells if c["scope"] == "UNIVERSE"):
        ci = (f"CI [{c['ci_low']:,.0f}, {c['ci_high']:,.0f}] p {c['p_value']:.2f}" if c.get("ci_low") is not None
              else "CI -")
        wf = f"wf+ {c['wf_positive_share']:.2f}/{c['wf_folds']}" if c.get("wf_folds") else "wf -"
        lines.append(f"    {c['family']:<19} {c['side']:<4} {c['layer']:<18} {c['regime_key']:<33} n={c['n']:<5} "
                     f"exp {c.get('expectancy', 0):>9,.0f}  {ci}  {wf}")
    return "\n".join(lines)


# ── the grades: the Research page's own answer ─────────────────────────────────────────────────────────────────────
EDGE, LOSES, NOT_PROVEN, FEW, UNGRADED = "edge", "loses", "not_proven", "few", "ungraded"


def _research() -> dict:
    """The research library as the page reads it (ideas.backtest_view.BacktestView.research)."""
    try:
        from backtest import research_rules
        return research_rules.view()
    except Exception as exc:  # noqa: BLE001 - stated, never an empty library (the page does the same)
        return {"state": "UNAVAILABLE", "reason": f"the research rules could not be read ({type(exc).__name__})"}


def _page_summary() -> dict:
    from ideas.backtest_summary import _page_build   # the page's own build (kept_page_summary keeps this answer)
    return _page_build()


def page_grades(summary: Callable[[], dict] | None = None, research: Callable[[], dict] | None = None) -> dict:
    """{state, rows: [{family, side, name, kind, grade, trades, mean, missing, why}], reason}: the Families tab of the
    Research page (ideas.backtest_view_parts.families_tab) over the page's own summary and research reads."""
    try:
        from backtest.research_rules import MIN_N, PROVEN, SMALL_EDGE
        from ideas import backtest_view_parts as parts
        s = (summary or _page_summary)()
        if s.get("state") not in ("OK", "OLDER_VERSION"):
            return {"state": "UNAVAILABLE", "reason": s.get("reason") or f"the results read {s.get('state')}", "rows": []}
        tab = parts.families_tab(s, None, None, None, (research or _research)())
    except Exception as exc:  # noqa: BLE001 - the log says the grades were not read; the run itself is done
        return {"state": "UNAVAILABLE", "reason": f"the Research page's grades could not be read ({type(exc).__name__})",
                "rows": []}
    rows = []
    for r in tab.get("rows") or []:
        g = r.get("grade") or {}
        word, n = g.get("grade"), int(r.get("trades") or 0)
        mean = g.get("mean_after_haircut") if "mean_after_haircut" in g else r.get("expectancy_rs")
        missing = [str(m) for m in g.get("missing") or []]
        if word in (PROVEN, SMALL_EDGE):
            why = EDGE
        elif n < MIN_N:
            why = FEW
        elif mean is None:
            why = UNGRADED
        else:
            why = LOSES if float(mean) <= 0 else NOT_PROVEN
        rows.append({"family": r.get("family"), "side": r.get("side"), "kind": r.get("kind"),
                     "name": f"{family_name(r.get('family'))} · {r.get('side')}", "grade": word, "trades": n,
                     "mean": mean, "missing": missing, "why": why})
    return {"state": "OK" if s.get("state") == "OK" else "OLDER_VERSION", "rows": rows,
            "min_n": MIN_N, "older_note": s.get("older_note")}


def _names(rows: list[dict], with_mean: bool = False) -> str:
    def one(r: dict) -> str:
        recent = " (recent sessions only)" if r.get("kind") == "RECENT_ONLY" else ""
        mean = f" {rupees(float(r['mean']), signed=True)}" if with_mean and r.get("mean") is not None else ""
        return f"{r['name']}{recent}{mean}"
    return ", ".join(one(r) for r in rows) if rows else "none"


def grade_lines(grades: dict) -> list[str]:
    """Owner log: the families by the grade the Research page gives them."""
    if grades.get("state") not in ("OK", "OLDER_VERSION"):
        return [f"Grades: not read ({grades.get('reason') or 'unknown'}); the Research page shows them."]
    rows, min_n = grades.get("rows") or [], grades.get("min_n")
    by = {k: [r for r in rows if r["why"] == k] for k in (EDGE, LOSES, NOT_PROVEN, FEW, UNGRADED)}
    head = "Grades as on the Research page (rupees per trade after costs):"
    if grades["state"] == "OLDER_VERSION":
        head = "Grades as on the Research page, still from the older rules (rupees per trade after costs):"
    lines = [head,
             "  Has an edge: " + ", ".join(f"{r['name']} ({r['grade'].lower()})" for r in by[EDGE]) if by[EDGE]
             else "  Has an edge: none",
             "  No edge, loses money: " + _names(by[LOSES], with_mean=True),
             "  No edge yet (makes money, not proven): " + _names(by[NOT_PROVEN], with_mean=True),
             f"  Too few trades to say (needs {min_n}): "
             + (", ".join(f"{r['name']} has {r['trades']}" for r in by[FEW]) if by[FEW] else "none")]
    if by[UNGRADED]:
        lines.append("  Could not be graded: " + "; ".join(
            f"{r['name']}: {r['missing'][0] if r['missing'] else 'no figure'}" for r in by[UNGRADED]))
    return lines


def grade_table(grades: dict) -> str:
    """Detail file: every family's page grade with its reasons."""
    if grades.get("state") not in ("OK", "OLDER_VERSION"):
        return f"\nResearch page grades: not read ({grades.get('reason')})"
    lines = [f"\nResearch page grades ({grades['state']}):"]
    for r in grades.get("rows") or []:
        lines.append(f"  {r['family']:<26} {r['side']:<4} {r['kind']:<11} {r['grade']:<10} n={r['trades']:<6} "
                     f"mean {r['mean'] if r['mean'] is not None else '-'}  missing: {'; '.join(r['missing']) or '-'}")
    return "\n".join(lines)


# ── the run's output ───────────────────────────────────────────────────────────────────────────────────────────────
def owner_lines(*, finished_at: datetime, seconds: float, trades: int, stats: dict, gaps: dict, grades: dict,
                detail_path: Path | None, data_as_of: str | None = None) -> list[str]:
    """The owner log, pure (fixed inputs in the tests)."""
    from shared.session import IST
    when = finished_at.astimezone(IST)
    lines = [f"Backtest run finished {when:%d %b %H:%M} IST, took {duration_words(seconds)}: {trades:,} trades replayed"
             + (f", data up to {data_as_of}." if data_as_of else ".")]
    lines += grade_lines(grades)
    holdout = holdout_only_layers(stats)
    if holdout:
        layers = stats.get("layers") or {}
        lines.append(f"Trades only after the holdout start, nothing earlier to test on: {len(holdout)} layer"
                     f"{'s' if len(holdout) != 1 else ''} (" + ", ".join(
                         f"{layer_words(k)}, {int(layers[k]['trades']):,} trades" for k in holdout) + ").")
    lines += not_tested_lines(gaps, stats)
    if detail_path is not None:
        lines.append(f"Full detail: {detail_path}")
    return lines


class RunOutput:
    """Collects a run's detail text and, at the end, writes the detail file and prints the owner log."""

    def __init__(self, root: Path, config: dict, started_monotonic: float,
                 clock: Callable[[], float] | None = None, now: Callable[[], datetime] | None = None) -> None:
        import time
        stats_file = Path((config.get("data") or {}).get("stats_file", "backtest/stats.json"))
        self.path = Path(root) / stats_file.parent / DETAIL_FILE
        self.root, self.config = Path(root), config
        self.started, self.parts = started_monotonic, []
        self.clock = clock or time.monotonic
        if now is None:
            from shared.session import IST
            now = lambda: datetime.now(IST)   # noqa: E731 - the finish time, labelled in IST
        self.now = now

    def detail(self, text: str) -> None:
        self.parts.append(str(text))

    def finish(self, stats: dict, gaps: dict, trades: int, *, gate: bool, data_as_of: str | None = None,
               grades: Callable[[], dict] | None = None, out: Callable[[str], None] | None = None) -> list[str]:
        # T-3715: the metrics pack (funnel, trade figures, breakdowns, luck test) from the run's own files, report only
        from backtest.core import metrics_pack
        self.parts.extend(metrics_pack.lines(metrics_pack.attach(stats, self.root, self.config)))
        got = (grades or page_grades)() if gate else {
            "state": "UNAVAILABLE", "reason": "this run did not write the results the Research page reads"}
        self.parts.append(grade_table(got))
        self.parts.append(not_evaluated_line(gaps))
        self.parts.append(apart_line(gaps))   # T-3806 review S4: old total = this total + the counts kept apart
        for code in sorted((gaps.get("reasons") or {})):
            self.parts.append(f"  {code}: {gaps['reasons'][code]}")
        written: Path | None = self.path
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text("\n".join(self.parts) + "\n", encoding="utf-8")
            tmp.replace(self.path)
        except OSError as exc:   # the owner log says so; the run's results are written already
            written = None
            self.parts.append(f"(detail file not written: {type(exc).__name__})")
        lines = owner_lines(finished_at=self.now(), seconds=self.clock() - self.started, trades=trades, stats=stats,
                            gaps=gaps, grades=got, detail_path=written, data_as_of=data_as_of)
        if written is None:
            lines.append("Full detail: not written (the data folder could not be written).")
        say = out or (lambda line: print(line, flush=True))
        for line in lines:
            say(line)
        return lines


# ---- T-3647: the certification job's owner log (backtest.core.certify) ----
# Before: one raw line per gate cell ("TRIAL_NIFTY_ORB60 PE TREND_UP|NORMAL_VOL|AGAINST n=85 HOLD cert -
# INSUFFICIENT_TRADES,T_STAT_BELOW_MIN,..."), 111 of them a night. Now a few plain lines: how many setups pass, how many
# are held and the top reasons in the verdict contract's words with their counts; the per-cell table goes to
# CERTIFY_DETAIL_FILE beside gate_report.json.
CERTIFY_DETAIL_FILE = "certify-detail.txt"
CERTIFY_TOP_REASONS = 5
# the gate's reason codes the verdict contract (shared.contracts.backtest_verdict.TEXT) has no words for
GATE_REASON_WORDS = {"INSUFFICIENT_SESSIONS": "too few sessions with regime-matched trades",
                     "T_STAT_BELOW_MIN": "day-to-day results too uneven to trust (t statistic below the minimum)"}


def gate_reason_words(code: str) -> str:
    from shared.contracts.backtest_verdict import TEXT
    return TEXT.get(code) or GATE_REASON_WORDS.get(code) or code.replace("_", " ").lower()


def certify_lines(report: dict, detail_path: Path | None) -> list[str]:
    """The certification run in a few plain lines (report only: every figure is the report's own)."""
    cells = report.get("cells") or []
    passing = [c for c in cells if c.get("thresholds") == "PASS"]
    usable = [c for c in passing if c.get("certification") == "CERTIFIED" and c.get("approval") == "APPROVED"
              and c.get("family_status") == "PUBLISHED_PRIOR"]
    held = len(cells) - len(passing)
    lines = [f"Certification: {len(cells)} setups (strategy, side and market type) checked against the backtest gate:"
             f" {len(passing)} pass every check, {held} held; {len(usable)} also certified and owner approved."]
    counts: dict[str, int] = {}
    for c in cells:
        for code in dict.fromkeys(c.get("reasons") or []):   # a reason counted once per setup
            counts[code] = counts.get(code, 0) + 1
    if counts:
        top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:CERTIFY_TOP_REASONS]
        more = len(counts) - len(top)
        lines.append("Most common reasons a setup is held: " + "; ".join(
            f"{gate_reason_words(code)} ({n} setup{'s' if n != 1 else ''})" for code, n in top)
            + (f"; and {more} other reason{'s' if more != 1 else ''}" if more > 0 else "") + ".")
    cert = report.get("certification") or {}
    if cert.get("status") == "SKIPPED":
        lines.append(f"Holdout certification skipped: {cert.get('reason')}.")
    elif cert:
        lines.append(f"Holdout certification: {cert.get('recorded', 0)} new result"
                     f"{'s' if cert.get('recorded', 0) != 1 else ''} recorded; {cert.get('trials') or 0:,} trials so far.")
        over = (cert.get("trial_budget") or {}).get("over_budget") or []
        if over:
            families = len({c.get("family") for c in over})
            lines.append(f"Warning only: {families} strateg{'ies' if families != 1 else 'y'} tried more variants this year"
                         " than the trial budget allows (names in the detail file).")
    total = (report.get("track_record") or {}).get("total") or {}
    if total:
        months = len((report.get("track_record") or {}).get("months") or [])
        parts = [f"{'passing' if k == 'ELIGIBLE' else 'held' if k == 'HOLD' else k.lower()} setups {int(v.get('n') or 0):,}"
                 f" trades, net {rupees(v.get('net_rupees'))}" for k, v in sorted(total.items())]
        lines.append(f"Track record of the last {months} months: " + "; ".join(parts) + ".")
    lines.append(f"Full detail: {detail_path}" if detail_path else
                 "Full detail: not written (the data folder could not be written).")
    return lines


def write_certify_detail(report: dict, text: str) -> Path | None:
    """The per-cell table beside gate_report.json; None when it could not be written (the owner log says so)."""
    report_file = report.get("report_file")
    if not report_file:
        return None
    path = Path(report_file).with_name(CERTIFY_DETAIL_FILE)
    try:
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(text + "\n", encoding="utf-8")
        tmp.replace(path)
    except OSError:
        return None
    return path
