"""T-830 honest scoring of the paper ledger (ideas/paper_ledger.py). PAPER / SIMULATED, decision support only.

Per family x rule version x backtest-gate verdict (and per validation split): n decided, T1-before-stop hits, the
Wilson interval of the hit rate, the no-skill and after-costs break-even rate for the cell's median geometry, and the
expectancy in R after costs (config/costs.yaml) with a session-clustered bootstrap interval, plus the worst day.

Every statistic comes from the one reporting baseline (backtest/baseline.py): the same Wilson interval, the same
break-even formulas, the same bootstrap and the same minimum sample, validation.yaml ``reporting.min_n``. Below that
minimum a cell is INSUFFICIENT_SAMPLE: its counts are shown, its rate, interval and expectancy are not (no new
threshold). Samples are never pooled across rule versions or gate verdicts. Only LIVE rows count; REPLAY / SIMULATED /
DEMO rows are reported as excluded. Sessions are split chronologically (backtest/splits.embargoed_split): development
and holdout cells are separate. Holm adjustment applies when variants are compared (T-831 REPLAY variants); the live
ledger holds one variant per cell, so none is applied and the response says so.

T-831 REPLAY (ideas/paper_replay.py): candidate rule versions replayed over recorded sessions live in their own
table of the same ledger file and are scored only by ``score_replay`` (the same score_cell per cell, Holm across the
candidates scored together). ``score`` never sees them; the API's default stays LIVE (kind=REPLAY asks for them).

Nothing here approves, sizes or executes anything; AI never reads it as a verdict. Refinement of a rule happens only
through pre-registered variants and the existing promote / backtest gate, approved by the user.
"""
from __future__ import annotations

import json
from datetime import date
from functools import lru_cache
from pathlib import Path
from statistics import median

from ideas import reward_risk
from ideas.paper_ledger import DECIDED, LABEL, LIVE, NOTE, SCHEMA_VERSION, PaperLedger

INSUFFICIENT = "INSUFFICIENT_SAMPLE"
OK = "OK"
MULTIPLE_COMPARISONS = ("Holm adjustment applies only when candidate variants are compared (T-831 REPLAY); the live "
                        "ledger has one variant per cell, so none is applied.")
CELL_KEYS = ("family", "rule_version", "gate_verdict", "split")


def _settings() -> dict:
    from backtest.baseline import settings
    return settings()


_CORE = Path(__file__).resolve().parents[1]
_LOTS_FILE = _CORE / "backtest" / "data" / "fo_lots.json"
_INSTRUMENTS_FILE = _CORE / "config" / "instruments.yaml"


def _lots_file() -> "object":
    """The dated NSE lots file as a FoLots, parsed once per file state (T-4260: it is 1 MB; the lookup per underlying parsed it
    again, 223 times for one GET /api/ideas/paper-capital, 12 s)."""
    from backtest.core.data import FoLots
    from config_cache import memo_by_stat
    return memo_by_stat("paper_scores.fo_lots", [_LOTS_FILE],
                        lambda: FoLots(json.loads(_LOTS_FILE.read_text(encoding="utf-8"))))


def _instrument_lots() -> dict[str, int]:
    """{name: lot} of the instrument table by every name it knows an index by, read once per file state (the first row wins)."""
    import yaml
    from config_cache import memo_by_stat

    def read() -> dict[str, int]:
        out: dict[str, int] = {}
        for row in (yaml.safe_load(_INSTRUMENTS_FILE.read_text(encoding="utf-8")) or {}).get("instruments") or []:
            if row.get("lot_size"):
                for name in (row.get("instrument_id"), row.get("option_root"), row.get("kite_option_name")):
                    if name is not None:
                        out.setdefault(str(name), int(row["lot_size"]))
        return out
    return memo_by_stat("paper_scores.instrument_lots", [_INSTRUMENTS_FILE], read)


