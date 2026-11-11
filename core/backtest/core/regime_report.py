"""T-2246: the backtest's verdict figures split by market regime, and the T-1006 loss-filter rule variants (read-only).

    python -m backtest.core.regime_report                         # intraday regime (the live classifier)
    python -m backtest.core.regime_report --regime-source daily   # the rows' own regime (gate daily trend)
    python -m backtest.core.regime_report --since 2026-10-17      # T-1008 fresh holdout: sessions after 16 Oct
    python -m backtest.core.regime_report --format json --out /tmp/t2246

Reads ``trades.jsonl`` and ``rejected_candidates.jsonl`` of the last ``run`` (config/backtest.yaml data); it never writes
into the cache, changes no trading value and decides nothing: evidence for the owner's regime-conditioned Ready decision.

Cells: family x side x layer (MODELLED|5minute, MODELLED|minute, REAL_OPTION|minute, and T-2924 EQUITY|15minute for the
cash families BREAKOUT / PULLBACK) x regime (TREND_UP / RANGE /
TREND_DOWN / unknown, plus ALL). Figures per cell (the gate's own :func:`stats.cell_metrics`, 1 lot): n, expectancy after
costs, stressed expectancy (slippage x gate_cache.cost_stress_multiplier), T1 hit rate vs the cost-adjusted break-even
rate, net R (net rupees / initial risk) with a session-clustered bootstrap interval. A cell below the certification
minimum (risk.yaml backtest_gate min_trades / min_sessions) is marked "too few to judge".

Rule sets (T-1006): ``all three filters`` = trades.jsonl (the rule in force); ``old rule`` = those trades plus the
LOSS_FILTER would-have-been rows (each rejected row's labelled ``counterfactual``); ``<filter> alone`` = the old rule
minus the rows whose ``loss_filters_failed`` contains that filter. Variants are listed only for family x side cells
that have LOSS_FILTER rows. Cycle-2 re-entries after a filtered cycle 1 are not in the counterfactual (T-1006 note).

Regime source:
* ``intraday`` (default): ``ideas.ideas.regime.classify_regime`` on NIFTY 5-minute candles, the live pass's
  classifier, through ``intraday_regimes`` on the backtest cache's own NIFTY 5-minute bars
  under the data root (T-2272; breadth is not cached: INSUFFICIENT, a REPLAY approximation), at the last completed 5-minute bar closed by the trade's entry time (the previous session's last bar
  before 09:20); mapped to the gate vocabulary by ``ideas.regime_vocab``. Labels with no trend equivalent
  (volatility, uncertain, event risk) and entries without NIFTY 5-minute bars are ``unknown``. No classified bar at
  all is refused (exit 2), never a report of only ``unknown``.
* ``daily``: the row's ``regime`` (NIFTY daily trend as of the previous close, ``backtest.selection.regime``).
"""
from __future__ import annotations

import argparse
import json
import sys
from bisect import bisect_right
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable

from backtest.core import data_root, load_config
from backtest.core.stats import LABELLED, bootstrap, cell_metrics, horizon_closed, layer_key

REGIMES = ("TREND_UP", "RANGE", "TREND_DOWN", "unknown")
ALL = "ALL"
# T-2924: EQUITY|15minute is the cash families' layer (the gate's deciding EQUITY layer); without it every BREAKOUT /
# PULLBACK trade was dropped from this report and from the Backtest page's recent windows
LAYERS = ("MODELLED|5minute", "MODELLED|minute", "REAL_OPTION|minute", "EQUITY|15minute")
CURRENT, OLD = "all three filters (in force)", "old rule (no loss filters)"
TOO_FEW = "too few to judge"
LOSS_FILTER = "LOSS_FILTER"
FILTER_NAMES = ("market_agrees", "cost_share", "late_cutoff")   # the loss filters stored ideas were judged by
LOOKBACK_DAYS = 4   # calendar days before a session whose last bars give the regime of an entry before 09:20
# T-3294: the STANDALONE report's own count of closed 5-minute bars per classification (the T-1354 warm-up). The options
# lane and its matrix never use it: they read lane_regime_bars() (config/ideas.yaml option_lane.qualification.regime_bars,
# the one trading value), so a change there cannot leave the replay on another window.
STANDALONE_REGIME_BARS = 260


