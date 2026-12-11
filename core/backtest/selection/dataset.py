"""Dataset builder (T-184): replay/live ideas (IdeaStore, read-only use) + as-of features + outcome labels.

One row per idea of a configured family that has a signal event. Rows whose idea never activated, or whose
option bars are missing, keep their features but carry no label (``label`` None) and are never trained on.
Label: 1 when the outcome is T1_BEFORE_STOP, 0 for STOP_FIRST / NEITHER; ``net_rupees`` after costs.
"""
from __future__ import annotations

import csv
import json
import math
from datetime import date, datetime, time
from functools import lru_cache
from pathlib import Path
from typing import Callable

from shared.contracts.kite_names import INDEX_SPOT_NAMES, index_root
from ideas.ideas.equity import daily_contexts
from shared.session import IST
from shared.contracts.bar import Bar, bars_from_kite
from backtest.selection import data_root
from backtest.selection.features import (Signal, UniverseSession, idea_features, known_bars, option_features,
                                           prev_context, price_features, relative_strength)
from backtest.selection.news_features import NewsFeatures
from backtest.selection.regime import daily_breadth, own_trend_sign, session_regime
from shared.contracts.daily_trend import before

LABELLED = {"T1_BEFORE_STOP": 1, "STOP_FIRST": 0, "NEITHER": 0}
MINUTE_STORE = "minute_history/minute"   # under the replay data root (shared.data_dirs.minute_history_dir's layout)
META_COLUMNS = ["idea_id", "session", "symbol", "family", "direction", "signal_at", "entry_at", "entry", "stop",
                "t1", "lot_size", "contract", "baseline_order", "notified_in_replay", "regime", "nifty_trend",
                "vix_status", "breadth_source", "news_status", "outcome", "label", "net_rupees", "r_multiple",
                "label_status"]


def _load(path: Path) -> list[Bar]:
    if not path.is_file():
        return []
    return bars_from_kite(json.loads(path.read_text(encoding="utf-8"))["candles"])


class MarketCache:
    """Read-only view of the replay Kite cache (``replay_lab/data`` layout)."""

    def __init__(self, root: Path, config: dict) -> None:
        self.root, self.config = Path(root), config

    def _first(self, *relative: str) -> list[Bar]:
        for rel in relative:
            bars = self._cached(rel)
            if bars:
                return bars
        return []

    @lru_cache(maxsize=4096)
    def _cached(self, rel: str) -> list[Bar]:
        return _load(self.root / rel)

    def daily(self, symbol: str) -> list[Bar]:
        return self._first(f"universe/day/{symbol}.json", f"history/{symbol.replace(' ', '_')}_day.json")

    def minutes(self, symbol: str) -> list[Bar]:
        # T-3166: the stored Kite 1-minute history (backtest.tools.fetch_minute_history, the store the archive and the
        # night replays read); the retired universe/minute folder no longer exists, so every minute read came back empty
        return self._first(f"{MINUTE_STORE}/{symbol.replace(' ', '_')}.json", f"history/{symbol.replace(' ', '_')}_minute.json")

    def option_minutes(self, tradingsymbol: str) -> list[Bar]:
        return self._first(f"history/{tradingsymbol}_minute.json", f"universe/options_minute/{tradingsymbol}.json")

    def option_label_bars(self, tradingsymbol: str) -> list[Bar]:
        """Finest premium bars for LABELLING only: 1-minute, else the 5-minute replay cache. Features never use
        the coarser fallback (a 5-minute bar is not known at its first minute)."""
        return self.option_minutes(tradingsymbol) or self._first(f"universe/options/{tradingsymbol}.json")

    def vix(self) -> list[Bar]:
        return self._first(*self.config["data"]["vix_files"])

    @lru_cache(maxsize=1)
    def industries(self) -> dict[str, str]:
        path = self.root / self.config["data"]["catalogue"]
        if not path.is_file():
            return {}
        return {r["symbol"]: r.get("industry") or "" for r in json.loads(path.read_text(encoding="utf-8"))["rows"]}

    def universe_with(self, interval: str) -> list[str]:
        """The symbols held at ``interval``: day bars in universe/day, 1-minute bars in the minute store (its file names
        write a space as '_', fetch_minute_history; NSE symbols hold no '_')."""
        if interval == "minute":
            folder = self.root / MINUTE_STORE
            return sorted(p.stem.replace("_", " ") for p in folder.glob("*.json")) if folder.is_dir() else []
        folder = self.root / "universe" / interval
        return sorted(p.stem for p in folder.glob("*.json")) if folder.is_dir() else []


