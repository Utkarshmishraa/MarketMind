"""T-4333 (owner 21 Nov 2026: "use the studied alert channel's calls and exit / profit-booking notices to see how they trade"): how the studied
channel trades, from its own stored posts and the results table it published for 16 to 20 Nov 2026. RESEARCH, PURE (no I/O, no bars): every
function takes the parsed audit ideas (``trades.json`` of the R-117 audit) and the stored table, and returns aggregates. Nothing here is
republished; the table is the channel's own claim (UNAUDITED) and every count is small (22 rows over five sessions).

Three things:
1. ``reconcile_days``: the table's own rows against the table's own daily summary (do the rows add up to what the channel says it made).
2. ``parse_check``: our parse of the posts against the table row by row (same day, name, strike, side): does our reading of the closing post agree
   with the status the channel printed. Where the audit ends before the row (it stops on 17 Nov 12:01) the row is "not covered", never a miss.
3. ``payoff_shape``: win / loss / scratch shape of the published rows by status, and the claimed outcome by closing-post label of the audit's
   ideas (``channel_audit.outcome_summary`` per label).

Status words of the table (the channel's own): SL (stop), Early Exit in Profits / Losses, T1 & TSL / T2 & TSL (a target, then the trailing stop),
T1 & EXIT / T2 & EXIT / T2 (a target, then a manual exit), C2C (cost to cost), Ongoing.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date

from backtest.research import channel_audit as au

LABEL = ("UNAUDITED, as stated by the channel: its own published table of 16 to 20 Nov 2026 (22 rows, five sessions) and its own posts; small "
         "n, no verdict. Local research only, nothing republished.")

STATUS_KIND = {
    "SL": "stop",
    "Early Exit in Losses": "early_loss",
    "Early Exit in Profits": "early_profit",
    "T1 & TSL": "target_then_trail",
    "T2 & TSL": "target_then_trail",
    "T1 & EXIT": "target_then_exit",
    "T2 & EXIT": "target_then_exit",
    "T2": "target",
    "C2C": "cost",
    "Ongoing": "open",
}
SCRATCH_PCT = 0.5     # |percent| below this is a scratch (the table rounds to one decimal)
TOLERANCE_PP = 1.5    # percentage points: the table's percent against our own reading of the same posts


def kind_of(status: str) -> str:
    return STATUS_KIND.get(status, "other")


def reconcile_days(table: dict) -> list[dict]:
    """Per day: the rows the table shows against the table's own daily summary (trades, rupees on the ideal basis). ``complete`` when the rows
    add up exactly; ``rows_missing`` when the summary counts more trades than the rows show (a row cut off the screenshot)."""
    rows_by_day: dict[str, list[dict]] = defaultdict(list)
    for r in table["rows"]:
        rows_by_day[r["date"]].append(r)
    out = []
    for day, _wd, n, wins, _losses, _wr, total, _per in table["daily_summary"]:
        rows = rows_by_day.get(day, [])
        counted = [r for r in rows if r["status"] != "Ongoing"]
        rupees = sum(r["pnl_ideal"] for r in counted)
        out.append({"day": day, "rows_shown": len(rows), "trades_in_summary": n, "rupees_in_rows": rupees, "rupees_in_summary": total,
                    "wins_in_rows": sum(1 for r in counted if r["pnl_ideal"] > 0), "wins_in_summary": wins,
                    "complete": len(counted) == n and rupees == total,
                    "rows_missing": max(n - len(counted), 0), "rupees_gap": total - rupees})
    return out


def _find(row: dict, trades: list[dict]) -> list[dict]:
    return [t for t in trades if (t.get("idea_time") or "")[:10] == row["date"] and t.get("underlying") == row["symbol"]
            and t.get("side") == row["side"] and abs(float(t.get("strike") or 0) - float(row["strike"])) < 1e-6]


def parse_check(table: dict, trades: list[dict], audit_end: str | None = None) -> dict:
    """Row by row: is the idea in our audit, and does our reading of its closing posts agree with the printed status. ``audit_end`` is the stamp
    the audit stops at (rows after it are "not covered")."""
    end = audit_end or max((t.get("idea_time") or "" for t in trades), default="")
    rows = []
    for r in table["rows"]:
        if r["date"] > end[:10]:
            rows.append({"day": r["date"], "name": r["symbol"], "status": r["status"], "result": "not covered"})
            continue
        hits = _find(r, trades)
        if not hits:
            rows.append({"day": r["date"], "name": r["symbol"], "status": r["status"], "result": "idea not in the audit"})
            continue
        t = hits[0]
        c = au.claimed(t)
        printed = r["pct_1lot"]
        first = None if c["first"] is None else round(c["first"] * 100, 1)
        final = None if c["final"] is None else round(c["final"] * 100, 1)
        kind = kind_of(r["status"])
        if c["kind"] == "unpriced" or c["kind"] == "suspect":
            res = "audit has the idea, the closing post carries no price" if t.get("close_time") else "audit has the idea, no closing post read"
        elif kind == "stop" and c["kind"] == "stop":
            res = "agrees"
        elif first is not None and final is not None and min(first, final) - TOLERANCE_PP <= printed <= max(first, final) + TOLERANCE_PP:
            res = "agrees"   # the printed percent is the first booking, the last exit, or a mix of the two legs: it lies between them
        elif final is not None and abs(final - printed) <= TOLERANCE_PP:
            res = "agrees"
        else:
            res = "disagrees"
        rows.append({"day": r["date"], "name": r["symbol"], "status": r["status"], "printed_pct_1lot": printed, "audit_first_pct": first,
                     "audit_final_pct": final, "audit_outcome": t.get("outcome"), "result": res})
    c = Counter(x["result"] for x in rows)
    covered = [x for x in rows if x["result"] != "not covered"]
    return {"rows": rows, "counts": dict(c), "covered": len(covered), "agree": c.get("agrees", 0), "disagree": c.get("disagrees", 0),
            "audit_stops_at": end}


def published_payoff(table: dict) -> dict:
    """The win / loss / scratch shape of the published rows (ideal basis and 1-lot basis), by status kind. UNAUDITED, small n."""
    done = [r for r in table["rows"] if r["status"] != "Ongoing"]
    openrows = [r for r in table["rows"] if r["status"] == "Ongoing"]
    out = {"label": LABEL, "closed_rows": len(done), "open_rows": len(openrows)}
    for basis in ("pct_ideal", "pct_1lot"):
        v = [r[basis] for r in done]
        w = [x for x in v if x > SCRATCH_PCT]
        lo = [-x for x in v if x < -SCRATCH_PCT]
        k = len(w)
        out[basis] = {"win": au.rate(k, len(v)), "scratch": len(v) - len(w) - len(lo), "mean_pct": round(sum(v) / len(v), 2),
                      "mean_win_pct": round(sum(w) / len(w), 2) if w else None, "mean_loss_pct": round(-sum(lo) / len(lo), 2) if lo else None,
                      "payoff_ratio": round((sum(w) / len(w)) / (sum(lo) / len(lo)), 2) if w and lo else None}
    by: dict[str, list[dict]] = defaultdict(list)
    for r in done:
        by[kind_of(r["status"])].append(r)
    out["by_status_kind"] = {k: {"n": len(v), "mean_pct_ideal": round(sum(r["pct_ideal"] for r in v) / len(v), 2),
                                 "rupees_ideal": sum(r["pnl_ideal"] for r in v)} for k, v in sorted(by.items())}
    out["rupees_ideal_closed"] = sum(r["pnl_ideal"] for r in done)
    out["open_loss_rupees"] = sum(r["pnl_ideal"] for r in openrows)
    out["note"] = ("A row still shown as Ongoing is counted at its printed figure outside the closed rows: the channel's own daily summaries "
                   "leave it out, so a total that drops it reads better than the books.")
    return out


def by_exit_label(trades: list[dict]) -> dict:
    """Claimed outcome by the closing-post label of the audit's option ideas: n, share, priced share, mean claimed return and R, the win rate."""
    opts = [t for t in trades if au.option_idea(t)]
    labels: dict[str, list[dict]] = defaultdict(list)
    for t in opts:
        labels[t.get("outcome") or "none"].append(t)
    out = {}
    for lab, v in sorted(labels.items(), key=lambda kv: -len(kv[1])):
        s = au.outcome_summary(v)
        out[lab] = {"n": len(v), "share": round(len(v) / len(opts), 4), "priced_or_implied": s["priced_or_implied"],
                    "mean_return": s["mean_return"], "mean_r": s["mean_r"], "win_share": (s["win"] or {}).get("rate"),
                    "minutes_to_close_post": (au.lifecycle(v) or {}).get("minutes_to_close_post")}
    return out


