"""T-1021 (owner 18 Oct): the Backtest page showed nothing although the nightly backtest runs. Read-only summary of the
latest COMPLETE backtest-gate run per idea family and side, from the same gate cache the ideas gate reads
(backtest/core/gate_store.py; one source, R-109).

T-1683 (perf probe 24 Oct: this read took 1.6-1.8 s cold): it read EVERY cell of a version (~29 000 rows of a 133 MB
table, by a full scan, twice when the page falls back to the older version) to use the 192 UNIVERSE ones, and hashed
the ~50 fingerprinted files again. It now reads only the UNIVERSE cells (index cells_version_scope) and the memoised
version (gate_store.current_version).

Totals come from the UNIVERSE cells of the live config version: every modelled trade sits in exactly one
(family, side, regime, layer) cell there, so adding the cells up counts each trade once. Expectancy (net rupees per
trade after modelled costs, the gate's own unit) and T1 rate are trade-weighted averages of the cells. Certification is the first holdout verdict per family and side (the holdout is used once). Anything
unreadable is stated as UNAVAILABLE, never as zero.

T-1535: each row also carries `expectancy_ci`, the likely range of that average. Each cell's interval is the gate's
session-clustered bootstrap (backtest.yaml gate_cache.bootstrap, two-sided at its ci_level). The cells hold disjoint
trades, so the trade-weighted average's half-width is sqrt(sum (w_i * h_i)^2) with w_i = n_i / N and h_i the cell's
half-width (normal approximation; the level is the cells' own, so it cancels). One cell is passed through exactly. A
cell without an interval (under the bootstrap's min_trades) leaves the family range unknown (None), never guessed.

T-2341 (owner 29 Oct: "the cards look unchanged since inception"): the cells hold the DEVELOPMENT sessions only
(backtest.yaml gate_cache.development_only), so a new session never moves the long-run figure: it lands in the holdout.
Each row therefore also carries (additive; older readers ignore them):
* ``by_regime``: the long-run figure split by the NIFTY daily trend of the cells' regime_key (the gate's own regime,
  the ``daily`` source of backtest.core.regime_report), trade-weighted over the cells like the family figure;
* ``recent`` (page route only, :func:`attach_recent`): from the last run's ``trades.jsonl`` /
  ``rejected_candidates.jsonl`` through :func:`backtest.core.regime_report.build` (one computation, no copy):
  the last 20 and 60 tested sessions, the sessions the newest run added since the previous COMPLETE run
  (``covered_through`` of each, the gate's one rule), the T-1006 loss-filter effect over the last 60 sessions (rule in
  force vs the old rule) and the REAL_OPTION sample. Memoised by the two files' stat (they change once per night
  run); never part of the submit check's build_summary. Unreadable files: ``recent.state`` UNAVAILABLE with the
  reason, the rest of the read unchanged.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Callable

import asyncio
import json
import logging
import re
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, Path as PathParam, Request
from ideas.http_perf import off_loop_json

log = logging.getLogger(__name__)   # routed through shared.observability by the service setup


def _num(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def _family_ci(group: list[dict], mean: float | None) -> list[float] | None:
    """The likely range of a family's trade-weighted expectancy from its cells' bootstrap intervals (see module doc)."""
    used = [c for c in group if int(c.get("n") or 0) and _num(c.get("expectancy")) is not None]
    if mean is None or not used:
        return None
    lows, highs = [_num(c.get("ci_low")) for c in used], [_num(c.get("ci_high")) for c in used]
    if any(v is None for v in lows + highs):
        return None
    if len(used) == 1:
        return [round(lows[0], 2), round(highs[0], 2)]
    total = sum(int(c["n"]) for c in used)
    half = sum((int(c["n"]) / total * (hi - lo) / 2) ** 2 for c, lo, hi in zip(used, lows, highs)) ** 0.5
    return [round(mean - half, 2), round(mean + half, 2)]


def combine(group: list[dict]) -> dict:
    """Trade-weighted figures of disjoint cells (``n``, ``expectancy``, ``t1_rate``): the one weighting of the family
    row, its regimes and the recent windows. Unknown stays None."""
    n = sum(int(c.get("n") or 0) for c in group)
    exp_w = [(int(c.get("n") or 0), _num(c.get("expectancy"))) for c in group]
    exp_w = [(k, v) for k, v in exp_w if k and v is not None]
    t1_w = [(int(c.get("n") or 0), _num(c.get("t1_rate"))) for c in group if c.get("n") and _num(c.get("t1_rate")) is not None]
    froms = [c["from_session"] for c in group if c.get("from_session")]
    tos = [c["to_session"] for c in group if c.get("to_session")]
    return {"trades": n,
            "expectancy_rs": round(sum(k * v for k, v in exp_w) / sum(k for k, _ in exp_w), 4) if exp_w else None,
            "t1_rate": round(sum(k * v for k, v in t1_w) / sum(k for k, _ in t1_w), 4) if t1_w else None,
            "from_session": min(froms) if froms else None, "to_session": max(tos) if tos else None,
            # cells of one family can share sessions: the largest cell's count is a lower bound of the union
            "sessions": max((int(c.get("sessions") or 0) for c in group), default=0) or None}


TRENDS = ("TREND_UP", "RANGE", "TREND_DOWN")


def by_regime(group: list[dict]) -> list[dict]:
    """The family's cells split by the NIFTY daily trend (first part of regime_key), TRENDS order, then unknown."""
    split: dict[str, list[dict]] = defaultdict(list)
    for c in group:
        trend = str(c.get("regime_key") or "").split("|")[0]
        split[trend if trend in TRENDS else "unknown"].append(c)
    order = {t: i for i, t in enumerate(TRENDS)}
    keep = ("trades", "expectancy_rs", "t1_rate", "sessions")
    return [{"regime": k, **{f: v for f, v in combine(split[k]).items() if f in keep}}
            for k in sorted(split, key=lambda k: (order.get(k, 9), k))]