def catalogue_lot(symbol: str, session: str | None) -> tuple[int | None, str | None]:
    """The lot of ``symbol`` in the dated NSE lots file (stocks, backtest/data/fo_lots.json) or the instrument table
    (indices, config/instruments.yaml, which may be stale: labelled). Never raises: (None, None) when unknown."""
    try:
        # the instrument table is read as its file (not through ideas.instruments: that module reaches the market
        # client, and this one is on the engine path through my_strategies); T-4260: each file parsed once per file state
        lot = _instrument_lots().get(str(symbol))
        if lot:
            return lot, "instrument table (config, may be stale)"
        day = date.fromisoformat(str(session))
        found = _lots_file().lot(str(symbol), day, day)
        return (found[0], f"NSE F&O bhavcopy lot file ({found[1].lower()})") if found else (None, None)
    except Exception:   # a lookup that cannot run is a missing cross-check, never a failed read
        return None, None


def split_of(sessions: list[str]) -> tuple[dict[str, str], dict]:
    """({session: development | embargo | holdout}, split block) from backtest.splits (validation.yaml)."""
    from backtest.splits import embargoed_split
    split = embargoed_split(sessions)
    where = {s: name for name in ("development", "embargo", "holdout") for s in split[name]}
    return where, {k: split[k] for k in ("rule", "development", "embargo", "holdout", "holdout_fraction",
                                          "embargo_sessions")}


def score_cell(rows: list[dict], cfg: dict | None = None) -> dict:
    """The honest block for one cell's LIVE rows."""
    from backtest.baseline import (break_even_rate, break_even_rate_after_costs, expectancy_interval,
                                     wilson_interval)
    cfg = cfg or _settings()
    min_n = int(cfg["min_n"])
    decided = [r for r in rows if r["outcome"] in DECIDED]
    hits = sum(r["outcome"] == "T1_BEFORE_STOP" for r in decided)
    n = len(decided)
    # T-1522: the one helper; T1 by definition (a hit here is T1 before the stop, so the no-skill rate needs the T1 R)
    rr = [v for v in (reward_risk.value(r.get("card_entry"), r.get("stop"), [r.get("target_1")], "t1")
                      for r in decided if r.get("risk_points")) if v is not None]
    priced = priced_rows(rows)
    cost_r = [(r["gross_r"] - r["net_r"]) for r in priced if r.get("gross_r") is not None]
    days: dict[str, float] = {}
    for r in priced:
        days[r["session"]] = days.get(r["session"], 0.0) + float(r["net_r"])
    sufficient = n >= min_n
    rr_med = median(rr) if rr else None
    cost_med = median(cost_r) if cost_r else None
    block = {"status": OK if sufficient else INSUFFICIENT, "n": n, "min_n": min_n, "hits": hits,
             "stops": sum(r["outcome"] == "STOP_FIRST" for r in decided),
             "expired": sum(r["outcome"] == "EXPIRED" for r in decided),
             "open": sum(r["status"] == "OPEN" for r in rows), "entered": len(rows),
             "sessions": len({r["session"] for r in rows}),
             "reward_risk_median": round(rr_med, 3) if rr_med is not None else None, "reward_risk_basis": "t1",
             "no_skill_rate": break_even_rate(rr_med),
             "break_even_after_costs": break_even_rate_after_costs(rr_med, cost_med),
             "hit_rate": None, "hit_rate_ci": None, "ci_level": cfg["ci_level"],
             "expectancy_r": {"n": len(priced), "mean": None, "ci": None, "resampled": None},
             "worst_day_r": None, "fill_basis": _count(rows, "entry_fill_basis"),
             "exit_basis": _count([r for r in rows if r["status"] == "CLOSED"], "exit_fill_basis")}
    if not sufficient:
        block["note"] = f"INSUFFICIENT SAMPLE: n={n} decided, minimum {min_n} (validation.yaml reporting.min_n); no rate shown"
        return block
    block["hit_rate"] = round(hits / n, 4)
    block["hit_rate_ci"] = wilson_interval(hits, n, cfg["ci_level"])
    if priced:
        exp = expectancy_interval([float(r["net_r"]) for r in priced], [r["session"] for r in priced],
                                  int(cfg["bootstrap_samples"]), float(cfg["ci_level"]), int(cfg["bootstrap_seed"]))
        block["expectancy_r"] = {"n": exp["n"], "mean": exp["mean"], "ci": exp["ci"], "resampled": exp.get("resampled")}
        worst = min(days.items(), key=lambda kv: (kv[1], kv[0]))
        block["worst_day_r"] = {"session": worst[0], "net_r": round(worst[1], 4)}
    block["note"] = None
    return block


