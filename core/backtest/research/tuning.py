"""The options lane's tuning loop (owner 12 Nov 2026: "the router loses money under the stress execution model ... keep
running the simulation and fix our system to produce the best possible results"). SIMULATED, research only.

One repeatable job re-scores candidate rules on every recorded day with the research package:

* **Inputs**: a lane_matrix CSV of scoring-only replays (every trigger that passed the four checks, its qualification
  components, contract, entry, stop, T1, NIFTY's regime and the quote's liquidity facts) and the contracts' 1-minute
  bars (backtest.sandbox.ports.RecordedBars). Each alert is simulated ONCE per execution model (base, stress) and exit
  variant (the plan exit, held to the close) with backtest.research.execution (ask in, bid out, measured spread,
  slippage ticks of the contract's own tick, stop gaps, T1 only on a trade-through); every candidate is then a filter
  over those trades, so 10 000 candidates cost one simulation.
* **Grid** (``grid``): the qualification rule (lane_matrix.grid: count of agreeing components, ADX minimum, DI gap,
  required components, the regime rules, plus the live router), the quality filters (minimum premium, maximum tick
  as % of premium, maximum half-spread, minimum open interest in lots; ``quality_ok``), the exit (plan or hold to the
  close) and an optional cap of alerts a day (the first N of the day in time order: what a trader would see).
* **Validation** (T-3496, review 13 Nov 2026): one FIXED dated holdout window (config/validation.yaml lane_tuning,
  backtest.splits.fixed_window_split): its sessions are never development on any night, it is read only once the window
  is complete and once per candidate set (the live rule and the development leaders; the same set again shows its stored
  figures), and every run is a backtest.trial_ledger row with the running try count. Before 13 Nov the newest 3 days
  were held out, so every day became holdout once and development after. On the development days, walk-forward folds (expanding window, one test day each): each fold picks the best candidate on
  the days before it (STRESS result after costs, at least ``min_a_day`` alerts a day, at most ``max_a_day``) and scores
  it on the next day, so the walk-forward line is out-of-sample by construction. Then every candidate is ranked on all
  development days and the leaders are scored on the holdout (base and stress, day-clustered bootstrap, 3- and
  5-position portfolios).
* **Proposal**: positive under base AND stress on the holdout, at most about ``max_a_day`` alerts a day (``passes``),
  AND its holdout q (Benjamini-Yekutieli over every lane tuning try so far, ``corrected``) within fdr_q; the holdout
  period is read once, ever (review C F-3 / F-9: ``period_reads``).
  A proposal is never switched on here: it is written with its evidence lines, UNCALIBRATED until the owner approves.
* **Registry**: every candidate's figures (failures included) go to a write-once ``<run>-candidates.jsonl`` beside the
  registry's experiments (sha256 recorded), and the run plus each proposal are experiment rows
  (backtest.research.registry). Why not one JSON row per candidate: System > Strategies reads every experiment file on
  each request (ideas.system_view.strategies.read_registry); 10 000 files would make that page slow.

    python -m backtest.research.tuning --csv MATRIX.csv --data-dir DIR --md OUT.md [--json OUT.json] [--session D]
        [--register]

Decision support only: nothing here changes a setting, places an order or is read by a live gate.
"""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

LABEL = ("SIMULATED: execution-aware replay of the recorded days (ask in, bid out, measured spread, slippage ticks "
         "UNCALIBRATED); 1 lot each; same-day judge; walk-forward folds and a fixed dated holdout window read once per candidate set")
MODELS = ("base", "stress")
EXITS = ("plan", "close")
PREMIUMS = (0, 10, 20, 30, 50)          # minimum premium, Rs
TICK_PCTS = (None, 0.5, 0.25)         # maximum tick as % of the premium
SPREADS = (None, 0.75)                     # maximum half-spread %, below the live 1.5 (None = the live check only)
OIS = (None, 500)                          # minimum open interest, lots, above the live 100 (None = the live check only)
DAY_CAPS = (None, 10)                   # the first N alerts of the day
MY_STRATEGIES = (True, False)              # the My strategy signals in the lane (owner 7 Nov: live) or left out
MIN_A_DAY, MAX_A_DAY = 1.0, 10.0
LEADERS = 15                               # the development days' best by stress that the holdout judges
MAX_ADX = 30                               # the grid's ADX 35 / 40 rules kept too few alerts on 10 Nov (matrix report)


@dataclass(frozen=True)
class Quality:
    """The alert quality filters (config/ideas.yaml option_lane.quality, default off). None = not judged."""
    min_premium: float = 0
    max_tick_pct: float | None = None
    max_half_spread_pct: float | None = None
    min_oi_lots: float | None = None
    my_strategies: bool = True       # False: the lane's My strategy signals left out (a research option only)

    def words(self) -> str:
        parts = []
        if self.min_premium:
            parts.append(f"premium >= Rs {self.min_premium:g}")
        if self.max_tick_pct is not None:
            parts.append(f"tick <= {self.max_tick_pct:g}% of premium")
        if self.max_half_spread_pct is not None:
            parts.append(f"half-spread <= {self.max_half_spread_pct:g}%")
        if self.min_oi_lots is not None:
            parts.append(f"OI >= {self.min_oi_lots:g} lots")
        if not self.my_strategies:
            parts.append("no My strategy signals")
        return ", ".join(parts) or "no quality filter"