def lane_regime_bars(params: dict | None = None) -> int:
    """T-3294: THE regime window of the options lane, its replay and its matrix: ``regime_bars`` of
    option_lane.qualification (ideas.ideas.option_lane.qualify.settings on config/ideas.yaml, or on ``params``)."""
    from ideas.ideas.option_lane import qualify
    from ideas.ideas.params import load_params
    cfg = qualify.settings(params if params is not None else load_params())
    if cfg is None:
        raise ValueError("option_lane.qualification is off: the lane has no regime window")
    return int(cfg["regime_bars"])


def read_jsonl(path: Path) -> Iterable[dict]:
    if not path.is_file():
        return
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def counterfactuals(rejected: Iterable[dict]) -> list[dict]:
    """The labelled would-have-been trades of the LOSS_FILTER rejections (other rejections carry no trade)."""
    return [dict(r["counterfactual"]) for r in rejected
            if r.get("reason_code") == LOSS_FILTER and isinstance(r.get("counterfactual"), dict)]


def failed_filters(row: dict) -> set[str]:
    return {f.strip() for f in str(row.get("loss_filters_failed") or "").split(",") if f.strip()}


def rule_sets(trades: list[dict], cf: list[dict]) -> dict[str, list[dict]]:
    sets = {CURRENT: trades, OLD: trades + cf}
    for name in FILTER_NAMES:
        sets[f"{name} alone"] = trades + [c for c in cf if name not in failed_filters(c)]
    return sets


def live_canonical(native: str | None) -> str:
    """A live MarketRegime value in the gate vocabulary (ideas.regime_vocab)."""
    from ideas import regime_vocab
    label = regime_vocab.to_canonical(native)["canonical"] if native else None
    return label if label in REGIMES else "unknown"


def daily_regime(row: dict) -> str:
    """The row's ``regime``: already the gate vocabulary (TREND_UP / TREND_DOWN / RANGE; None = unavailable)."""
    label = row.get("regime")
    return label if label in REGIMES else "unknown"


class IntradayRegime:
    """Regime at a trade's entry from a sorted series of (5-minute bar close time, live MarketRegime value)."""

    def __init__(self, labels: Iterable[tuple[datetime, str]]) -> None:
        series = sorted(labels, key=lambda x: x[0])
        self.times = [t for t, _ in series]
        self.values = [v for _, v in series]

    def __call__(self, row: dict) -> str:
        at = datetime.fromisoformat(str(row["entry_at"]))
        i = bisect_right(self.times, at) - 1
        if i < 0 or at - self.times[i] > timedelta(days=LOOKBACK_DAYS):
            return "unknown"
        return live_canonical(self.values[i])


def intraday_regime(rows: Iterable[dict], five_minute: list) -> IntradayRegime:
    """The live classifier's labels on ``five_minute`` (NIFTY 5-minute bars) for every session of ``rows`` (and the
    days before, for entries before 09:20)."""
    wanted: set[date] = set()
    for row in rows:
        day = date.fromisoformat(str(row["session"]))
        wanted.update(day - timedelta(days=k) for k in range(LOOKBACK_DAYS + 1))
    print(f"classifying NIFTY 5-minute regimes for {len(wanted)} calendar days ...", file=sys.stderr, flush=True)
    labels = intraday_regimes(sorted(wanted), five_minute=five_minute)
    return IntradayRegime(pair for series in labels.values() for pair in series)


