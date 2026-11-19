"""T-3451 (owner's 13 Nov 2026 outside review): a CUSUM decay monitor on each research rule's LIVE (forward) signal-minus-control
series, plus one portfolio CUSUM over the index rules. RESEARCH, decision support only: a breach is a labelled decay warning on the
rule's Backtest row and one WARNING line (shared.observability -> Operations); it never pauses, switches off or blocks a strategy or
an alert (owner: improve, never switch off; D-013).

The series: per rule line, the day's mean net after costs of the rule's primary reading minus the same line of its no-signal control
(``research_rules`` tiers[line].control), on days both traded. Rules without a control are not monitored (said in the result).

* Baseline: mu and sigma of that series on the rule's DEVELOPMENT span only (``dev/<rule>.json`` series; any day on or after the
  development's ``holdout_from`` is dropped, so the holdout is never read), per India VIX bucket (the stored daily VIX close of the
  session BEFORE the day, ``backtest.tools.vix_history``; edges in config). A bucket with fewer than ``min_bucket_days`` days uses the
  whole development span's mu and sigma (said per day as ``basis``).
* Event days masked in both spans: market-wide RBI policy / Union Budget days and index expiry days from the stored sources
  (market_events repository, config/event_calendar.yaml, session_schedule special sessions). The series is daily, so an expiry day is masked
  whole (the afternoon cannot be cut out of a daily figure). Days before the sources begin are not masked: the count is reported.
* CUSUM (Page 1954, Biometrika 41(1/2) 100-115, https://doi.org/10.1093/biomet/41.1-2.100): one-sided for a fall of the edge,
  z = (x - mu_b) / sigma_b, S = max(0, S - z - k), breach when S > h. k and h in config/validation.yaml ``decay_monitor``: UNCALIBRATED.
* Portfolio: the index rules' lines (universe NIFTY / BANKNIFTY only) combined each day with inverse-variance weights (1 / the line's
  development variance) over the lines that have a value that day; the same baseline and CUSUM on the combined series.

    python -m backtest.research.decay --session 2026-11-13 [--root R]
Reads only (latest.json, dev/*.json, the VIX file, the event sources); writes ``decay.json`` beside latest.json. Seconds; no Kite, no
order, nothing switched off.
"""
from __future__ import annotations

import argparse
import bisect
import logging
import math
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import yaml

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

SCHEMA = "decay_monitor/1"
FILE_NAME = "decay.json"
CORE = Path(__file__).resolve().parents[2]
VALIDATION_YAML = CORE / "config" / "validation.yaml"
EVENT_CALENDAR = CORE / "config" / "event_calendar.yaml"
DECAY, OK, RECOVERED = "DECAY WARNING", "OK", "RECOVERED"
NO_BASELINE, NO_FORWARD, NO_CONTROL = "NO BASELINE", "NO FORWARD DAYS", "NO CONTROL"
CITATION = {"title": "E. S. Page (1954), Continuous Inspection Schemes, Biometrika 41(1/2) 100-115",
            "url": "https://doi.org/10.1093/biomet/41.1-2.100"}
LABEL = ("RESEARCH: CUSUM decay monitor on the forward signal-minus-control series against the development baseline (per India VIX "
         "bucket, event days masked). A warning only: it never switches a strategy off and never blocks an alert. Thresholds UNCALIBRATED.")
KEYS = ("vix_edges", "min_bucket_days", "min_dev_days", "k", "h", "mask_event_types", "expiry_underlyings")


