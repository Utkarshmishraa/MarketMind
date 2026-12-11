"""Backtest gate cache (T-225 Batch 1): regime-matched cells, the regime of every session, certifications, runs.

``python -m backtest.core.cli run --gate`` writes one run per transaction (``runs.status`` COMPLETE or
FAILED). Batch 2's gate reads it read-only with an indexed lookup; nothing here evaluates, approves, holds or
routes an idea, and nothing places orders. SQLite rule: WAL + ``busy_timeout = 30000`` on every connection
(modelled on ``IdeaStore.connect`` / ``Repository.connect``); a read-only connection never creates the file.

The gate config version is the hash of everything that changes a cell or a verdict: ideas.yaml, strategies.yaml,
costs.yaml, validation.yaml, the ``backtest_gate`` block of risk.yaml (design section 3.5), plus backtest.yaml's
``engine`` and ``gate_cache`` blocks (the replay model and the cell statistics themselves) and its ``history_from`` (the
first tested session, owner 13 Nov 2026), plus the code the backtest
and the certification load and the other config files it reads (``IMPLEMENTATION_FILES``, T-1358).
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any, Iterator

import yaml

from config_cache import memo_by_stat, parse_yaml

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
# T-1358 (found 22 Oct: daytime deploys of live plumbing left 119 of 222 entry checks without a backtest figure, so
# enforce_negative held nothing): the implementation fingerprint is EXACTLY the code the backtest build and the
# certification load: the import closure of CLOSURE_ROOTS (module and function level) without NOT_RESULT_INPUTS,
# plus the configuration files that code reads. backtest/tests/test_t1358_fingerprint.py fails when this list
# differs from the computed closure, or when the code names a config file that is not hashed.
CLOSURE_ROOTS = ("backtest.core.cli", "backtest.core.engine", "backtest.core.stats",
                 "backtest.core.incremental", "backtest.core.certify", "backtest.core.gate_rules")
NOT_RESULT_INPUTS = (   # reached by an import, but no cell or certification depends on them (never traversed)
    "backtest/core/live_verdict.py",   # the live verdict file (T-3591); certify uses its evaluate for the
                                             # report-only track record. The threshold rules are backtest/core/gate_rules.py
    "shared/contracts/risk_rules.py",  # certify reads risk.yaml through it (T-3023); the backtest_gate block is hashed
    "backtest/core/lookup.py",         # the advisory stats lookup of `cli show`
    "backtest/kite_session.py",            # the Kite-session exit code of the fetch step
    "shared/contracts/kite_session.py",      # T-1739: the fetch step's Kite-login answer check
    "backtest/core/manifest.py",       # T-1263: the approval manifest digests these hashes and HOLDs a
                                             # mismatched approval; it changes no cell or certification result
    "backtest/core/coverage.py",       # T-1738: the record of which session each data layer holds (read only)
    "backtest/core/run_report.py",     # T-3805: what a run prints (owner log, detail file, the page's grades read)
    "backtest/core/input_guard.py",    # P0 18 Nov 2026: the input lock, the settled-close wait and the end-of-run
                                             # input check decide whether a run starts or publishes, never a cell
    "backtest/core/stale_check.py",    # T-3255: incremental reads only the container memory limit through it (cgroup_memory_mb,
                                             # the worker count); its rebuild lock, progress and wait budget change no cell
    "shared/contracts/market_data_client.py",  # HTTP client of the fetch step; the backtest reads the cached files
    "shared/contracts/kite_history.py",      # T-2797/T-2798: the fetch step's request cap and re-adjust detector
    "shared/contracts/history_gaps.py",      # T-3781: the fetch step's whole-day request window (which Kite reads)
    "shared/observability/",                 # logging
    "jobs/",                                 # the job result line
    "backtest/trial_ledger.py",            # T-1585: trial counts feed the report-only DSR / PBO / budget, no verdict
    "strategy_lab/__init__.py",              # the package import loads the research-lab strategies (spec.py,
                                             # strategies.py); certify calls only strategy_lab/stats.py
)
IMPLEMENTATION_FILES = (
    "config_cache.py",   # T-1669: load_params and the version read their YAML through the parse-once cache
    "shared/contracts/event_kinds.py",   # T-1530: the one stop-hit kind set (evidence, lifecycle readers)
    "shared/contracts/engine_bars.py",   # T-2988 / T-3248: the one 1m -> N-minute resampler data.resample and the rules call
    "shared/contracts/indicators.py", "shared/contracts/kite_names.py", "shared/contracts/session_date.py",
    "shared/contracts/strikes.py", "market_rates.py",
    "shared/contracts/option_facts.py",   # 5 Nov: the one IV solver (implied_vol) the option rules call
    "shared/contracts/batch_result.py",   # T-3004: the batch result file contract (moved from jobs.result)
    "shared/contracts/broker_mis.py",   # T-2235: cash_short reads the MIS square-off times through it (T-1642)
    "shared/session.py", "option_charges.py", "quote_tape.py", "ideas/ideas/cash_short.py", "ideas/ideas/equity.py",
    "ideas/ideas/evidence.py", "ideas/ideas/lifecycle.py",
    "ideas/ideas/options.py", "shared/contracts/ideas_params.py",
    "ideas/ideas/simulate.py",   # T-4122: ideas/ideas/series.py deleted (its two Bar adapters; callers call shared)
    "shared/contracts/bar.py", "shared/contracts/option_contract.py",   # T-3022: the Bar and Contract types (moved from ideas)
    "shared/contracts/ambiguous_bar.py",   # review C A6: the one ambiguous_bar_rule reader (lifecycle, outcomes)
    "shared/contracts/daily_context.py",   # T-3023: the DailyContext type (moved from ideas/ideas/equity.py)
    "shared/contracts/numeric.py", "ideas/reward_risk.py",   # T-1522: the backtest now calls the one parser / R:R helper
    "shared/contracts/money.py",   # T-2823: the one money formatter the loss filters / messages text through
    "backtest/core/__init__.py", "backtest/core/certify.py", "backtest/core/cli.py",
    "backtest/core/data.py", "backtest/core/engine.py", "backtest/core/fo_history.py",   # T-3448: data.py reads the F&O membership history
    "backtest/core/gate_rules.py",
    "backtest/core/continuous.py",   # T-3423: Cache.continuous_futures reads the adjusted futures series through it
                                     # (roll / split back-adjustment changes every bar a futures rule reads)
    "backtest/core/nse_adjustments.py", "config/fo_adjustment_days.json",   # T-3429: NSE's record decides which split it adjusts
    "backtest/core/scheme_days.py", "config/stock_scheme_days.json",   # T-4134: a stock's series starts at its demerger ex-date
    "data_quality/__init__.py", "data_quality/validate.py",   # T-2799: the one candle check the data read runs
    "backtest/core/gate_store.py", "backtest/core/incremental.py", "backtest/core/stats.py",
    "backtest/core/stored_universe.py",   # T-2756: the one liquidity rule; the stored-bars universe it builds
    "backtest/core/fo_eligibility.py",   # T-4128: the equity universe of each session from the fo_eod store
    "backtest/core/sizing.py",   # T-4129: the martingale refusal every run checks; the gate report's sizing block
    "backtest/data/fo_list_monthly.json",   # T-2756: the monthly NSE F&O lists fo_member reads
    "backtest/data/fo_lots.json",   # T-3127: the dated NSE lots an exited F&O stock is scaled by
    "backtest/baseline.py",
    "backtest/outcomes.py", "backtest/selection/__init__.py", "backtest/selection/regime.py", "shared/contracts/daily_trend.py",
    "backtest/splits.py", "strategy_lab/stats.py",
    # audit 16 Nov 2026 (F4): the one bootstrap the certification interval, the baseline and the replay interval call
    "backtest/quant/__init__.py", "backtest/quant/resample.py", "backtest/quant/rng.py",
    "config/session_schedule.yaml", "config/session_days.json", "config/market_calendar.json", "config/instruments.yaml",
    "config/selection.yaml", "config/market_rates.yaml", "config/broker_rules.yaml",   # T-1358: regime labels, rates, MIS
    "config/early_exit.yaml",   # T-2348: the one plan exit time (time_stop.last_exit_ist) the idea lifecycle exits at
    "config/paper_ledger.yaml",   # T-2735: the backtest labels with the paper ledger's newest slippage base
    "config/friction_table.json",   # T-3132: the measured spread that base reads
    "config/event_calendar.yaml", "config/option_guide.yaml",   # 5 Nov: read by shared/contracts/option_facts.py
    # T-3021: the 44 EMA family runs the live rule's own code, so the rule and its settings are backtest inputs
    "backtest/core/ema44.py", "collector/__init__.py", "collector/bars.py", "collector/config.py",
    "collector/first_bar.py",   # T-3593: the scanner's first-bar view (collector/scanner.py imports it)
    "collector/indicators.py", "collector/replay_walk.py", "collector/rules.py", "collector/scanner.py",
    "collector/state.py", "collector/telemetry.py", "collector/types.py", "signal_mode.py", "shared/data_dirs.py",
    "config/signal_engine.yaml",
    "ideas/ideas/paper_trials.py",   # T-3021: the trials' own rule code (their pre-registrations are sha256-pinned in it)
    "shared/contracts/nifty_day.py",   # T-3021: the T-2952 with-the-day rule the ORB trial reads
    # T-3529: the multi-leg research unit, its friction model, the one payoff formula and their settings
    "backtest/core/multileg.py", "backtest/research/execution.py",
    "shared/contracts/strategy_math.py", "config/multileg_research.yaml", "config/strategy_math.yaml",
    "shared/contracts/strike_rules.py",   # T-3612: the multi-leg strike chooser, shared with the Desk's Strategy ideas
    # T-3550: the dated final settlement price the multi-leg unit settles at expiry on; the Kite calculation leg bound
    # strategy_math reads since T-3551
    "shared/contracts/fo_settlement.py", "shared/contracts/kite_api_catalogue.py", "config/derivatives_settlement.yaml",
    "config/kite_api_catalogue.yaml",
)
# T-3481 (owner 13 Nov 2026, "optimisation required": a deploy that touched one family's rule reran every family for
# hours): the stored replay of each symbol (incremental.UnitStore) is keyed by a SHARED part plus the parts of the
# families that symbol's replay runs. Each part below owns its families' own rule code (the import closure of its
# ``roots``, without anything the shared code also imports), its own config files and its families' own config
# sections (strategies.yaml families.<F>, validation.yaml labelling.family_horizon.<F>, whether backtest.yaml
# engine.families selects <F>). Everything else in IMPLEMENTATION_FILES / VERSIONED_CONFIG is shared: a change there
# reruns every family, as before. ``layers``: the replay layers that run the part's families; ``trial_roots``: only the
# underlyings a trial of the part trades (paper_trials.TRIALS). backtest/tests/test_t3481_family_fingerprint.py fails
# when a part's files differ from the computed closure, or a file is in two parts.
FAMILY_PARTS = {
    "44 EMA pullback": {
        "families": ("INTRADAY_44EMA_PULLBACK",), "roots": ("backtest.core.ema44",),
        "files": ("backtest/core/ema44.py", "collector/__init__.py", "collector/bars.py", "collector/config.py",
                  "collector/first_bar.py", "collector/indicators.py", "collector/replay_walk.py", "collector/rules.py",
                  "collector/scanner.py",
                  "collector/state.py", "collector/telemetry.py", "collector/types.py", "shared/data_dirs.py",
                  "signal_mode.py", "config/signal_engine.yaml"),
        "layers": ("MODELLED", "REAL_OPTION"), "trial_roots": False},
    "paper trials": {
        "families": ("TRIAL_NIFTY_ORB60", "TRIAL_NIFTY_GAPDOWN_GO", "TRIAL_BANKNIFTY_ST30"),
        "roots": ("ideas.ideas.paper_trials",),
        "files": ("ideas/ideas/paper_trials.py", "shared/contracts/nifty_day.py"),
        "layers": ("MODELLED", "REAL_OPTION"), "trial_roots": True},
    "stock families": {
        "families": ("BREAKOUT", "PULLBACK"), "roots": (), "files": (), "layers": ("EQUITY",), "trial_roots": False},
    # T-3529: the multi-leg strategy research (NOT CERTIFIED research rows, no replay layer of its own): a change to
    # its code or config reruns no stored replay sub-unit
    "multi-leg research": {
        "families": ("MULTILEG_RESEARCH",), "roots": ("backtest.core.multileg",),
        "files": ("backtest/core/multileg.py", "backtest/research/execution.py",
                  "shared/contracts/strategy_math.py", "config/multileg_research.yaml", "config/strategy_math.yaml",
                  "shared/contracts/strike_rules.py", "shared/contracts/fo_settlement.py", "shared/contracts/kite_api_catalogue.py",
                  "config/derivatives_settlement.yaml", "config/kite_api_catalogue.yaml"),
        "layers": (), "trial_roots": False},
}
VERSIONED_CONFIG = ("ideas.yaml", "strategies.yaml", "costs.yaml", "validation.yaml", "risk.yaml", "backtest.yaml")
STATUSES = ("PUBLISHED_PRIOR", "UNPROVEN", "DISABLED")
# T-1063 (found live 19 Oct: adding the sample_trades table here changed the version, so every stored result read as
# stale and the Backtest page was empty for a day): of THIS file only the parts that change a cell or a verdict are
# fingerprinted (how the strategy library is read and which settings feed the version); the store class, the example
# trades and the run bookkeeping change no result.
VERSIONED_HERE = ("IMPLEMENTATION_FILES", "VERSIONED_CONFIG", "STATUSES", "VERSIONED_HERE", "load_strategies",
                  "_verdict_inputs", "implementation_version", "gate_config_version", "_versioned_source",
                  "_meaning_of", "_ast_text", "_canonical_json", "_config_source",   # T-2641: hashing by meaning
                  "_blocks_source",   # T-1669: the risk/backtest parse
                  "GATE_UNREAD_IDEAS_BLOCKS")   # owner brief 10 Nov 2026: live-only ideas.yaml blocks
# Owner incident brief 10 Nov 2026 (P1 fingerprint churn): the two rebuilds of 10 Nov (versions 58889a3c3917 and
# cdcaed4102a1, deploys e28716ba9 and b35de495e) each named only config/ideas.yaml, and of it only the option_lane block
# changed (the live options alert lane's qualification, T-3291). No file of the gate's code (IMPLEMENTATION_FILES) reads
# that block, so it changes no cell and no verdict; hashing it threw the whole cache away twice in one day. Blocks listed
# here leave the gate version; backtest/tests/test_brief_1110_fingerprint.py fails when a gate file starts to read one.
GATE_UNREAD_IDEAS_BLOCKS = ("option_lane",)

CELL_COLUMNS = ("scope", "symbol", "family", "side", "regime_key", "layer", "config_version", "n", "t1_rate",
                "expectancy", "ci_low", "ci_high", "p_value", "stressed_expectancy", "max_dd", "max_dd_r",
                "t_stat", "t_stat_sessions", "wf_positive_share",
                "wf_folds", "break_even_t1_rate", "median_reward_risk", "from_session", "to_session", "sessions",
                "symbols", "peer_source", "peer_n", "peer_expectancy", "peer_ci_low", "shrunk_expectancy", "as_of",
                "run_id", "generated_at",
                # T-4127: the Deflated Sharpe inputs of the cell (session-level P&L) and the trials of its family
                "sr_session", "sr_n", "sr_skew", "sr_kurtosis", "family_trials")
DSR_CELL_COLUMNS = {"sr_session": "REAL", "sr_n": "INTEGER", "sr_skew": "REAL", "sr_kurtosis": "REAL",
                    "family_trials": "INTEGER"}
REGIME_COLUMNS = ("session", "nifty_trend", "adx", "ema_slope_atr", "vix_level", "vix_percentile", "vix_state",
                  "breadth")

SCHEMA = """
CREATE TABLE IF NOT EXISTS cells (
    scope TEXT NOT NULL, symbol TEXT NOT NULL, family TEXT NOT NULL, side TEXT NOT NULL, regime_key TEXT NOT NULL,
    layer TEXT NOT NULL, config_version TEXT NOT NULL, n INTEGER NOT NULL, t1_rate REAL, expectancy REAL,
    ci_low REAL, ci_high REAL, p_value REAL, stressed_expectancy REAL, max_dd REAL, max_dd_r REAL,
    t_stat REAL, t_stat_sessions INTEGER, wf_positive_share REAL,
    wf_folds INTEGER, break_even_t1_rate REAL, median_reward_risk REAL, from_session TEXT, to_session TEXT,
    sessions INTEGER, symbols INTEGER, peer_source TEXT, peer_n INTEGER, peer_expectancy REAL, peer_ci_low REAL,
    shrunk_expectancy REAL, as_of TEXT, run_id TEXT NOT NULL, generated_at TEXT NOT NULL,
    sr_session REAL, sr_n INTEGER, sr_skew REAL, sr_kurtosis REAL, family_trials INTEGER,
    PRIMARY KEY (symbol, family, side, regime_key, layer, config_version));