def horizon_reader() -> Callable[[str, str], dict]:
    """T-2874: (family, side) -> the horizon its backtest trades are labelled over, from config
    (``backtest.core.engine.family_horizon``: a stock family's own holding period, an option family's labelling
    horizon). A config that cannot be read is stated UNAVAILABLE on the row, never a guess and never a failed read."""
    try:
        from backtest.core.engine import family_horizon
        from backtest.splits import load_validation
        from shared.contracts.ideas_params import load_params
        labelling, params = load_validation().get("labelling") or {}, load_params()
    except Exception as exc:  # noqa: BLE001 - the horizon is display only; the rest of the row stands
        reason = f"horizon config unreadable ({type(exc).__name__})"
        return lambda family, side: {"state": "UNAVAILABLE", "reason": reason}

    def of(family: str, side: str) -> dict:
        try:
            return {"state": "OK", **family_horizon(family, side, labelling, params)}
        except Exception as exc:  # noqa: BLE001
            return {"state": "UNAVAILABLE", "reason": f"horizon config unreadable ({type(exc).__name__})"}
    return of


def summarize(cells: list[dict], certifications: list[dict],
              horizon: Callable[[str, str], dict] | None = None,
              owner_action: Callable[[dict], dict | None] | None = None,
              bench: dict | None = None) -> list[dict]:
    """One row per (family, side) from UNIVERSE cells; pure, so it is tested without a cache (``horizon``: T-2874,
    default ``horizon_reader()``; ``owner_action``: T-2873, the newest owner approval action of a certification's
    cell, default none). T-2997: a row with any MODELLED-layer cell carries ``upper_bound`` (backtest.model_bound: the
    model's premiums were kinder than the recorded ones in the 6 Nov benchmark; ``bench`` that benchmark, default read
    from backtest.yaml), and ``modelled_trades`` how many of its trades are modelled; label only, never a pass."""
    from backtest import model_bound
    from backtest.core.manifest import go_live_switch
    horizon = horizon or horizon_reader()
    bench = bench if bench is not None else model_bound.benchmark()
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for c in cells:
        if c.get("scope") == "UNIVERSE" and c.get("family") and c.get("side"):
            groups[(c["family"], c["side"])].append(c)
    verdicts: dict[tuple, dict] = {}
    for cert in sorted(certifications, key=lambda r: str(r.get("evaluated_at") or "")):
        key = (cert.get("family"), cert.get("side"))
        if cert.get("repeat") or key in verdicts:
            continue
        verdicts[key] = cert
    rows = []
    for (family, side), group in sorted(groups.items()):
        whole = combine(group)
        cert = verdicts.get((family, side))
        expectancy = whole["expectancy_rs"]
        rows.append({
            "family": family, "side": side, "trades": whole["trades"], "cells": len(group),
            "expectancy_rs": expectancy, "expectancy_ci": _family_ci(group, expectancy),
            "t1_rate": whole["t1_rate"], "from_session": whole["from_session"], "to_session": whole["to_session"],
            "by_regime": by_regime(group), "horizon": horizon(family, side),
            "certification": (cert or {}).get("verdict") or "NOT_CERTIFIED",
            "certified_at": (cert or {}).get("evaluated_at"),
            # T-3547: the layer whose holdout earned the certificate (REAL_OPTION / EQUITY); the row's figures above are
            # trade-weighted over every layer in ``layers``, so the grade names its own basis
            "certified_layer": (cert or {}).get("layer") if (cert or {}).get("verdict") == "CERTIFIED" else None,
            "layers": sorted({str(c.get("layer")).split("|", 1)[0] for c in group if c.get("layer")}),
            # T-1152: a CERTIFIED cell needs the owner's approval reference before the gate can route it ELIGIBLE
            "approval": (("APPROVED" if str(cert.get("approval_ref") or "").strip() else "CERTIFIED_NOT_APPROVED")
                         if (cert or {}).get("verdict") == "CERTIFIED" else None),
            "approval_ref": (cert or {}).get("approval_ref"),
            # T-2873: the owner go-live switch beside the readiness, read only (OFF by default)
            "owner_go_live": go_live_switch(cert, owner_action(cert) if cert and owner_action else None),
            "upper_bound": model_bound.upper_bound([c.get("layer") for c in group], bench),
            "modelled_trades": sum(int(c.get("n") or 0) for c in group if model_bound.is_modelled(c.get("layer"))),
        })
    return rows