def _at(value) -> datetime:
    stamp = datetime.fromisoformat(str(value))
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=IST)


def load_ideas(database: Path, sessions: list[date] | None, families: list[str]) -> list[dict]:
    """Ideas with events through IdeaStore's read API (no writes)."""
    from ideas.ideas.store import IdeaStore
    store = IdeaStore(database, "REPLAY")
    wanted = [s.isoformat() for s in sessions] if sessions else [None]
    ideas: list[dict] = []
    for session in wanted:
        ideas += [i for i in store.ideas(limit=1_000_000, session=session) if i["family"] in families]
    return ideas


def signal_from_idea(idea: dict, config: dict) -> tuple[Signal | None, datetime | None, dict]:
    """Signal (as published) and activation time of one stored idea; info holds non-feature metadata."""
    events = idea.get("events") or []
    sig_event = next((e for e in events if e["type"] in config["dataset"]["signal_events"]), None)
    if sig_event is None:
        return None, None, {}
    act_event = next((e for e in events if e["type"] in config["dataset"]["activation_events"]), None)
    contract = idea.get("contract") or {}
    option_type = contract.get("option_type")
    direction = (1 if option_type == "CE" else -1) if option_type else (1 if idea["side"] == "BUY" else -1)
    detail = sig_event.get("detail") or {}
    targets = detail.get("targets") or idea.get("targets") or []
    watch = next((e for e in events if e["type"] == "WATCHLIST"), None)
    level = (watch or {}).get("detail", {}).get("level")
    # T-905 / SSOT-02: index roots are cached under their spot name (the one index-name home, was selection.yaml
    # symbol_aliases with NIFTY / BANKNIFTY only)
    signal = Signal(idea_id=idea["idea_id"], symbol=INDEX_SPOT_NAMES.get(idea["symbol"], idea["symbol"]),
                    family=idea["family"], session=date.fromisoformat(idea["opened_session"]),
                    at=_at(sig_event["at"]), direction=direction,
                    entry=float(sig_event.get("price") or idea.get("entry") or 0.0),
                    stop=float(detail.get("stop") or idea.get("stop") or 0.0),
                    t1=float(targets[0]) if targets else None, lot_size=int(contract.get("lot_size") or 1),
                    level=float(level) if level else None, contract=contract or None)
    info = {"notified_in_replay": bool(idea.get("notify", True))
            and sig_event["event_id"] not in set(idea.get("silent_events") or []),
            "targets": [float(t) for t in targets],
            "strength": abs(detail.get("spot", 0) - level) / level if level and detail.get("spot") else 0.0}
    return signal, (_at(act_event["at"]) if act_event else None), info


def default_labeller() -> Callable[..., dict]:
    """The shared outcome labeller (T-182, ``backtest.outcomes``) with costs and labelling rules bound.

    Horizon: ``config/validation.yaml`` labelling.horizon_sessions, the same window the scoreboard uses
    (review 5 Oct: a same-day horizon trained the model on a different target than the scoreboard measures).
    The most recent sessions can have fewer future days available; the scoreboard shares that limit.
    """
    import option_charges
    from backtest import outcomes  # owned by the outcome-ledger work; imported lazily
    from backtest.splits import load_validation
    from backtest.tools.scoreboard import horizon_bars
    costs = option_charges.load_costs()
    rules = dict(load_validation().get("labelling", {}))
    sessions = int(rules.get("horizon_sessions", 1))

    def label(entry, stop, targets, lot_size, bars, entry_at, lots=1, symbol=None):
        window, until = horizon_bars(bars, entry_at, sessions)
        bound = {**rules, "symbol": symbol}   # T-3166: the measured costs are per name; none gives no net (T-3132)
        if until is not None:
            bound["until"] = until
        return outcomes.label_option_trade(entry, stop, targets, lot_size, window, entry_at, costs,
                                           bound, lots=lots)
    label.costs_version = costs.get("config_version")
    return label