def rate_differences(pairs: dict, cfg: dict | None = None) -> dict:
    """Owner 5 Nov 2026: do two score_cell blocks' target-1-first rates differ? ``pairs`` = {key: (cell a, cell b)};
    only pairs with both cells OK (n >= min_n) are tested: a pooled two-proportion test each, Holm across the tested
    pairs at alpha = 1 - ci_level. -> {key: {"p", "p_adjusted", "differs", "diff_pts" (a - b, points)}}; untested
    keys are absent."""
    from backtest.baseline import holm, two_proportion_p
    cfg = cfg or _settings()
    alpha = round(1.0 - float(cfg.get("ci_level", 0.95)), 6)
    pvals = {k: (two_proportion_p(a["hits"], a["n"], b["hits"], b["n"]) if a.get("status") == OK and b.get("status") == OK
                 else None) for k, (a, b) in pairs.items()}
    out = {}
    for k, (adjusted, rejected) in holm(pvals, alpha).items():
        a, b = pairs[k]
        out[k] = {"p": pvals[k], "p_adjusted": adjusted, "differs": rejected,
                  "diff_pts": round((a["hit_rate"] - b["hit_rate"]) * 100, 1)}
    return {"alpha": alpha, "tested": len(out), "pairs": out}


def priced_rows(rows: list[dict]) -> list[dict]:
    """The ledger's priced rows: CLOSED with an after-costs result (the one definition: score_cell, type_records)."""
    return [r for r in rows if r["status"] == "CLOSED" and r.get("net_r") is not None]


TYPE_KEYS = ("family", "side", "kind")


def type_key(family, side, kind) -> tuple[str, str, str]:
    """An idea type as the ledger keys it: family, side (BUY when absent, as paper_row) and segment kind."""
    return (str(family or "UNKNOWN"), str(side or "BUY").upper(), str(kind or "").upper())


def proof_provenance(row: dict):
    """T-2642 Part 8: the vocabulary member of one ledger row (shared.contracts.provenance, context paper) from the ONE
    record rule (provenance.record_label, as ideas/outcome_records: an option without a recorded quote fill is MODELLED)."""
    from shared.contracts import provenance
    return provenance.of(provenance.record_label(row, row, None), "paper")


def type_records(rows: list[dict]) -> dict[tuple[str, str, str], dict]:
    """T-2688: {(family, side, kind): {n, mean_net_rupees, mean_net_r, sessions}} over the LIVE priced rows of the
    ledger: n priced paper ideas, their mean net rupees per lot after costs (the ledger's own net_rupees_1_lot) and, on
    the SAME rows, their mean net R after costs (the ledger's net_r; T-2878: the owner's proof rule needs both
    positive). T-2766 (owner decision 6 Nov 2026): ``sessions`` {session: [net rupees of each idea]} of the same rows,
    for the proof rule's trading-day checks and its session-clustered bootstrap (clustered_lower_bound). No outcome is
    recomputed. T-2642 Part 8: only a LIVE-DATA PAPER OUTCOME counts as proof; a MODELLED row (an option filled without
    a recorded quote), a replay or a test row never does."""
    from shared.contracts.provenance import counts_as_paper_proof
    groups: dict[tuple[str, str, str], list[tuple[float, float, str]]] = {}
    for r in priced_rows([r for r in rows if r["provenance"] == LIVE and counts_as_paper_proof(proof_provenance(r))]):
        if r.get("net_rupees_1_lot") is None:
            continue
        groups.setdefault(type_key(r.get("family"), r.get("side"), r.get("kind")), []).append(
            (float(r["net_rupees_1_lot"]), float(r["net_r"]), str(r.get("session") or "")))
    out = {}
    for key, trios in groups.items():
        sessions: dict[str, list[float]] = {}
        for rupees, _r, session in trios:
            sessions.setdefault(session, []).append(rupees)
        out[key] = {"n": len(trios), "mean_net_rupees": round(sum(t[0] for t in trios) / len(trios), 2),
                    "mean_net_r": round(sum(t[1] for t in trios) / len(trios), 4),
                    "sessions": {s: sessions[s] for s in sorted(sessions)}}
    return out