def certification_of(rows: list[dict], family: str) -> tuple[bool, bool]:
    """(certified, owner approved) of one family from summary rows (any side): the one reading of the T-1152 evidence."""
    mine = [r for r in rows if r.get("family") == family]
    return (any(r.get("certification") == "CERTIFIED" for r in mine),
            any(r.get("approval") == "APPROVED" for r in mine))


def family_submit_allowed(family: str, summary: Callable[[], dict] | None = None) -> tuple[bool, str]:
    """T-1776: may engine signals of ``family`` become inbox ideas? Only with a CERTIFIED backtest verdict for the CURRENT
    rule version AND the owner's approval reference (T-1152); a machine override to submit alone is never enough. Every
    read failure, an older-version or empty cache refuses (fail closed). T-1034's readiness check joins here when built."""
    try:
        s = (summary or build_summary)()
    except Exception as exc:  # noqa: BLE001 - unreadable evidence refuses submit
        return False, f"backtest summary unreadable ({type(exc).__name__})"
    if s.get("state") != "OK":
        return False, f"backtest summary {s.get('state')}: {s.get('reason') or 'no current-version verdict'}"
    certified, approved = certification_of(s.get("families") or [], family)
    if not certified:
        return False, f"{family} has no CERTIFIED backtest verdict"
    if not approved:
        return False, f"{family} is CERTIFIED without an owner approval reference"
    return True, f"{family} CERTIFIED and owner-approved"


def attach_samples(families: list[dict], samples: list[dict]) -> None:
    """T-1056: each family row carries its stored example trades (newest wins and stops, as evidence); a cache written
    before the examples existed gives none, stated by the page as "examples appear after the next nightly run"."""
    by: dict[tuple, dict[str, list]] = {}
    for s in samples:
        by.setdefault((s.get("family"), s.get("side")), {"win": [], "loss": []}).setdefault(s.get("kind"), []).append(
            {k: v for k, v in s.items() if k not in ("family", "side", "kind")})
    for row in families:
        got = by.get((row["family"], row["side"]), {})
        row["examples"] = {"wins": got.get("win", []), "losses": got.get("loss", [])}


def build_summary(open_store: Callable[[], tuple[Any, str]] | None = None) -> dict:
    """Latest COMPLETE run's family table plus its freshness; any failure is UNAVAILABLE with the reason."""
    from ideas import backtest_freshness
    try:
        freshness = backtest_freshness.current_cached()
    except Exception as exc:  # noqa: BLE001
        freshness = {"state": "UNAVAILABLE", "stale": True, "message": f"freshness unknown ({type(exc).__name__})"}
    try:
        reader, version = (open_store or _open_store)()
        if reader is None:
            return {"state": "UNAVAILABLE", "reason": version, "families": [], "freshness": freshness}
        run = reader.latest_run("COMPLETE")
        shown = version
        action = getattr(reader, "latest_approval_action", None)
        owner_action = ((lambda c: action(c.get("family"), c.get("side"), c.get("market_regime"), c.get("layer")))
                        if action else None)   # T-2873: a withdraw / suspend / rollback turns the switch OFF
        families = summarize(reader.cells(version, scope="UNIVERSE"), reader.certifications(),
                             owner_action=owner_action)
        # T-1063: a deploy that changes the version leaves no cells for it until the rebuild; show the latest complete
        # run's own results, stated as an older version (never an empty page, never passed off as current)
        built = (run or {}).get("config_version")
        if not families and built and built != version:
            shown = built
            families = summarize(reader.cells(built, scope="UNIVERSE"), reader.certifications(),
                                 owner_action=owner_action)
        attach_samples(families, reader.samples(shown) if hasattr(reader, "samples") else [])
    except Exception as exc:  # noqa: BLE001 - unreadable cache: stated, never zero
        log.warning("backtest_summary_unreadable error=%s", type(exc).__name__)
        return {"state": "UNAVAILABLE", "reason": f"backtest cache unreadable ({type(exc).__name__})",
                "families": [], "freshness": freshness}
    older = bool(families) and shown != version
    return {"state": ("OLDER_VERSION" if older else "OK") if families else "EMPTY", "config_version": version, "shown_version": shown,
            "older_note": ("These results were built for an older version of the rules or code; the rebuild for the "
                           "current version runs right after a deploy outside market hours, else after the close.") if older else None,
            "run": {k: (run or {}).get(k) for k in ("run_id", "started_at", "finished_at", "trials", "cells", "status")},
            "families": families, "freshness": freshness,
            "basis": "Modelled trades on the development sessions (the gate's basis), expectancy in net rupees per trade after modelled costs; "
                     "certification = first holdout verdict; the likely range combines the gate's per-cell bootstrap intervals "
                     "(unknown when a cell has too few trades for one). Replay data, not live results.",
            # T-2997: the one words of the MODELLED-premium upper bound (each such row carries it as upper_bound)
            "modelled_upper_bound": _bound_text()}


def _bound_text() -> str:
    from backtest import model_bound
    return model_bound.text_of(model_bound.benchmark())


# ── T-2341: recent windows, since the previous run, loss filters, real options ─────────────────────────────────────
WINDOWS = (20, 60)
REAL_OPTION = "REAL_OPTION|minute"
_SESSION = re.compile(r'"session":\s*"(\d{4}-\d{2}-\d{2})"')