def payoff_shape(trades: list[dict]) -> dict:
    """The audit's option ideas: overall claimed payoff (three return bases, win-rate bounds), the lifecycle (booking, stop to cost, target
    posts, time to close), by instrument and by year, and the exit-label table. Claims, not fills."""
    opts = [t for t in trades if au.option_idea(t)]
    out = {"label": au.LABEL, "ideas": len(opts)}
    for key in ("first", "final", "blend"):
        out[f"claimed_{key}"] = au.outcome_summary(opts, key)
    out["lifecycle"] = au.lifecycle(opts)
    out["by_instrument"] = {k: {"ideas": len(v), "blend": au.outcome_summary(v, "blend"), "lifecycle": au.lifecycle(v)}
                            for k, v in au.group(opts, au.instrument).items()}
    out["by_year"] = {k: au.outcome_summary(v, "blend") for k, v in au.group(opts, lambda t: (t.get("idea_time") or "")[:4]).items()}
    out["by_exit_label"] = by_exit_label(trades)
    names = Counter(t.get("underlying") for t in opts)
    out["underlyings"] = {"distinct": len(names), "top_share": round(sum(n for _k, n in names.most_common(10)) / max(len(opts), 1), 4),
                          "top": names.most_common(10)}
    return out


def first_date(trades: list[dict]) -> date | None:
    stamps = [t.get("idea_time") for t in trades if t.get("idea_time")]
    return date.fromisoformat(min(stamps)[:10]) if stamps else None
