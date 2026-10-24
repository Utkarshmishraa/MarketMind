"""T-1460 (withdraw the older idea when the opposite direction posts) and T-1461 (hold entries against the current
regime): the LIVE half of the pre-registered studies (docs/designs/T-1460-study.md, T-1461-study.md). The staged-lane
replay half is ``replay_lab.tools.direction_rules_study`` (unchanged).

RECORDED LIVE DATA, research only: reads a read-only COPY of the decisions database and the cached 1-minute bars;
never downloads, never writes a database, changes no rule.

    python -m replay_lab.studies.idea_rules_study --db /var/tmp/a13/orch.sqlite3 --data-dir /var/tmp/a13/data \\
        --out /var/tmp/a13/idea_rules.json
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Callable

from orchestrator.ideas.intraday_regime import CURRENT, TREND_DIRECTION, alignment
from orchestrator.ideas.series import bars_from_kite
from orchestrator.regime_vocab import to_canonical
from replay_lab.baseline import expectancy_interval, wilson_interval
from replay_lab.studies.live_ideas import load, paired_difference
from replay_lab.tools.direction_rules_study import arbiter

MIN_N = 30                 # config/validation.yaml reporting.min_n
MIN_TRADE_CHANGING = 10    # T-1460 pre-registration, decision rule 1
ALIGNMENTS = ("AGAINST", "WITH", "NEUTRAL", "UNKNOWN")


# ── T-1460 ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def withdraw_rows(lines: list[dict], price_at: Callable[[dict, datetime], float | None]) -> list[dict]:
    """One row per older idea at the FIRST opposite post that found it live: KEPT R (what happened) and WITHDRAWN R
    (PENDING: no trade = 0; ACTIVE: closed at its own contract's 1-minute close at the post, before costs)."""
    by_id = {r["id"]: r for r in lines}
    first: dict[str, dict] = {}
    for p in sorted(arbiter(lines)["pairs"], key=lambda p: p["newer_post"]):
        first.setdefault(p["older"], p)
    rows = []
    for older_id, p in first.items():
        a, b = by_id[older_id], by_id[p["newer"]]
        post = datetime.fromisoformat(p["newer_post"])
        kept = (a["realised_r"] if a["entered"] else 0.0)
        row = {"session": a["session"], "symbol": a["symbol"], "older": older_id, "older_family": a["family"],
               "older_label": a["contract"].get("label") or a["symbol"], "newer": b["id"],
               "newer_label": b["contract"].get("label") or b["symbol"], "post": p["newer_post"],
               "older_state": p["older_state"], "older_first_outcome": a["first_outcome"], "kept_r": kept}
        if p["older_state"] == "PENDING":
            later = a["entered"] and a["act"] is not None and a["act"] > post
            row.update(later_entered=later, withdrawn_r=0.0, trade_changing=bool(later),
                       priced=True)
        else:
            px = price_at(a, post)
            sign = 1 if str(a["side"]).upper() == "BUY" else -1
            ok = px is not None and a["entry_price"] and a["risk_points"]
            row.update(later_entered=False, exit_price_at_post=px, priced=bool(ok),
                       withdrawn_r=round(sign * (px - a["entry_price"]) / a["risk_points"], 4) if ok else None,
                       trade_changing=bool(ok))
        row["no_result"] = row["kept_r"] is None
        rows.append(row)
    return rows


def withdraw_summary(rows: list[dict]) -> dict:
    changing = [r for r in rows if r["trade_changing"] and r["kept_r"] is not None and r["withdrawn_r"] is not None]
    diffs = [r["withdrawn_r"] - r["kept_r"] for r in changing]
    pending_later = [r for r in rows if r["older_state"] == "PENDING" and r["later_entered"]]
    out = {"pairs": len(rows), "by_session": dict(Counter(r["session"] for r in rows)),
           "by_older_state": dict(Counter(r["older_state"] for r in rows)),
           "pending_never_entered": sum(1 for r in rows if r["older_state"] == "PENDING" and not r["later_entered"]),
           "pending_later_entered": len(pending_later),
           "pending_later_entered_r": [r["kept_r"] for r in pending_later],
           "active_priced": sum(1 for r in rows if r["older_state"] == "ACTIVE" and r["priced"]),
           "trade_changing_with_result": len(changing),
           "withdrawn_minus_kept_sum_r": round(sum(diffs), 4) if diffs else 0.0,
           "too_small": len(changing) < MIN_TRADE_CHANGING}
    out["removed_a_winner"] = any(r["kept_r"] is not None and r["kept_r"] > 0 for r in pending_later)
    if len(changing) >= MIN_TRADE_CHANGING:
        out["withdrawn_minus_kept_mean"] = expectancy_interval(diffs, [r["session"] for r in changing])
    return out


class MinuteBars:
    """Close of the 1-minute bar containing ``at`` for an idea's own instrument (option contract or stock), from the
    cached files; None when the file or the minute is missing (never imputed)."""

    def __init__(self, data_dir: str | Path):
        self.data = Path(data_dir)
        self._cache: dict[str, dict] = {}

    def _series(self, name: str, option: bool) -> dict:
        if name not in self._cache:
            path = self.data / "universe" / ("options_minute" if option else "minute") / f"{name}.json"
            bars = {}
            if path.exists():
                raw = json.loads(path.read_text(encoding="utf-8"))
                bars = {b.ts: b.close for b in bars_from_kite(raw["candles"] if isinstance(raw, dict) else raw)}
            self._cache[name] = bars
        return self._cache[name]

    def __call__(self, idea: dict, at: datetime) -> float | None:
        option = idea["kind"] == "OPTION"
        name = idea["tradingsymbol"] if option else str(idea["symbol"]).replace(" ", "_")
        return self._series(name, option).get(at.replace(second=0, microsecond=0))


# ── T-1461 ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def align_view_a(r: dict) -> str:
    """The regime stamped at detection (native label re-mapped with FORMING, as T-1354) against the idea."""
    canonical = to_canonical(r["regime_native"])["canonical"]
    return alignment(r["kind"], r["side"], r["contract"], {"direction": TREND_DIRECTION.get(canonical)})


def align_view_b(r: dict) -> tuple[str, bool] | None:
    """(alignment, fresh) from the entry's own intraday_regime evidence (23 Oct on), or None without it."""
    ev = r.get("intraday_evidence")
    if not ev:
        return None
    return ev.get("alignment") or "UNKNOWN", (ev.get("regime") or {}).get("basis") == CURRENT


def group_stats(rows: list[dict]) -> dict:
    res = [r for r in rows if r["realised_r"] is not None]
    t1 = sum(r["first_outcome"] == "T1" for r in rows)
    stop = sum(r["first_outcome"] == "STOP" for r in rows)
    return {"entries": len(rows), "with_result": len(res), "sessions": len({r["session"] for r in res}),
            "first_outcome": dict(Counter(r["first_outcome"] for r in rows)),
            "t1_before_stop": t1, "stop_first": stop,
            "t1_rate": round(t1 / (t1 + stop), 4) if t1 + stop else None, "t1_wilson95": wilson_interval(t1, t1 + stop),
            "sum_r": round(sum(r["realised_r"] for r in res), 3),
            "mean_r": expectancy_interval([r["realised_r"] for r in res], [r["session"] for r in res]),
            "small_sample": len(res) < MIN_N}


def regime_summary(lines: list[dict]) -> dict:
    entries = [r for r in lines if r["entered"]]
    for r in entries:
        r["align_a"] = align_view_a(r)
        b = align_view_b(r)
        r["align_b"], r["fresh_b"] = (b if b else (None, False))
    sessions = sorted({r["session"] for r in entries})
    pick = lambda rows, a: [r for r in rows if r["align_a"] == a]  # noqa: E731
    pts = lambda rows: [(r["session"], r["realised_r"]) for r in rows if r["realised_r"] is not None]  # noqa: E731
    view_b = [r for r in entries if r["align_b"] is not None]
    fresh = [r for r in view_b if r["fresh_b"]]
    return {
        "view_a": {a: group_stats(pick(entries, a)) for a in ALIGNMENTS},
        "view_a_by_session": {s: {a: group_stats(pick([r for r in entries if r["session"] == s], a))
                                  for a in ("AGAINST", "WITH")} for s in sessions},
        "view_a_against_minus_with": paired_difference(pts(pick(entries, "AGAINST")), pts(pick(entries, "WITH"))),
        "view_b_sessions": sorted({r["session"] for r in view_b}),
        "view_b_all": {a: group_stats([r for r in view_b if r["align_b"] == a]) for a in ALIGNMENTS},
        "view_b_fresh": {a: group_stats([r for r in fresh if r["align_b"] == a]) for a in ALIGNMENTS},
        "view_b_basis": dict(Counter(((r["intraday_evidence"] or {}).get("regime") or {}).get("basis") for r in view_b)),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", required=True, help="a read-only COPY of a decisions database backup")
    parser.add_argument("--data-dir", required=True, help="the copied replay-data caches (universe/minute, options_minute)")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    lines = load(args.db)
    rows = withdraw_rows(lines, MinuteBars(args.data_dir))
    report = {"label": "RECORDED LIVE DATA, research only (T-1460 / T-1461); no rule changed",
              "sessions": sorted({r["session"] for r in lines}), "ideas": len(lines),
              "entries": sum(1 for r in lines if r["entered"]),
              "t1460": {"summary": withdraw_summary(rows), "rows": rows},
              "t1461": regime_summary(lines)}
    Path(args.out).write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("sessions", "ideas", "entries")}))
    print("T-1460", json.dumps(report["t1460"]["summary"], default=str))
    for key in ("view_a", "view_a_against_minus_with", "view_b_basis", "view_b_fresh"):
        print("T-1461", key, json.dumps(report["t1461"][key], default=str))


if __name__ == "__main__":
    main()