def _figure(cells: list[dict], minimum: dict | None) -> dict | None:
    """One family figure from regime_report cells (regime ALL) of any layers; None when there is no trade."""
    out = combine(cells) if cells else None
    if not out or not out["trades"]:
        return None
    out["enough"] = (None if minimum is None else
                     out["trades"] >= minimum["min_trades"] and (out["sessions"] or 0) >= minimum["min_sessions"])
    return out


def _families(report: dict | None, rule_set: str, layers: tuple[str, ...] | None = None) -> dict[tuple, list[dict]]:
    from backtest.core.regime_report import ALL
    out: dict[tuple, list[dict]] = defaultdict(list)
    for c in ((report or {}).get("rule_sets") or {}).get(rule_set) or []:
        if c.get("regime") == ALL and (layers is None or c.get("layer") in layers):
            out[(c["family"], c["side"])].append({**c, "from_session": None, "to_session": None})
    return out


def recent_report(trades: list[dict], cf: list[dict], sessions: list[str], previous: str | None,
                  gate_cache: dict, minimum: dict | None, deciding: tuple[str, ...] = ()) -> dict:
    """Pure: per (family, side) the last 20 / 60 tested sessions, the sessions after ``previous`` (the previous run's
    covered_through), the loss-filter effect over the last 60 sessions and the REAL_OPTION sample, each one
    regime_report.build of the same rows (daily regime, the gate's own). T-2901: ``deciding`` (risk.yaml
    backtest_gate.layers: regime_report.deciding_layers) adds ``deciding``, the last-60 figure of the family's deciding
    layer (the long-run row's layer, so the 5-minute and 1-minute replays of one signal are not counted twice; T-2924:
    EQUITY|15minute for the cash families)."""
    from backtest.core import regime_report as rr
    from backtest.core.stats import evidence_basis_counts
    if not sessions:
        return {"state": "UNAVAILABLE", "reason": "no tested session in the last run's trades", "families": {}}
    # the windows show no likely range: no bootstrap here (the long-run row keeps the gate's intervals)
    cache = {k: v for k, v in (gate_cache or {}).items() if k != "bootstrap"}
    limit = minimum or {"min_trades": 0, "min_sessions": 0}
    span = max(WINDOWS)
    starts = {w: sessions[-w] if len(sessions) >= w else sessions[0] for w in WINDOWS}

    def run(rows: list[dict], cf_rows: list[dict], since: str | None = None) -> dict:
        return rr.build(rows, cf_rows, rr.daily_regime, cache, limit, since=since)

    reports = {w: run(trades, cf if w == span else [], starts[w]) for w in WINDOWS}
    new_sessions = [s for s in sessions if previous and s > previous]
    since_prev = run(trades, [], new_sessions[0]) if new_sessions else None
    real = run([t for t in trades if t.get("layer") == "REAL_OPTION"], [])
    current = {w: _families(reports[w], rr.CURRENT) for w in WINDOWS}
    old = _families(reports[span], rr.OLD)
    prev = _families(since_prev, rr.CURRENT)
    reals = _families(real, rr.CURRENT, (REAL_OPTION,))
    decides = _families(reports[span], rr.CURRENT, tuple(deciding)) if deciding else {}
    # T-2756: what the deciding figure stands on (the monthly F&O list and the survivors-only universe counted apart)
    grouped_basis: dict[tuple, list[dict]] = defaultdict(list)
    for t in trades:
        if t["session"] >= starts[span] and rr.layer_key(t) in deciding:
            grouped_basis[(t["family"], t["side"])].append(t)
    families = {}
    for key in sorted(set().union(*current.values(), old, prev, reals)):
        kept, before = _figure(current[span].get(key, []), minimum), _figure(old.get(key, []), minimum)
        kept_n = (kept or {}).get("trades", 0)
        loss_filter = None
        if before and before["trades"] > kept_n:
            held = before["trades"] - kept_n
            kept_sum = ((kept or {}).get("expectancy_rs") or 0) * kept_n
            loss_filter = {"sessions": span, "kept": kept, "old_rule": before, "filtered_trades": held,
                           "filtered_expectancy_rs": (round((before["expectancy_rs"] * before["trades"] - kept_sum) / held, 4)
                                                      if before["expectancy_rs"] is not None else None)}
        families["|".join(key)] = {
            **{f"last_{w}": _figure(current[w].get(key, []), minimum) for w in WINDOWS},
            "since_previous_run": _figure(prev.get(key, []), minimum) if new_sessions else None,
            "loss_filter": loss_filter, "real_option": _figure(reals.get(key, []), minimum),
            "deciding": ({**got, "layer": "+".join(sorted({c["layer"] for c in decides[key]})),
                          "evidence_basis": evidence_basis_counts(grouped_basis.get(key, []))}
                         if (got := _figure(decides.get(key, []), minimum)) else None)}
    return {"state": "OK", "windows": {str(w): {"sessions": min(w, len(sessions)), "from_session": starts[w],
                                                  "to_session": sessions[-1]} for w in WINDOWS},
            "previous_run": {"covered_through": previous, "new_sessions": new_sessions},
            "minimum": minimum, "families": families,
            "basis": "The last run's trades of every layer, trade-weighted like the long-run figure, on the newest tested "
                     "sessions (development and holdout); the loss-filter effect compares the rule in force with the old "
                     "rule on the same sessions. Replay data, not live results."}