CREATE INDEX IF NOT EXISTS cells_version_scope ON cells (config_version, scope);
CREATE TABLE IF NOT EXISTS certifications (
    family TEXT NOT NULL, side TEXT NOT NULL, market_regime TEXT NOT NULL, layer TEXT NOT NULL,
    config_version TEXT NOT NULL, dev_json TEXT, holdout_json TEXT, verdict TEXT, evaluated_at TEXT NOT NULL,
    repeat INTEGER NOT NULL DEFAULT 0, holdout_sessions TEXT, approval_ref TEXT, approved_at TEXT);
CREATE TABLE IF NOT EXISTS regime_daily (
    session TEXT PRIMARY KEY, nifty_trend TEXT, adx REAL, ema_slope_atr REAL, vix_level REAL, vix_percentile REAL,
    vix_state TEXT, breadth REAL);
CREATE TABLE IF NOT EXISTS sample_trades (
    config_version TEXT NOT NULL, family TEXT NOT NULL, side TEXT NOT NULL, kind TEXT NOT NULL, rank INTEGER NOT NULL,
    trade_json TEXT NOT NULL, run_id TEXT NOT NULL, PRIMARY KEY (config_version, family, side, kind, rank));
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT, config_version TEXT NOT NULL, as_of TEXT,
    trials INTEGER, cells INTEGER, status TEXT NOT NULL, detail TEXT, inputs_json TEXT);
