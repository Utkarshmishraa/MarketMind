"""T-4331 RESEARCH, NOT CERTIFIED: the owner's hand method of marking NIFTY levels, tested over the past year against random levels.

The owner (21 Nov 2026): marks yearly, then weekly, then daily highs and lows, watches how they hold in a session on 5 and 15 minute
candles, at a level waits for a chop and then 2 or 3 same-colour candles, and reads Supertrend and Heikin Ashi. This tool marks the levels
by rule (``backtest.research.hand_levels``, bars completed before each open), measures the reaction at every touch and runs the
pre-declared trade variants (``backtest.research.hand_level_events``) on the stored NIFTY 50 5-minute and daily bars (15-minute bars are
the repo resampler's), against random levels (200 seeds) and the previous-day-high-and-low set, with the first / second half split.
Nothing here alerts, gates or changes a live setting. Parameters: ``backtest/studies/t4331_hand_levels_preregistration.json``.

    python -m backtest.tools.hand_levels_study run --data <data root holding backtest/5minute/NIFTY_50 and day/NIFTY_50> --out <folder> [--workers 6]
        [--from YYYY-MM-DD --to YYYY-MM-DD --warmup-from YYYY-MM-DD: another window (e.g. the development window), the same variants]
    python -m backtest.tools.hand_levels_study register --evaluated-at YYYY-MM-DD [--path research_trials.jsonl]
"""
from __future__ import annotations

import argparse
import copy
import csv
import gzip
import hashlib
import json
import multiprocessing as mp
import sys
import time as _time
from bisect import bisect_left
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from backtest.research import hand_level_events as ev
from backtest.research import hand_level_report as rep
from backtest.research import hand_levels as hl
from shared.contracts import indicators as ind

TICKET, FAMILY, LAYER = "T-4331", "HAND_LEVELS", "UNDERLYING_REPLAY"
LAYER_DEV = "UNDERLYING_REPLAY_DEVELOPMENT"   # the same variants on the development window 2018-01-01 .. 2024-04-25: their own tries
STUDIES = Path(__file__).resolve().parents[1] / "studies"
PREREG = STUDIES / "t4331_hand_levels_preregistration.json"
MARKS = STUDIES / "t4331_owner_hand_marks_21nov.json"   # comparison only, never an input
LABEL = ("RESEARCH, NOT CERTIFIED. NIFTY index only (futures fees as the cost proxy; option or futures execution is not modelled). "
         "No alert, overlay or setting changes from this study.")
HOLDOUT_INSIDE = ("This window lies inside the repository's pinned research holdout (from {hold}, already read by earlier studies): a "
                  "descriptive reading of the period, not a certification and not an untouched holdout.")
HOLDOUT_OUTSIDE = "This window ends before the pinned research holdout (from {hold}): development data, the holdout was not read."
IST = timezone(timedelta(hours=5, minutes=30))
_G: dict = {}


def load_prereg(path: Path = PREREG) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def study_version(path: Path = PREREG) -> str:
    """12 hex of the pre-registration and the three study modules, line endings normalised: any change is a new version and new tries."""
    digest = hashlib.sha256()
    for p in (path, Path(hl.__file__), Path(ev.__file__), Path(rep.__file__), Path(__file__)):
        digest.update(Path(p).read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:12]


def _minute_of_day(text: str) -> int:
    return int(text[:2]) * 60 + int(text[3:5])