def prepare(five_minute: list) -> list:
    """THE bar preparation of the regime classifier (T-3291 parity, owner 10 Nov 2026: "the same 260 closed 5-minute
    NIFTY bars as replay ... the same indicator implementation and preprocessing"), used by the replay
    (:func:`intraday_regimes`, backtest.sandbox.lane_matrix) and the live options lane (:func:`regime_at` through
    ideas.ideas.option_lane.qualify.regime_of) alike: NIFTY 5-minute bars (``ts`` = bar open, aware) as closed
    ideas.candles.Candle (close = open + 5 minutes), oldest first, one bar per open time (a repeated open keeps the last
    read). Session anchoring is the source's own, the same in both: open + k x 5 minutes from the session's real open
    (Kite's 5-minute series live; backtest.core.data.resample of the 1-minute cache in replay, shared.session's open).
    Gaps are not filled and nothing is resampled here: a missing bar is missing in both paths."""
    from ideas.candles import Candle
    by_open = {b.ts: b for b in sorted(five_minute, key=lambda b: b.ts)}
    return [Candle(b.ts.astimezone(timezone.utc), (b.ts + timedelta(minutes=5)).astimezone(timezone.utc),
                   b.open, b.high, b.low, b.close, int(b.volume or 0), True, "5m")
            for b in (by_open[t] for t in sorted(by_open))]


def classifier_window(candles: list, at: datetime, bars: int, closes: list | None = None) -> tuple[list | None, dict]:
    """The classifier's input at ``at`` (both paths): exactly the last ``bars`` candles of :func:`prepare` CLOSED by
    ``at`` (close time <= ``at``; the forming candle and every later one excluded). (window, {}) or (None, why) when
    fewer than ``bars`` closed candles exist (counted: ``closed_bars``) or the last one is over LOOKBACK_DAYS old.
    ``closes``: the candles' close times, when the caller already has them (the replay walks every bar)."""
    closes = closes if closes is not None else [c.close_time for c in candles]
    end = bisect_right(closes, at)
    if end < bars:
        return None, {"why": f"fewer than {bars} closed NIFTY 5-minute bars", "closed_bars": end, "needed": bars}
    if at - closes[end - 1] > timedelta(days=LOOKBACK_DAYS):
        return None, {"why": f"the last closed NIFTY 5-minute bar is over {LOOKBACK_DAYS} days old"}
    return candles[end - bars:end], {}


def _classify(window: list) -> tuple[str, dict] | None:
    """The live classifier at the last candle's close of ``window`` (:func:`classifier_window`; that session's candles
    for VWAP): (MarketRegime value, the inputs it read), None when no snapshot can be made. Reads nothing after it."""
    from ideas.indicators import compute_snapshot
    from ideas.ideas.regime import classify_regime
    from ideas.ideas.series import IST
    candle = window[-1]
    day = candle.open_time.astimezone(IST).date()
    session = [c for c in window if c.open_time.astimezone(IST).date() == day]
    tech = compute_snapshot(window, "NIFTY", session_candles=session)
    if tech is None:
        return None
    regime = classify_regime(tech.close, tech.ema_20, tech.ema_50, tech.ema_200, tech.supertrend_direction,
                             tech.supertrend_crossover, tech.rsi, tech.vwap, tech.atr, tech.atr_pct,
                             timestamp=candle.close_time)
    inputs = {"bar_close": candle.close_time.astimezone(IST).isoformat(), "candles": len(window), "close": tech.close,
              "ema_20": tech.ema_20, "ema_50": tech.ema_50, "ema_200": tech.ema_200,
              "supertrend_direction": tech.supertrend_direction, "supertrend_crossover": tech.supertrend_crossover,
              "rsi": tech.rsi, "vwap": tech.vwap, "atr_pct": tech.atr_pct, "breadth": "INSUFFICIENT"}
    return regime.regime.value, {k: (round(v, 2) if isinstance(v, float) else v) for k, v in inputs.items()}


def intraday_regimes(sessions: list[date], five_minute: list,
                     warmup: int = STANDALONE_REGIME_BARS) -> dict[str, list[tuple[datetime, str | None]]]:
    """T-1354 replay: the live regime classifier (ideas.ideas.regime.classify_regime on ideas.indicators
    compute_snapshot of NIFTY 5-minute candles, as the live pass) at every completed 5-minute bar of ``sessions``, on
    ``five_minute`` (NIFTY 5-minute bars, T-2272: the backtest's own cache), each on exactly the ``warmup`` closed bars
    ending there (:func:`classifier_window`, the live lane's own preparation; fewer = None, read as unknown).
    {session: [(bar close time, MarketRegime value | None)]}. Breadth is not recorded in the cache, so it is
    INSUFFICIENT here (the live snapshot also used breadth): a REPLAY approximation."""
    from ideas.ideas.series import IST
    candles = prepare(five_minute)
    closes = [c.close_time for c in candles]
    wanted = {d.isoformat() for d in sessions}
    out: dict[str, list[tuple[datetime, str | None]]] = {d: [] for d in sorted(wanted)}
    for candle in candles:
        day = candle.open_time.astimezone(IST).date().isoformat()
        if day not in wanted:
            continue
        window, _ = classifier_window(candles, candle.close_time, warmup, closes)
        got = _classify(window) if window else None
        out[day].append((candle.close_time, got[0] if got else None))
    return out


