"""T-4336 stage 3: the pieces every calibration study of stage 3 shares. RESEARCH, read-only on a copy of the backtest data.

* ``load_rows``: the stored backtest trades (``trades.jsonl[.gz]``) of chosen layers and families, development sessions only,
  with the net R of each trade (net rupees / risk rupees) and the walk-forward span it belongs to (selection 2018 to 2021,
  confirmation 2022 to the development end; the pinned holdout is never read, ``backtest.splits.embargoed_split``).
* ``paired``: the one comparison every threshold study makes: a score per variant (a difference of mean net R between two groups of
  trades, the groups decided by the variant), against the current value, on the SAME trades, with a session-cluster bootstrap of the
  paired difference. Holm over the variants of one setting. Verdicts KEPT / FLAT / CHANGE_PROPOSED / INSUFFICIENT by the
  decision rule of the study's pre-registration (a proposal is never a live change).
* ``ledger_rows``: every variant tried is one row of the trial ledger (``backtest/research_trials.jsonl``), whether it passes or not.

No Kite call, no setting, registry or config change.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import random
import sys
from collections import defaultdict
from pathlib import Path
from typing import Callable, Iterable

import numpy as np

CORE = Path(__file__).resolve().parents[2]
if str(CORE) not in sys.path:
    sys.path.insert(0, str(CORE))

from backtest import splits, trial_ledger  # noqa: E402
from backtest.tools.calibration_sweep import holm, holm_adjusted  # noqa: E402,F401

SELECTION_END, CONFIRM_START = "2021-12-31", "2022-01-04"
BOOT, SEED, ALPHA = 4000, 4338, 0.05
TICKET = "T-4336 stage 3"


def read_rows(path: Path, layers: Iterable[str] | None = None, families: Iterable[str] | None = None) -> Iterable[dict]:
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            r = json.loads(line)
            if layers is not None and r.get("layer") not in layers:
                continue
            if families is not None and r.get("family") not in families:
                continue
            yield r


def net_r(r: dict) -> float | None:
    if not r.get("risk_rupees") or r.get("net_rupees") is None:
        return None
    return float(r["net_rupees"]) / float(r["risk_rupees"])


def span_of(session: str, dev: set[str], selection: set[str], confirmation: set[str]) -> str | None:
    if session in selection:
        return "selection"
    if session in confirmation:
        return "confirmation"
    return None


def split_sessions(sessions: Iterable[str]) -> dict:
    """The family's development sessions split into the selection and the confirmation span (embargo between), holdout left unread."""
    split = splits.embargoed_split(sorted(set(sessions)))
    dev = split["development"]
    return {"selection": [s for s in dev if s <= SELECTION_END], "confirmation": [s for s in dev if s >= CONFIRM_START],
            "holdout_first": split["holdout"][0] if split["holdout"] else None, "rule": split["rule"]}


def development_rows(rows: list[dict]) -> tuple[list[dict], dict]:
    """The rows (each with ``r`` and ``span``) of the development sessions only; the holdout rows are dropped unread."""
    sp = split_sessions(r["session"] for r in rows)
    sel, con = set(sp["selection"]), set(sp["confirmation"])
    out = []
    for r in rows:
        v = net_r(r)
        s = "selection" if r["session"] in sel else "confirmation" if r["session"] in con else None
        if s is not None and v is not None:
            out.append({**r, "r": v, "span": s})
    return out, sp


def sample_by_symbol(rows: list[dict], limit: int, seed: int) -> list[dict]:
    """A seeded sample over whole symbols (one symbol's bars are read once), until ``limit`` trades are reached."""
    by: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by[str(r["symbol"])].append(r)
    names = sorted(by)
    random.Random(seed).shuffle(names)
    out: list[dict] = []
    for n in names:
        if len(out) >= limit:
            break
        out += by[n]
    return out


def _cluster_arrays(trades: list[dict], labels: dict[str, list], sessions: list[str]):
    idx = {s: i for i, s in enumerate(sessions)}
    return idx