def load_settings(path: Path | None = None) -> dict:
    """The ``decay_monitor`` block of config/validation.yaml. Raises ValueError (nothing is written)."""
    raw = (yaml.safe_load(Path(path or VALIDATION_YAML).read_text(encoding="utf-8")) or {}).get("decay_monitor")
    if not isinstance(raw, dict) or any(k not in raw for k in KEYS):
        raise ValueError(f"validation.yaml decay_monitor missing or incomplete (needs {', '.join(KEYS)})")
    cfg = {"vix_edges": [float(x) for x in raw["vix_edges"]], "min_bucket_days": int(raw["min_bucket_days"]),
           "min_dev_days": int(raw["min_dev_days"]), "k": float(raw["k"]), "h": float(raw["h"]),
           "mask_event_types": [str(x) for x in raw["mask_event_types"]],
           "expiry_underlyings": [str(x).upper() for x in raw["expiry_underlyings"]]}
    if cfg["vix_edges"] != sorted(cfg["vix_edges"]) or cfg["k"] < 0 or cfg["h"] <= 0 or min(cfg["min_bucket_days"], cfg["min_dev_days"]) < 2:
        raise ValueError(f"validation.yaml decay_monitor out of range: {raw!r}")
    return cfg


# ------------------------------------------------------------------------------------------------- pure parts

def diff_series(signal: dict | None, control: dict | None) -> dict:
    """{day: signal minus control} on the days both have a value."""
    signal, control = signal or {}, control or {}
    return {d: float(signal[d]) - float(control[d]) for d in sorted(signal) if d in control}


def vix_buckets(days, vix_closes: dict, edges: list[float]) -> dict:
    """{day: bucket index or None}: the bucket of the stored VIX close of the last session BEFORE the day (known at the open)."""
    stamps = sorted(vix_closes)
    out = {}
    for d in days:
        i = bisect.bisect_left(stamps, d) - 1
        out[d] = bisect.bisect_right(edges, float(vix_closes[stamps[i]])) if i >= 0 else None
    return out


def _mu_sd(values: list[float]) -> tuple[float, float] | None:
    if len(values) < 2:
        return None
    mu = sum(values) / len(values)
    sd = math.sqrt(sum((v - mu) ** 2 for v in values) / (len(values) - 1))
    return (mu, sd) if sd > 0 else None


def baseline(dev: dict, buckets: dict, masked: set, holdout_from: str | None, cfg: dict) -> dict | None:
    """mu / sigma of the development series, whole span and per VIX bucket; masked days and any day on or after ``holdout_from`` dropped.
    None when fewer than ``min_dev_days`` days remain or the series has no spread."""
    keep = {d: v for d, v in dev.items() if d not in masked and not (holdout_from and d >= holdout_from)}
    whole = _mu_sd(list(keep.values())) if len(keep) >= cfg["min_dev_days"] else None
    if whole is None:
        return None
    per: dict = {}
    for d, v in keep.items():
        if buckets.get(d) is not None:
            per.setdefault(buckets[d], []).append(v)
    by_bucket = {b: _mu_sd(v) for b, v in per.items() if len(v) >= cfg["min_bucket_days"]}
    return {"days": len(keep), "mu": whole[0], "sd": whole[1], "span": [min(keep), max(keep)],
            "buckets": {b: {"mu": m[0], "sd": m[1], "days": len(per[b])} for b, m in by_bucket.items() if m}}


def cusum(fwd: dict, base: dict, buckets: dict, masked: set, cfg: dict) -> dict:
    """Page's one-sided lower CUSUM over the forward days (masked days skipped). DECAY WARNING while S > h; RECOVERED when it crossed
    h earlier and is back under it; OK otherwise."""
    s, path, breach_on, used = 0.0, [], None, 0
    for d in sorted(fwd):
        if d in masked:
            continue
        b = base["buckets"].get(buckets.get(d))
        mu, sd = (b["mu"], b["sd"]) if b else (base["mu"], base["sd"])
        z = (float(fwd[d]) - mu) / sd
        s = max(0.0, s - z - cfg["k"])
        used += 1
        path.append([d, round(s, 4), "vix bucket" if b else "whole span"])
        if s > cfg["h"] and breach_on is None:
            breach_on = d
    if not used:
        return {"state": NO_FORWARD, "days": 0, "masked": sum(1 for d in fwd if d in masked)}
    state = DECAY if s > cfg["h"] else RECOVERED if breach_on else OK
    return {"state": state, "s": round(s, 4), "h": cfg["h"], "k": cfg["k"], "days": used, "masked": sum(1 for d in fwd if d in masked),
            "breach_on": breach_on, "last": path[-1][0], "path": path[-20:]}