def regime_at(five_minute: list, at: datetime, warmup: int) -> tuple[str, dict]:
    """T-3291 (owner 10 Nov 2026, the options lane's regime router): the gate label (TREND_UP / RANGE / TREND_DOWN /
    unknown) at the last 5-minute bar CLOSED by ``at``, on the same :func:`prepare` + :func:`classifier_window` as
    :func:`intraday_regimes` (one preparation, one classifier): exactly ``warmup`` closed bars, no bar closing after
    ``at`` read. "unknown" with fewer closed bars (``closed_bars`` counted), a last bar over LOOKBACK_DAYS old or no
    snapshot. Returns (label, the classifier's inputs: the NIFTY values it read). ``warmup`` has no default (T-3294): the
    lane passes lane_regime_bars()."""
    window, why = classifier_window(prepare(five_minute), at, warmup)
    if window is None:
        return "unknown", why
    got = _classify(window)
    if got is None:
        return "unknown", {"why": "no classifier snapshot on the NIFTY 5-minute bars"}
    native, inputs = got
    return live_canonical(native), {**inputs, "classifier": native}


def scored(rows: Iterable[dict]) -> list[dict]:
    """The verdict population of :func:`stats.summarise`: labelled, priced, holding window closed."""
    return [r for r in rows if r.get("outcome") in LABELLED and r.get("net_rupees") is not None and horizon_closed(r)]


def cell(rows: list[dict], gate_cache: dict, minimum: dict, key: str) -> dict:
    m = cell_metrics(rows, gate_cache, key, [])
    out = {k: m.get(k) for k in ("n", "sessions", "expectancy", "stressed_expectancy", "t1_rate", "break_even_t1_rate",
                                 "ci_low", "ci_high")}
    if out["t1_rate"] is not None and out["break_even_t1_rate"] is not None:
        out["t1_minus_break_even"] = round(out["t1_rate"] - out["break_even_t1_rate"], 4)
    r_rows = [{**r, "net_rupees": float(r["net_rupees"]) / float(r["risk_rupees"])} for r in rows
              if r.get("risk_rupees") is not None and float(r["risk_rupees"]) > 0]
    if r_rows:
        out["net_r"] = round(sum(r["net_rupees"] for r in r_rows) / len(r_rows), 4)
        out["net_r_n"] = len(r_rows)
        boot = gate_cache.get("bootstrap") or {}
        if boot and len(r_rows) >= int(boot.get("min_trades", 1)):
            ci = bootstrap(r_rows, int(boot["samples"]), float(boot["ci_level"]), int(boot["seed"]), key + "|R")
            out["net_r_ci"] = [ci["ci_low"], ci["ci_high"]]
    few = (out["n"] or 0) < minimum["min_trades"] or (out["sessions"] or 0) < minimum["min_sessions"]
    if few:
        out["verdict"] = TOO_FEW
    elif (out["expectancy"] or 0) > 0 and (out["stressed_expectancy"] or 0) > 0:
        out["verdict"] = "positive after costs, stressed included"
    else:
        out["verdict"] = "not positive"
    return out