def spread_stats(trades: list[dict], group: Callable[[int, dict], int | None], sessions: list[str], n_variants: int,
                 boot: int = BOOT, seed: int = SEED) -> dict:
    """Mean net R of two groups per variant and their spread (group 1 minus group 0), per variant, on the same trades; the session-cluster
    bootstrap of each spread and of each variant's spread minus variant 0's (the current value). ``group(v, trade)`` -> 1, 0 or None (left out)."""
    idx = {s: i for i, s in enumerate(sessions)}
    S = len(sessions)
    tot = np.zeros((n_variants, 2, S))
    cnt = np.zeros((n_variants, 2, S))
    for t in trades:
        i = idx.get(t["session"])
        if i is None:
            continue
        for v in range(n_variants):
            g = group(v, t)
            if g is None:
                continue
            tot[v, g, i] += t["r"]
            cnt[v, g, i] += 1
    draws = np.random.default_rng(seed).integers(0, S, size=(boot, S))

    def spread(vv: int, d):
        num1, den1 = tot[vv, 1][d].sum(axis=1), cnt[vv, 1][d].sum(axis=1)
        num0, den0 = tot[vv, 0][d].sum(axis=1), cnt[vv, 0][d].sum(axis=1)
        ok = (den1 > 0) & (den0 > 0)
        out = np.full(len(d), np.nan)
        out[ok] = num1[ok] / den1[ok] - num0[ok] / den0[ok]
        return out
    full = np.arange(S)[None, :]
    base_draw = spread(0, draws)
    out = []
    for v in range(n_variants):
        n1, n0 = int(cnt[v, 1].sum()), int(cnt[v, 0].sum())
        m1 = float(tot[v, 1].sum() / n1) if n1 else None
        m0 = float(tot[v, 0].sum() / n0) if n0 else None
        sp = None if m1 is None or m0 is None else m1 - m0
        sd = spread(v, draws)
        good = ~np.isnan(sd)
        ci = [float(np.percentile(sd[good], 2.5)), float(np.percentile(sd[good], 97.5))] if good.sum() > 100 else [None, None]
        row = {"variant": v, "n_group1": n1, "n_group0": n0, "mean_group1": m1, "mean_group0": m0, "spread": sp, "spread_ci95": ci}
        if v > 0:
            d = sd - base_draw
            g2 = ~np.isnan(d)
            if g2.sum() > 100 and sp is not None and out[0]["spread"] is not None:
                diff = sp - out[0]["spread"]
                p = min(1.0, 2.0 * min(float((d[g2] >= 0).mean()), float((d[g2] <= 0).mean())))
                row.update({"spread_minus_current": diff, "diff_ci95": [float(np.percentile(d[g2], 2.5)), float(np.percentile(d[g2], 97.5))],
                            "p": max(p, 1.0 / boot)})
        out.append(row)
    return {"sessions": S, "variants": out}


def decide(selection: dict, confirmation: dict, labels: list[str], margin: float = 0.03, half_margin: float = 0.015,
           min_group: int = 200, flat_band: float = 0.05) -> dict:
    """The decision rule of the stage-3 threshold studies (written in each pre-registration, the same everywhere):

    CHANGE_PROPOSED  a variant beats the current value on the selection span by at least ``margin`` R of spread (Holm p < 0.05 over the
                     variants) and again on the confirmation span (same sign, p < 0.05, at least ``half_margin``): the smallest change of
                     those that pass is the proposal (never a live change).
    FLAT             no variant differs from the current value (every variant's selection and confirmation difference interval lies inside
                     +-``flat_band`` R): the value does not matter within the range tried.
    KEPT             otherwise (a variant looked better on selection but did not confirm, or is worse): the current value stays.
    INSUFFICIENT     a group of the current value has fewer than ``min_group`` trades on the selection span."""
    cur = selection["variants"][0]
    if min(cur["n_group1"], cur["n_group0"]) < min_group:
        return {"verdict": "INSUFFICIENT", "why": f"the current value's groups hold {cur['n_group1']} and {cur['n_group0']} trades on the selection span (< {min_group})"}
    pv = [v.get("p", 1.0) for v in selection["variants"][1:]]
    adj = holm_adjusted(pv) if pv else []
    passing = []
    for k, v in enumerate(selection["variants"][1:], start=1):
        c = confirmation["variants"][k]
        if v.get("spread_minus_current") is not None and v["spread_minus_current"] >= margin and adj[k - 1] < ALPHA \
                and c.get("spread_minus_current") is not None and c["spread_minus_current"] >= half_margin and c.get("p", 1.0) < ALPHA:
            passing.append(k)
    if passing:
        k = passing[0]
        return {"verdict": "CHANGE_PROPOSED", "variant": labels[k], "why": "beats the current value on both spans (Holm on the selection span)"}
    flat = all(v.get("diff_ci95") and v["diff_ci95"][0] is not None and abs(v["diff_ci95"][0]) <= flat_band and abs(v["diff_ci95"][1]) <= flat_band
               for v in selection["variants"][1:] + confirmation["variants"][1:] if "diff_ci95" in v)
    if flat:
        return {"verdict": "FLAT", "why": f"every variant's difference to the current value lies inside +-{flat_band} R on both spans"}
    return {"verdict": "KEPT", "why": "no variant beat the current value on both spans after the Holm correction"}


def ledger_rows(ticket: str, module: str, layer: str, evaluated_at: str, version: str, variants: list[str], family: str) -> list[dict]:
    return trial_ledger.study_rows_for(ticket, module, [layer], evaluated_at, version, family, variants)


def prereg_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def write_json(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8", newline="\n")