def quality_ok(row: dict, q: Quality) -> bool:
    """One alert through the quality filters. A fact the quote did not record (a replay priced from a bar: no spread,
    no open interest) passes a filter on it: the filter judges only what was recorded (the same as the live check)."""
    premium = row.get("entry")
    if premium is None:
        return False
    if not q.my_strategies and row.get("source") == "my_strategy":
        return False
    if q.min_premium and premium < q.min_premium:
        return False
    if q.max_tick_pct is not None and row["tick"] / premium * 100 > q.max_tick_pct:
        return False
    hs = row.get("half_spread_pct")
    if q.max_half_spread_pct is not None and hs is not None and hs > q.max_half_spread_pct:
        return False
    oi = row.get("oi_lots")
    if q.min_oi_lots is not None and oi is not None and oi < q.min_oi_lots:
        return False
    return True


@dataclass(frozen=True)
class Candidate:
    rule: object                    # lane_matrix.Rule or Switch
    quality: Quality
    exit: str
    day_cap: int | None
    key: str = field(default="", compare=False)

    def words(self) -> str:
        return (f"{self.rule.name} | {self.quality.words()} | exit {self.exit}"
                + (f" | first {self.day_cap} a day" if self.day_cap else ""))


def grid(rules: list) -> list[Candidate]:
    out = []
    for rule, p, t, s, o, my, e, cap in itertools.product(rules, PREMIUMS, TICK_PCTS, SPREADS, OIS, MY_STRATEGIES, EXITS,
                                                         DAY_CAPS):
        c = Candidate(rule, Quality(p, t, s, o, my), e, cap)
        out.append(Candidate(rule, c.quality, e, cap, hashlib.sha256(c.words().encode()).hexdigest()[:12]))
    return out


def prepare(rows: list[dict], data_dir: Path) -> list[dict]:
    """Every alert simulated once per model and exit; adds ``tick``, ``sim`` {(model, exit): trade} and the order key."""
    from backtest.research import costs as research_costs
    from backtest.research import execution
    from backtest.research.rerun import Walker, start_of
    from backtest.research.scorecard import tick_of
    from option_charges import friction_for
    walker = Walker(Path(data_dir))
    all_costs = research_costs.load()
    out = []
    for r in rows:
        if r.get("entry") is None or r.get("stop") is None or not r.get("contract"):
            continue
        tick, tick_basis = tick_of(r["contract"], r["symbol"])
        plan, close = walker.times(r["session"])
        start = start_of(r)
        day_costs, _ = research_costs.dated(r["session"], all_costs)
        cell = friction_for(r["contract"], float(r["entry"]), r["bar_close_at"])
        bars = walker.bars(r["session"], r["contract"])
        sim = {}
        for m, e in itertools.product(MODELS, EXITS):
            sim[(m, e)] = execution.simulate(ask=float(r["entry"]), stop=float(r["stop"]), target=r.get("t1"),
                                             bars=bars, start=start,
                                             exit_at=execution.exit_time(e, start, plan, close),
                                             lot=r.get("lot_size"), model=execution.MODELS[m], cell=cell, tick=tick,
                                             costs=day_costs, symbol=r["contract"],
                                             bar_close=execution.row_bar_close(r))
        out.append({**r, "tick": tick, "tick_basis": tick_basis, "sim": sim, "fired_at": r["bar_close_at"]})
    return sorted(out, key=lambda r: (r["session"], r["bar_close_at"], r["symbol"], r["side"]))


class Book:
    """Per-candidate per-day figures, computed with numpy over the prepared alerts."""

    def __init__(self, rows: list[dict], days: list[str]):
        import numpy as np
        self.np, self.rows, self.days = np, rows, days
        self.day_of = np.array([days.index(r["session"]) for r in rows])
        self.onehot = np.zeros((len(rows), len(days)))
        self.onehot[np.arange(len(rows)), self.day_of] = 1.0
        starts = np.searchsorted(self.day_of, np.arange(len(days)))
        self.day_start = starts[self.day_of]       # the index of each alert's first alert of its day
        self.net = {k: np.array([(r["sim"][k].get("net") or 0.0) for r in rows]) for k in rows[0]["sim"]} if rows else {}
        self.judged = {k: np.array([r["sim"][k].get("net") is not None for r in rows]) for k in self.net}
        self._rule = {}
        self._quality = {}

    def mask(self, c: Candidate):
        np = self.np
        rk = id(c.rule)
        if rk not in self._rule:
            self._rule[rk] = np.array([bool(c.rule.passes(r)) for r in self.rows])
        if c.quality not in self._quality:
            self._quality[c.quality] = np.array([quality_ok(r, c.quality) for r in self.rows])
        m = self._rule[rk] & self._quality[c.quality]
        if c.day_cap:
            cs = np.cumsum(m)
            before = np.where(self.day_start > 0, cs[self.day_start - 1], 0)
            m = m & ((cs - before) <= c.day_cap)
        return m

    def per_day(self, c: Candidate) -> dict:
        """{model: per-day net array, "alerts": per-day count, "wins_<model>", "judged_<model>"}."""
        m = self.mask(c)
        out = {"alerts": m.astype(float) @ self.onehot}
        for model in MODELS:
            k = (model, c.exit)
            out[model] = (self.net[k] * m) @ self.onehot
            j = m & self.judged[k]
            out[f"judged_{model}"] = j.astype(float) @ self.onehot
            out[f"wins_{model}"] = (j & (self.net[k] > 0)).astype(float) @ self.onehot
        return out

    def trades(self, c: Candidate, model: str, days: list[str]) -> list[dict]:
        m = self.mask(c)
        want = set(days)
        return [{**{k: r.get(k) for k in ("session", "fired_at", "symbol", "side", "contract", "family", "regime")},
                 **r["sim"][(model, c.exit)], "sector": r.get("sector"), "index_group": r.get("index_group"),
                 "score": r.get("score")}
                for r, keep in zip(self.rows, m) if keep and r["session"] in want]