def clustered_lower_bound(sessions: dict, samples: int, ci_level: float, seed: int) -> float | None:
    """T-2766 (owner decision 6 Nov 2026): the lower end of the session-clustered bootstrap interval (two-sided
    ``ci_level``) of the mean net rupees per idea after costs: whole sessions are resampled, never single ideas (the
    ideas of one session move together), with a fixed seed (the one bootstrap, backtest/baseline.expectancy_interval).
    ``sessions``: a type record's {session: [net rupees]}. None when fewer than two ideas or two sessions (no
    interval). Kept per input, so a Desk refresh does not resample again."""
    groups = tuple((str(s), tuple(float(v) for v in vals)) for s, vals in sorted((sessions or {}).items()) if vals)
    return _clustered_lower_bound(groups, int(samples), float(ci_level), int(seed))


@lru_cache(maxsize=1024)
def _clustered_lower_bound(groups: tuple, samples: int, ci_level: float, seed: int) -> float | None:
    from backtest.baseline import expectancy_interval
    if len(groups) < 2:
        return None
    values = [v for _s, vals in groups for v in vals]
    labels = [s for s, vals in groups for _v in vals]
    ci = expectancy_interval(values, labels, samples, ci_level, seed).get("ci")
    return None if ci is None else round(float(ci[0]), 2)


def reporting_settings(validation: dict | None = None) -> dict:
    """validation.yaml ``reporting`` over its documented defaults, the one reader (backtest.baseline.settings)."""
    return {**_settings(), **(validation or {})}


def session_interval(values: list[float], sessions: list[str], cfg: dict) -> tuple[float, float] | None:
    """The session-clustered bootstrap interval (cfg: reporting ci_level, bootstrap_samples, bootstrap_seed; whole sessions
    resampled) of the mean of ``values``; None below two values (the one bootstrap, backtest/baseline.expectancy_interval)."""
    from backtest.baseline import expectancy_interval
    ci = expectancy_interval(values, sessions, int(cfg["bootstrap_samples"]), float(cfg["ci_level"]),
                             int(cfg["bootstrap_seed"])).get("ci")
    return (float(ci[0]), float(ci[1])) if ci else None


_TYPE_CACHE: dict = {}


def type_records_of(ledger: PaperLedger) -> dict[tuple[str, str, str], dict]:
    """type_records of the built ledger, read once per ledger build (key: the runs table's count and newest built_at).
    Raises FileNotFoundError when the ledger has not been built, sqlite3.Error when it cannot be read: the caller fails
    closed. Read only."""
    if not ledger.exists():
        raise FileNotFoundError(str(ledger.database_path))
    with ledger.read() as conn:
        built = tuple(conn.execute("SELECT COUNT(*), MAX(built_at) FROM paper_ledger_runs").fetchone())
        key = (str(ledger.database_path), built)
        if _TYPE_CACHE.get("key") == key:
            return _TYPE_CACHE["records"]
        rows = [dict(r) for r in conn.execute(
            "SELECT provenance, status, session, family, side, kind, entry_fill_basis, net_r, net_rupees_1_lot "
            "FROM paper_ledger "
            "WHERE provenance=? AND status='CLOSED'", (LIVE,))]
    records = type_records(rows)
    _TYPE_CACHE.update(key=key, records=records)
    return records


