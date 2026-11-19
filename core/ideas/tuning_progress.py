"""Owner 4 Nov 2026 ("how our tuning is going - any update on what has been tuned so far"): the "Tuning so far" block of
GET /api/ideas/research-loop (ideas/research_loop.view), from the stores only:

* the research loop's stored nights (paper-ledger table ``research_loop``): nights run, families searched, trials per
  family (all nights), the best variant of the newest search with its walk-forward fold stability;
* the owner's decisions (ideas store ``ui_prefs``: versioned research configs and rejections): approved, rejected,
  rolled back;
* the committed offline studies (backtest/study_results.py: raw reports + the pre-registered success bars).

Pure: the caller passes what it read. RESEARCH / SIMULATED; nothing here changes a live value, and live cards never read
an approved research version yet (research_loop.LIVE_CARDS), so ``applied_to_live_cards`` is always 0 today.
"""
from __future__ import annotations

SCHEMA = "tuning_progress/1"


def _family_rows(bodies: list[dict]) -> list[dict]:
    """One row per family x side over every stored night (bodies newest first). ``last_state`` / ``last_reason`` /
    ``last_tried``: the newest night's own state, its reason when it did not search, and its session; ``last_session``
    stays the newest night that searched."""
    out: dict[tuple, dict] = {}
    for body in reversed(bodies):   # oldest first, so the newest night's figures win
        for row in ((body.get("search") or {}).get("families") or []):
            key = (row.get("family"), row.get("side"))
            cur = out.setdefault(key, {"family": key[0], "side": key[1], "nights_searched": 0, "trials": 0,
                                       "trial_budget": None, "last_session": None, "last_state": None, "best": None,
                                       "baseline_r": None, "candidates_found": 0})
            cur["last_state"] = row.get("state")
            # T-3898: a night that did not search (FAILED, NO_TRADES, a budget stop) says why and when, also when it is
            # the family's first night (17 Nov: 44 EMA pullback CE / PE read "FAILED, 0 nights" with no reason)
            cur["last_tried"] = body.get("session")
            cur["last_reason"] = None if row.get("state") == "DONE" else (row.get("reason") or "no reason was recorded")
            if row.get("state") != "DONE":
                continue
            best = row.get("best") or {}
            folds = {k: v for k, v in (best.get("fold_r") or {}).items() if isinstance(v, (int, float))}
            cur.update(nights_searched=cur["nights_searched"] + 1, last_session=body.get("session"),
                       trials=int(row.get("attempts_all_nights") or row.get("attempts") or 0),
                       trial_budget=row.get("trial_budget"), baseline_r=(row.get("baseline") or {}).get("objective_r"),
                       candidates_found=cur["candidates_found"] + int(row.get("candidates") or 0),
                       best={"changed": best.get("changed"), "objective_r": best.get("objective_r"),
                             "positive_share": best.get("positive_share"), "worst_fold": best.get("worst_fold"),
                             "folds": len(folds), "folds_positive": sum(1 for v in folds.values() if v > 0),
                             "status": best.get("status")} if best else None)
    return sorted(out.values(), key=lambda r: (str(r["family"]), str(r["side"])))


def _decisions(cfgs: dict, decided: dict) -> dict:
    history = [h for row in cfgs.values() for h in (row.get("history") or [])]
    in_force = [{"family": f, "side": s, "version": row.get("version"), "action": row.get("action")}
                for (f, s), row in sorted(cfgs.items())]
    return {"approved": sum(1 for h in history if h.get("action") == "APPROVED"),
            "rolled_back": sum(1 for h in history if h.get("action") == "ROLLED_BACK"),
            "rejected": sum(1 for d in decided.values() if str(d.get("decision") or "REJECTED") == "REJECTED"),
            "in_force": [r for r in in_force if r["action"] == "APPROVED"]}


TIMEFRAMES = ("5m", "15m", "30m", "60m", "D")
TIMEFRAME_LABEL = "MODELLED / RESEARCH"


def _compact(r: dict, source: str) -> dict:
    sel, oos = r.get("selection") or {}, r.get("oos") or {}
    return {"timeframe": r.get("timeframe"), "variant": r.get("variant"), "family": r.get("family"),
            "instrument": r.get("instrument"), "live_family": bool(r.get("live_family")), "status": r.get("status"),
            "selection_r": sel.get("mean_net_r"), "oos_r": oos.get("mean_net_r"), "trades": sel.get("trades"),
            "oos_trades": oos.get("trades"), "positive_years": r.get("positive_years"), "source": source,
            "label": TIMEFRAME_LABEL}