def figures(pd: dict, idx: list[int]) -> dict:
    """Totals over the day indexes ``idx`` of one candidate's per-day arrays."""
    n = len(idx) or 1
    out = {"days": len(idx), "alerts": int(pd["alerts"][idx].sum()), "a_day": round(float(pd["alerts"][idx].sum()) / n, 2),
           "a_day_max": int(pd["alerts"][idx].max()) if idx else 0}
    for m in MODELS:
        judged = float(pd[f"judged_{m}"][idx].sum())
        out[m] = round(float(pd[m][idx].sum()), 2)
        out[f"{m}_win"] = round(float(pd[f"wins_{m}"][idx].sum()) / judged, 3) if judged else None
        out[f"{m}_pos_days"] = int((pd[m][idx] > 0).sum())
    return out


def eligible(f: dict, min_a_day: float = MIN_A_DAY, max_a_day: float = MAX_A_DAY) -> bool:
    return min_a_day <= f["a_day"] <= max_a_day


def walk_forward(book: Book, cands: list[Candidate], cache: dict, dev: list[int], first_train: int = 5) -> list[dict]:
    """Expanding-window folds on the development days: pick on the days before, score the next day."""
    folds = []
    for k in range(first_train, len(dev)):
        train, test = dev[:k], [dev[k]]
        best, best_f = None, None
        for c in cands:
            f = figures(cache[c.key], train)
            if eligible(f) and (best_f is None or f["stress"] > best_f["stress"]):
                best, best_f = c, f
        if best is None:
            folds.append({"test_day": book.days[dev[k]], "pick": None, "train": None, "test": None})
            continue
        folds.append({"test_day": book.days[dev[k]], "pick": best.words(), "key": best.key, "train": best_f,
                      "test": figures(cache[best.key], test)})
    return folds


def passes(f: dict, max_a_day: float = MAX_A_DAY) -> bool:
    """The size bar of a proposal: positive under base AND stress on the holdout, at most about ``max_a_day`` alerts a
    day. Necessary, not enough: ``tune`` also needs the multiple-testing correction (``corrected``)."""
    return f["base"] > 0 and f["stress"] > 0 and f["a_day"] <= max_a_day * 1.2


def day_p(values) -> float | None:
    """One-sided p of a positive mean daily stress net (the days' t, normal reading: research_rules.one_sided_p); None
    with fewer than 2 days."""
    import math
    from backtest.research_rules import one_sided_p
    xs = [float(v) for v in values]
    n = len(xs)
    if n < 2:
        return None
    mean = sum(xs) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in xs) / (n - 1))
    return one_sided_p(mean / sd * math.sqrt(n)) if sd > 0 else (0.0 if mean > 0 else 1.0)


def corrected(pvals: dict, tries: int) -> tuple[dict, float]:
    """Review C F-3 (17 Nov 2026): the existing whole-search correction (search_correction.benjamini_yekutieli, valid under
    any dependence) over the judged candidates' holdout p-values with m = EVERY lane tuning try so far (this run
    included): ({key: q}, the q a pass needs: validation.yaml search_correction fdr_q)."""
    from backtest.research import search_correction
    return search_correction.benjamini_yekutieli(pvals, m=tries), float(search_correction.settings()["fdr_q"])


def enrich(rows: list[dict], data_dir: Path) -> list[dict]:
    from backtest.research import rerun
    sectors, fifty = rerun.groups(Path(data_dir))
    maturity = rerun.maturity_map()
    return [rerun.enrich(r, sectors, fifty, maturity) for r in rows]