def monitor(dev: dict, fwd: dict, buckets: dict, masked: set, holdout_from: str | None, cfg: dict) -> dict:
    """One series: its baseline and CUSUM."""
    base = baseline(dev, buckets, masked, holdout_from, cfg)
    if base is None:
        return {"state": NO_BASELINE, "reason": f"fewer than {cfg['min_dev_days']} unmasked development days with a control, or no spread"}
    return {**cusum(fwd, base, buckets, masked, cfg),
            "baseline": {"days": base["days"], "span": base["span"], "mu": round(base["mu"], 6), "sd": round(base["sd"], 6),
                         "buckets": {str(b): {k: round(v, 6) if isinstance(v, float) else v for k, v in x.items()}
                                     for b, x in sorted(base["buckets"].items())}}}


def combine(members: list[tuple[dict, float]]) -> dict:
    """{day: inverse-variance weighted mean} over the members ((series, development variance)) with a value that day."""
    days = sorted({d for s, _ in members for d in s})
    out = {}
    for d in days:
        got = [(s[d], 1.0 / var) for s, var in members if d in s and var > 0]
        if got:
            out[d] = sum(v * w for v, w in got) / sum(w for _, w in got)
    return out


# ------------------------------------------------------------------------------------------------- inputs

def masked_days(start: str, end: str, cfg: dict, *, events_dir: Path | None = None, calendar: Path | None = None) -> tuple[set, dict]:
    """Event days in [start, end] from the stored sources, and the count each source gave. A source that cannot be read gives none
    (counted as unreadable in the result, never guessed)."""
    days: set = set()
    counts: dict = {}
    types = set(cfg["mask_event_types"])
    try:
        from market_events.service import events_between
        got = [e for e in events_between(start, end, directory=events_dir)
               if e["event_type"] in types and (e.get("symbol") is None or e["event_type"] == "EXPIRY")
               and (e["event_type"] != "EXPIRY" or str(e.get("symbol") or "").upper() in cfg["expiry_underlyings"])]
        days |= {e["date"] for e in got}
        counts["market_events"] = len({e["date"] for e in got})
    except (OSError, ValueError, KeyError) as exc:
        counts["market_events"] = f"unreadable ({type(exc).__name__})"
    try:   # config/event_calendar.yaml: the dated, sourced market-wide entries (schema in the file's header)
        rows = (yaml.safe_load(Path(calendar or EVENT_CALENDAR).read_text(encoding="utf-8")) or {}).get("events") or []
        cal = {str(r.get("date")) for r in rows if isinstance(r, dict) and str(r.get("kind") or "").upper() in types
               and not r.get("symbols") and start <= str(r.get("date")) <= end}
        days |= cal
        counts["event_calendar"] = len(cal)
    except (OSError, yaml.YAMLError, AttributeError) as exc:
        counts["event_calendar"] = f"unreadable ({type(exc).__name__})"
    from shared import session
    special = {d for d, era in (session.load().special or {}).items()
               if "BUDGET" in types and "budget" in str(getattr(era, "name", "")).lower() and start <= d <= end}
    days |= special
    counts["special_sessions"] = len(special)
    return days, counts