def read_recent_inputs(trades_path: Path, rejected_path: Path, previous: str | None) -> tuple[list, list, list]:
    """(trades, loss-filter counterfactuals, every tested session). Only rows from the oldest window start (or the first
    session after ``previous``) and real-option rows are parsed: the session is read from the line text first, so the
    10-year rows are never decoded."""
    from backtest.core import regime_report as rr
    with open(trades_path, encoding="utf-8") as handle:
        sessions = sorted({m.group(1) for line in handle if (m := _SESSION.search(line))})
    if not sessions:
        return [], [], []
    span = max(WINDOWS)
    first = min([sessions[-span] if len(sessions) >= span else sessions[0]]
                + [s for s in sessions if previous and s > previous][:1])
    trades = []
    with open(trades_path, encoding="utf-8") as handle:
        for line in handle:
            m = _SESSION.search(line)
            if m and (m.group(1) >= first or '"layer":"REAL_OPTION"' in line):
                row = json.loads(line)
                if rr.layer_key(row) in rr.LAYERS:   # T-3128: a row of another layer is never in a report: not held
                    trades.append(row)
    cf: list[dict] = []
    if rejected_path.is_file():
        # 30 Oct 00:50 live: decoding every 10-year loss-filter row pinned decisions at 3.95 of 4 GB; only the window's
        # rows are decoded now (the session read from the line text first, like the trades above). T-3128: each row is
        # cut to its counterfactual as it is read (its ``inputs``, ~4 KB a row, were held for the whole window)
        with open(rejected_path, encoding="utf-8") as handle:
            for line in handle:
                if rr.LOSS_FILTER not in line:
                    continue
                m = _SESSION.search(line)
                if m and m.group(1) >= first:
                    cf += [c for c in rr.counterfactuals([json.loads(line)]) if str(c.get("session") or "") >= first
                           and rr.layer_key(c) in rr.LAYERS]
    return trades, cf, sessions


def previous_covered(reader: Any, latest: dict | None) -> str | None:
    """``covered_through`` (the gate's one rule) of the COMPLETE run before ``latest``; None when there is none."""
    from backtest.core.live_verdict import covered_through
    if not latest or not latest.get("started_at") or not hasattr(reader, "connect"):
        return None
    with reader.connect() as conn:
        row = conn.execute("SELECT * FROM runs WHERE status = 'COMPLETE' AND started_at < ? "
                           "ORDER BY started_at DESC LIMIT 1", (latest["started_at"],)).fetchone()
    return covered_through(dict(row)) if row else None


def _recent_files() -> tuple[Path, Path, dict]:
    from backtest.core import data_root, load_config as backtest_config
    bt = backtest_config()
    root, data = data_root(bt), bt.get("data") or {}
    if root is None:
        raise FileNotFoundError("no replay data root")
    return (Path(root) / data.get("trades_file", "backtest/trades.jsonl"),
            Path(root) / data.get("rejected_candidates_file", "backtest/rejected_candidates.jsonl"),
            bt.get("gate_cache") or {})


def attach_recent(summary: dict, reader: Any = None, files: Callable[[], tuple[Path, Path, dict]] | None = None,
                  minimum: Callable[[], dict | None] | None = None,
                  deciding: Callable[[], tuple[str, ...]] | None = None) -> dict:
    """Adds ``recent`` to the summary and to each family row, and (T-2901) ``recent_only_families``; any failure is
    stated, never zero, never raised."""
    from config_cache import memo_by_stat
    from backtest.core import regime_report as rr
    try:
        trades_path, rejected_path, gate_cache = (files or _recent_files)()
        if not trades_path.is_file():
            raise FileNotFoundError(f"no trades file at {trades_path}")
        least = (minimum or rr.certification_minimum)()
        layer = tuple((deciding or rr.deciding_layers)())
        previous = previous_covered(reader, summary.get("run")) if reader is not None else None

        def compute() -> dict:
            trades, cf, sessions = read_recent_inputs(trades_path, rejected_path, previous)
            return recent_report(trades, cf, sessions, previous, gate_cache, least, layer)

        recent = memo_by_stat(("t2341_recent", str(trades_path), previous, json.dumps(least, sort_keys=True), layer),
                              [trades_path, rejected_path], compute)
    except Exception as exc:  # noqa: BLE001 - the long-run read stays; the recent rows say why they are missing
        log.warning("backtest_recent_unreadable error=%s", type(exc).__name__)
        recent = {"state": "UNAVAILABLE", "reason": f"recent sessions unreadable ({type(exc).__name__})", "families": {}}
    by_key = recent.get("families") or {}
    for row in summary.get("families") or []:
        row["recent"] = by_key.get(f"{row['family']}|{row['side']}")
    summary["recent"] = {k: v for k, v in recent.items() if k != "families"}
    summary["recent_only_families"] = recent_only_rows(summary.get("families") or [], recent)
    return summary