def run(args) -> tuple[str, dict]:
    """The loop on a lane_matrix CSV: ``args.csv``, ``args.data_dir`` (the replay data root, also the runtime trial
    ledger's root), optional ``args.window`` (else validation.yaml lane_tuning) and ``args.session``."""
    from backtest.research import rerun
    from backtest.sandbox import lane_matrix
    from backtest.splits import lane_holdout_window
    from backtest.trial_ledger import ledger_path
    rows = enrich(rerun.read_table(Path(args.csv)), Path(args.data_dir))
    days = sorted({r["session"] for r in rows})
    prepared = prepare(rows, Path(args.data_dir))
    rules = [lane_matrix.router()] + [r for r in lane_matrix.grid() if r.adx_min <= MAX_ADX]
    window = tuple(getattr(args, "window", None) or lane_holdout_window())
    out = tune(prepared, days, rules, window, ledger_path(Path(args.data_dir)), getattr(args, "session", None),
               live_config=lane_config_hash())
    md = report(days, prepared, out)
    return md, {"results": out["results"], "scored": out["scored"]}


HOLDOUT_READ, HOLDOUT_SPENT, HOLDOUT_OPEN, HOLDOUT_EMPTY = "READ", "SPENT", "WINDOW_OPEN", "NO_DAYS"
LANE_PERIOD = "LANE_TUNING"   # the holdout_once window name prefix of a lane tuning holdout period
READER = "T-3496 lane tuning (nightly lane_challenger)"


def holdout_set(window: tuple[str, str], keys: list[str]) -> str:
    """The candidate set judged on the holdout (the live rule and the leaders) with its window: 16 hex."""
    return hashlib.sha256(json.dumps([list(window), sorted(keys)]).encode()).hexdigest()[:16]


def holdout_ledger(ledger: Path) -> Path:
    """The runtime one-time holdout ledger (backtest.core.holdout_once's format) beside the runtime trial ledger: the
    committed ledger is read-only in the jobs image (T-3189), so a nightly read is recorded here."""
    return Path(ledger).parent / "holdout_spent.jsonl"


def period_name(window: tuple[str, str]) -> str:
    return f"{LANE_PERIOD}:{window[0]}:{window[1]}"


def period_reads(window: tuple[str, str], ledger: Path) -> list[dict]:
    """Review C F-3 / F-9 (17 Nov 2026): every recorded READ of a lane tuning holdout period overlapping ``window``, in
    the committed holdout ledger and the runtime one, oldest first. A period is spent by its first read whatever set of
    candidates read it: the key is the PERIOD, never the candidate set."""
    from backtest.core import holdout_once
    out = []
    for path in (holdout_once.LEDGER, holdout_ledger(ledger)):
        for r in holdout_once.ledger_rows(path):
            name = str(r.get("window") or "")
            if r.get("event") != holdout_once.READ or not name.startswith(LANE_PERIOD + ":"):
                continue
            _, first, last = name.split(":", 2)
            if first <= window[1] and window[0] <= last:
                out.append(r)
    return sorted(out, key=lambda r: str(r.get("read_on") or ""))


def lane_config_hash(params: dict | None = None) -> str:
    """The live lane's settings as one 16-hex hash: config/ideas.yaml ``option_lane`` (canonical JSON)."""
    if params is None:
        from shared.contracts.ideas_params import load_params
        params = load_params()
    body = json.dumps((params or {}).get("option_lane"), sort_keys=True, default=str)
    return hashlib.sha256(body.encode()).hexdigest()[:16]


def window_candidates(window: tuple[str, str], ledger: Path) -> list[dict]:
    """The live settings frozen for ``window`` (holdout_once CANDIDATE events, committed and runtime ledgers)."""
    from backtest.core import holdout_once
    return holdout_once.window_candidates(period_name(window), [holdout_once.LEDGER, holdout_ledger(ledger)])


def register_live(window: tuple[str, str], config: str, session: str | None, ledger: Path) -> dict:
    """Trading committee (17 Nov 2026): the live lane settings ``config`` as a CANDIDATE of ``window``. Settings already
    recorded keep their first session; new ones (a change inside the window) start at the session AFTER ``session``
    (a nightly run sees settings changed after that session's close), never before the window opens, so the window's
    earlier sessions never count as out-of-sample for settings that did not exist yet."""
    from datetime import date
    import shared.session
    from backtest.core import holdout_once
    known = next((r for r in window_candidates(window, ledger) if r.get("config") == config), None)
    if known is not None:
        return known
    after = shared.session.next_session(date.fromisoformat(session)).isoformat() if session else window[0]
    start = max(window[0], after)
    return holdout_once.record_candidate(period_name(window), config, start,
                                         f"live option_lane settings first seen by the lane tuning run of {session}",
                                         ledger=holdout_ledger(ledger))


def _first_read_row(ledger: Path, window: tuple[str, str]) -> dict | None:
    """The trial-ledger row of the run that read ``window`` (its stored figures); None when not on this machine."""
    from backtest.trial_ledger import lane_rows, read_rows
    for row in lane_rows(read_rows(ledger)):
        h = row.get("holdout") or {}
        if h.get("state") == HOLDOUT_READ and tuple(h.get("window") or ()) == tuple(window):
            return row
    return None