class FeatureBuilder:
    """Caches per-symbol daily contexts, per-session universe grids and regime records."""

    def __init__(self, market: MarketCache, news: NewsFeatures, config: dict) -> None:
        self.market, self.news, self.config = market, news, config
        self.bar_minutes = config["dataset"]["bar_minutes"]
        self._contexts: dict[str, list] = {}
        self._universe: dict[date, UniverseSession] = {}
        self._regime: dict[date, dict] = {}
        self._daily_universe: dict[str, list[Bar]] | None = None

    def contexts(self, symbol: str) -> list:
        if symbol not in self._contexts:
            self._contexts[symbol] = daily_contexts(symbol, self.market.daily(symbol))
        return self._contexts[symbol]

    def universe_daily(self) -> dict[str, list[Bar]]:
        if self._daily_universe is None:
            self._daily_universe = {s: self.market.daily(s) for s in self.market.universe_with("day")}
        return self._daily_universe

    def universe(self, session: date) -> UniverseSession:
        if session not in self._universe:
            minutes, prev_close = {}, {}
            for symbol in self.market.universe_with("minute"):
                bars = [b for b in self.market.minutes(symbol) if b.session == session]
                prior = before(self.market.daily(symbol), session)
                if bars and prior:
                    minutes[symbol], prev_close[symbol] = bars, prior[-1].close
            self._universe[session] = UniverseSession(session, minutes, prev_close, self.config, self.bar_minutes)
        return self._universe[session]

    def regime(self, session: date) -> dict:
        if session not in self._regime:
            self._regime[session] = session_regime(session, self.market.daily(self.config["data"]["benchmark"]),
                                                   self.market.vix(), self.universe_daily(), self.config)
        return self._regime[session]

    def build(self, signal: Signal) -> dict:
        cfg = self.config
        prev = prev_context(self.contexts(signal.symbol), signal.session)
        today = [b for b in self.market.minutes(signal.symbol) if b.session == signal.session]
        today_known = known_bars(today, signal.at, self.bar_minutes)
        row = price_features(signal, prev, today_known, cfg)
        option_known = []
        if signal.contract and signal.contract.get("tradingsymbol"):
            option_known = known_bars([b for b in self.market.option_minutes(signal.contract["tradingsymbol"])
                                       if b.session == signal.session], signal.at, self.bar_minutes)
        row.update(option_features(signal, option_known, row["spot"], cfg))
        row.update(idea_features(signal, cfg["dataset"]["lots"], cfg))
        benchmark = cfg["data"]["benchmark"]
        bench_prev = prev_context(self.contexts(benchmark), signal.session)
        bench_known = known_bars([b for b in self.market.minutes(benchmark) if b.session == signal.session],
                                 signal.at, self.bar_minutes)
        bench_ret = (bench_known[-1].close / bench_prev.close - 1) * 100 if bench_known and bench_prev else None
        universe = self.universe(signal.session)
        industry = self.market.industries().get(signal.symbol)
        peers = {s for s, ind in self.market.industries().items() if industry and ind == industry}
        sector_ret, n_peers = universe.sector_return(signal.at, signal.symbol, peers) if peers else (None, 0)
        row.update(relative_strength(signal, row["ret_since_prev_close_pct"], bench_ret, sector_ret))
        row["sector"], row["sector_peers"] = industry, n_peers
        breadth = universe.breadth(signal.at)
        regime = self.regime(signal.session)
        if breadth["breadth_source"] == "UNAVAILABLE" and regime.get("daily_breadth_above_ema") is not None:
            breadth["breadth_source"] = "DAILY"
        row.update(breadth)
        row.update({k: regime[k] for k in ("regime", "nifty_trend", "nifty_adx", "nifty_ema_slope_atr", "vix_level",
                                           "vix_percentile", "vix_status", "daily_breadth_above_ema",
                                           "daily_advancers")})
        row["nifty_trend_aligned"] = signal.direction * regime["nifty_trend_sign"]
        own_daily = before(self.market.daily(signal.symbol), signal.session)
        row["own_trend_aligned"] = signal.direction * own_trend_sign(own_daily, cfg)
        news_symbol = index_root(signal.symbol) or signal.symbol
        row.update(self.news.features(news_symbol, signal.at))
        return row