def build(trades: list[dict], cf: list[dict], regime_of: Callable[[dict], str], gate_cache: dict, minimum: dict,
          since: str | None = None, until: str | None = None) -> dict:
    def keep(r: dict) -> bool:
        return layer_key(r) in LAYERS and (not since or r["session"] >= since) and (not until or r["session"] <= until)
    trades, cf = scored(r for r in trades if keep(r)), scored(r for r in cf if keep(r))
    affected = {(r["family"], r["side"]) for r in cf}
    labels: dict[int, str] = {}
    out: dict[str, list[dict]] = {}
    for name, rows in rule_sets(trades, cf).items():
        groups: dict[tuple, list[dict]] = defaultdict(list)
        for r in rows:
            if name != CURRENT and (r["family"], r["side"]) not in affected:
                continue
            regime = labels.setdefault(id(r), regime_of(r))
            base = (r["family"], r["side"], layer_key(r))
            groups[base + (regime,)].append(r)
            groups[base + (ALL,)].append(r)
        order = {v: i for i, v in enumerate(LAYERS)} | {v: i for i, v in enumerate(REGIMES + (ALL,))}
        cells = []
        for key in sorted(groups, key=lambda k: (k[0], k[1], order[k[2]], order[k[3]])):
            family, side, layer, regime = key
            cells.append({"family": family, "side": side, "layer": layer, "regime": regime,
                          **cell(groups[key], gate_cache, minimum, "|".join((name,) + key))})
        out[name] = cells
    counts: dict[str, int] = defaultdict(int)
    for r in trades:
        counts[labels.get(id(r)) or regime_of(r)] += 1
    return {"rule_sets": out, "trades": len(trades), "loss_filter_rows": len(cf),
            "trades_by_regime": dict(sorted(counts.items())), "since": since, "until": until,
            "min_trades": minimum["min_trades"], "min_sessions": minimum["min_sessions"],
            "cost_stress_multiplier": gate_cache.get("cost_stress_multiplier"),
            "ci_level": (gate_cache.get("bootstrap") or {}).get("ci_level")}


def certification_minimum() -> dict | None:
    """risk.yaml backtest_gate min_trades / min_sessions through the gate's own parse (None when unreadable: a caller
    refuses or says "minimum unknown", never guesses). Shared by this report and the Backtest page read (T-2341)."""
    from backtest.core import gate_store
    gate = (gate_store._blocks_source(gate_store.CONFIG_DIR)[0] or {}).get("backtest_gate") or {}
    if "min_trades" not in gate or "min_sessions" not in gate:
        return None
    return {"min_trades": int(gate["min_trades"]), "min_sessions": int(gate["min_sessions"])}


def deciding_layers() -> tuple[str, ...]:
    """T-2901 / T-2924: risk.yaml backtest_gate.layers (the layer that decides an idea kind's backtest figure: OPTION
    MODELLED|5minute, EQUITY EQUITY|15minute) through the same parse, in this report's LAYERS order; only the values
    that are one of LAYERS, () when unreadable. An option family has no EQUITY trade and a cash family no option one,
    so one family's figure never adds two layers of the same signal."""
    from backtest.core import gate_store
    gate = (gate_store._blocks_source(gate_store.CONFIG_DIR)[0] or {}).get("backtest_gate") or {}
    wanted = set((gate.get("layers") or {}).values())
    return tuple(layer for layer in LAYERS if layer in wanted)


def _num(value, digits: int = 0) -> str:
    return "-" if value is None else f"{value:,.{digits}f}"