def tune(prepared: list[dict], days: list[str], rules: list, window: tuple[str, str], ledger: Path,
         session: str | None = None, extras: bool = True, live_config: str | None = None) -> dict:
    """T-3496: choose on development days, judge on the FIXED holdout window ONCE, record the run.

    * the split is backtest.splits.fixed_window_split: a window session is never development on any night;
    * review C F-3 / F-9 (17 Nov 2026): the holdout PERIOD is read once, ever: the first complete read is recorded
      (backtest.core.holdout_once.record_read, before any figure is computed) and spends the period for every later
      candidate set; a later run is SPENT, judges nothing new and proposes nothing new (the first read's figures and
      verdicts are shown); new candidates need a new untouched period declared (validation.yaml lane_tuning);
    * a pass needs the size bar (``passes``) AND the multiple-testing correction (``corrected``: Benjamini-Yekutieli over
      every lane tuning try so far), never only a positive sum;
    * every run is one backtest.trial_ledger row (candidates, the running total, the holdout state and figures): the
      try count stated next to the UNCALIBRATED lane settings;
    * trading committee (17 Nov 2026): ``live_config`` (lane_config_hash of the settings in force) is a CANDIDATE of the
      window from its first session (``register_live``); the live rule is judged only on the window's sessions from
      that day on (``live_from``), so a change inside the window is never out-of-sample on days before it existed."""
    from backtest.core import holdout_once
    from backtest.splits import fixed_window_split
    from backtest.trial_ledger import TRY_UNIT, lane_tries, read_rows, record_lane_run
    split = fixed_window_split(days, *window)
    dev, hold = split["development"], split["holdout"]
    book = Book(prepared, days)
    cands = grid(rules)
    cache = {c.key: book.per_day(c) for c in cands}
    at = {d: i for i, d in enumerate(days)}
    di, hi = [at[d] for d in dev], [at[d] for d in hold]
    folds = walk_forward(book, cands, cache, di)
    scored = []
    for c in cands:
        d = figures(cache[c.key], di)
        scored.append({"key": c.key, "candidate": c, "words": c.words(), "dev": d, "holdout": None,
                       "eligible": eligible(d), "passes": False})
    ranked, seen = [], set()
    for s in sorted((s for s in scored if s["eligible"]), key=lambda s: -s["dev"]["stress"]):
        same = (s["dev"]["alerts"], s["dev"]["stress"], s["dev"]["base"])
        if same not in seen:   # a filter that removed nothing repeats its parent: the simplest (first in the grid) is kept
            seen.add(same)
            ranked.append(s)
    leaders = ranked[:LEADERS]
    for i, s in enumerate(ranked):
        s["rank"] = i + 1
    live = next(s for s in scored if s["candidate"].rule is rules[0] and s["candidate"].quality == Quality()
                and s["candidate"].exit == "plan" and s["candidate"].day_cap is None)
    judged = [live] + [s for s in leaders if s is not live]
    frozen = register_live(window, live_config, session or (days[-1] if days else None), ledger) if live_config else None
    live_from = (frozen or {}).get("from") or window[0]
    live_hi = [at[d] for d in hold if d >= live_from]   # the window's sessions these settings were live for
    set_key = holdout_set(window, [s["key"] for s in judged])
    reads = period_reads(window, ledger)
    spent = _first_read_row(ledger, window) if reads else None
    state = (HOLDOUT_SPENT if reads else HOLDOUT_EMPTY if not hold else HOLDOUT_READ if split["complete"] else HOLDOUT_OPEN)
    tries = lane_tries(read_rows(ledger)) + len(cands)   # every variant tried so far, this run included
    if state == HOLDOUT_READ:   # the ledger first (T-3189): a read that cannot be recorded is not made
        holdout_once.record_read(period_name(window), window[0], READER, session or days[-1], None,
                                 f"{len(judged)} candidates judged (the live rule and the top development leaders) "
                                 f"after {tries} tries", ledger=holdout_ledger(ledger))
    stored = ((spent or {}).get("holdout") or {}).get("figures") or {}
    verdicts = ((spent or {}).get("holdout") or {}).get("verdicts") or {}
    if state == HOLDOUT_READ:
        days_of = {s["key"]: (live_hi if s is live else hi) for s in judged}
        for s in judged:
            s["holdout"] = figures(cache[s["key"]], days_of[s["key"]]) if days_of[s["key"]] else None
        q, need = corrected({s["key"]: day_p(cache[s["key"]]["stress"][days_of[s["key"]]]) for s in judged}, tries)
        for s in judged:
            s["holdout_q"] = q.get(s["key"])
            s["passes"] = bool(s["eligible"] and s["holdout"] and passes(s["holdout"]) and s["holdout_q"] is not None
                               and s["holdout_q"] <= need)
    else:   # SPENT: the first read's figures and verdicts only; OPEN / EMPTY: nothing judged
        for s in judged:
            s["holdout"] = stored.get(s["key"])
            s["holdout_q"] = (verdicts.get(s["key"]) or {}).get("q")
            s["passes"] = bool((verdicts.get(s["key"]) or {}).get("passes"))
    proposals = [s for s in leaders if s["passes"]]
    extra = holdout_extra(book, [live] + leaders[:5], hold) if extras and state == HOLDOUT_READ else {}
    every = next((s for s in scored if s["candidate"].rule.name.startswith("no qualification")
                  and s["candidate"].quality == Quality() and s["candidate"].exit == "plan"
                  and s["candidate"].day_cap is None), None)
    picks = proposals[:1] or leaders[:1]
    shown = [i for i, d in enumerate(days) if d in set(dev) or state == HOLDOUT_READ]   # a spent or open window: dev only
    daily = {name: [{"day": days[i], **figures(cache[s["key"]], [i])} for i in shown]
             for name, s in (("before: every trigger", every), ("router (live)", live),
                             *((f"proposal: {p['words']}", p) for p in picks)) if s is not None}
    wf_test = [f["test"] for f in folds if f["test"]]
    wf = {m: round(sum(t[m] for t in wf_test), 2) for m in MODELS}
    wf["alerts"] = sum(t["alerts"] for t in wf_test)
    wf["days"] = len(wf_test)
    row = record_lane_run(ledger, {
        "ticket": "T-3496", "family": "OPTION_LANE", "status": "LANE_TUNING", "evaluated_at": session or (days[-1] if days else None),
        "candidates": len(cands), "development": [dev[0], dev[-1]] if dev else None, "development_days": len(dev),
        "holdout": {"window": list(window), "days": hold, "state": state, "set": set_key,
                    "read_at": (spent.get("evaluated_at") if spent else
                                (reads[0].get("read_on") if reads else None) if state == HOLDOUT_SPENT else
                                (session or days[-1]) if state == HOLDOUT_READ else None),
                    "reads": len(reads) + (state == HOLDOUT_READ), "tries": tries,
                    "figures": {s["key"]: s["holdout"] for s in judged} if state == HOLDOUT_READ else None,
                    "verdicts": {s["key"]: {"q": s["holdout_q"], "passes": s["passes"]} for s in judged}
                    if state == HOLDOUT_READ else None}})
    trials = {"this_run": len(cands), "running_total": row["lane_tries_total"], "trial_number": row["trial_number"],
              "unit": TRY_UNIT}
    results = {"days": days, "dev": dev, "holdout": hold, "window": list(window), "holdout_state": state,
               "holdout_read_at": row["holdout"]["read_at"] if state in (HOLDOUT_READ, HOLDOUT_SPENT) else None,
               "walk_forward": wf, "folds": folds, "live": _plain(live), "leaders": [_plain(s) for s in leaders],
               "proposals": [_plain(s) for s in proposals], "extra": extra, "candidates": len(cands),
               "alerts": len(prepared), "daily": daily, "trials": trials,
               "live_settings": {"config": live_config, "from": live_from, "holdout_days": [days[i] for i in live_hi]}
               if live_config else None, "window_candidates": window_candidates(window, ledger)}
    return {"results": results, "scored": scored, "ranked": ranked, "live": live, "proposals": proposals,
            "extra": extra, "folds": folds, "wf": wf, "daily": daily}