CREATE TABLE IF NOT EXISTS family_demotions (
    family TEXT NOT NULL, side TEXT NOT NULL, demoted_at TEXT NOT NULL, session TEXT NOT NULL, reason TEXT NOT NULL,
    approval_ref TEXT, evidence_json TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS family_demotions_no_update BEFORE UPDATE ON family_demotions
    BEGIN SELECT RAISE(ABORT, 'family_demotions is append-only'); END;
CREATE TRIGGER IF NOT EXISTS family_demotions_no_delete BEFORE DELETE ON family_demotions
    BEGIN SELECT RAISE(ABORT, 'family_demotions is append-only'); END;
CREATE TABLE IF NOT EXISTS approval_actions (
    family TEXT NOT NULL, side TEXT NOT NULL, market_regime TEXT NOT NULL, layer TEXT NOT NULL, action TEXT NOT NULL,
    reason TEXT NOT NULL, at TEXT NOT NULL, config_version TEXT, approval_ref TEXT, target_digest TEXT);
CREATE TRIGGER IF NOT EXISTS approval_actions_no_update BEFORE UPDATE ON approval_actions
    BEGIN SELECT RAISE(ABORT, 'approval_actions is append-only'); END;
CREATE TRIGGER IF NOT EXISTS approval_actions_no_delete BEFORE DELETE ON approval_actions
    BEGIN SELECT RAISE(ABORT, 'approval_actions is append-only'); END;
CREATE TABLE IF NOT EXISTS go_live_presses (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, who TEXT NOT NULL, family TEXT NOT NULL, side TEXT NOT NULL,
    action TEXT NOT NULL, outcome TEXT NOT NULL, certificate_id TEXT, config_version TEXT, detail TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS go_live_presses_no_update BEFORE UPDATE ON go_live_presses
    BEGIN SELECT RAISE(ABORT, 'go_live_presses is append-only'); END;
CREATE TRIGGER IF NOT EXISTS go_live_presses_no_delete BEFORE DELETE ON go_live_presses
    BEGIN SELECT RAISE(ABORT, 'go_live_presses is append-only'); END;
"""


SAMPLE_KEYS = ("layer", "interval", "symbol", "session", "entry_at", "entry", "stop", "t1", "contract", "strike", "expiry",
               "lot_size", "quantity", "outcome", "exit_reason", "first_touch_at", "time_to_t1_minutes", "net_rupees",
               "gross_rupees", "cost_rupees", "regime_key",
               "lot_size_basis",   # T-2869: the example's lot basis (CONTRACT / DATED_LOT / CURRENT_CATALOGUE) on the page
               "premium_basis")    # T-3449: REAL_PRICES or MODELLED premiums


def pick_samples(trades: list[dict], per_kind: int = 5) -> list[dict]:
    """T-1056 (owner 18 Oct: "back testing has results but no evidence attached"): per family and side, the newest
    ``per_kind`` wins (T1 before the stop) and the newest ``per_kind`` stops, each with its levels, times and result, so
    a result can be opened and checked on the chart. Losses are kept exactly like wins. Pure; stored by finish_run."""
    groups: dict[tuple, dict[str, list]] = {}
    for t in trades:
        kind = {"T1_BEFORE_STOP": "win", "STOP_FIRST": "loss"}.get(t.get("outcome"))
        if not kind or not t.get("family") or not t.get("side") or not t.get("entry_at"):
            continue
        groups.setdefault((t["family"], t["side"]), {"win": [], "loss": []})[kind].append(t)
    out = []
    for (family, side), kinds in sorted(groups.items()):
        for kind, rows in kinds.items():
            for rank, t in enumerate(sorted(rows, key=lambda r: str(r["entry_at"]), reverse=True)[:per_kind]):
                out.append({"family": family, "side": side, "kind": kind, "rank": rank,
                            "trade": {k: t.get(k) for k in SAMPLE_KEYS if k in t}})
    return out


# â”€â”€ config â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def load_strategies(path: Path | None = None) -> dict[str, Any]:
    """config/strategies.yaml, validated: every class carries evidence and a known status; every family maps to a
    listed class and carries a status (UNPROVEN when its class is UNPROVEN)."""
    raw = Path(path or CONFIG_DIR / "strategies.yaml").read_bytes()
    library = yaml.safe_load(raw) or {}
    classes, families = library.get("classes") or {}, library.get("families") or {}
    for name, spec in classes.items():
        if spec.get("status") not in STATUSES:
            raise ValueError(f"strategy class {name}: status must be one of {STATUSES}")
        if spec.get("status") != "UNPROVEN" and not spec.get("evidence"):
            raise ValueError(f"strategy class {name}: a {spec.get('status')} class needs evidence citations")
    for name, spec in families.items():
        if spec.get("class") not in classes:
            raise ValueError(f"family {name}: unknown class {spec.get('class')!r}")
        if spec.get("status") not in STATUSES:
            raise ValueError(f"family {name}: status must be one of {STATUSES}")
        if classes[spec["class"]]["status"] == "UNPROVEN" and spec["status"] != "UNPROVEN":
            raise ValueError(f"family {name}: maps to an UNPROVEN class but is marked {spec['status']}")
    library["config_version"] = sha256(raw).hexdigest()[:12]
    return library


def family_status(library: dict, family: str | None) -> str:
    """T-3567 (owner 14 Nov 2026, "why unmapped"): THE status of one replayed family, for every reader (the gate
    printout, certify, the family ladder). config/strategies.yaml ``families.<F>.status`` when the library lists it;
    a family it does not list (the paper trials of ideas/ideas/paper_trials.py and the signal engine's
    INTRADAY_44EMA_PULLBACK, whose status lives in their pre-registrations and the display-only family evidence file) is UNPROVEN, the
    library's own rule for a family no published class maps (header of strategies.yaml). Never PUBLISHED_PRIOR without
    a library row, so such a family can never become eligible (fail closed). Deliberately not in VERSIONED_HERE and no
    strategies.yaml rows were added: it changes no cell, and a strategies.yaml row would start a new rule version
    (ideas/rule_version.py) and a new paper sample for INTRADAY_44EMA_PULLBACK."""
    row = ((library or {}).get("families") or {}).get(family or "")
    status = row.get("status") if isinstance(row, dict) else None
    return status if status in STATUSES else "UNPROVEN"


# The hash input of the advisory mode: the Batch 2 mode name, kept as a literal (T-2351 deleted that mode) because
# changing it would re-key every cached backtest version.
HASHED_MODE = "shadow"


def _verdict_inputs(block):
    """The risk.yaml backtest_gate block as it enters the version hash. The mode changes no cell and no verdict, so
    advisory hashes as ``HASHED_MODE``. T-3591 (D-013): the holding modes and their allow_override switch are deleted,
    which changed this version once."""
    if not isinstance(block, dict):
        return block
    out = dict(block)
    if out.get("mode") == "advisory":   # T-2261: advisory changes no cell and no verdict
        out["mode"] = HASHED_MODE
    return out


def implementation_version(source_root: Path | None = None) -> str:
    """Relocatable fingerprint of executable strategy, outcome and gate rules.

    Missing required source is an error, never a legacy-compatible version.
    Read the files themselves rather than trusting file timestamps or a stale Git HEAD; T-2641: each file enters by
    its meaning (``_versioned_source``), so a comment, docstring or formatting edit keeps the version.
    """
    root = Path(source_root or Path(__file__).resolve().parents[2])
    digest = sha256(b"marketmind-implementation-v2\n")   # T-2641: v2 = hashed by meaning, not bytes
    for name in IMPLEMENTATION_FILES:
        digest.update(name.encode() + b"\n")
        digest.update(sha256(_versioned_source(name, (root / name).read_bytes())).digest())
    return digest.hexdigest()


_VERSIONED_SOURCE: dict[str, tuple[bytes, bytes]] = {}   # T-1669: file name -> (sha256 of its bytes, its meaning)


def _versioned_source(name: str, raw: bytes) -> bytes:
    """T-2641 (1 Nov: a docstring edit in shared/contracts/indicators.py threw away every backtest result and rebuilt
    them for ~70 min): what of one input file enters the version. Python: its syntax tree without docstrings (comments,
    blank lines and formatting never reach the tree); of gate_store.py only the VERSIONED_HERE definitions (T-1063).
    YAML / JSON: the parsed data. A definition that disappears is an error. T-1669: the parse runs once per content."""
    key = sha256(raw).digest()
    hit = _VERSIONED_SOURCE.get(name)
    if hit is None or hit[0] != key:
        hit = (key, _meaning_of(name, raw))
        _VERSIONED_SOURCE[name] = hit
    return hit[1]


def _meaning_of(name: str, raw: bytes) -> bytes:
    import ast
    if name.endswith((".yaml", ".yml")):
        return _canonical_json(yaml.safe_load(raw))
    if name.endswith(".json"):
        return _canonical_json(json.loads(raw.decode("utf-8")))
    if not name.endswith(".py"):
        return raw
    tree = ast.parse(raw.decode("utf-8"))
    if name != "backtest/core/gate_store.py":
        return _ast_text(tree).encode("utf-8")
    found: dict[str, str] = {}   # T-1063: only the result-changing parts of this file, in VERSIONED_HERE order
    for node in tree.body:
        names = ([node.name] if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else
                 [t.id for t in getattr(node, "targets", []) if isinstance(t, ast.Name)])
        for defined in names:
            if defined in VERSIONED_HERE:
                found[defined] = _ast_text(node)
    missing = [n for n in VERSIONED_HERE if n not in found]
    if missing:
        raise OSError(f"gate_store.py is missing versioned definitions: {missing}")
    return "\n".join(found[n] for n in VERSIONED_HERE).encode("utf-8")


def _ast_text(node) -> str:
    """A syntax tree as text: node type and fields, no positions, docstrings dropped. Written here instead of
    ast.dump because ast.dump's output differs between Python versions (3.13 hides empty fields; 3.12 adds
    type_params); fields that are None or empty are skipped, so a new empty field keeps the text. The text is the same
    on every Python 3.11.x (the images run python:3.11-slim); a Python minor that renames AST nodes changes it once."""
    import ast
    if isinstance(node, list):
        return "[" + ",".join(_ast_text(n) for n in node) + "]"
    if not isinstance(node, ast.AST):
        return repr(node)
    parts = [type(node).__name__]
    for field, value in ast.iter_fields(node):
        if field == "body" and isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) \
                and value and isinstance(value[0], ast.Expr) and isinstance(value[0].value, ast.Constant) \
                and isinstance(value[0].value.value, str):
            value = value[1:]   # the docstring changes no behaviour
        if value is None or value == []:
            continue
        parts.append(f"{field}={_ast_text(value)}")
    return "(" + " ".join(parts) + ")"


def _canonical_json(data) -> bytes:
    """Parsed YAML / JSON as one canonical text: key order, comments and whitespace do not count; a non-text key keeps
    its type (``1`` and ``"1"`` differ)."""
    def norm(value):
        if isinstance(value, dict):
            return {(k if isinstance(k, str) else f"<{type(k).__name__}>{k!r}"): norm(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [norm(v) for v in value]
        return value
    return json.dumps(norm(data), sort_keys=True, default=str, separators=(",", ":")).encode("utf-8")


def _config_source(name: str, path: Path) -> bytes:
    """T-2641: a VERSIONED_CONFIG file as it enters the version: its parsed data (ideas.yaml without the monitoring and
    routing-only blocks, T-229 / T-1353 / T-1354), so a comment or formatting edit keeps the version."""
    if not path.is_file():
        return b"<missing>"
    data = parse_yaml(path.read_bytes(), str(path))
    if name == "ideas.yaml" and isinstance(data, dict):
        from shared.contracts.ideas_params import ROUTING_ONLY_BLOCKS, UNVERSIONED_BLOCKS
        data = {k: v for k, v in data.items()
                if k not in UNVERSIONED_BLOCKS + ROUTING_ONLY_BLOCKS + GATE_UNREAD_IDEAS_BLOCKS}
    return _canonical_json(data)


def _blocks_source(folder: Path) -> tuple[dict, dict]:
    """risk.yaml and backtest.yaml as parsed mappings ({} when missing); T-1669: parsed once per file content
    (config_cache), the bytes still read on every call."""
    out = []
    for path in (folder / "risk.yaml", folder / "backtest.yaml"):
        out.append((parse_yaml(path.read_bytes(), str(path)) or {}) if path.is_file() else {})
    return out[0], out[1]


def gate_config_version(config_dir: Path | None = None, source_root: Path | None = None) -> str:
    """Hash of every input that changes a cell or a gate verdict (see the module docstring)."""
    folder = Path(config_dir or CONFIG_DIR)
    digest = sha256()
    for name in VERSIONED_CONFIG[:4]:   # whole files; risk.yaml and backtest.yaml enter as the blocks below
        digest.update(f"{name}\n".encode())
        digest.update(_config_source(name, folder / name))
    risk, backtest = _blocks_source(folder)
    blocks = {"risk.backtest_gate": _verdict_inputs(risk.get("backtest_gate")), "backtest.engine": backtest.get("engine"),
              "backtest.gate_cache": backtest.get("gate_cache"),
              "backtest.history_from": backtest.get("history_from")}   # owner 13 Nov 2026: the first tested session
    digest.update(json.dumps(blocks, sort_keys=True, default=str).encode())
    digest.update(b"\nimplementation:" + implementation_version(source_root).encode())
    return digest.hexdigest()[:12]


def version_inputs(config_dir: Path | None = None, source_root: Path | None = None) -> dict[str, str]:
    """T-1659 (owner 24 Oct: "backtest version mismatch (no further reason recorded)"): per input of
    gate_config_version, a short hash of exactly the bytes that enter it, so a stored run can say WHICH files changed
    since it was built. Not part of the version itself (this function is not in VERSIONED_HERE)."""
    folder, root = Path(config_dir or CONFIG_DIR), Path(source_root or Path(__file__).resolve().parents[2])
    short = lambda raw: sha256(raw).hexdigest()[:12]  # noqa: E731
    out: dict[str, str] = {}
    for name in VERSIONED_CONFIG[:4]:
        out[f"config/{name}"] = short(_config_source(name, folder / name))
    risk, backtest = _blocks_source(folder)
    out["config/risk.yaml (backtest_gate)"] = short(json.dumps(_verdict_inputs(risk.get("backtest_gate")),
                                                               sort_keys=True, default=str).encode())
    out["config/backtest.yaml (engine, gate_cache, history_from)"] = short(json.dumps(
        {"engine": backtest.get("engine"), "gate_cache": backtest.get("gate_cache"),
         "history_from": backtest.get("history_from")}, sort_keys=True, default=str).encode())
    for name in IMPLEMENTATION_FILES:
        raw = (root / name).read_bytes()
        out[name] = short(_versioned_source(name, raw))
    return out


def changed_inputs(stored: dict | None, current: dict) -> list[str] | None:
    """The inputs whose hash differs between a stored run and now (None when the run has no record of them)."""
    if not isinstance(stored, dict) or not stored:
        return None
    return sorted(name for name in set(stored) | set(current) if stored.get(name) != current.get(name))


def _input_paths(config_dir: Path | None, source_root: Path | None) -> list[Path]:
    folder, root = Path(config_dir or CONFIG_DIR), Path(source_root or Path(__file__).resolve().parents[2])
    return [folder / n for n in VERSIONED_CONFIG] + [root / n for n in IMPLEMENTATION_FILES]


def current_version(config_dir: Path | None = None, source_root: Path | None = None) -> str:
    """T-1669: gate_config_version() for the live readers (Backtest page, settings overview, batch health, stale check),
    hashed again only when one of its input files changed size or mtime (config_cache.memo_by_stat). The full hash
    reads ~50 files and took 56-97 ms per read in the decisions container. Same value; any edit re-hashes."""
    compute = gate_config_version   # looked up per call and part of the key: a patched one never reads the memo
    return memo_by_stat(("gate_config_version", compute, str(config_dir), str(source_root)),
                        _input_paths(config_dir, source_root), lambda: compute(config_dir, source_root))


def current_inputs(config_dir: Path | None = None, source_root: Path | None = None) -> dict[str, str]:
    """T-1669: version_inputs() memoised like current_version (a copy per call; the stored dict is never handed out)."""
    compute = version_inputs
    return dict(memo_by_stat(("version_inputs", compute, str(config_dir), str(source_root)),
                             _input_paths(config_dir, source_root), lambda: compute(config_dir, source_root)))


# â”€â”€ T-3481: per-family parts of the stored replay â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

# the version_inputs entries that section_inputs splits into a shared section and per-family sections; for the
# per-family rerun they are read through their sections, never as a whole
SPLIT_WHOLE = ("config/strategies.yaml", "config/validation.yaml", "config/backtest.yaml (engine, gate_cache, history_from)")
SHARED_SECTIONS = ("config/strategies.yaml without the families of FAMILY_PARTS",
                   "config/validation.yaml without the families of FAMILY_PARTS",
                   "config/backtest.yaml (engine without the selection of the families of FAMILY_PARTS, gate_cache, "
                   "history_from)")


def family_section_names(family: str) -> tuple[str, str, str]:
    """The three config sections one family owns, as section_inputs names them."""
    return (f"config/strategies.yaml families.{family}", f"config/validation.yaml labelling.family_horizon.{family}",
            f"config/backtest.yaml engine.families selects {family}")


def _part_families() -> dict[str, str]:
    return {family: part for part, spec in FAMILY_PARTS.items() for family in spec["families"]}


def section_inputs(config_dir: Path | None = None) -> dict[str, str]:
    """The SPLIT_WHOLE inputs in parts: per family of FAMILY_PARTS its own sections (family_section_names), and the
    rest of each file (SHARED_SECTIONS). Short hashes like version_inputs; not part of the gate version."""
    folder = Path(config_dir or CONFIG_DIR)
    short = lambda value: sha256(_canonical_json(value)).hexdigest()[:12]  # noqa: E731
    owned = _part_families()
    out: dict[str, str] = {}
    for (name, path), shared_name, section in zip(
            (("strategies.yaml", ("families",)), ("validation.yaml", ("labelling", "family_horizon"))),
            SHARED_SECTIONS, (0, 1)):
        raw = _config_source(name, folder / name)
        data = None if raw == b"<missing>" else json.loads(raw)
        holder = data
        for key in path:
            holder = holder.get(key) if isinstance(holder, dict) else None
        for family in owned:
            out[family_section_names(family)[section]] = short(holder.pop(family, None) if isinstance(holder, dict)
                                                              else None)
        out[shared_name] = short(data)
    _, backtest = _blocks_source(folder)
    engine = backtest.get("engine")
    selected = list((engine.get("families") or ()) if isinstance(engine, dict) else ())
    if isinstance(engine, dict):
        engine = {**engine, "families": [f for f in selected if f not in owned]}
    out[SHARED_SECTIONS[2]] = short({"engine": engine, "gate_cache": backtest.get("gate_cache"),
                                     "history_from": backtest.get("history_from")})
    for family in owned:
        out[family_section_names(family)[2]] = short(family in selected)
    return out


def run_inputs(config_dir: Path | None = None, source_root: Path | None = None) -> dict[str, str]:
    """What a run records (runs.inputs_json): version_inputs plus section_inputs."""
    return {**version_inputs(config_dir, source_root), **section_inputs(config_dir)}


def input_part(name: str) -> str | None:
    """The FAMILY_PARTS part that owns one run_inputs entry, or None when it is shared."""
    for part, spec in FAMILY_PARTS.items():
        if name in spec["files"] or any(name in family_section_names(f) for f in spec["families"]):
            return part
    return None


def part_digests(inputs: dict[str, str]) -> dict:
    """{"shared": hash, "parts": {part: hash}} of run_inputs: the shared hash covers every entry no part owns (the
    SPLIT_WHOLE entries through their sections) and FAMILY_PARTS itself; a part's hash only its own entries."""
    def digest(value) -> str:
        return sha256(_canonical_json(value)).hexdigest()[:16]
    shared = sorted((k, v) for k, v in inputs.items() if k not in SPLIT_WHOLE and input_part(k) is None)
    return {"shared": digest([shared, FAMILY_PARTS]),
            "parts": {part: digest(sorted((k, v) for k, v in inputs.items() if input_part(k) == part))
                      for part in FAMILY_PARTS}}


def part_symbols() -> dict[str, list[str] | None]:
    """Per part, the only underlyings its families trade (``trial_roots``: paper_trials.TRIALS), or None (every
    symbol of its layers)."""
    out: dict[str, list[str] | None] = {}
    for part, spec in FAMILY_PARTS.items():
        if spec["trial_roots"]:
            from ideas.ideas.paper_trials import TRIALS
            out[part] = sorted({t.root for t in TRIALS if t.family in spec["families"]})
        else:
            out[part] = None
    return out


def rerun_plan(stored: dict | None, current: dict[str, str]) -> dict:
    """T-3481: which families' stored replays a rebuild recomputes, and why, in plain words. ``stored``: the stored
    run's run_inputs (None / empty when it has no record), ``current``: run_inputs of this code. A changed shared
    entry recomputes every family; a changed part entry only that part's families; the cells and certifications are
    rebuilt from the replays either way."""
    changed = changed_inputs(stored, current)
    if changed is None:
        return {"all": True, "parts": sorted(FAMILY_PARTS), "families": [], "inputs": None,
                "why": "every family's stored replay is recomputed: the stored run has no record of its inputs"}
    sections_known = all(name in stored for name in SHARED_SECTIONS)
    shared, by_part = [], {}
    for name in changed:
        if name in SPLIT_WHOLE and sections_known:
            continue   # its sections say which part changed
        part = input_part(name)
        if part is None:
            shared.append(name)
        else:
            by_part.setdefault(part, []).append(name)

    def listed(names: list[str]) -> str:
        return ", ".join(names[:6]) + (f" and {len(names) - 6} more" if len(names) > 6 else "")
    if shared:
        return {"all": True, "parts": sorted(FAMILY_PARTS), "families": [], "inputs": shared,
                "why": f"every family's stored replay is recomputed: shared backtest inputs changed ({listed(shared)})"}
    if not by_part:
        return {"all": False, "parts": [], "families": [], "inputs": [],
                "why": "no family's stored replay is recomputed; the results are rebuilt from the stored replays"}
    parts = sorted(by_part)
    families = [f for p in parts for f in FAMILY_PARTS[p]["families"]]
    said = "; ".join(f"{p} ({', '.join(FAMILY_PARTS[p]['families'])}): {listed(by_part[p])} changed" for p in parts)
    return {"all": False, "parts": parts, "families": families, "inputs": [n for p in parts for n in by_part[p]],
            "why": f"only these families' stored replays are recomputed, every other family's are reused: {said}"}


# â”€â”€ store â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

class GateStore:
    def __init__(self, path: Path, read_only: bool = False) -> None:
        self.path, self.read_only = Path(path), read_only

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        if self.read_only:
            connection = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True, timeout=10)
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(self.path, timeout=10)
        connection.execute("PRAGMA busy_timeout = 30000")
        if not self.read_only:
            connection.execute("PRAGMA journal_mode = WAL")
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            # DB audit 17 Nov 2026: cells_family (family, side, regime_key, layer, config_version) served no query: cell()
            # uses the primary key, cells(version[, scope]) and finish_run's DELETE use cells_version_scope (EXPLAIN on
            # the 16 Nov copy). It held 63 MB of the 380 MB file and cost a third of finish_run's write (61 -> 40 ms per
            # version in memory). Dropped once (753 ms on the 628k-row copy); its pages return at the next VACUUM.
            conn.execute("DROP INDEX IF EXISTS cells_family")
            # Existing caches are user data. Add new statistics without deleting or recreating them;
            # an old cache still fails closed because its config version no longer matches.
            columns = {row[1] for row in conn.execute("PRAGMA table_info(cells)")}
            if "t_stat" not in columns:
                conn.execute("ALTER TABLE cells ADD COLUMN t_stat REAL")
            if "t_stat_sessions" not in columns:
                conn.execute("ALTER TABLE cells ADD COLUMN t_stat_sessions INTEGER")
            if "max_dd_r" not in columns:   # T-878: drawdown in R; old rows stay NULL -> MISSING_STAT -> HOLD
                conn.execute("ALTER TABLE cells ADD COLUMN max_dd_r REAL")
            for name, kind in DSR_CELL_COLUMNS.items():   # T-4127: NULL on older rows (their DSR is UNAVAILABLE)
                if name not in columns:
                    conn.execute(f"ALTER TABLE cells ADD COLUMN {name} {kind}")
            # T-1155: the exact holdout sessions an evaluation looked at (NULL on older rows: their sessions_range is
            # used). T-1152: the owner's approval reference of a CERTIFIED cell (NULL = not approved -> HOLD
            # NOT_APPROVED). Nullable additions only; no row is rewritten.
            run_columns = {row[1] for row in conn.execute("PRAGMA table_info(runs)")}
            if "inputs_json" not in run_columns:   # T-1659: per-input hashes of the run's version (NULL on older runs)
                conn.execute("ALTER TABLE runs ADD COLUMN inputs_json TEXT")
            cert_columns = {row[1] for row in conn.execute("PRAGMA table_info(certifications)")}
            for name in ("holdout_sessions", "approval_ref", "approved_at", "manifest_json", "manifest_digest"):
                if name not in cert_columns:
                    conn.execute(f"ALTER TABLE certifications ADD COLUMN {name} TEXT")

    def pragmas(self) -> dict:
        with self.connect() as conn:
            return {"journal_mode": conn.execute("PRAGMA journal_mode").fetchone()[0],
                    "busy_timeout": conn.execute("PRAGMA busy_timeout").fetchone()[0]}

    def begin_run(self, config_version: str, as_of: str | None = None, inputs: dict | None = None) -> str:
        """``inputs``: the per-input hashes of ``config_version`` (default: run_inputs() of this code), so a
        later version change names the files that changed (T-1659) and the families whose replays rerun (T-3481)."""
        run_id = uuid.uuid4().hex
        inputs = run_inputs() if inputs is None else inputs
        with self.connect() as conn:
            conn.execute("INSERT INTO runs (run_id, started_at, config_version, as_of, status, inputs_json) "
                         "VALUES (?, ?, ?, ?, ?, ?)", (run_id, datetime.now(timezone.utc).isoformat(), config_version,
                                                       as_of, "RUNNING", json.dumps(inputs, sort_keys=True)))
        return run_id

    def finish_run(self, run_id: str, config_version: str, cells: list[dict], regime_rows: list[dict],
                   trials: int, as_of: str | None = None, samples: list[dict] | None = None) -> None:
        """Replace every cell of ``config_version`` and upsert the regime rows in ONE transaction, then mark the run
        COMPLETE; a failure rolls everything back (the previous cells stay) and the run is marked FAILED."""
        now = datetime.now(timezone.utc).isoformat()
        try:
            with self.connect() as conn:
                conn.execute("DELETE FROM cells WHERE config_version = ?", (config_version,))
                conn.executemany(
                    f"INSERT INTO cells ({', '.join(CELL_COLUMNS)}) VALUES ({', '.join('?' * len(CELL_COLUMNS))})",
                    [tuple({**c, "config_version": config_version, "as_of": as_of, "run_id": run_id,
                            "generated_at": now}.get(col) for col in CELL_COLUMNS) for c in cells])
                conn.executemany(
                    f"INSERT OR REPLACE INTO regime_daily ({', '.join(REGIME_COLUMNS)}) "
                    f"VALUES ({', '.join('?' * len(REGIME_COLUMNS))})",
                    [tuple(r.get(col) for col in REGIME_COLUMNS) for r in regime_rows])
                if samples is not None:   # T-1056: example trades per family and side (evidence on the Backtest page)
                    conn.execute("DELETE FROM sample_trades WHERE config_version = ?", (config_version,))
                    conn.executemany("INSERT INTO sample_trades VALUES (?, ?, ?, ?, ?, ?, ?)",
                                     [(config_version, s["family"], s["side"], s["kind"], s["rank"],
                                       json.dumps(s["trade"], default=str), run_id) for s in samples])
                conn.execute("UPDATE runs SET finished_at = ?, trials = ?, cells = ?, status = 'COMPLETE' "
                             "WHERE run_id = ?", (now, trials, len(cells), run_id))
        except Exception as exc:
            self.fail_run(run_id, f"{type(exc).__name__}: {exc}")
            raise

    def fail_run(self, run_id: str, detail: str) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE runs SET finished_at = ?, status = 'FAILED', detail = ? WHERE run_id = ?",
                         (datetime.now(timezone.utc).isoformat(), detail[:500], run_id))

    def cell(self, symbol: str, family: str, side: str, regime_key: str, layer: str,
             config_version: str) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM cells WHERE symbol = ? AND family = ? AND side = ? AND regime_key = ? "
                               "AND layer = ? AND config_version = ?",
                               (symbol, family, side, regime_key, layer, config_version)).fetchone()
        return dict(row) if row else None

    def cells(self, config_version: str | None = None, scope: str | None = None) -> list[dict]:
        """Every cell (of ``config_version`` / of one ``scope`` when given). T-1683: the Backtest page needs only the
        UNIVERSE cells of one version (192 of ~29 000 rows); index cells_version_scope serves that lookup."""
        where = [(c, v) for c, v in (("config_version", config_version), ("scope", scope)) if v is not None]
        sql = ("SELECT * FROM cells" + (" WHERE " + " AND ".join(f"{c} = ?" for c, _ in where) if where else "")
               + " ORDER BY family, side, regime_key, layer, symbol")
        with self.connect() as conn:
            rows = conn.execute(sql, tuple(v for _, v in where)).fetchall()
        return [dict(r) for r in rows]

    def family_trials(self, config_version: str) -> dict[str, int]:
        """T-4127: {family: trials} of one config version, as finish_run stored them on its cells."""
        with self.connect() as conn:
            rows = conn.execute("SELECT family, MAX(family_trials) FROM cells WHERE config_version = ? "
                                "AND family_trials IS NOT NULL GROUP BY family", (config_version,)).fetchall()
        return {r[0]: int(r[1]) for r in rows}

    def regime(self, session: str) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM regime_daily WHERE session = ?", (session,)).fetchone()
        return dict(row) if row else None

    def certification(self, family: str, side: str, market_regime: str, layer: str,
                      config_version: str) -> dict | None:
        """The FIRST (non-repeat) certification of one family x market-regime cell (T-225 Batch 2). A repeat
        evaluation is recorded for audit but never replaces the first: the holdout is used once."""
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM certifications WHERE family = ? AND side = ? AND market_regime = ? "
                               "AND layer = ? AND config_version = ? AND repeat = 0 ORDER BY evaluated_at LIMIT 1",
                               (family, side, market_regime, layer, config_version)).fetchone()
        return dict(row) if row else None

    def first_certification(self, family: str, side: str, market_regime: str, layer: str) -> dict | None:
        """Return the first holdout result across all config versions; holdout is not reset by tuning."""
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM certifications WHERE family = ? AND side = ? AND market_regime = ? "
                               "AND layer = ? AND repeat = 0 ORDER BY evaluated_at LIMIT 1",
                               (family, side, market_regime, layer)).fetchone()
        return dict(row) if row else None

    def spent_holdout(self, family: str, side: str, market_regime: str, layer: str, sessions: list[str]) -> set[str]:
        """T-1155: which of ``sessions`` this cell's holdout has already spent, across EVERY config version and repeat
        (the holdout is keyed on the sessions it looked at, not on the configuration). A row that stored its exact
        sessions spends those; an older row spends every session inside its recorded ``sessions_range``; a row with
        neither spends all of ``sessions`` (fail closed). T-1584: a pooled (ALL_MARKETS) cell also counts the sessions
        spent by the older per-market-type certifications of the same family x side x layer."""
        from backtest.core.gate_rules import ALL_MARKETS
        with self.connect() as conn:
            if market_regime == ALL_MARKETS:
                rows = conn.execute("SELECT * FROM certifications WHERE family = ? AND side = ? AND layer = ?",
                                    (family, side, layer)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM certifications WHERE family = ? AND side = ? AND market_regime = ? "
                                    "AND layer = ?", (family, side, market_regime, layer)).fetchall()
        wanted, spent = set(sessions), set()
        for row in map(dict, rows):
            if row.get("holdout_sessions"):
                spent |= wanted & set(json.loads(row["holdout_sessions"]))
                continue
            span = (json.loads(row.get("holdout_json") or "null") or {}).get("sessions_range")
            if isinstance(span, list) and len(span) == 2 and all(span):
                spent |= {s for s in wanted if span[0] <= s <= span[1]}
            else:
                spent |= wanted
        return spent

    def record_approval(self, family: str, side: str, market_regime: str, layer: str, config_version: str,
                        approval_ref: str, now: datetime | None = None,
                        now_parts: dict[str, str] | None = None) -> dict:
        """T-1152: MANUAL owner action only (``python -m backtest.core.certify approve ...``; nothing calls this
        automatically). Attaches the owner's approval reference to the first non-repeat CERTIFIED certification of one
        cell for ``config_version``. Refuses an empty reference, a cell that is not CERTIFIED for that version, and a
        cell that already carries an approval (an approval is never overwritten). Returns the approved row."""
        ref = str(approval_ref or "").strip()
        if not ref:
            raise ValueError("an approval reference is required")
        first = self.certification(family, side, market_regime, layer, config_version)
        if not first or first.get("verdict") != "CERTIFIED":
            raise ValueError(f"{family} {side} {market_regime} {layer}: no CERTIFIED certification for config "
                             f"{config_version} (found {(first or {}).get('verdict')})")
        if first.get("approval_ref"):
            raise ValueError(f"already approved ({first['approval_ref']}); an approval is never overwritten")
        stamp = (now or datetime.now(timezone.utc)).isoformat()
        # T-1263: the approval is bound to one evidence manifest (code, settings, dataset, cost model)
        from backtest.core import manifest
        bound = manifest.build(first, now_parts or manifest.current_parts(config_version, current_inputs()))
        with self.connect() as conn:
            changed = conn.execute(
                "UPDATE certifications SET approval_ref = ?, approved_at = ?, manifest_json = ?, manifest_digest = ? "
                "WHERE rowid = (SELECT rowid FROM "
                "certifications WHERE family = ? AND side = ? AND market_regime = ? AND layer = ? AND config_version = ? "
                "AND repeat = 0 ORDER BY evaluated_at LIMIT 1) AND approval_ref IS NULL",
                (ref, stamp, json.dumps(bound, sort_keys=True), bound["digest"], family, side, market_regime, layer,
                 config_version)).rowcount
        if changed != 1:
            raise ValueError("approval not recorded (the certification changed meanwhile)")
        return {**first, "approval_ref": ref, "approved_at": stamp, "manifest_json": json.dumps(bound, sort_keys=True),
                "manifest_digest": bound["digest"]}

    def record_approval_action(self, family: str, side: str, market_regime: str, layer: str, action: str,
                               reason: str, now: datetime | None = None, target_digest: str | None = None) -> dict:
        """T-1263: MANUAL owner action only (``python -m backtest.core.approvals``): append WITHDRAW, SUSPEND,
        RESUME or ROLLBACK for one cell. A reason is required; ROLLBACK needs the digest of an earlier approval of
        this cell. Append-only (triggers); the certification and its approval row are never changed."""
        from backtest.core import manifest
        why = str(reason or "").strip()
        if action not in manifest.ACTIONS:
            raise ValueError(f"action must be one of {manifest.ACTIONS}")
        if not why:
            raise ValueError("a reason is required")
        approved = self.approved_certifications(family, side, market_regime, layer)
        if not approved:
            raise ValueError(f"{family} {side} {market_regime} {layer}: no owner-approved certification")
        if action == "ROLLBACK" and target_digest not in {r.get("manifest_digest") for r in approved[:-1]}:
            raise ValueError("ROLLBACK needs --to <digest> of an EARLIER approval of this cell")
        latest = approved[-1]
        row = {"family": family, "side": side, "market_regime": market_regime, "layer": layer, "action": action,
               "reason": why, "at": (now or datetime.now(timezone.utc)).isoformat(),
               "config_version": latest.get("config_version"), "approval_ref": latest.get("approval_ref"),
               "target_digest": target_digest if action == "ROLLBACK" else None}
        with self.connect() as conn:
            conn.execute("INSERT INTO approval_actions (family, side, market_regime, layer, action, reason, at, "
                         "config_version, approval_ref, target_digest) VALUES (:family, :side, :market_regime, :layer, "
                         ":action, :reason, :at, :config_version, :approval_ref, :target_digest)", row)
        return row

    def record_go_live_press(self, row: dict) -> dict:
        """T-2873: append one press of the owner go-live button (who, when, family x side, certificate id, action,
        outcome, detail); append-only (triggers). Returns the row with its ``id``, the reference an approval carries."""
        keys = ("at", "who", "family", "side", "action", "outcome", "certificate_id", "config_version", "detail")
        with self.connect() as conn:
            cur = conn.execute(f"INSERT INTO go_live_presses ({', '.join(keys)}) VALUES ({', '.join('?' for _ in keys)})",
                               tuple(row.get(k) for k in keys))
            return {"id": cur.lastrowid, **{k: row.get(k) for k in keys}}

    def go_live_presses(self, limit: int = 50) -> list[dict]:
        """T-2873: the newest presses of the owner go-live button first; none for an older cache without the table."""
        try:
            with self.connect() as conn:
                rows = conn.execute("SELECT * FROM go_live_presses ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
        except sqlite3.OperationalError:   # no such table (older cache, read-only)
            return []
        return [dict(r) for r in rows]

    def approved_certifications(self, family: str, side: str, market_regime: str, layer: str) -> list[dict]:
        """T-1263: every owner-approved certification of one cell (any config version), oldest approval first."""
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM certifications WHERE family = ? AND side = ? AND market_regime = ? "
                                "AND layer = ? AND approval_ref IS NOT NULL ORDER BY approved_at",
                                (family, side, market_regime, layer)).fetchall()
        return [dict(r) for r in rows]

    def latest_approval_action(self, family: str, side: str, market_regime: str, layer: str) -> dict | None:
        """T-1263: the newest owner action on one cell, or None (also for an older cache without the table)."""
        try:
            with self.connect() as conn:
                row = conn.execute("SELECT * FROM approval_actions WHERE family = ? AND side = ? AND market_regime = ? "
                                   "AND layer = ? ORDER BY at DESC, rowid DESC LIMIT 1",
                                   (family, side, market_regime, layer)).fetchone()
        except sqlite3.OperationalError:   # no such table (older cache, read-only)
            return None
        return dict(row) if row else None

    def samples(self, config_version: str) -> list[dict]:
        """T-1056: the stored example trades of ``config_version`` ([] for a cache written before they existed)."""
        try:
            with self.connect() as conn:
                rows = conn.execute("SELECT family, side, kind, rank, trade_json FROM sample_trades WHERE config_version = ? "
                                    "ORDER BY family, side, kind, rank", (config_version,)).fetchall()
        except sqlite3.OperationalError:   # no such table (older cache, read-only)
            return []
        return [{"family": r[0], "side": r[1], "kind": r[2], "rank": r[3], **json.loads(r[4])} for r in rows]

    def record_demotion(self, row: dict) -> dict:
        """T-1589: append one automatic demotion of a family x side (ideas/family_ladder.py). Append-only (the
        table's triggers refuse UPDATE / DELETE); it never reads or changes a certification or its owner approval:
        the gate HOLDs a family whose latest demotion is newer than its approval (DEMOTED)."""
        record = {"family": row["family"], "side": row["side"], "demoted_at": row["demoted_at"],
                  "session": row["session"], "reason": row["reason"], "approval_ref": row.get("approval_ref"),
                  "evidence_json": json.dumps(row.get("evidence") or {}, sort_keys=True, default=str)}
        with self.connect() as conn:
            conn.execute("INSERT INTO family_demotions (family, side, demoted_at, session, reason, approval_ref, "
                         "evidence_json) VALUES (:family, :side, :demoted_at, :session, :reason, :approval_ref, "
                         ":evidence_json)", record)
        return record

    def latest_demotion(self, family: str, side: str) -> dict | None:
        """T-1589: the newest demotion of one family x side, or None (also for an older cache without the table)."""
        try:
            with self.connect() as conn:
                row = conn.execute("SELECT * FROM family_demotions WHERE family = ? AND side = ? "
                                   "ORDER BY demoted_at DESC LIMIT 1", (family, side)).fetchone()
        except sqlite3.OperationalError:   # no such table (older cache, read-only)
            return None
        return dict(row) if row else None

    def certifications(self, config_version: str | None = None) -> list[dict]:
        with self.connect() as conn:
            if config_version is None:
                rows = conn.execute("SELECT * FROM certifications ORDER BY evaluated_at").fetchall()
            else:
                rows = conn.execute("SELECT * FROM certifications WHERE config_version = ? ORDER BY evaluated_at",
                                    (config_version,)).fetchall()
        return [dict(r) for r in rows]

    def record_certification(self, row: dict) -> None:
        with self.connect() as conn:
            # T-1152: a new certification is never born approved (approval_ref stays NULL; record_approval sets it)
            sessions = row.get("holdout_sessions")
            conn.execute("INSERT INTO certifications (family, side, market_regime, layer, config_version, dev_json, "
                         "holdout_json, verdict, evaluated_at, repeat, holdout_sessions) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (row["family"], row["side"], row["market_regime"], row["layer"], row["config_version"],
                          json.dumps(row.get("dev"), sort_keys=True, default=str),
                          json.dumps(row.get("holdout"), sort_keys=True, default=str), row["verdict"],
                          row["evaluated_at"], int(bool(row.get("repeat"))),
                          json.dumps(sorted(sessions)) if sessions is not None else None))

    def latest_run(self, status: str | None = "COMPLETE") -> dict | None:
        with self.connect() as conn:
            if status is None:
                row = conn.execute("SELECT * FROM runs ORDER BY started_at DESC LIMIT 1").fetchone()
            else:
                row = conn.execute("SELECT * FROM runs WHERE status = ? ORDER BY started_at DESC LIMIT 1",
                                   (status,)).fetchone()
        return dict(row) if row else None


def store_path(root: Path, config: dict) -> Path:
    return Path(root) / ((config.get("gate_cache") or {}).get("file") or "backtest/gate.sqlite3")