def recent_only_rows(rows: list[dict], recent: dict, horizon: Callable[[str, str], dict] | None = None) -> list[dict]:
    """T-2901 (owner proof rule 5 Nov 2026): a (family, side) the last run tested but with no long-run row. Since
    T-2735's point-in-time F&O list a stock session counts only from the first NFO catalogue snapshot (14 Oct 2026) and
    an index session has no volume for the INTRADAY rules (NO_VOLUME_HISTORY), so INTRADAY_BREAKOUT / _BREAKDOWN have
    trades only in the holdout sessions and no development cell: the Backtest page had no row for them and the proof
    rule (card_readiness.type_proof) read "no backtest of this type" although the backtest replays them with the live
    rule functions. T-2924: the cash families BREAKOUT / PULLBACK have the same hole (their stock sessions count only
    from the first NIFTY Total Market snapshot, mid-October 2026, T-2756: 1 Oct 2025 on the stored-daily universe) and get
    their row from the EQUITY|15minute layer. One row each from the deciding layer's last-60-session figure, labelled ``basis`` RECENT_ONLY with
    the certification minimum it is judged against; never certified (the holdout verdict needs development cells).
    Kept beside ``families`` (``recent_only_families``) so no reader takes it for a long-run figure. Pure."""
    from backtest import model_bound
    from backtest.core.manifest import go_live_switch
    from ideas.ideas.type_lifecycle import RECENT_ONLY
    if recent.get("state") != "OK":
        return []
    have = {(r.get("family"), r.get("side")) for r in rows}
    window = (recent.get("windows") or {}).get(str(max(WINDOWS))) or {}
    minimum = recent.get("minimum")
    out = []
    horizon = horizon or horizon_reader()   # T-2874: the row's own horizon, as the long-run rows
    for name, figures in sorted((recent.get("families") or {}).items()):
        family, side = name.split("|", 1)
        got = (figures or {}).get("deciding")
        if (family, side) in have or not got or not got.get("trades"):
            continue
        out.append({"family": family, "side": side, "basis": RECENT_ONLY, "layer": got["layer"],
                    "trades": got["trades"], "expectancy_rs": got["expectancy_rs"], "t1_rate": got["t1_rate"],
                    "sessions": got["sessions"], "enough": got["enough"], "minimum": minimum,
                    "evidence_basis": got.get("evidence_basis") or {},
                    "window": {"sessions": window.get("sessions"), "from_session": window.get("from_session"),
                               "to_session": window.get("to_session")},
                    "real_option": figures.get("real_option"), "horizon": horizon(family, side),
                    "certification": "NOT_CERTIFIED", "approval": None, "owner_go_live": go_live_switch(None),
                    # T-2997: a MODELLED deciding layer's figure is an upper bound of the recorded prices
                    "upper_bound": model_bound.upper_bound(str(got["layer"]).split("+")),
                    "text": (f"Recent sessions only: {got['trades']:,} modelled trades over {got['sessions'] or 0} "
                             f"sessions of the last {window.get('sessions') or max(WINDOWS)} tested (holdout, not "
                             "certified); no trade in the development sessions")})
    return out


def _store_file() -> Path | None:
    """The gate cache's SQLite file from backtest.yaml (None without a replay data root)."""
    from backtest.core import data_root, gate_store, load_config as backtest_config
    bt = backtest_config()
    root = data_root(bt)
    return gate_store.store_path(root, bt) if root is not None else None


def _open_store() -> tuple[Any, str]:
    from backtest.core import gate_store
    path = _store_file()
    if path is None or not path.is_file():
        return None, f"no backtest cache at {path or 'any configured data root'}"
    return gate_store.GateStore(path, read_only=True), gate_store.current_version()


def _report_file() -> Path | None:
    """T-2432: backtest/gate_report.json under the replay data root (validation.yaml backtest_gate.report_file)."""
    from backtest.core import data_root, load_config as backtest_config
    from backtest.splits import load_validation
    root = data_root(backtest_config())
    name = (load_validation().get("backtest_gate") or {}).get("report_file", "backtest/gate_report.json")
    return root / name if root is not None else None


def _closest(version: str | None) -> dict:
    """T-2432: the "closest to certified" list from the certification report against the configs now in force; any
    failure is stated, never an empty list (ideas/certification_distance.py)."""
    try:
        from ideas import certification_distance
        from shared.contracts.risk_rules import load_config as risk_config
        from backtest import model_bound
        from backtest.core import gate_rules
        from backtest.splits import load_validation
        path = _report_file()
        if path is None or not path.is_file():
            return {"state": "UNAVAILABLE", "reason": "no certification report found", "cells": []}
        risk, _ = risk_config()
        return certification_distance.closest(json.loads(path.read_text(encoding="utf-8")),
                                              risk.get("backtest_gate") or {}, load_validation(), version, gate_rules,
                                              model_bound.upper_bound)
    except Exception as exc:  # noqa: BLE001
        log.warning("certification_distance_unreadable error=%s", type(exc).__name__)
        return {"state": "UNAVAILABLE", "reason": f"certification report unreadable ({type(exc).__name__})", "cells": []}


