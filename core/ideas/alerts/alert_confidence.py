"""T-3200 (owner, 7 Nov 2026: "then lets have range of confidence on them ? like currently its 35-45% range as u stated"): a label on every option idea alert, never a promise. The one thing that reads it to decide is the alert filter's rising bar (``alert_filter.judge``), and only whether an idea sounds; it never approves, sizes or orders.

"Right about 35-45 % on 420 like this" = how often alerts like it reached the first target before the stop, with an honest interval (whole sessions resampled, because ideas of one day move together), the sample, net rupees a
lot beside it and the session count. Under the minimum sample a bucket says "too few to say". Recorded premiums only live; a modelled figure would say modelled.

Buckets, few on purpose: the row group, the ladder rung (``all`` while the filter is off), index or stock, side. A thin bucket falls to the same without the row group, then says too few.
Where the figures come from: ``config/alert_confidence_seed.json`` (per bucket, per session, from ``backtest.tools.alert_noise_search --bands``) and, nightly, the forward record (``python -m ideas.alert_confidence_job``), merged by session,
so the label's session count grows by itself. Pure apart from ``read_table``.
"""
from __future__ import annotations

import json
import logging
import random
from pathlib import Path
from typing import Iterable, Mapping

from shared.contracts.money import rupees

_log = logging.getLogger(__name__)
SEED = Path(__file__).resolve().parents[2] / "config" / "alert_confidence_seed.json"
TABLE_NAME = "alert_confidence.json"
DETAIL_KEY = "confidence"
REGIMES = ("up", "sideways", "down")
ALL_TIERS = "all"
MIN_ALERTS, MIN_SESSIONS = 50, 5     # below this: "too few to say". UNCALIBRATED; the calibration table in the search report is the check
ROUND_TO = 5                         # the interval is shown outward to the nearest 5 %: more digits than the sample holds would read as a promise
DRAWS = 1000
SEED_RNG = 20261107
TOO_FEW = "Right: too few alerts like this to say"
BASIS = "first target before the stop, recorded premiums"
_table_cache: dict = {}


def family_group(family: str | None) -> str:
    """The few row groups a bucket keeps. A new family falls to ``other``."""
    name = str(family or "")
    if name.startswith("STAGED"):
        return "staged"
    if name.startswith("INTRADAY"):
        return "intraday"
    if name in ("BREAKOUT", "PULLBACK"):
        return "engine"
    if name.startswith("MY_DEMA_10_20_15"):
        return "my 15-min breakdown"
    if name.startswith("MY_STRONG"):
        return "my running trend"
    if "HOLD" in name:
        return "my stock hold"
    if name.startswith(("MY_EMA", "MY_DEMA", "MY_STOCK")):
        return "my stock cross"
    if name.startswith("MY_"):
        return "my index"
    return "other"


def bucket(group: str, tier: str, is_index: bool, side: str) -> str:
    return f"{group}|{tier}|{'index' if is_index else 'stock'}|{side}"


def wider(key: str) -> str:
    """The same bucket with any row group of its own stream: the engine's ideas and the owner's setups are never pooled."""
    group, tier, who, side = key.split("|")
    return f"{'my *' if group.startswith('my') else 'engine *'}|{tier}|{who}|{side}"


def accumulate(rows: Iterable[Mapping]) -> dict[str, dict[str, list]]:
    """{bucket: {session: [alerts, first-target wins, net rupees]}} from rows {session, group, tier, is_index, side, t1, net_rs}; each row counts in its bucket and its wider bucket."""
    out: dict[str, dict[str, list]] = {}
    for r in rows:
        key = bucket(r["group"], r["tier"], r["is_index"], r["side"])
        keys = [key, wider(key)]
        if r.get("regime"):
            keys.append(f"{wider(key)}|{r['regime']}")
        for k in keys:
            cell = out.setdefault(k, {}).setdefault(r["session"], [0, 0, 0.0])
            cell[0] += 1
            cell[1] += int(bool(r["t1"]))
            cell[2] += float(r["net_rs"])
    return out


def merge(seed: Mapping, forward: Mapping) -> dict:
    """Forward sessions over the seed's, session by session: a session the forward record holds replaces the seed's figure, never adds to it."""
    out = {k: dict(v) for k, v in seed.items()}
    for key, days in forward.items():
        out.setdefault(key, {}).update(days)
    return out


def interval(days: Mapping[str, list], draws: int = DRAWS, seed: int = SEED_RNG) -> tuple[float, float]:
    """95 % of the first-target share over resampled whole sessions, in %."""
    cells = list(days.values())
    rng = random.Random(seed)
    means = []
    for _ in range(draws):
        n = wins = 0
        for cell in rng.choices(cells, k=len(cells)):
            n += cell[0]
            wins += cell[1]
        means.append(wins / n * 100 if n else 0.0)
    means.sort()
    return means[int(0.025 * draws)], means[int(0.975 * draws)]