def _count(rows: list[dict], key: str) -> dict:
    out: dict[str, int] = {}
    for r in rows:
        name = str(r.get(key) or "NONE")
        out[name] = out.get(name, 0) + 1
    return dict(sorted(out.items()))


REFUSED_PAPER = "REFUSED_PAPER"   # = session_outcomes.REFUSED_PAPER


def refused_summary(rows: list[dict]) -> dict:
    """T-4012: what the lane's REFUSED setups did as paper trades, per refusing check (spread, oi, depth, price, ...): rows,
    closed, target 1 first, stop first, and the closed rows' mean net R and net rupees per lot after costs (a descriptive
    count, never a grade: it answers "did the refusal block winners?" once the sample is large enough, min_n)."""
    out: dict[str, dict] = {}
    for r in rows:
        if r.get("provenance") != REFUSED_PAPER:
            continue
        cell = out.setdefault(str(r.get("refused_check") or "UNKNOWN"),
                              {"rows": 0, "closed": 0, "t1_before_stop": 0, "stop_first": 0, "net_r": [], "net_rupees": []})
        cell["rows"] += 1
        cell["closed"] += r.get("status") == "CLOSED"
        cell["t1_before_stop"] += r.get("outcome") == "T1_BEFORE_STOP"
        cell["stop_first"] += r.get("outcome") == "STOP_FIRST"
        for key, name in (("net_r", "net_r"), ("net_rupees_1_lot", "net_rupees")):
            if r.get("status") == "CLOSED" and r.get(key) is not None:
                cell[name].append(float(r[key]))
    for cell in out.values():
        r, m = cell.pop("net_r"), cell.pop("net_rupees")
        cell.update(priced=len(r), mean_net_r=round(sum(r) / len(r), 3) if r else None,
                    net_rupees_1_lot=round(sum(m), 2) if m else None)
    return {"label": "Refused (paper): setups the options lane refused, scored as paper; in no live total",
            "by_check": dict(sorted(out.items()))}


def score(rows: list[dict], cfg: dict | None = None) -> dict:
    """Cells over the LIVE rows of the ledger (any rows: dicts with the paper_ledger columns)."""
    cfg = cfg or _settings()
    live = [r for r in rows if r["provenance"] == LIVE]
    excluded = _count([r for r in rows if r["provenance"] != LIVE], "provenance")
    where, split = split_of(sorted({r["session"] for r in live}))
    groups: dict[tuple, list[dict]] = {}
    for r in live:
        key = (r["family"], r["rule_version"], r["gate_verdict"], where.get(r["session"], "development"))
        groups.setdefault(key, []).append(r)
    cells = [{**dict(zip(CELL_KEYS, key)), **score_cell(group, cfg)} for key, group in sorted(groups.items())]
    # owner 11 Dec 2026 ("why does it still say too few to judge"): the cells cut one idea type by rule version, check and
    # period; ``families`` is the same scorer over ALL its live rows together (rule changes mixed, said on screen)
    by_family: dict[str, list[dict]] = {}
    for r in live:
        by_family.setdefault(r["family"], []).append(r)
    return {"cells": cells, "families": [{"family": f, **score_cell(g, cfg)} for f, g in sorted(by_family.items())],
            "split": split, "excluded_non_live": excluded, "live_rows": len(live),
            "refused_paper": refused_summary(rows),
            "min_n": int(cfg["min_n"]), "min_n_source": "config/validation.yaml reporting.min_n",
            "multiple_comparisons": MULTIPLE_COMPARISONS}


HOLM_ALPHA = 0.05
REPLAY_KEYS = ("rule_version_id", "family", "source_rule_version", "gate_verdict", "split")
REPLAY_MULTIPLE_COMPARISONS = (
    "Holm step-down (alpha 0.05) across the candidate rule versions scored together, within each family x source "
    "rule version x gate verdict x split; 'current' is the comparison, not a candidate. Test per cell: one-sided "
    "session-clustered bootstrap p of 'net expectancy <= 0' (backtest/baseline.expectancy_p_value, same resamples "
    "as the interval). A cell below min_n is not tested.")