def _page_build() -> dict:
    """The Backtest page's answer built from the store: the family table plus (T-2341) its recent windows."""
    opened: list = []

    def store() -> tuple[Any, str]:
        got = _open_store()
        opened.append(got[0])
        return got

    summary = build_summary(store)
    # T-2341: the recent windows come with this page read only (never with the submit check's build_summary)
    if summary.get("state") not in ("OK", "OLDER_VERSION"):
        return summary
    built = attach_recent(summary, opened[0] if opened else None)
    # T-2432: what each idea still misses for certification, from the certification run's own report (one read)
    built["closest_to_certified"] = _closest(summary.get("config_version"))
    # T-2447: the exit these figures judge (T-2421), in words from the one switch (live_verdict.judged_exit_words), so
    # the page names it next to every figure; the setting is part of the rule version, so it is kept with the answer
    from backtest.core.live_verdict import judged_exit_words
    built["judged_exit"] = judged_exit_words()
    return built


KEPT_STATES = ("OK", "OLDER_VERSION", "EMPTY")


class _NotKept(Exception):
    """A page answer that states a read failure: returned, never kept (the next read tries the store again)."""

    def __init__(self, summary: dict) -> None:
        super().__init__(summary.get("reason") or summary.get("state"))
        self.summary = summary


def _keepable(answer: dict) -> bool:
    """A page answer that may be kept: a stated read failure (here or in the recent rows) never is."""
    return answer.get("state") in KEPT_STATES and (answer.get("recent") or {}).get("state") != "UNAVAILABLE"


def _page_inputs() -> tuple[Path, str, list[Path]] | None:
    """(store file, rule version, the files the kept answer depends on), or None when the store or its version cannot
    be read (the uncached build then states the failure)."""
    from backtest.core import gate_store
    try:
        path = _store_file()
        version = gate_store.current_version() if path is not None and path.is_file() else None
    except Exception as exc:  # noqa: BLE001 - the uncached build states the failure
        log.warning("backtest_families_key_unreadable error=%s", type(exc).__name__)
        path = version = None
    if version is None:
        return None
    # The WAL counts while it holds pages: a read-only open of a checkpointed store creates an EMPTY one (no change)
    wal = path.with_name(path.name + "-wal")
    inputs = [path] + ([wal] if wal.is_file() and wal.stat().st_size > 0 else [])
    try:
        trades_path, rejected_path, _ = _recent_files()
        inputs += [trades_path, rejected_path]
    except Exception:  # noqa: BLE001 - attach_recent states this in the answer, which is then not kept
        pass
    try:   # T-2432: a new certification run rewrites this report; it is part of the kept answer's key
        report = _report_file()
        if report is not None:
            inputs.append(report)
    except Exception:  # noqa: BLE001 - the list states its own read failure
        pass
    return path, version, inputs


def _kept_page(path: Path, version: str, inputs: list[Path]) -> dict:
    """The page answer without its freshness line, kept per (store file, rule version) while no input file changes
    (config_cache.memo_by_stat), or the stated read failure (returned, never kept)."""
    from config_cache import memo_by_stat

    def compute() -> dict:
        built = _page_build()
        if not _keepable(built):
            raise _NotKept(built)
        return built
    try:
        kept = memo_by_stat(("t2362_families", str(path), version), inputs, compute)
    except _NotKept as failed:
        return failed.summary
    from ideas.ideas import type_lifecycle
    # T-2642 Part 8: the Desk's stage line reads these (T-2901: with the recent-only rows, through the one reader)
    type_lifecycle.remember_families(type_lifecycle.families_of(kept) or [])
    return kept


def _with_freshness(kept: dict) -> dict:
    from ideas import backtest_freshness
    try:
        freshness = backtest_freshness.current_cached()
    except Exception as exc:  # noqa: BLE001 - as build_summary: stated, never "current"
        freshness = {"state": "UNAVAILABLE", "stale": True, "message": f"freshness unknown ({type(exc).__name__})"}
    # T-2872: the one attempted-trial count and the yearly trial budget across studies (kept per ledger file stat)
    from backtest.trial_ledger import study_evidence_now
    return {**kept, "freshness": freshness, "study_evidence": study_evidence_now()}


def page_summary() -> dict:
    """T-2362 (perf probe 30 Oct 06:01 IST: 3.9 s against 500 ms): every read opened the gate store and rebuilt the
    family table, the by-regime splits, the example trades and the recent windows, although they change only when a
    backtest run (or an owner approval reference) writes the store, the night run rewrites its trades files, or a
    deploy changes the rule version. One answer is now kept per (store file, rule version) and rebuilt only when the
    store file or its WAL, or the trades / loss-filter files change size or mtime (config_cache.memo_by_stat, the one
    stat memo). The freshness line is read per request (its own one-minute cache): it moves with the clock, not the
    store. A read failure (UNAVAILABLE, here or in the recent rows) is returned and never kept."""
    key = _page_inputs()
    if key is None:
        return _page_build()
    kept = _kept_page(*key)
    return _with_freshness(kept) if _keepable(kept) else kept