# ---------------------------------------------------------------------------------------------------------------------- data
def load_arrays(data_root: Path, cfg: dict) -> dict:
    """Read the stored NIFTY 50 bars through the backtest cache and build every array the run needs."""
    from backtest.core import data as bdata
    from config_cache import parse_yaml
    import shared.session as session
    from backtest.tools import index_study_common as common
    config_path = Path(__file__).resolve().parents[2] / "config" / "backtest.yaml"
    cache = bdata.Cache(Path(data_root), parse_yaml(config_path.read_bytes(), str(config_path)))
    b5 = cache.bars("5minute", "NIFTY 50")
    bd = cache.bars("day", "NIFTY 50")
    warm = date.fromisoformat(cfg["window"]["warmup_intraday_from"])
    b5 = [b for b in b5 if b.session >= warm]
    b15 = bdata.resample(b5, 15)
    daily_dates = [b.ts.astimezone(IST).date() for b in bd]
    series = hl.daily_series(daily_dates, [b.open for b in bd], [b.high for b in bd], [b.low for b in bd], [b.close for b in bd],
                             int(cfg["levels"]["atr_period"]))
    sessions = sorted({b.session for b in b5})
    index_of = {d: g for g, d in enumerate(sessions)}
    # the plan exit and the last signal bar come from shared.session through the one study helper (no clock literal here)
    opened = session.grid_open(session.previous_session(datetime.now(IST).date())).strftime("%H:%M")
    _, until, exit_by = common.plan_window(opened)
    exit_minute, signal_minute = _minute_of_day(exit_by), _minute_of_day(until)
    iseries = {}
    for m in cfg["intra_sources"]:
        bm = bdata.resample(b5, int(m))
        iseries[int(m)] = hl.IntraSeries(int(m), np.array([b.high for b in bm]), np.array([b.low for b in bm]),
                                         np.array([b.session.toordinal() for b in bm]), sessions)
    out = {"series": series, "sessions": sessions, "index_of": index_of, "exit_minute": exit_minute, "signal_minute": signal_minute,
           "intra": {}, "counts": {}, "iseries": iseries}
    for minutes, bars in ((5, b5), (15, b15)):
        ts = [b.ts.astimezone(IST) for b in bars]
        close_ts = np.array([int(t.timestamp()) // 60 + minutes for t in ts], dtype=np.int64)
        open_min = np.array([t.hour * 60 + t.minute for t in ts], dtype=int)
        sess = np.array([index_of[t.date()] for t in ts], dtype=int)
        out["intra"][minutes] = ev.build_intra(minutes, close_ts, [b.open for b in bars], [b.high for b in bars], [b.low for b in bars],
                                                [b.close for b in bars], sess, len(sessions), open_min, exit_minute, signal_minute, cfg)
        per = np.bincount(sess, minlength=len(sessions))
        out["counts"][minutes] = per
    return out


def window_sessions(arr: dict, cfg: dict, limit: int | None = None) -> tuple[list[int], list[dict]]:
    """(session indexes the study uses, the sessions it leaves out with the reason). A session is used when its 5-minute bar count is the
    full one (the most common count), so a special session (Muhurat) or a gap is out and counted."""
    sessions, per = arr["sessions"], arr["counts"][5]
    first = date.fromisoformat(cfg["window"]["from"])
    stop = str(cfg["window"]["to"])
    last = date.fromisoformat(stop) if stop[:1].isdigit() else date.max
    in_window = [g for g, d in enumerate(sessions) if first <= d <= last]
    full = int(np.bincount(per[in_window]).argmax()) if in_window else 0
    used, left = [], []
    for g in in_window:
        if per[g] == full and arr["counts"][15][g] == full // 3:
            used.append(g)
        else:
            left.append({"date": sessions[g].isoformat(), "bars_5m": int(per[g]), "reason": "not a full session"})
    return (used[:limit] if limit else used), left


def attach_filters(arr: dict, cfg: dict) -> dict:
    """Supertrend on the 15-minute bars (seen from the 5-minute bars at their close) and on the daily bars, and the daily Heikin Ashi colour,
    all from shared.contracts.indicators (the repo's one implementation). Returns the per-session context."""
    i5, i15 = arr["intra"][5], arr["intra"][15]
    st = cfg["filters"]["supertrend"]
    series, sessions = arr["series"], arr["sessions"]
    day_st = {}
    for period, mult in st["settings"]:
        d15 = ev.add_supertrend(i15, period, mult)
        i5.st[(int(period), float(mult), "15m")] = ev.map_to_base(i5, i15, d15)
        dd = ind.supertrend(list(series.h), list(series.l), list(series.c), int(period), float(mult))[1]
        arrd = np.array([0 if v is None else int(v) for v in dd], dtype=int)
        day_st[(int(period), float(mult))] = np.array([arrd[bisect_left(series.dates, d) - 1] if bisect_left(series.dates, d) > 0 else 0 for d in sessions])
    ho, hh, hlw, hc = ind.heikin_ashi(list(series.o), list(series.h), list(series.l), list(series.c))
    color = np.where(np.array(hc) > np.array(ho), 1, np.where(np.array(hc) < np.array(ho), -1, 0))
    day_ha = np.array([color[bisect_left(series.dates, d) - 1] if bisect_left(series.dates, d) > 0 else 0 for d in sessions])
    return {"st": day_st, "ha": day_ha, "ha_run_min": int(cfg["filters"]["heikin_ashi"]["run_min"])}


def fee_array(arr: dict) -> np.ndarray:
    """The futures round-trip fee schedule of each session's date, percent of the entry price (the one repo function, costs.yaml)."""
    from backtest.tools.tomorrow_watchlist_stretch_study import fee_pct
    from option_charges import load_costs
    costs = load_costs()
    memo: dict = {}
    out = np.zeros(len(arr["sessions"]))
    for g, d in enumerate(arr["sessions"]):
        if d not in memo:
            memo[d] = fee_pct(costs, d)
        out[g] = memo[d]
    return out


# ---------------------------------------------------------------------------------------------------------------------- runs
def level_sources(G: dict) -> dict:
    """{source: {session index: level set}} for every source of the study: HAND (the owner's marker), BODY (candle bodies), TIGHT (the first
    design's spacing), I30 / I60 (30-minute / 1-hour swings) and PDHL (the previous day's high and low only)."""
    arr, cfgl = G["arr"], G["cfg"]["levels"]
    out: dict = {"HAND": {}, "BODY": {}, "TIGHT": {}, "PDHL": {}, **{f"I{m}": {} for m in G["cfg"]["intra_sources"]}}
    for g in G["W"]:
        day = arr["sessions"][g]
        found = {"HAND": hl.levels_for(arr["series"], day, cfgl), "BODY": hl.levels_for(arr["series"], day, cfgl, mode="body"),
                 "TIGHT": hl.levels_for(arr["series"], day, cfgl, spacing="TIGHT"), "PDHL": hl.previous_day_levels(arr["series"], day, cfgl)}
        for m in G["cfg"]["intra_sources"]:
            found[f"I{m}"] = hl.intra_levels(arr["iseries"][int(m)], arr["series"], day, cfgl)
        for name, res in found.items():
            if res is not None:
                out[name][g] = res
    return out


def source_thr(cfgl: dict, source: str, res: dict):
    """The merge distance a source's random baseline must respect (the same one its real levels were merged with)."""
    if source.startswith("I"):
        tol = float(cfgl["intra"]["merge_atr"]) * res["atr"]
        return lambda a, b: tol
    return hl.spacing_fn(cfgl, "TIGHT" if source == "TIGHT" else "OWNER", res["pc"], res["atr"])


def pass_cfg(cfg: dict, zone) -> dict:
    """The run's config with the zone of one pass: None keeps the default ATR zone, a number is a percent zone."""
    if zone is None:
        return cfg
    c = copy.deepcopy(cfg)
    c["zone"] = {"mode": "PCT", "pct": float(zone)}
    return c


def passes_of(specs: list[dict]) -> dict[str, list[dict]]:
    out: dict = {}
    for s in specs:
        out.setdefault(s["pass"], []).append(s)
    return out


def run_pass(G: dict, levels: dict, specs: list[dict], cfg: dict, keep_trades: bool) -> dict:
    """One pass over the window: signals of every session once per bar size, then every variant's trades. {"trades"|"agg": {name: ...}, "counts": {bar: counts}}."""
    prices, ranks, confs = {}, {}, {}
    for g, res in levels.items():
        prices[g] = np.array([x.price for x in res["levels"]], dtype=float)
        ranks[g] = np.array([x.rank for x in res["levels"]], dtype=int)
        confs[g] = np.array([x.conf for x in res["levels"]], dtype=int)
    out = {"trades": {}, "agg": {}, "counts": {}}
    for bar in sorted({s["bars"] for s in specs}):
        it = G["arr"]["intra"][bar]
        signals, events = [], []
        for g in G["W"]:
            if g not in levels:
                continue
            sc = ev.scan_session(it, g, prices[g], ranks[g], confs[g], cfg)
            signals += sc["signals"]
            events += sc["events"]
        out["counts"][bar] = rep.event_counts(events)
        for spec in (s for s in specs if s["bars"] == bar):
            trades = ev.run_variant(it, signals, spec["kinds"], spec["ranks"], spec["flt"], G["ctx"], G["fee"], cfg, prices, spec["next_level"],
                                    spec["min_conf"])
            out["agg"][spec["name"]] = rep.aggregate(trades, G["pos"], len(G["W"]))
            if keep_trades:
                out["trades"][spec["name"]] = trades
    return out


def run_all(G: dict, levels: dict, specs: list[dict], cfg: dict, keep_trades: bool) -> dict:
    """Every pass (one per level source and zone) of ``specs`` over ``levels`` = {source: {session: level set}}; the results merged by variant name,
    the event counts kept per pass."""
    out = {"trades": {}, "agg": {}, "counts": {}}
    for key, group in passes_of(specs).items():
        part = run_pass(G, levels[group[0]["source"]], group, pass_cfg(cfg, group[0]["zone"]), keep_trades)
        out["trades"].update(part["trades"])
        out["agg"].update(part["agg"])
        out["counts"][key] = part["counts"]
    return out


def seed_job(seed: int) -> tuple[int, dict]:
    G = _G
    base = int(G["cfg"]["baseline"]["seed_base"])
    levels: dict = {}
    for n, (source, real_by_g) in enumerate(G["levels"].items()):
        if source == "PDHL":
            continue
        levels[source] = {}
        for g, real in real_by_g.items():
            rng = np.random.default_rng([base + seed, G["arr"]["sessions"][g].toordinal(), n])
            levels[source][g] = hl.random_levels(real, G["cfg"]["levels"], rng, source_thr(G["cfg"]["levels"], source, real))
    res = run_all(G, levels, G["specs"], G["cfg"], False)
    return seed, {"agg": res["agg"], "counts": res["counts"]}


def override(cfg: dict, change: dict) -> dict:
    c = copy.deepcopy(cfg)
    if "touch_scale" in change:            # the zone width x the factor, whatever the zone's mode
        z = c["zone"]
        z["atr" if z["mode"] == "ATR" else "pct"] = float(z["atr" if z["mode"] == "ATR" else "pct"]) * float(change["touch_scale"])
    if "target_r" in change:
        c["trade"]["target_r"] = float(change["target_r"])
    return c


def _scale_zone(group_cfg_zone, change: dict):
    return None if group_cfg_zone is None else float(group_cfg_zone) * float(change.get("touch_scale", 1.0))


def sensitivity_job(item: tuple[str, dict]) -> tuple[str, dict]:
    """One neighbour reading of every variant: the zone x0.5 / x2 (a percent zone is scaled too) or the target 1R / 2R."""
    key, change = item
    G = _G
    c = override(G["cfg"], change)
    specs = [{**s, "zone": _scale_zone(s["zone"], change)} for s in G["specs"]]
    res = run_all(G, G["levels"], specs, c, True)
    return key, {name: rep.trade_metrics(t, G["pos"], len(G["W"]), G["half_at"])["all"] for name, t in res["trades"].items()}


# ---------------------------------------------------------------------------------------------------------------------- report
def _counts_rows(owner: dict, seeds: list[dict], naive: dict, only_all: bool = False) -> dict:
    """Touches and outcome shares and the chop-then-confirm figures per rank for the owner's levels, random levels and PDHL (MULTI = rank 0
    in the counts: the touches of levels confirmed on two or more timeframes)."""
    def get(c: dict, kind: str, ranks: tuple, *tail) -> int:
        return sum(c.get((kind, r) + tail, 0) for r in ranks)

    out = {}
    for name, ranks in {**rep.SET_RANKS, "MULTI": (0,)}.items():
        if only_all and name != "ALL":
            continue
        row = {}
        for label, src in (("owner", [owner]), ("random", seeds), ("pdhl", [naive] if naive else [])):
            if not src:
                continue
            per = []
            for c in src:
                touches = get(c, "touch", ranks)
                done = touches - get(c, "outcome", ranks, "INCOMPLETE")
                part = {"touches": touches, "complete": done}
                for o in ("HOLD", "BREAK", "CHOP"):
                    part[o] = get(c, "outcome", ranks, o)
                for m in (2, 3):
                    n = get(c, "ctc", ranks, m)
                    part[f"ctc{m}"] = n
                    part[f"ctc{m}_hold"] = get(c, "ctc_result", ranks, m, "HOLD")
                    part[f"ctc{m}_break"] = get(c, "ctc_result", ranks, m, "BREAK")
                    for w in ("RIGHT", "WRONG", "NEITHER", "INCOMPLETE"):
                        part[f"ctc{m}_{w.lower()}"] = get(c, "ctc_cont", ranks, m, w)
                per.append(part)
            keys = per[0].keys()
            mean = {k: float(np.mean([p[k] for p in per])) for k in keys}
            row[label] = _shares(mean)
            if label == "random":
                share = [_shares(p) for p in per]
                row["random_p5_p95"] = {k: [round(float(np.percentile([s[k] for s in share if s.get(k) is not None], 5)), 2),
                                            round(float(np.percentile([s[k] for s in share if s.get(k) is not None], 95)), 2)]
                                        for k in ("hold_pct", "break_pct", "chop_pct", "ctc2_pct", "ctc3_pct", "ctc2_right_pct", "ctc3_right_pct")
                                        if any(s.get(k) is not None for s in share)}
        out[name] = row
    return out


def _shares(p: dict) -> dict:
    """Plain numbers: counts and shares (percent of the complete touches; continuation as percent of the confirmations that could be judged)."""
    def pct(a, b):
        return None if not b else round(100.0 * a / b, 2)
    out = {"touches": round(p["touches"], 1), "complete": round(p["complete"], 1)}
    for o in ("HOLD", "BREAK", "CHOP"):
        out[o.lower() + "_pct"] = pct(p[o], p["complete"])
    for m in (2, 3):
        n = p[f"ctc{m}"]
        out[f"ctc{m}_n"] = round(n, 1)
        out[f"ctc{m}_pct"] = pct(n, p["touches"])
        out[f"ctc{m}_hold_n"], out[f"ctc{m}_break_n"] = round(p[f"ctc{m}_hold"], 1), round(p[f"ctc{m}_break"], 1)
        judged = p[f"ctc{m}_right"] + p[f"ctc{m}_wrong"] + p[f"ctc{m}_neither"]
        out[f"ctc{m}_right_pct"] = pct(p[f"ctc{m}_right"], judged)
        out[f"ctc{m}_wrong_pct"] = pct(p[f"ctc{m}_wrong"], judged)
        out[f"ctc{m}_neither_pct"] = pct(p[f"ctc{m}_neither"], judged)
    return out


def build_report(G: dict, real_res: dict, naive_res: dict, seed_res: list[dict], sens: dict, specs: list[dict], naive_specs: list[dict]) -> dict:
    """The study result: header, data facts, level facts, reaction tables, every variant with its random comparison and grade, the answers."""
    from backtest.research.search_correction import benjamini_yekutieli
    cfg, W, pos, half_at = G["cfg"], G["W"], G["pos"], G["half_at"]
    n_w = len(W)
    rng = np.random.default_rng(int(cfg["baseline"]["bootstrap_seed"]))
    boot = rng.integers(0, n_w, size=(int(cfg["baseline"]["bootstrap_draws"]), n_w))
    rows, pvals_own, pvals_edge, arrs = {}, {}, {}, {}
    for spec in specs:
        name = spec["name"]
        own = rep.trade_metrics(real_res["trades"][name], pos, n_w, half_at)
        r_net = np.vstack([s["agg"][name]["net"] for s in seed_res])
        r_n = np.vstack([s["agg"][name]["n"] for s in seed_res])
        cmp = rep.compare_random(real_res["agg"][name], r_net, r_n, half_at, boot)
        arrs[name] = (real_res["agg"][name], r_net.mean(axis=0), r_n.mean(axis=0))
        nb = [v[name] for k, v in sens.items() if name in v]
        rows[name] = {"spec": {k: spec[k] for k in ("group", "set", "bars", "rule", "label", "next_level", "source", "zone")}, "owner": own, "vs_random": cmp,
                      "neighbours": {k: v[name] for k, v in sens.items() if name in v}, "_nb": nb}
        pvals_own[name] = rep.p_of_t(own["all"].get("t"))
        pvals_edge[name] = rep.p_of_t(cmp.get("t_diff"))
    total_tries = len(specs) + len(naive_specs)
    q_own = benjamini_yekutieli(pvals_own, total_tries)
    q_edge = benjamini_yekutieli(pvals_edge, total_tries)
    for name, row in rows.items():
        row["grade"] = rep.grade(row["owner"], row.pop("_nb"), q_own.get(name), row["vs_random"], q_edge.get(name))
        row["q_own"], row["q_vs_random"] = q_own.get(name), q_edge.get(name)
    naive = {s["name"]: rep.trade_metrics(naive_res["trades"][s["name"]], pos, n_w, half_at) for s in naive_specs}
    counts = {}
    for key in real_res["counts"]:
        counts[key] = {}
        for bar in sorted(real_res["counts"][key]):
            counts[key][f"{bar}m"] = _counts_rows(real_res["counts"][key][bar], [s["counts"][key][bar] for s in seed_res],
                                                   naive_res["counts"].get("PDHL", {}).get(bar) if key == rep.HAND else None, key != rep.HAND)
    return {"variants": rows, "pdhl": naive, "reactions": counts, "filter_effects": filter_effects(specs, rows, arrs, boot),
            "against_the_default": against_default(rows), "break_retest_vs_fade": rule_split(rows), "headline": headline(rows),
            "tries": {"declared_variants": len(specs), "baseline_variants": len(naive_specs), "sensitivity_readings": len(specs) * len(sens),
                      "total": total_tries + len(specs) * len(sens)}}


def _brief(v: dict) -> dict:
    o, c = v["owner"]["all"], v["vs_random"]
    return {"trades": o.get("n"), "win_pct": o.get("win_pct"), "net_r": o.get("mean"), "gross_r": o.get("gross_mean"), "pf": o.get("pf"), "max_dd_r": o.get("max_dd_r"),
            "random_net_r": c.get("random_avg_r"), "edge": c.get("diff"), "edge_ci": c.get("diff_ci"), "seed_rank_p": c.get("seed_rank_p"),
            "first_half": v["owner"]["first"].get("mean"), "second_half": v["owner"]["second"].get("mean"), "grade": v["grade"]["grade"]}


def against_default(rows: dict) -> list[dict]:
    """The zone-width, candle-body, spacing and 30m / 1h variants next to the default marker's same rule and bar size (the 5-minute fit of the
    tolerance, the body against the wick, the owner's spacing against the first design, the 30m / 1h levels against the daily ones)."""
    out = []
    for name, v in rows.items():
        sp = v["spec"]
        if sp["group"] in ("zone", "body", "tight", "intra"):
            base = f"ALL|{sp['bars']}m|{sp['rule']}"
            out.append({"variant": name, "group": sp["group"], "against": base, **_brief(v), "default": _brief(rows[base])})
    return out


def rule_split(rows: dict) -> dict:
    """Break-and-retest results apart from the fade results (the owner's recent example is a break-retest), per level set and bar size."""
    out: dict = {}
    for name, v in rows.items():
        sp = v["spec"]
        if sp["group"] == "base" and sp["rule"] in ("FADE", "RETEST", "CTC2", "CTC3"):
            out.setdefault(f"{sp['set']}|{sp['bars']}m", {})[sp["rule"]] = _brief(v)
    return out


def _avg_b(net: np.ndarray, n: np.ndarray, boot: np.ndarray):
    s_, c_ = net[boot].sum(axis=1), n[boot].sum(axis=1)
    return np.where(c_ > 0, s_ / np.where(c_ > 0, c_, np.nan), np.nan)


def filter_effects(specs: list[dict], rows: dict, arrs: dict, boot: np.ndarray) -> list[dict]:
    """For each filtered variant against the same rule on the same levels with no filter: the owner's change, the same filter's change on
    random levels (the filter alone), and the difference of the two with a session-bootstrap range (what the filter adds beyond what it does
    to any level)."""
    out = []
    for spec in specs:
        if spec["group"] not in ("st", "ha"):
            continue
        name, base = spec["name"], f"ALL|{spec['bars']}m|{spec['rule']}"
        (fo, fr_net, fr_n), (uo, ur_net, ur_n) = arrs[name], arrs[base]
        o_f, o_u = _avg_b(fo["net"], fo["n"], boot), _avg_b(uo["net"], uo["n"], boot)
        r_f, r_u = _avg_b(fr_net, fr_n, boot), _avg_b(ur_net, ur_n, boot)
        extra = (o_f - o_u) - (r_f - r_u)
        extra = extra[~np.isnan(extra)]
        a, b = rows[name]["vs_random"], rows[base]["vs_random"]

        def change(x, y):
            return None if x is None or y is None else round(x - y, 4)
        out.append({"variant": name, "unfiltered": base, "filter": spec["label"], "bars": spec["bars"], "rule": spec["rule"],
                    "trades_filtered": a["owner_trades"], "trades_unfiltered": b["owner_trades"],
                    "owner_avg_r_filtered": a["owner_avg_r"], "owner_avg_r_unfiltered": b["owner_avg_r"],
                    "owner_change": change(a["owner_avg_r"], b["owner_avg_r"]),
                    "random_avg_r_filtered": a["random_avg_r"], "random_avg_r_unfiltered": b["random_avg_r"],
                    "random_change_filter_alone": change(a["random_avg_r"], b["random_avg_r"]),
                    "filter_adds_on_hand_levels": None if not len(extra) else round(float(np.mean(extra)), 4),
                    "filter_adds_ci": None if len(extra) < 20 else [round(float(np.percentile(extra, 2.5)), 4), round(float(np.percentile(extra, 97.5)), 4)],
                    "filtered_edge_over_random": a.get("diff"), "filtered_edge_over_random_ci": a.get("diff_ci")})
    return out


def headline(rows: dict) -> dict:
    """Plain counts for the summary: how many variants beat random at the usual 5 % rank, how many chance alone would give, the grades, the best by edge over random."""
    below = [n for n, v in rows.items() if v["vs_random"].get("seed_rank_p") is not None and v["vs_random"]["seed_rank_p"] <= 0.05]
    grades: dict = {}
    for v in rows.values():
        grades[v["grade"]["grade"]] = grades.get(v["grade"]["grade"], 0) + 1
    ranked = sorted((n for n, v in rows.items() if v["vs_random"].get("t_diff") is not None and v["owner"]["all"].get("n", 0) >= 30),
                    key=lambda n: -rows[n]["vs_random"]["t_diff"])
    best = [{"variant": n, "trades": rows[n]["owner"]["all"]["n"], "owner_avg_r": rows[n]["owner"]["all"]["mean"], "random_avg_r": rows[n]["vs_random"]["random_avg_r"],
             "edge": rows[n]["vs_random"]["diff"], "edge_ci": rows[n]["vs_random"]["diff_ci"], "seed_rank_p": rows[n]["vs_random"]["seed_rank_p"],
             "grade": rows[n]["grade"]["grade"]} for n in ranked[:8]]
    return {"variants": len(rows), "seed_rank_p_at_or_below_0.05": len(below), "expected_by_chance_at_0.05": round(0.05 * len(rows), 1),
            "variants_with_edge_ci_above_zero": sum(1 for v in rows.values() if (v["vs_random"].get("diff_ci") or [0, 0])[0] > 0),
            "grades": grades, "best_by_edge_over_random_n30": best}


def level_facts(G: dict) -> dict:
    """How many levels each source marks a day, by rank, and how many are confirmed on two or more timeframes."""
    out = {}
    for source, real in G["levels"].items():
        if not real:
            continue
        per_rank = {name: [] for name in hl.RANK_NAMES.values()}
        for res in real.values():
            for rank, name in hl.RANK_NAMES.items():
                per_rank[name].append(sum(1 for x in res["levels"] if x.rank == rank))
        out[source] = {"sessions_with_levels": len(real), "levels_per_day_mean": {k: round(float(np.mean(v)), 2) for k, v in per_rank.items()},
                       "levels_per_day_total_mean": round(float(np.mean([len(r["levels"]) for r in real.values()])), 2),
                       "confirmed_on_2_or_more_timeframes_per_day": round(float(np.mean([sum(1 for x in r["levels"] if x.conf >= 2) for r in real.values()])), 2),
                       "raw_levels_before_merge_mean": round(float(np.mean([r["raw"] for r in real.values()])), 1)}
    return out


def _tag(x: "hl.Level") -> dict:
    return {"price": round(x.price, 2), "rank": hl.RANK_NAMES[x.rank], "kind": x.kind, "confirmed_on_timeframes": x.conf, "known_on": x.known_on.isoformat(), "source": x.source}


def owner_comparison(G: dict) -> dict:
    """The code's own marks of the last two weeks and, as of the owner's 21 Nov chart, beside his hand marks (comparison only; hindsight marks
    are never an input). Each hand mark: the nearest level the code marked (the whole merged set, not only the band the touches use), its distance,
    and MATCHED within the owner's cross-chart difference of 0.25 %, NEAR within 0.6 % (his largest difference of 166 points), else MISSED;
    each code level in the band with no hand mark within 0.6 % is listed as one the code marked and he did not (INVENTED)."""
    import shared.session as session
    series, sessions, cfgl = G["arr"]["series"], G["arr"]["sessions"], G["cfg"]["levels"]
    marks = json.loads(MARKS.read_text(encoding="utf-8"))
    nxt = session.next_session(series.dates[-1])
    full = hl.levels_for(series, nxt, cfgl, banded=False)
    banded = hl.levels_for(series, nxt, cfgl)
    hand = {"board_row": [(p, c) for c, v in marks["board_row_T4331"].items() if isinstance(v, list) for p in v],
            "screenshot_higher_timeframe": [(p, "HTF") for p in marks["screenshots_21nov"]["higher_timeframe_blue"]],
            "screenshot_day": [(p, "day") for p in marks["screenshots_21nov"]["day_levels_yellow_last_two_weeks"]]}
    codes = full["levels"]
    rows = []
    for source, items in hand.items():
        for price, tag in sorted(items):
            near = min(codes, key=lambda x: abs(x.price - price))
            gap, pct = near.price - price, abs(near.price - price) / price * 100.0
            rows.append({"owner_mark": price, "owner_group": f"{source}:{tag}", "nearest_code_level": _tag(near), "distance_points": round(gap, 2),
                         "distance_pct": round(pct, 3), "verdict": "MATCHED" if pct <= 0.25 else "NEAR" if pct <= 0.6 else "MISSED",
                         "inside_the_band_the_touches_use": any(abs(x.price - near.price) < 1e-9 for x in banded["levels"])})
    every_mark = [p for items in hand.values() for p, _ in items]
    extra = [{**_tag(x), "nearest_owner_mark": min(every_mark, key=lambda p: abs(p - x.price))} for x in banded["levels"]
             if min(abs(p - x.price) / x.price * 100.0 for p in every_mark) > 0.6]
    recent = [g for g in G["W"] if g in G["levels"]["HAND"]][-10:]
    return {"note": marks["status"], "code_levels_for_the_session": nxt.isoformat(), "last_close": round(full["pc"], 2), "daily_atr": round(full["atr"], 2),
            "band_points": [round(full["pc"] - cfgl["band_atr"] * full["atr"], 1), round(full["pc"] + cfgl["band_atr"] * full["atr"], 1)],
            "owner_marks_vs_code": rows, "code_levels_in_band_with_no_owner_mark_within_0.6pct": extra,
            "code_levels_in_band": [_tag(x) for x in banded["levels"]],
            "code_levels_last_ten_sessions": {sessions[g].isoformat(): [[round(x.price, 1), hl.RANK_NAMES[x.rank], x.conf] for x in G["levels"]["HAND"][g]["levels"]]
                                              for g in recent},
            "owner_last_two_weeks": marks["screenshots_21nov"]["last_two_weeks_pattern"],
            "counts": {v: sum(1 for r in rows if r["verdict"] == v) for v in ("MATCHED", "NEAR", "MISSED")}}


def write_trades(path: Path, G: dict, real_res: dict) -> None:
    it = {5: G["arr"]["intra"][5], 15: G["arr"]["intra"][15]}
    with gzip.open(path, "wt", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["variant", "session", "signal_close_ist", "direction", "entry", "exit", "risk_pts", "gross_r", "net_r", "exit_reason", "rank", "kind"])
        for name, trades in real_res["trades"].items():
            bar = int(name.split("|")[1].rstrip("m"))
            for t in trades:
                close = datetime.fromtimestamp(int(it[bar].close_ts[t[1]]) * 60, IST)
                w.writerow([name, G["arr"]["sessions"][t[0]].isoformat(), close.strftime("%H:%M"), t[2], round(t[3], 2), round(t[4], 2),
                            round(t[5], 2), round(t[6], 4), round(t[7], 4), t[8], hl.RANK_NAMES[t[9]], t[10]])


def run(data_root: Path, out_dir: Path, workers: int, seeds: int | None, limit: int | None, prereg_path: Path = PREREG,
        window: dict | None = None, ledger: Path | None = None) -> dict:
    t0 = _time.time()
    cfg = load_prereg(prereg_path)
    cfg["window"].update(window or {})
    arr = load_arrays(data_root, cfg)
    W, left = window_sessions(arr, cfg, limit)
    ctx = attach_filters(arr, cfg)
    n_seeds = int(seeds or cfg["baseline"]["random_seeds"])
    G = {"cfg": cfg, "arr": arr, "W": W, "pos": {g: p for p, g in enumerate(W)}, "half_at": len(W) // 2, "ctx": ctx, "fee": fee_array(arr)}
    G["specs"], G["naive_specs"] = rep.variant_specs(cfg), rep.naive_specs(cfg)
    G["levels"] = level_sources(G)
    print(f"[{_time.time() - t0:5.0f}s] {len(W)} sessions used, {len(left)} left out, {len(G['specs'])} variants + {len(G['naive_specs'])} baseline variants", flush=True)
    real_res = run_all(G, G["levels"], G["specs"], cfg, True)
    naive_res = run_all(G, G["levels"], G["naive_specs"], cfg, True)
    print(f"[{_time.time() - t0:5.0f}s] real and PDHL passes done", flush=True)
    _G.update(G)
    ctxmp = mp.get_context("fork")
    sens_items = list(rep.sensitivity_changes(cfg).items())
    with ctxmp.Pool(max(1, workers)) as pool:
        sens = dict(pool.imap_unordered(sensitivity_job, sens_items))
        print(f"[{_time.time() - t0:5.0f}s] {len(sens)} sensitivity passes done", flush=True)
        seed_res = [r for _, r in sorted(pool.imap_unordered(seed_job, range(n_seeds)), key=lambda x: x[0])]
    print(f"[{_time.time() - t0:5.0f}s] {n_seeds} random seeds done", flush=True)
    body = build_report(G, real_res, naive_res, seed_res, sens, G["specs"], G["naive_specs"])
    first, second_from = arr["sessions"][W[0]], arr["sessions"][W[G["half_at"]]]
    from backtest.tools import index_study_common as common
    hold = common.research_holdout_from()
    inside = arr["sessions"][W[-1]].isoformat() >= hold
    report = {"ticket": TICKET, "label": LABEL, "holdout": (HOLDOUT_INSIDE if inside else HOLDOUT_OUTSIDE).format(hold=hold),
              "reads_pinned_holdout": inside, "version": study_version(prereg_path), "run_at": datetime.now(IST).isoformat(timespec="seconds"),
              "owner_words": cfg["owner_words"], "question": cfg["question"],
              "window": {"first_session": first.isoformat(), "last_session": arr["sessions"][W[-1]].isoformat(), "sessions_used": len(W),
                         "first_half": f"{first.isoformat()} .. {arr['sessions'][W[G['half_at'] - 1]].isoformat()} ({G['half_at']} sessions)",
                         "second_half": f"{second_from.isoformat()} .. {arr['sessions'][W[-1]].isoformat()} ({len(W) - G['half_at']} sessions)",
                         "left_out": left, "instrument": "NIFTY 50 index, stored Kite 5-minute and daily bars (15-minute = the repo resampler on the 5-minute bars)",
                         "daily_history": {"first": arr["series"].dates[0].isoformat(), "last": arr["series"].dates[-1].isoformat(), "bars": len(arr["series"].dates)},
                         "exit_rule": f"flat by the last bar closing by the plan exit minute {arr['exit_minute']} (shared.session via index_study_common.plan_window); "
                                      f"last signal bar closes by minute {arr['signal_minute']}"},
              "costs": "futures round-trip fee schedule of the entry day (config/costs.yaml via tomorrow_watchlist_stretch_study.fee_pct, percent of the entry "
                       f"price; first session {G['fee'][W[0]]:.4f} %, last {G['fee'][W[-1]]:.4f} %) plus {cfg['trade']['slippage_points']} index point of slippage "
                       "per side (UNCALIBRATED house value); R = points / the stop distance",
              "parameters": cfg, "levels": level_facts(G), "owner_marks_vs_code": owner_comparison(G), "random_seeds": n_seeds, "half_cut_session": second_from.isoformat(), **body}
    if inside and ledger is not None:
        from backtest.core import holdout_once
        holdout_once.record_read("NIFTY_RESEARCH_HOLDOUT", hold, f"{TICKET} hand-levels study", datetime.now(IST).date().isoformat(),
                                 "owner request of 21 Nov 2026 relayed by the lead (T-4331): the past year of NIFTY levels; a descriptive read of a window earlier studies already read",
                                 f"sessions {report['window']['first_session']}..{report['window']['last_session']}: the level reactions and {len(G['specs']) + len(G['naive_specs'])} "
                                 f"pre-declared variants against random levels (version {report['version']})", ledger)
    out_dir.mkdir(parents=True, exist_ok=True)
    write_trades(out_dir / "trades.csv.gz", G, real_res)
    (out_dir / "result.json").write_text(json.dumps(report, indent=1, default=str, sort_keys=False) + "\n", encoding="utf-8")
    print(f"[{_time.time() - t0:5.0f}s] wrote {out_dir}", flush=True)
    return report


def tried_names(cfg: dict) -> list[str]:
    specs = rep.variant_specs(cfg) + rep.naive_specs(cfg)
    names = [s["name"] for s in specs]
    names += [n for s in rep.variant_specs(cfg) for n in rep.sensitivity_names(s["name"], cfg)]
    return names


def register(evaluated_at: str, path: Path | None, prereg_path: Path = PREREG) -> int:
    from backtest import trial_ledger
    cfg = load_prereg(prereg_path)
    rows = trial_ledger.study_rows_for(TICKET, "backtest.tools.hand_levels_study", [LAYER, LAYER_DEV], evaluated_at, study_version(prereg_path), FAMILY,
                                       tried_names(cfg))
    return trial_ledger.register(rows, path or trial_ledger.STUDY_REGISTER)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--data", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--workers", type=int, default=4)
    r.add_argument("--seeds", type=int)
    r.add_argument("--limit-sessions", type=int)
    r.add_argument("--from", dest="first")
    r.add_argument("--to")
    r.add_argument("--warmup-from")
    r.add_argument("--holdout-ledger", help="holdout_spent.jsonl to append the READ event to when the window lies inside the pinned holdout")
    g = sub.add_parser("register")
    g.add_argument("--evaluated-at", required=True)
    g.add_argument("--path")
    a = p.parse_args(argv)
    if a.cmd == "run":
        window = {k: v for k, v in (("from", a.first), ("to", a.to), ("warmup_intraday_from", a.warmup_from)) if v}
        run(Path(a.data), Path(a.out), a.workers, a.seeds, a.limit_sessions, window=window, ledger=Path(a.holdout_ledger) if a.holdout_ledger else None)
    else:
        print(f"registered {register(a.evaluated_at, Path(a.path) if a.path else None)} tries")
    return 0


if __name__ == "__main__":
    sys.exit(main())
