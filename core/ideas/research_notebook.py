"""T-3774 (roadmap Phase 4, design V-20 of the product-vision review): the research notebook, one register of every rule the
research library has tested or is waiting to test: its hypothesis, where it came from, the data window it was developed on,
its cost model, how many trades that gave, the net result after costs, the grade, how many times the holdout was read and
what the library says next. Institutional research-notebook practice: a dead idea stays visible, so nobody tests it again by
accident.

Built only from the night's research rule library (backtest.research_rules.view(), the same body GET
/api/ideas/backtest/view/research-rules serves), through the one reader of a rule's primary line
(ideas.ideas.my_strategies.nightly_of). Every figure is the library's own: nothing is computed here but wording and order.
RESEARCH, NOT CERTIFIED, paper, not advice: no row is an idea, an alert, a gate, a size or an order.

Honest gaps, said on the page rather than filled: a per-rule holdout read count is not recorded (the holdout is spent by
programs of studies, not by rules), so the register carries the library's own count of reads in its header; the paper
trials and the dead families of the old backtest are not rows of the library and are not here yet (next step: add them as
a second source of rows)."""
from __future__ import annotations

import re
from typing import Any

_TICKET = re.compile(r"\bT-\d{3,}\b[:;,]?\s*")


def _plain(text: Any) -> str:
    """The library's words without ticket numbers (none on screen): 'night 3 (T-3634: the heaviest ...)' -> 'night 3 (the heaviest ...)'."""
    return _TICKET.sub("", str(text or "")).strip()


LABEL = ("RESEARCH · NOT CERTIFIED · paper, not advice. Every rule the research library has tested or is waiting to test, "
         "graded on its own net after costs. Nothing here is an idea, an alert or an order.")
GRADE_WORDS = {"PROVEN": "Proven", "SMALL EDGE": "Small edge", "NO EDGE": "No edge yet"}
GRADE_ORDER = {"PROVEN": 0, "SMALL EDGE": 1, "NO EDGE": 2}
SOURCE_LIVE = "Your live setup (My strategy)"
SOURCE_LIBRARY = "Research library"
VERDICT = {"PROVEN": "Proven: it passed every check the library runs.",
           "SMALL EDGE": "Small edge: used only as a labelled tilt, never as a reason by itself.",
           "NO EDGE": "No edge found yet: do not test it again without a new reason."}
NEXT = {"PROVEN": "Keep watching its forward sessions for decay.",
        "SMALL EDGE": "Collect forward sessions; it is promoted only when the library's own checks pass.",
        "NO EDGE": "Leave it; a new variant needs its own hypothesis written first."}
UNGRADED = {"WAITING_BUDGET": "Not graded yet: waiting for a night with room (the heaviest rules are spread across nights).",
            "UNAVAILABLE": "Cannot be tested yet.", "CONTROL": "A no-signal baseline, never graded."}
# the library's decay monitor (a CUSUM on the forward signal-minus-control series: a warning only, never a switch) in words
DECAY_WORDS = {"OK": "No decay warning", "DECAY WARNING": "Decay warning: its forward results fell against its development baseline",
               "NO CONTROL": "Not watched: no no-signal control to compare with", "NO FORWARD DAYS": "Not watched yet: no forward sessions"}


def _holdout(research: dict) -> dict:
    """The library's own holdout record, as served: how many reads, by which window, and the words it wrote."""
    dev = research.get("development") if isinstance(research.get("development"), dict) else {}
    reads = [r for r in dev.get("holdout_reads") or [] if isinstance(r, dict)]
    return {"state": dev.get("holdout") or "not recorded", "from": dev.get("holdout_from"),
            "reads": sum(int(r.get("reads") or 0) for r in reads),
            "windows": [{"window": r.get("window"), "reads": int(r.get("reads") or 0)} for r in reads]}   # the library's own words name tickets: not served