def holdout_extra(book: Book, judged: list[dict], hold: list[str]) -> dict:
    """Day-clustered bootstrap and 3- / 5-position portfolios of the judged candidates on the holdout (read once)."""
    from backtest.research import costs as research_costs
    from backtest.research import metrics, portfolio

    def costs_of(day):
        return research_costs.dated(day, research_costs.load())[0]
    extra = {}
    for s in judged:
        c = s["candidate"]
        extra[s["key"]] = {
            "boot_stress": metrics.bootstrap(book.trades(c, "stress", hold), hold),
            "boot_base": metrics.bootstrap(book.trades(c, "base", hold), hold),
            "cap3_stress": _port(portfolio, book.trades(c, "stress", hold), hold, 3, costs_of),
            "cap5_stress": _port(portfolio, book.trades(c, "stress", hold), hold, 5, costs_of),
            "cap3_base": _port(portfolio, book.trades(c, "base", hold), hold, 3, costs_of),
            "cap5_base": _port(portfolio, book.trades(c, "base", hold), hold, 5, costs_of)}
    return extra


def _port(portfolio, trades, days, cap, costs_of) -> dict:
    p = portfolio.simulate(trades, days, portfolio.Config(cap=cap), costs_of)
    return {k: p[k] for k in ("taken", "refused", "total", "max_dd", "pf")}


def _plain(s: dict) -> dict:
    return {"key": s["key"], "words": s["words"], "dev": s["dev"], "holdout": s["holdout"], "passes": s["passes"],
            "holdout_q": s.get("holdout_q"), "rank": s.get("rank")}


def _rs(v) -> str:
    return "-" if v is None else f"{v:,.0f}"


def _pct(v) -> str:
    return "-" if v is None else f"{v * 100:.0f} %"


HEAD = ("| Candidate | Alerts a day (max) | ₹ base | ₹ stress | Win base / stress | Stress positive days |\n"
        "|---|---|---|---|---|---|")


def line(name: str, f: dict) -> str:
    return (f"| {name} | {f['a_day']:.1f} ({f['a_day_max']}) | {_rs(f['base'])} | {_rs(f['stress'])} | "
            f"{_pct(f['base_win'])} / {_pct(f['stress_win'])} | {f['stress_pos_days']}/{f['days']} |")