def _read(path: Path) -> dict | None:
    import json
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def run(session: str, out: Path, cfg: dict, vix_closes: dict, masked: set, mask_counts: dict) -> dict:
    """Every rule line with a control: its monitor; the index lines' portfolio monitor. ``out``: the research_rules folder."""
    from backtest.research_rules import PRIMARY
    from shared.contracts.kite_names import is_index
    def key(line: str) -> str:   # research_rules' development cache key of a try: line TAB reading
        return f"{line}\t{PRIMARY}"

    latest = _read(out / "latest.json") or {}
    rules = latest.get("rules") or []
    dev_cache: dict = {}

    def dev_of(name: str) -> tuple[dict, str | None]:
        if name not in dev_cache:
            body = _read(out / "dev" / f"{name}.json") or {}
            dev_cache[name] = (body.get("series") or {}, (body.get("development") or {}).get("holdout_from"))
        return dev_cache[name]

    by_name = {r.get("name"): r for r in rules}
    result, members = {}, []
    days_all = set()
    pairs = []
    for r in rules:
        for line, t in (r.get("tiers") or {}).items():
            ctl = t.get("control")
            if not ctl:
                result.setdefault(r["name"], {})[line] = {"state": NO_CONTROL}
                continue
            sd, hold = dev_of(r["name"])
            cd, chold = dev_of(ctl)
            dev = diff_series(sd.get(key(line)), cd.get(key(line)))
            fwd = diff_series(((r.get("forward") or {}).get("series") or {}).get(line),
                              (((by_name.get(ctl) or {}).get("forward") or {}).get("series") or {}).get(line))
            holdout = min(x for x in (hold, chold) if x) if (hold or chold) else None
            pairs.append((r, line, dev, fwd, holdout))
            days_all |= set(dev) | set(fwd)
    buckets = vix_buckets(days_all, vix_closes, cfg["vix_edges"])
    for r, line, dev, fwd, holdout in pairs:
        got = monitor(dev, fwd, buckets, masked, holdout, cfg)
        got["control"] = r["tiers"][line]["control"]
        result.setdefault(r["name"], {})[line] = got
        universe = set(r.get("universe") or ())
        if universe and all(is_index(u) for u in universe) and got.get("baseline"):
            keep = {d: v for d, v in dev.items() if not (holdout and d >= holdout)}
            members.append((keep, fwd, got["baseline"]["sd"] ** 2))
    if members:
        portfolio = monitor(combine([(d, v) for d, _, v in members]), combine([(f, v) for _, f, v in members]), buckets, masked, None, cfg)
        portfolio["lines"] = len(members)
    else:
        portfolio = {"state": NO_BASELINE, "reason": "no index rule line with a control and a development baseline", "lines": 0}
    body = {"schema": SCHEMA, "label": LABEL, "session": session, "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "settings": cfg, "citation": CITATION, "masked_days": len(masked), "mask_sources": mask_counts,
            "vix_days": len(vix_closes), "rules": result, "portfolio": portfolio}
    for name, lines in result.items():
        for line, got in lines.items():
            if got.get("state") == DECAY:
                _log.warning("strategy_decay_warning session=%s rule=%s line=%s since=%s cusum=%s h=%s (warning only: nothing switched off)",
                             session, name, line, got.get("breach_on"), got.get("s"), got.get("h"))
    if portfolio.get("state") == DECAY:
        _log.warning("strategy_decay_warning session=%s rule=PORTFOLIO lines=%s since=%s cusum=%s h=%s (warning only: nothing switched off)",
                     session, portfolio["lines"], portfolio.get("breach_on"), portfolio.get("s"), portfolio.get("h"))
    return body


def main(argv=None) -> int:  # pragma: no cover - process entry; run() carries the logic
    import json
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--session", required=True)
    parser.add_argument("--root", type=Path)
    args = parser.parse_args(argv)
    from backtest.research_rules import out_dir
    from backtest.tools.vix_history import load_vix
    try:
        cfg = load_settings()
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    out = out_dir(args.root)
    if not (out / "latest.json").is_file():
        print(f"no research_rules result under {out}: nothing to monitor tonight", flush=True)
        return 0
    vix = {row["ts"].date().isoformat(): row["close"] for row in (load_vix("2000-01-01", args.session, out=(out.parent.parent / "vix")) or [])}
    masked, counts = masked_days("2000-01-01", args.session, cfg)
    body = run(args.session, out, cfg, vix, masked, counts)
    tmp = out / (FILE_NAME + ".tmp")
    tmp.write_text(json.dumps(body, indent=1, sort_keys=True, default=str), encoding="utf-8")
    tmp.replace(out / FILE_NAME)
    warned = sum(1 for lines in body["rules"].values() for g in lines.values() if g.get("state") == DECAY)
    print(f"decay monitor {args.session}: {sum(len(v) for v in body['rules'].values())} rule lines, {warned} decay warnings, "
          f"portfolio {body['portfolio']['state']}, {len(masked)} event days masked", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