def timeframe_rows(bodies: list[dict], studies: list[dict], top: int = 8) -> dict:
    """T-2770: the strategy matrix by timeframe for the Tuning and Performance cards: per timeframe the newest nightly
    slice (research_loop body ``matrix``), else the newest committed strategy_matrix study; the best rows by the
    pre-registered ranking (status, then selection mean net R; out of sample never chooses) plus every live-family row
    (the live families' signal re-sampled on that timeframe); ``top`` = the matrix rows per timeframe on the card.
    MODELLED / RESEARCH: the live cards keep their own 5-minute evidence."""
    picked: dict[str, tuple[str, list]] = {}
    for body in bodies:   # newest first
        for s in ((body.get("matrix") or {}).get("timeframes") or []):
            if s.get("state") == "DONE" and s.get("timeframe") not in picked:
                picked[s["timeframe"]] = (f"nightly {body.get('session')}", s.get("rows") or [])
    for st in studies:    # newest first
        if st.get("kind") != "strategy_matrix":
            continue
        for tf in TIMEFRAMES:
            mine = [r for r in st.get("rows") or [] if r.get("timeframe") == tf]
            if mine and tf not in picked:
                picked[tf] = (f"study {st.get('ran')}", mine)
    rows, counts = [], []
    for tf in TIMEFRAMES:
        if tf not in picked:
            continue
        source, mine = picked[tf]
        ranked = sorted(mine, key=lambda r: (r.get("status") != "SUPPORTED", r.get("status") != "PROMISING",
                                             -((r.get("selection") or {}).get("mean_net_r") or -9)))
        keep = [r for r in ranked if not r.get("live_family")][:top] + [r for r in ranked
                                                                                     if r.get("live_family")]
        rows += [_compact(r, source) for r in keep]
        counts.append({"timeframe": tf, "source": source, "variants": len(mine),
                       "promising": sum(1 for r in mine if r.get("status") in ("PROMISING", "SUPPORTED")),
                       "supported": sum(1 for r in mine if r.get("status") == "SUPPORTED")})
    return {"label": TIMEFRAME_LABEL, "timeframes": counts, "rows": rows,
            "note": "Research rows on modelled option prices, development sessions only; the live idea cards keep "
                    "their own 5-minute evidence and nothing here changes them."}


FORWARD_TRIAL = "T-2770"


def forward_candidate(rows: list[dict], spec: dict) -> dict:
    """T-2770: the forward PAPER-only research idea type (backtest/tools/forward_paper_trial.py TRIALS["T-2770"]) from
    the forward trial ledger's rows. Watch only (T-2688): never a card, never ready to take."""
    mine = [r for r in rows if r.get("trial") == FORWARD_TRIAL]
    nets = [float(n) for r in mine for n in (r.get("nets") or [])]
    return {"trial": FORWARD_TRIAL, "variant": (spec.get("variants") or [None])[0], "start": spec.get("start"),
            "label": "PAPER TRIAL / SIMULATED · RESEARCH: watch only, never ready to take",
            "ready_to_take": False, "sessions": len({r.get("session") for r in mine}), "trades": len(nets),
            "net_total": round(sum(nets), 2) if nets else None,
            "net_per_trade": round(sum(nets) / len(nets), 1) if nets else None,
            "rule": "NIFTY BANK Supertrend(7,4) flip on 30-minute bars, ATM option, exit on the opposite flip or at "
                    "the plan exit; MODELLED premium, 1 lot, after costs"}


def summary(bodies: list[dict], cfgs: dict, decided: dict, studies: list[dict], forward: dict | None = None) -> dict:
    nights = sorted(b.get("session") for b in bodies if b.get("session"))
    families = _family_rows(bodies)
    decisions = _decisions(cfgs, decided)
    if decisions["in_force"]:
        live = (f"{len(decisions['in_force'])} approved research version(s) are measured by the research loop; nothing "
                "has been applied to live cards yet (they still use the config files).")
    else:
        live = "Nothing has been approved and nothing has been applied to live cards yet."
    return {"schema": SCHEMA, "label": "RESEARCH / SIMULATED",
            "nights": {"count": len(nights), "first": nights[0] if nights else None, "last": nights[-1] if nights else None,
                       "candidates_found": sum(len(b.get("candidates") or []) for b in bodies)},
            "families": families, "trials_total": sum(f["trials"] for f in families),
            "decisions": decisions, "applied_to_live_cards": 0, "live_cards": live,
            "by_timeframe": timeframe_rows(bodies, studies), "forward_candidate": forward,
            "studies": [{k: v for k, v in s.items() if k != "rows"} for s in studies]}