def _round_out(low: float, high: float, step: int = ROUND_TO) -> tuple[int, int]:
    down = int(low // step * step)
    up = int(-(-high // step) * step)
    return max(down, 0), min(up, 100)


def summarise(days: Mapping[str, list], modelled: bool = False, widen: float = 1.0) -> dict:
    """One bucket's figures; ``enough`` False when under the minimum sample. ``widen``: the factor the calibration check set on the half-width (the search report says why)."""
    n = sum(c[0] for c in days.values())
    alive = sum(1 for c in days.values() if c[0])
    out = {"alerts": n, "sessions": alive, "modelled": modelled, "enough": n >= MIN_ALERTS and alive >= MIN_SESSIONS}
    if n:
        out["win_pct"] = round(sum(c[1] for c in days.values()) / n * 100, 1)
        out["net_rs"] = round(sum(c[2] for c in days.values()) / n)
    if out["enough"]:
        low, high = interval(days)
        centre = out["win_pct"]
        out["band"] = _round_out(centre - (centre - low) * widen, centre + (high - centre) * widen)
    return out


def build(cells: Mapping[str, Mapping[str, list]], as_of: str, modelled: bool = False, widen: float = 1.0) -> dict:
    """The table the alerts read."""
    sessions = sorted({s for days in cells.values() for s in days})
    return {"schema": "alert_confidence/1", "as_of": as_of, "sessions": len(sessions), "first": sessions[0] if sessions else None, "last": sessions[-1] if sessions else None, "basis": BASIS,
            "min_alerts": MIN_ALERTS, "min_sessions": MIN_SESSIONS, "widen": widen, "buckets": {k: summarise(days, modelled, widen) for k, days in cells.items()}}


def find(table: Mapping | None, group: str, tier: str, is_index: bool, side: str) -> dict | None:
    """The row's own bucket, else the same with any row group; None when neither has the sample."""
    buckets = (table or {}).get("buckets") or {}
    key = bucket(group, tier, is_index, side)
    for k in (key, wider(key)):
        got = buckets.get(k)
        if got and got.get("enough"):
            return {**got, "bucket": k}
    return None


def regime_words(table: Mapping | None, key: str) -> str:
    """ "in up markets 40-50 %, in sideways 20-30 %", for the regimes with the sample; a regime without it stays unsaid here and the line says which were not seen."""
    buckets = (table or {}).get("buckets") or {}
    parts, missing = [], []
    for word in REGIMES:
        got = buckets.get(f"{wider(key)}|{word}")
        if got and got.get("enough"):
            parts.append(f"in {word} markets {got['band'][0]}-{got['band'][1]} %")
        else:
            missing.append(word)
    text = ", ".join(parts)
    if missing:
        text = f"{text}; {' and '.join(missing)}: too few to say" if text else f"{' and '.join(missing)}: too few to say"
    return text


def words(found: Mapping | None, table: Mapping | None) -> str:
    """The one line on the alert. A label: it says how often, on how many, over how many sessions."""
    if found is None:
        return f"{TOO_FEW}."
    low, high = found["band"]
    money = found.get("net_rs")
    net = f", net {rupees(money, signed=True)} a lot" if money is not None else ""
    kind = "modelled" if found.get("modelled") else "paper"
    return f"Right about {low}-{high} % on {found['alerts']:,d} like this ({BASIS}{net}; {kind}, {found['sessions']} sessions; {regime_words(table, found['bucket'])}). A label, not a promise."


def label(table: Mapping | None, family: str | None, tier: str, is_index: bool, side: str) -> dict:
    """{line, band, alerts, sessions, bucket} for one idea: what the alert and the Desk show."""
    found = find(table, family_group(family), tier, is_index, side)
    return {"line": words(found, table), "band": (found or {}).get("band"), "alerts": (found or {}).get("alerts"), "sessions": (found or {}).get("sessions"), "win_pct": (found or {}).get("win_pct"),
            "net_rs": (found or {}).get("net_rs"), "bucket": (found or {}).get("bucket")}


def read_table(ledger_db: str | Path | None) -> dict | None:
    """The nightly table beside the paper ledger, else the seed; both unreadable: None, and the alert says too few. Cached by file time."""
    candidates = [Path(ledger_db).with_name(TABLE_NAME)] if ledger_db else []
    for path in [*candidates, SEED]:
        try:
            stamp = path.stat().st_mtime
            if _table_cache.get("path") == path and _table_cache.get("stamp") == stamp:
                return _table_cache["table"]
            raw = json.loads(path.read_text(encoding="utf-8"))
            table = raw if "buckets" in raw else build(raw["cells"], str(raw.get("as_of") or ""), bool(raw.get("modelled")), float(raw.get("widen") or 1.0))
            _table_cache.update(path=path, stamp=stamp, table=table)
            return table
        except (OSError, ValueError, KeyError, TypeError):
            _log.info("alert_confidence_table_unreadable path=%s", path)
    return None