def score_replay(rows: list[dict], cfg: dict | None = None, baseline: str = "current") -> dict:
    """T-831: cells over the ADMITTED REPLAY rows (ideas/paper_replay.py), per candidate rule version x family x
    source rule version x gate verdict x split, each with score_cell's block; Holm across the candidates; plus a
    descriptive total per candidate (counts and sums, no statistic). LIVE rows are never read here."""
    from backtest.baseline import expectancy_p_value, holm
    cfg = cfg or _settings()
    replay = [r for r in rows if r.get("provenance") == "REPLAY" and r.get("basis") == "REPLAY"]
    admitted = [r for r in replay if r.get("admitted")]
    where, split = split_of(sorted({r["session"] for r in replay}))
    groups: dict[tuple, list[dict]] = {}
    for r in admitted:
        key = (r["rule_version_id"], r["family"], r["source_rule_version"], r["gate_verdict"],
               where.get(r["session"], "development"))
        groups.setdefault(key, []).append(r)
    cells = []
    for key, group in sorted(groups.items()):
        cell = {**dict(zip(REPLAY_KEYS, key)), "rule_version": group[0]["rule_version"], **score_cell(group, cfg)}
        priced = [g for g in group if g["status"] == "CLOSED" and g.get("net_r") is not None]
        cell["p_expectancy_le_0"] = (expectancy_p_value([float(g["net_r"]) for g in priced], [g["session"] for g in priced],
                                                        int(cfg["bootstrap_samples"]), int(cfg["bootstrap_seed"]))
                                     if cell["status"] == OK else None)
        cell["holm_p"] = cell["holm_rejected"] = None
        cells.append(cell)
    families: dict[tuple, dict] = {}
    for cell in cells:
        if cell["rule_version_id"] != baseline:
            families.setdefault(tuple(cell[k] for k in REPLAY_KEYS[1:]), {})[cell["rule_version_id"]] = cell
    for members in families.values():
        adjusted = holm({cid: c["p_expectancy_le_0"] for cid, c in members.items()}, HOLM_ALPHA)
        for cid, (p_adj, rejected) in adjusted.items():
            members[cid]["holm_p"], members[cid]["holm_rejected"] = p_adj, rejected
        for c in members.values():
            c["holm_m"] = sum(1 for m in members.values() if m["p_expectancy_le_0"] is not None)
    return {"cells": cells, "split": split, "totals": replay_totals(replay, baseline), "min_n": int(cfg["min_n"]),
            "min_n_source": "config/validation.yaml reporting.min_n", "holm_alpha": HOLM_ALPHA,
            "multiple_comparisons": REPLAY_MULTIPLE_COMPARISONS}