def _scope(rule: dict) -> str:
    universe = rule.get("universe") or []
    names = [("F&O stocks" if str(n) == "FNO_STOCKS" else str(n)) for n in (universe if isinstance(universe, list) else [universe]) if n]
    return ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")


def _row(rule: dict, research: dict) -> dict:
    from ideas.ideas import my_strategies as my
    name = str(rule.get("name") or "")
    state = str(rule.get("state") or "")
    title = str(rule.get("title") or name)
    night = my.nightly_of(name, research) if state in ("OK", "WAITING_BUDGET") else {}
    tier = night.get("tier") if night.get("tier") in GRADE_ORDER else None
    dev = rule.get("development") if isinstance(rule.get("development"), dict) else {}
    span = dev.get("span") if isinstance(dev.get("span"), (list, tuple)) and len(dev["span"]) == 2 else None
    forward = rule.get("forward") if isinstance(rule.get("forward"), dict) else {}
    line = next(iter((rule.get("tiers") or {}).values()), None) if isinstance(rule.get("tiers"), dict) else None
    reasons = [str(x) for x in ((line or {}).get("evidence_reasons") or (line or {}).get("reasons") or []) if x]
    verdict = VERDICT.get(tier) if tier else (UNGRADED.get(state) or rule.get("reason") or "Not graded.")
    row = {"key": name, "title": title, "source": SOURCE_LIVE if title.startswith("My strategy") else SOURCE_LIBRARY,
           "state": state, "grade": tier, "grade_word": GRADE_WORDS.get(tier, "Not graded"),
           "window": {"from": span[0], "to": span[1], "sessions": dev.get("sessions")} if span else None,
           "scope": _scope(rule), "timeframe": rule.get("timeframe"), "side": rule.get("sides"),
           "costs": _plain((line or {}).get("cost_words") or (f"{rule.get('costs')} costs" if rule.get("costs") else "")) or None,
           "trades": night.get("n") if night else None, "mean_net_pct": night.get("mean_net_pct") if night else None,
           "win_pct": night.get("win_pct") if night else None,
           "forward_trades": (forward.get("signals") if forward else None), "registered": rule.get("registered"),
           "verdict": _plain(verdict), "next_step": _plain(reasons[0] if tier == "NO EDGE" and reasons else NEXT.get(tier) or
                                                           rule.get("reason")) or None,
           "decay": DECAY_WORDS.get(str(((line or {}).get("decay") or {}).get("state") or "")) or None,
           "survivorship": bool(night.get("survivorship")) if night else False}
    row["search"] = " ".join(str(x) for x in (title, name, row["source"], row["scope"], row["grade_word"], row["verdict"],
                                              row["costs"] or "", row["timeframe"] or "", row["side"] or "")).lower()
    return row


def build(research: dict | None) -> dict:
    """The register from the research rule library's body. UNAVAILABLE with its reason when the library has not run."""
    if not isinstance(research, dict) or research.get("state") != "OK":
        why = (research or {}).get("reason") if isinstance(research, dict) else None
        return {"state": "UNAVAILABLE", "reason": why or "the research rule library has not run yet", "label": LABEL, "rows": []}
    rows = [_row(r, research) for r in research.get("rules") or [] if isinstance(r, dict) and r.get("name")
            and r.get("state") != "CONTROL"]
    rows.sort(key=lambda r: (GRADE_ORDER.get(r["grade"], 3), str(r["title"]).casefold(), r["key"]))
    counts = {word: sum(1 for r in rows if r["grade_word"] == word) for word in (*GRADE_WORDS.values(), "Not graded")}
    return {"state": "OK", "label": LABEL, "session": research.get("session"), "built_at": research.get("built_at"),
            "count": len(rows), "counts": counts, "holdout": _holdout(research),
            "tries_counted": research.get("tries_counted"), "rows": rows,
            "gaps": ["A holdout read is recorded per program of studies, not per rule: the header carries the library's own count.",
                     "Paper trials and the dead families of the old backtest are not rows yet."],
            "orders": "none: a notebook row is never an idea, an alert or an order"}