def build_dataset(config: dict, sessions: list[date] | None = None, ideas: list[dict] | None = None,
                  market: MarketCache | None = None, news: NewsFeatures | None = None,
                  labeller: Callable[..., dict] | None = None,
                  ideas_db: Path | None = None) -> tuple[list[dict], dict]:
    """Rows + metadata. Dependencies are injectable for tests; defaults read the replay cache and stores.
    Ideas come from ``ideas`` or the IdeaStore at ``ideas_db`` (no configured default since T-1857)."""
    root = market.root if market else data_root(config)
    if root is None:
        raise SystemExit(f"No replay cache found in {config['data']['roots']}")
    market = market or MarketCache(root, config)
    if ideas is None:
        if ideas_db is None:
            raise SystemExit("No idea database: pass --ideas-db <a Test-a-day run's sandbox database>")
        ideas = load_ideas(Path(ideas_db), sessions, config["dataset"]["families"])
    news = news or NewsFeatures.from_store(config)
    label_source = "injected"
    if labeller is None:
        try:
            labeller = default_labeller()
            label_source = (f"backtest.outcomes.label_option_trade (costs {labeller.costs_version}, "
                            f"horizon = entry session close)")
        except ImportError as exc:
            labeller, label_source = None, f"UNAVAILABLE ({exc})"
    builder = FeatureBuilder(market, news, config)
    rows: list[dict] = []
    for idea in ideas:
        signal, entry_at, info = signal_from_idea(idea, config)
        if signal is None or (sessions and signal.session not in sessions):
            continue
        row = {"idea_id": signal.idea_id, "session": signal.session.isoformat(), "symbol": signal.symbol,
               "family": signal.family, "direction": signal.direction, "signal_at": signal.at.isoformat(),
               "entry_at": entry_at.isoformat() if entry_at else None, "entry": signal.entry, "stop": signal.stop,
               "t1": signal.t1, "lot_size": signal.lot_size,
               "contract": (signal.contract or {}).get("tradingsymbol"),
               "notified_in_replay": info["notified_in_replay"], "_strength": info["strength"]}
        row.update(builder.build(signal))
        row.update(outcome=None, label=None, net_rupees=None, r_multiple=None)
        if entry_at is None:
            row["label_status"] = "NOT_ACTIVATED"
        elif labeller is None:
            row["label_status"] = "LABELLER_UNAVAILABLE"
        else:
            bars = [b for b in market.option_label_bars(row["contract"] or "") if b.session >= signal.session]
            result = labeller(signal.entry, signal.stop, info["targets"], signal.lot_size, bars, entry_at,
                              lots=config["dataset"]["lots"], symbol=signal.symbol)
            outcome = result.get("outcome")
            row.update(outcome=outcome, label=LABELLED.get(outcome), net_rupees=result.get("net_rupees"),
                       r_multiple=result.get("r_multiple"))
            row["label_status"] = "LABELLED" if outcome in LABELLED else (outcome or "NO_DATA")
        rows.append(row)
    _baseline_order(rows)
    meta = {"generated_at": datetime.now(IST).isoformat(), "config_version": config["config_version"],
            "algorithm_version": config.get("algorithm_version"), "data_root": str(root),
            "sessions": sorted({r["session"] for r in rows}), "rows": len(rows),
            "labelled_rows": sum(r["label"] is not None for r in rows),
            "labelled_sessions": sorted({r["session"] for r in rows if r["label"] is not None}),
            "label_source": label_source, "news": {"status": news.status, "detail": news.detail,
                                                   "coverage_start": news.coverage_start.isoformat()
                                                   if news.coverage_start else None,
                                                   "coverage_end": news.coverage_end.isoformat()
                                                   if news.coverage_end else None},
            "vix_available": bool(market.vix()), "label_status_counts": _counts(rows, "label_status"),
            "mode": "SHADOW — research only, no live effect"}
    return rows, meta


def _baseline_order(rows: list[dict]) -> None:
    """Current rule ranking: first-come within the session, ties broken by breakout strength (the staged
    notification budget's ordering key, ideas/ideas/policy.py)."""
    by_session: dict[str, list[dict]] = {}
    for row in rows:
        by_session.setdefault(row["session"], []).append(row)
    for items in by_session.values():
        for rank, row in enumerate(sorted(items, key=lambda r: (r["signal_at"], -r["_strength"], r["symbol"])), 1):
            row["baseline_order"] = rank
    for row in rows:
        row.pop("_strength", None)


def _counts(rows: list[dict], key: str) -> dict:
    out: dict = {}
    for row in rows:
        out[row[key]] = out.get(row[key], 0) + 1
    return out


def _cell(value):
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    return value


def save_dataset(rows: list[dict], meta: dict, out_dir: Path, name: str) -> dict[str, Path]:
    """JSONL (canonical) + CSV + metadata JSON. Parquet is skipped: pyarrow is not installed."""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {"jsonl": out_dir / f"{name}.jsonl", "csv": out_dir / f"{name}.csv", "meta": out_dir / f"{name}.meta.json"}
    with open(paths["jsonl"], "w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps({k: _cell(v) for k, v in row.items()}, default=str) + "\n")
    columns = META_COLUMNS + sorted({k for r in rows for k in r} - set(META_COLUMNS))
    with open(paths["csv"], "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: _cell(row.get(k)) for k in columns})
    paths["meta"].write_text(json.dumps(meta, indent=1, default=str), encoding="utf-8")
    return paths


def read_dataset(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]