def holdout_words(res: dict) -> str:
    """The holdout's state in plain words (T-3496 / review C F-3: a fixed period, read once, ever)."""
    a, b = res["window"]
    state = res["holdout_state"]
    if state == HOLDOUT_READ:
        return (f"the fixed window {a} to {b} ({len(res['holdout'])} sessions), read now, once: a pass needs the "
                f"multiple-testing correction over {res['trials']['running_total']:,} tries")
    if state == HOLDOUT_SPENT:
        return (f"the fixed window {a} to {b} was already read on {res['holdout_read_at']}; reading it again to choose "
                "is refused, so the first read's figures and verdicts are shown and nothing new is judged or proposed "
                "(not read again). To judge new candidates, declare a new untouched window in validation.yaml lane_tuning")
    if state == HOLDOUT_OPEN:
        return f"the fixed window {a} to {b} is not complete yet: not read; no proposal can pass before it is"
    return f"the fixed window {a} to {b} holds no recorded session: not read"


def trial_words(res: dict) -> str:
    """The live lane settings' label with the running try count (T-3496)."""
    t = res["trials"]
    return (f"UNCALIBRATED: lane tuning tries so far {t['running_total']:,} (this run {t['this_run']:,}; "
            "one try = one grid candidate scored)")


def report(days, prepared, out) -> str:
    res, scored, ranked, live = out["results"], out["scored"], out["ranked"], out["live"]
    dev, hold, folds, wf, daily, extra = res["dev"], res["holdout"], out["folds"], out["wf"], out["daily"], out["extra"]
    proposals = out["proposals"]
    ticks = {}
    for r in prepared:
        ticks[r["tick_basis"]] = ticks.get(r["tick_basis"], 0) + 1
    dev_span = f"{dev[0]} to {dev[-1]}" if dev else "none"
    out_lines = ["# Options lane tuning loop", "", f"Label: {LABEL}.", "", f"Live lane settings: {trial_words(res)}.", "",
                 f"Days: {', '.join(days)} ({len(days)}). Development: {len(dev)} days ({dev_span}), never a day of the "
                 f"holdout window. Holdout: {holdout_words(res)}.", "",
                 f"Alerts simulated: {len(prepared)} (scoring-only replays: every trigger that passed the four live checks). "
                 f"Candidates: {len(scored)} (qualification rules x quality filters x exit x alerts-a-day cap). Ticks: "
                 + "; ".join(f"{k}: {v}" for k, v in ticks.items()) + ".", "",
                 "## Walk-forward (out-of-sample by construction)", "",
                 f"Each fold picks the best STRESS result on the days before it (at least {MIN_A_DAY:g} and at most "
                 f"{MAX_A_DAY:g} alerts a day) and scores it on the next day. Sum over {wf['days']} test days: base "
                 f"₹{wf['base']:,.0f}, stress ₹{wf['stress']:,.0f}, {wf['alerts']} alerts.", "",
                 "| Test day | Pick (chosen on the days before) | Alerts | ₹ base | ₹ stress |", "|---|---|---|---|---|"]
    for f in folds:
        t = f["test"]
        out_lines.append(f"| {f['test_day']} | {f['pick'] or 'none eligible'} | {t['alerts'] if t else '-'} | "
                         f"{_rs(t['base']) if t else '-'} | {_rs(t['stress']) if t else '-'} |")
    out_lines += ["", "## The live router (plan exit, no quality filter)", "", HEAD, line("development days", live["dev"])]
    out_lines += [line("holdout", live["holdout"])] if live["holdout"] else []
    out_lines += ["", "## Leaders on the development days (ranked by stress), then their holdout", "", HEAD]
    for s in ranked[:LEADERS]:
        out_lines.append(line(s["words"] + " — dev", s["dev"]))
        if s["holdout"]:
            out_lines.append(line("↳ holdout", s["holdout"]))
    out_lines += ["", f"## Proposals (a top-{LEADERS} leader on the development days that is also positive under base and "
                      f"stress on the holdout, about {MAX_A_DAY:g} alerts a day or fewer): UNCALIBRATED until the owner "
                      "approves", ""]
    out_lines += ([HEAD] + [line(s["words"], s["holdout"]) for s in proposals]) if proposals else \
        [f"None: no top-{LEADERS} candidate of the development days stayed positive under both models on the holdout "
         f"({res['holdout_state']})."]
    if extra:
        out_lines += ["", "## Confidence and portfolios on the holdout", "",
                      "| Candidate | Stress: total (95 % interval), resamples > 0 | Base: same | Cap 3 base / stress | Cap 5 "
                      "base / stress |", "|---|---|---|---|---|"]
        names = {s["key"]: s["words"] for s in scored}
        for key, e in extra.items():
            bs, bb = e["boot_stress"], e["boot_base"]
            out_lines.append(f"| {names[key]} | {_rs(bs['total'])} ({_rs(bs['total_lo'])} to {_rs(bs['total_hi'])}), "
                             f"{_pct(bs['p_positive'])} | {_rs(bb['total'])} ({_rs(bb['total_lo'])} to {_rs(bb['total_hi'])}), "
                             f"{_pct(bb['p_positive'])} | {_rs(e['cap3_base']['total'])} / {_rs(e['cap3_stress']['total'])} | "
                             f"{_rs(e['cap5_base']['total'])} / {_rs(e['cap5_stress']['total'])} |")
    out_lines += ["", "## Per day: before (every trigger), the live router, the proposal", "",
                  "| Day | " + " | ".join(f"{n}: alerts, win base / stress, ₹ base / stress" for n in daily) + " |",
                  "|---|" + "---|" * len(daily)]
    shown = [f["day"] for f in next(iter(daily.values()), [])]
    for i, d in enumerate(shown):
        cells = []
        for rows in daily.values():
            f = rows[i]
            cells.append(f"{f['alerts']}, {_pct(f['base_win'])} / {_pct(f['stress_win'])}, {_rs(f['base'])} / "
                         f"{_rs(f['stress'])}")
        out_lines.append(f"| {d}{' (holdout)' if d in hold else ''} | " + " | ".join(cells) + " |")
    out_lines += ["", "## Limits", "",
                  f"- {len(hold)} holdout days and {len(dev)} development days: a day-level bootstrap on so few sessions is "
                  "wide, and these weeks do not contain every regime.",
                  f"- {res['trials']['running_total']:,} grid candidates have been scored by this loop so far: the best of "
                  "many is expected to look good by chance; no multiple-testing adjustment is applied (UNCALIBRATED).",
                  "- The quote facts (spread, open interest) exist only where the day's tape held the contract; a replay "
                  "priced from a bar passes a spread or OI filter (the live check judges only what it reads, too).",
                  "- Ticks: the replay's instrument snapshot has no tick size; a stock option strike under ₹250 is read as "
                  "tick 0.01 (NSE/FAOP/70382), labelled ESTIMATED.",
                  "- Slippage ticks, the stress multiplier and the near-flat band are UNCALIBRATED conventions.", ""]
    return "\n".join(out_lines)


