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
    """One row per family x side over every stored night (bodies newest first)."""
    out: dict[tuple, dict] = {}
    for body in reversed(bodies):   # oldest first, so the newest night's figures win
        for row in ((body.get("search") or {}).get("families") or []):
            key = (row.get("family"), row.get("side"))
            cur = out.setdefault(key, {"family": key[0], "side": key[1], "nights_searched": 0, "trials": 0,
                                       "trial_budget": None, "last_session": None, "last_state": None, "best": None,
                                       "baseline_r": None, "candidates_found": 0})
            cur["last_state"] = row.get("state")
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


def summary(bodies: list[dict], cfgs: dict, decided: dict, studies: list[dict]) -> dict:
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
            "studies": studies}