def replay_totals(replay: list[dict], baseline: str = "current") -> list[dict]:
    """DESCRIPTIVE per candidate (all families together, no rate, no test): entered / not entered, decided, T1 before
    stop, stop first, net R and net rupees (1 lot, priced rows only) and the difference to ``baseline``."""
    out = {}
    for cid in sorted({r["rule_version_id"] for r in replay}):
        mine = [r for r in replay if r["rule_version_id"] == cid]
        kept = [r for r in mine if r["admitted"]]
        priced = [r for r in kept if r["status"] == "CLOSED" and r.get("net_r") is not None]
        rupees = [r for r in kept if r.get("net_rupees_1_lot") is not None]
        out[cid] = {"rule_version_id": cid, "replayed": len(mine), "entered": len(kept), "not_entered": len(mine) - len(kept),
                    "decided": sum(r["outcome"] in DECIDED for r in kept),
                    "t1_before_stop": sum(r["outcome"] == "T1_BEFORE_STOP" for r in kept),
                    "stop_first": sum(r["outcome"] == "STOP_FIRST" for r in kept),
                    "expired": sum(r["outcome"] == "EXPIRED" for r in kept), "open": sum(r["status"] == "OPEN" for r in kept),
                    "priced": len(priced), "net_r": round(sum(float(r["net_r"]) for r in priced), 4),
                    "net_rupees_1_lot": round(sum(float(r["net_rupees_1_lot"]) for r in rupees), 2),
                    "sessions": sorted({r["session"] for r in mine}), "fill_basis": _count(kept, "entry_fill_basis"),
                    "exit_basis": _count([r for r in kept if r["status"] == "CLOSED"], "exit_fill_basis"),
                    "not_entered_reasons": _count([{"r": r["replay_reason"].split(":")[0]} for r in mine
                                                   if not r["admitted"]], "r"),
                    "label": "DESCRIPTIVE (no rate, no test; families pooled only in this total)"}
    base = out.get(baseline)
    for total in out.values():
        total["vs_current"] = None if base is None else {
            "net_r": round(total["net_r"] - base["net_r"], 4),
            "net_rupees_1_lot": round(total["net_rupees_1_lot"] - base["net_rupees_1_lot"], 2),
            "entered": total["entered"] - base["entered"]}
    return list(out.values())


def _replay_rows(conn, ids: list[str] | None = None, sessions: list[str] | None = None) -> list[dict]:
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='paper_replay'").fetchone():
        return []
    rows = [dict(r) for r in conn.execute("SELECT * FROM paper_replay ORDER BY session, entry_at, rule_version_id, idea_id")]
    return [r for r in rows if (ids is None or r["rule_version_id"] in ids)
            and (sessions is None or r["session"] in sessions)]


def _replay_envelope(**body) -> dict:
    from ideas.paper_replay import LABEL as REPLAY_LABEL, NOTE as REPLAY_NOTE
    return {"schema": SCHEMA_VERSION, "label": REPLAY_LABEL, "basis": "REPLAY", "kind": "REPLAY", "simulated": True,
            "decision_support_only": True, "orders": "none: the paper ledger never places, modifies or cancels an order",
            "live_rule_change": "none: a REPLAY score never changes a live rule; the owner decides from it",
            "note": REPLAY_NOTE, **body}


def replay_scores_view(ledger: PaperLedger, ids: list[str] | None = None, sessions: list[str] | None = None) -> dict:
    """GET body (kind=REPLAY) and the CLI's report. Read only (never creates the ledger file or table)."""
    if not ledger.exists():
        return _replay_envelope(status="UNAVAILABLE", reason="the paper ledger has not been built yet")
    with ledger.read() as conn:
        rows = _replay_rows(conn, ids, sessions)
    if not rows:
        return _replay_envelope(status="UNAVAILABLE", reason="no REPLAY run stored (python -m ideas.paper_replay)")
    return _replay_envelope(status="OK", rule_versions=sorted({r["rule_version_id"] for r in rows}),
                            sessions=sorted({r["session"] for r in rows}), **score_replay(rows))


def _rows(conn, session: str | None = None) -> list[dict]:
    sql = "SELECT * FROM paper_ledger" + (" WHERE session=?" if session else "") + " ORDER BY session, entry_at, idea_id"
    return [dict(r) for r in conn.execute(sql, (session,) if session else ())]


def _envelope(**body) -> dict:
    return {"schema": SCHEMA_VERSION, "label": LABEL, "basis": "PAPER", "simulated": True, "decision_support_only": True,
            "orders": "none: the paper ledger never places, modifies or cancels an order", "note": NOTE, **body}


def unavailable(reason: str) -> dict:
    return _envelope(status="UNAVAILABLE", reason=reason)


RECENT_WEEKS = 4   # Backtest > Paper's KPI span (display only): MarketMind's own LIVE paper ideas of the last 4 weeks