def write_candidates(scored: list[dict], path: Path) -> Path:
    """Every candidate (failures included), one JSON line each, write-once."""
    with open(path, "x", encoding="utf-8") as fh:
        for s in scored:
            fh.write(json.dumps(_plain(s), sort_keys=True, default=str) + "\n")
    return path


def register(args, out: dict, md_path: Path) -> list[Path]:
    from backtest.research import registry
    res, scored = out["results"], out["scored"]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")   # a file stamp in UTC (no host-local clock)
    folder = registry.root() / "experiments"
    folder.mkdir(parents=True, exist_ok=True)
    cand = write_candidates(scored, folder / f"{stamp}-tuning-candidates.jsonl")
    common = {"dataset": {"days": res["days"], "csv": registry.file_ref(Path(args.csv)), "bars": str(args.data_dir),
                          "candidates": registry.file_ref(cand)},
              "assumptions": [LABEL], "tuned_on": res["dev"]}
    paths = [registry.register_experiment({
        **common, "name": f"tuning-loop-{stamp}",
        "hypothesis": "a qualification rule, quality filter and exit stay positive under STRESS out-of-sample",
        "baseline": "the live regime router, plan exit, no quality filter", "candidate": f"{res['candidates']} candidates",
        "changes": ["qualification grid", "quality filters", "exit plan / close", "alerts a day cap"],
        "results": {"report": str(md_path), "walk_forward": res["walk_forward"], "live": res["live"],
                    "leaders": res["leaders"][:5], "proposals": [p["words"] for p in res["proposals"]],
                    "trials": res["trials"], "holdout_state": res["holdout_state"], "window": res["window"]},
        "decision": "proposals only; nothing switched on", "reason": "owner 12 Nov 2026 tuning loop", "status": "OK",
        "judged_on": res["holdout"]})]
    for p in res["proposals"][:3]:
        paths.append(registry.register_experiment({
            **common, "name": f"tuning-proposal-{p['key']}", "hypothesis": p["words"],
            "baseline": "the live regime router", "candidate": p["words"], "changes": [p["words"]],
            "results": {"dev": p["dev"], "holdout": p["holdout"]}, "decision": "proposed, UNCALIBRATED: owner approval",
            "reason": "positive under base and stress on the one holdout read, multiple-testing corrected",
            "status": "OK", "judged_on": res["holdout"]}))
    return paths


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="The options lane tuning loop (SIMULATED; no orders, no setting "
                                                 "changed).")
    parser.add_argument("--csv", required=True, help="a lane_matrix CSV of scoring-only replays")
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--md", required=True)
    parser.add_argument("--json")
    parser.add_argument("--session", help="the run's session (ISO date) for the trial ledger row; default the newest day")
    parser.add_argument("--register", action="store_true")
    args = parser.parse_args(argv)
    md, out = run(args)
    Path(args.md).write_text(md, encoding="utf-8")
    if args.json:
        Path(args.json).write_text(json.dumps(out["results"], indent=1, default=str), encoding="utf-8")
    if args.register:
        for p in register(args, out, Path(args.md)):
            print("registered", p)
    print(f"wrote {args.md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