def markdown(report: dict) -> str:
    lines = [f"# Backtest by market regime (T-2246, T-1006 loss filters)", "",
             f"Regime: {report.get('regime_source')} - {report.get('regime_basis')}",
             f"Trades scored: {report['trades']:,}; LOSS_FILTER would-have-been rows: {report['loss_filter_rows']:,}; "
             f"trades by regime: {report['trades_by_regime']}",
             f"Rupees per lot after costs; stressed = slippage x {report['cost_stress_multiplier']}; net R interval "
             f"{report['ci_level']} session-clustered; '{TOO_FEW}' = n < {report['min_trades']} or sessions < "
             f"{report['min_sessions']} (risk.yaml backtest_gate)."
             + (f" Sessions {report['since'] or '...'} to {report['until'] or '...'}." if report["since"] or report["until"]
                else ""), ""]
    for name, cells in report["rule_sets"].items():
        lines += [f"## {name}", "", "| family | side | layer | regime | n | exp Rs | stressed Rs | T1 vs BE | net R [CI] | verdict |",
                  "|---|---|---|---|---:|---:|---:|---|---|---|"]
        for c in cells:
            t1 = "-" if c.get("t1_rate") is None else (
                f"{c['t1_rate']:.0%} vs {c['break_even_t1_rate']:.0%}" if c.get("break_even_t1_rate") is not None
                else f"{c['t1_rate']:.0%} vs -")
            ci = c.get("net_r_ci")
            r = "-" if c.get("net_r") is None else f"{c['net_r']:+.3f}" + (f" [{ci[0]:+.2f}, {ci[1]:+.2f}]" if ci else "")
            lines.append(f"| {c['family']} | {c['side']} | {c['layer']} | {c['regime']} | {c['n']:,} | "
                         f"{_num(c.get('expectancy'))} | {_num(c.get('stressed_expectancy'))} | {t1} | {r} | {c['verdict']} |")
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m backtest.core.regime_report", description=__doc__.split("\n")[0])
    parser.add_argument("--regime-source", choices=("intraday", "daily"), default="intraday")
    parser.add_argument("--since", help="first session (YYYY-MM-DD), e.g. the T-1008 fresh holdout")
    parser.add_argument("--until", help="last session (YYYY-MM-DD)")
    parser.add_argument("--root", type=Path, help="replay data root (default: config/backtest.yaml / MIA_BACKTEST_DATA_DIR)")
    parser.add_argument("--out", type=Path, help="folder for regime_report.json + regime_report.md (default: reports dir)")
    parser.add_argument("--format", choices=("md", "json"), default="md", help="what is printed to stdout")
    args = parser.parse_args(argv)

    from backtest.paths import reports_dir
    config = load_config()
    root = args.root or data_root(config)
    if root is None or not Path(root).is_dir():
        print("no replay data root found (config/backtest.yaml data.roots or MIA_BACKTEST_DATA_DIR)", file=sys.stderr)
        return 2
    data = config.get("data") or {}
    trades_path = Path(root) / data.get("trades_file", "backtest/trades.jsonl")
    rejected_path = Path(root) / data.get("rejected_candidates_file", "backtest/rejected_candidates.jsonl")
    minimum = certification_minimum()
    if minimum is None:
        print("risk.yaml backtest_gate min_trades / min_sessions unreadable: refusing a report without the "
              "certification minimum", file=sys.stderr)
        return 2
    trades = list(read_jsonl(trades_path))
    if not trades:
        print(f"no trades in {trades_path}", file=sys.stderr)
        return 2
    cf = counterfactuals(read_jsonl(rejected_path))
    if args.regime_source == "daily":
        regime_of: Callable[[dict], str] = daily_regime
        basis = "the row's regime: NIFTY daily trend as of the previous close (backtest.selection.regime, the gate's)"
    else:
        from backtest.core.data import Cache
        benchmark = (config.get("stats") or {}).get("regime_benchmark", "NIFTY 50")
        regime_of = intraday_regime(trades + cf, Cache(Path(root), config).bars("5minute", benchmark))
        if not regime_of.times:
            print(f"no {benchmark} 5-minute bar classified under {root} (backtest cache 5minute): refusing a report "
                  "with every trade 'unknown'", file=sys.stderr)
            return 2
        basis = ("live classifier ideas.ideas.regime.classify_regime on NIFTY 5-minute candles at the last bar "
                 "closed by the entry (breadth INSUFFICIENT: REPLAY approximation), mapped by ideas.regime_vocab")
    report = build(trades, cf, regime_of, config.get("gate_cache") or {}, minimum, args.since, args.until)
    report = {"generated_at": datetime.now(timezone.utc).isoformat(), "regime_source": args.regime_source,
              "regime_basis": basis, "trades_file": str(trades_path), "rejected_file": str(rejected_path),
              "trades_file_mtime": datetime.fromtimestamp(trades_path.stat().st_mtime, timezone.utc).isoformat(),
              **report}
    out = args.out or reports_dir() / "regime_report"
    out.mkdir(parents=True, exist_ok=True)
    text = markdown(report)
    (out / "regime_report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    (out / "regime_report.md").write_text(text, encoding="utf-8")
    print(json.dumps(report, indent=1) if args.format == "json" else text)
    print(f"written {out / 'regime_report.json'} and {out / 'regime_report.md'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