def recent(rows: list[dict], since: str, weeks: int = RECENT_WEEKS) -> dict:
    """MarketMind's own LIVE paper ideas from ``since`` (an IST session date): calls, entered, priced, the net rupees
    for 1 lot after costs and the one score_cell block of the entered rows (the same scorer, the same minimum)."""
    live = [r for r in rows if r["provenance"] == LIVE and r["session"] >= since]
    entered = [r for r in live if r.get("entry_fill") is not None or r.get("outcome") in DECIDED]
    net = [float(r["net_rupees_1_lot"]) for r in entered if r.get("net_rupees_1_lot") is not None]
    return {"weeks": weeks, "since": since, "calls": len(live), "entered": len(entered), "priced": len(net),
            "net_rupees_1_lot_total": round(sum(net), 2) if net else None,
            "score": score_cell(entered) if entered else None}


def scores_view(ledger: PaperLedger) -> dict:
    """GET body: every cell's honest block, plus ``recent`` (MarketMind's own LIVE paper ideas of the last
    RECENT_WEEKS weeks). Read only (never creates the ledger file)."""
    from datetime import timedelta

    from ideas import clock as clk
    if not ledger.exists():
        return unavailable("the paper ledger has not been built yet (nightly batch job paper_ledger)")
    with ledger.read() as conn:
        rows = _rows(conn)
        runs = [dict(r) for r in conn.execute("SELECT session, built_at, rows, live_rows, open_rows FROM paper_ledger_runs"
                                              " ORDER BY session")]
    since = (clk.today() - timedelta(days=7 * RECENT_WEEKS)).isoformat()
    return _envelope(status="OK", sessions=[r["session"] for r in runs], runs=runs, recent=recent(rows, since),
                     **score(rows))


def replay_session_view(ledger: PaperLedger, session: str) -> dict:
    """GET body (kind=REPLAY): every candidate's REPLAY rows of one source session. Read only."""
    if not ledger.exists():
        return _replay_envelope(status="UNAVAILABLE", session=session, reason="the paper ledger has not been built yet",
                                items=[])
    with ledger.read() as conn:
        rows = _replay_rows(conn, sessions=[session])
    import json
    for r in rows:
        r["targets"] = json.loads(r.pop("targets_json") or "[]")
        r["levels_valid"], r["admitted"] = bool(r["levels_valid"]), bool(r["admitted"])
    return _replay_envelope(status="OK" if rows else "UNAVAILABLE", session=session, items=rows,
                            **({} if rows else {"reason": "no REPLAY run for this session"}))


def session_view(ledger: PaperLedger, session: str) -> dict:
    """GET body: the ledger rows of one session (LIVE and non-LIVE, each with its provenance). Read only."""
    if not ledger.exists():
        return unavailable("the paper ledger has not been built yet (nightly batch job paper_ledger)")
    from ideas.paper_ledger import REMOVED, revision_note, session_revisions
    with ledger.read() as conn:
        rows = _rows(conn, session)
        run = conn.execute("SELECT session, built_at, rows, live_rows, open_rows FROM paper_ledger_runs WHERE session=?",
                           (session,)).fetchone()
        revised = session_revisions(conn, session)
    if run is None:
        return _envelope(status="UNAVAILABLE", session=session, reason="no paper ledger run for this session", items=[])
    import json
    for r in rows:
        r["targets"] = json.loads(r.pop("targets_json") or "[]")
        r["levels_valid"] = bool(r["levels_valid"])
        if (revs := [x for x in revised.get(str(r["idea_id"]), []) if x["field"] != REMOVED]):
            # T-3554: a figure an earlier run stored and the rebuild changed is labelled with its old value
            r["revisions"], r["revision_note"] = revs, revision_note(revs)
    shown = {str(r["idea_id"]) for r in rows}
    removed = [{"idea_id": idea_id, "revisions": revs, "revision_note": revision_note(revs)}
               for idea_id, revs in revised.items() if idea_id not in shown and any(x["field"] == REMOVED for x in revs)]
    return _envelope(status="OK", session=session, run=dict(run), items=rows, **({"removed": removed} if removed else {}))