def build_router() -> APIRouter:
    """The owner go-live button and its press record. T-3273: the page's families read is the prepared Backtest view
    (ideas/backtest_view.py GET /api/ideas/backtest/view/families), which reads :func:`kept_page_summary`."""
    router = APIRouter()

    # T-2873: the owner go-live button. Writes are behind the service token (app-wide guard, T-1190) and the web
    # proxy's owner marker (from_this_pc, T-1768); the press list is an owner-only read (front-door-routes.json private)
    @router.post(GO_LIVE_PATH + "/{family}/{side}")
    async def backtest_go_live(request: Request, family: str = PathParam(..., pattern=r"^[A-Z0-9_]{1,40}$"),
                               side: str = PathParam(..., pattern=r"^[A-Z]{2,4}$"), body: dict | None = Body(None)):
        from shared.observability.service_token import VIEW_ONLY_REFUSAL, from_this_pc
        if not from_this_pc(request.headers):
            raise HTTPException(403, VIEW_ONLY_REFUSAL)
        body = body or {}
        if body.get("confirm") is not True:
            raise HTTPException(400, "Confirm the go-live change first")
        login = str(request.headers.get("tailscale-user-login") or "").strip()
        who = f"owner via Tailscale {login}" if login else "owner on this PC"
        from backtest.core.go_live import Refused
        try:
            return await asyncio.to_thread(go_live_press, family, side, str(body.get("action") or ""), who)
        except Refused as exc:
            raise HTTPException(409, str(exc)) from exc

    @router.get(GO_LIVE_PATH + "/presses")
    async def backtest_go_live_presses():
        return await asyncio.to_thread(go_live_presses)

    return router


GO_LIVE_PATH = "/api/ideas/backtest/go-live"


def _go_live_context():
    """(writable gate store, deciding layers, rules version, certification ledger) of the live cache, by the CLI's own
    readers (backtest.core.approvals). Refused when there is no cache."""
    from backtest.core import data_root, gate_store, go_live, load_config as backtest_config
    from backtest.core.approvals import ledger_path
    from shared.contracts.risk_rules import load_config as risk_config
    path = _store_file()
    if path is None or not path.is_file():
        raise go_live.Refused(f"no backtest cache at {path or 'any configured data root'}")
    store = gate_store.GateStore(path)
    store.initialize()   # adds the go_live_presses table to an older cache (CREATE IF NOT EXISTS)
    layers = ((risk_config()[0].get("backtest_gate") or {}).get("layers") or {}).values()
    return store, list(layers), gate_store.current_version(), ledger_path(data_root(backtest_config()))


def go_live_press(family: str, side: str, action: str, who: str) -> dict:
    """T-2873: one owner press on the live gate cache (backtest.core.go_live.press)."""
    from backtest.core import go_live
    store, layers, version, ledger = _go_live_context()
    return go_live.press(store, layers, family, side, action, who, version, ledger)


def go_live_presses() -> dict:
    """T-2873: the newest presses (the audit rows), owner only at the front door; read only (a read never writes the
    cache: an older cache without the table answers no presses)."""
    try:
        store, _version = _open_store()
        if store is None:
            return {"state": "UNAVAILABLE", "reason": _version, "presses": []}
        return {"state": "OK", "presses": store.go_live_presses()}
    except Exception as exc:  # noqa: BLE001 - stated, never an empty "no presses"
        log.warning("backtest_go_live_presses_unreadable error=%s", type(exc).__name__)
        return {"state": "UNAVAILABLE", "reason": f"backtest cache unreadable ({type(exc).__name__})", "presses": []}


def _families_kept():
    import math
    import time

    from ideas.read_flights import KeptAnswers
    return KeptAnswers(time.monotonic, math.inf, math.inf, max_queries=4, keepable=_keepable,
                       on_error=lambda exc: log.warning("backtest_families_rebuild_failed error=%s", type(exc).__name__))


FAMILIES_KEPT = _families_kept()   # the ONE kept page answer of the process (the Backtest page and the stages read)


async def kept_page_summary(disk=None) -> dict:
    """page_summary through FAMILIES_KEPT (see build_router): a read after a store write is answered at once from the
    kept answer (``rebuilding: true``) while one background build replaces it. Owner 5 Nov 2026 (slow list: Stages
    1.6 s, p50 40 ms): GET /idea-types/stages read page_summary directly, so every read after a gate-store / WAL /
    trades-file change waited for the full 3-5 s rebuild the Backtest page's own read already avoids."""
    from config_cache import _stats

    def key_and_stamp():
        key = _page_inputs()
        return key, (_stats(key[2]) if key is not None else None)
    key, stamp = await asyncio.to_thread(key_and_stamp)
    if key is None:
        return await asyncio.to_thread(_page_build)
    path, version, inputs = key
    # DB audit 17 Nov 2026 (``disk``: ideas.kept_on_disk): a new process takes the answer the same code build kept for
    # these exact inputs (the same files at the same size and mtime), so its first read is not the 3-5 s build
    disk_key = [str(path), version, repr(stamp)]
    if disk is not None and FAMILIES_KEPT.peek((str(path), version), None, stamp) is None:
        got = await asyncio.to_thread(disk.load, "page-summary", disk_key)
        if got is not None:
            FAMILIES_KEPT.seed((str(path), version), None, stamp, got[0])
    how, answer = await FAMILIES_KEPT.read((str(path), version), None, stamp,
                                           lambda: asyncio.to_thread(_kept_page, path, version, inputs))
    if how == "built" and disk is not None and _keepable(answer):
        await asyncio.to_thread(disk.save, "page-summary", answer, disk_key)
    if not _keepable(answer):
        return answer
    body = await asyncio.to_thread(_with_freshness, answer)
    return {**body, "rebuilding": True} if how == "stale" else body
