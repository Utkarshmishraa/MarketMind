"""The paper priority list as the ideas service reads it (owner 12 Nov 2026: a setup that works on paper gets its alerts
on the Desk first and always rung). PAPER / SIMULATED, decision support only.

The night writes the list (backtest.research.priority, rule in config/alerts.yaml ``priority_list``) as ``priority.json``
in the scorecard folder ($MIA_SCORECARD_DIR). Here it is only read: {family: entry} with each entry's label ("Priority:
small edge on paper" / "Priority: proven on paper") and its evidence line. A missing, unreadable, foreign or expired list
(today after its ``valid_until``) lists nothing: priority is earned again each night, never assumed.

T-3426 (owner 13 Nov 2026 00:00: "alerts fired by active strategies/rules with an edge in backtesting get the priority
lane"): the ONE priority rule has a second way in, ``backtest_edge``: a live My strategy that is switched ON (the setups
file with the owner's switch, my_strategies.load) and whose grade is PROVEN or SMALL EDGE, read through the one grade
function (setup_grades -> my_strategies.library_grade) and never re-computed here, gets "Priority · backtest edge" with its
grade's record as the evidence. T-3588: the options lane's My strategy alerts read the same setup_grades, so an alert and
this list never disagree on a grade.
Committee review 13 Nov 2026 (action 1): that grade is the research library's tier for the setup (my_strategies.library_grade on
nightly_of, joined to the forward record), never the grade typed in config/my_strategies.yaml; and one bet (underlying, side, hold)
has at most one priority entry, the stronger grade (then the larger library t, then the family name) keeping it. ``current`` is the union
(a setup on the paper list keeps its paper entry). Research rules raise no alert (CLAUDE.md), so they never reach this.

Priority orders and labels an alert and makes it ring; it never raises an alert, passes a quality check, approves or
sizes anything (the gates stay fail closed; D-013: an alert without priority still alerts, labelled). The ideas service
does not import the research package: it reads the file.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

SCORECARD_ENV = "MIA_SCORECARD_DIR"   # = backtest.research.scorecard.SCORECARD_ENV
FILE_NAME = "priority.json"           # = backtest.research.priority.FILE_NAME
SCHEMA = "paper_priority/1"
BACKTEST_LABEL = "Priority · backtest edge"   # T-3426
EDGE_GRADES = ("PROVEN", "SMALL EDGE")       # = backtest.research_rules PROVEN / SMALL_EDGE (the one grader's tiers)
_log = logging.getLogger(__name__)
_cache: dict = {"key": None, "body": None}
_grades: dict = {"key": None, "grades": {}}


def folder() -> Path | None:
    named = os.getenv(SCORECARD_ENV, "").strip()
    return Path(named) if named else None


def _body(path: Path) -> dict | None:
    """The file's body, read again only when its size or time changed."""
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path), st.st_mtime_ns, st.st_size)
    if _cache["key"] != key:
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _log.warning("priority_list_unreadable", exc_info=True)
            body = None
        _cache.update(key=key, body=body)
    return _cache["body"]


def listed(body: dict | None, today: str) -> dict[str, dict]:
    """{family: {label, grade, evidence}} of a list body that counts on ``today`` (YYYY-MM-DD). Pure."""
    if not isinstance(body, dict) or body.get("schema") != SCHEMA:
        return {}
    until = str(body.get("valid_until") or "")
    if not until or today > until:
        return {}
    out = {}
    for e in body.get("listed") or []:
        if isinstance(e, dict) and e.get("family") and e.get("label"):
            out[str(e["family"])] = {"label": str(e["label"]), "grade": e.get("grade"),
                                     "evidence": str(e.get("evidence") or "")}
    return out


def backtest_edge(on: bool, graded: dict | None) -> dict | None:
    """T-3426, the rule: a setup switched ON whose grade (``graded``: my_strategies.library_grade's {grade, label, forward}) is
    PROVEN or SMALL EDGE -> its entry {label, grade, evidence}; else None. Pure."""
    g = graded or {}
    if not on or g.get("grade") not in EDGE_GRADES:
        return None
    evidence = " ".join(x for x in (str(g.get("label") or "").strip(), str(g.get("forward") or "").strip()) if x)
    return {"label": BACKTEST_LABEL, "grade": g["grade"], "evidence": evidence or str(g["grade"])}


def bet_keys(strategy) -> frozenset:
    """The bets a setup's alerts make: (underlying, side, hold) for each option root it watches (its group when it has no
    watchlist). Two setups sharing one key ring on the same move. Pure."""
    hold = strategy.config["hold"]
    held = f"{hold['horizon']}:{hold.get('sessions')}" if hold["horizon"] == "sessions" else str(hold["horizon"])
    roots = sorted(strategy.watchlist) if strategy.watchlist is not None else [strategy.universe]
    return frozenset((str(root), int(strategy.direction), held) for root in roots)


def one_per_bet(entries: dict[str, dict], keys: dict[str, frozenset], grades: dict[str, dict]) -> dict[str, dict]:
    """At most one priority entry per bet: the stronger grade first (PROVEN over SMALL EDGE), then the larger library t, then
    the family name; a setup any of whose bets is already taken is left out. Pure."""
    def strength(family: str):
        g = grades.get(family) or {}
        t = g.get("t")
        return (EDGE_GRADES.index(g["grade"]) if g.get("grade") in EDGE_GRADES else len(EDGE_GRADES),
                -(t if isinstance(t, (int, float)) else float("-inf")), family)
    taken: set = set()
    out = {}
    for family in sorted(entries, key=strength):
        mine = keys.get(family) or frozenset()
        if mine & taken:
            continue
        taken |= mine
        out[family] = entries[family]
    return out


def backtest_listed(settings, grades: dict[str, dict], on: dict[str, bool] | None = None) -> dict[str, dict]:
    """{family: entry} of every setup of ``settings`` (my_strategies.Settings, switches laid over; ``on`` overrides a setup's
    switch) the rule lists, one per bet. ``grades``: {family: my_strategies.library_grade}. Pure."""
    entries, keys = {}, {}
    for s in settings.strategies:
        switched_on = (on or {}).get(s.family, bool(settings.enabled and s.enabled))
        entry = backtest_edge(bool(switched_on), grades.get(s.family))
        if entry:
            entries[s.family], keys[s.family] = entry, bet_keys(s)
    return one_per_bet(entries, keys, grades)


def library_grades(settings, rows: list[dict], view: dict | None = None) -> dict[str, dict]:
    """{family: my_strategies.library_grade} of every setup: the library's tier (``view``: my_strategies.library_view(),
    read when None) joined to its forward record from the paper ledger ``rows``. Pure given ``view``."""
    from ideas.ideas import my_strategies as my
    body = my.library_view() if view is None else view
    forward = my.forward_results(rows)
    return {s.family: my.library_grade(my.nightly_of(s.family, body), forward.get(s.family)) for s in settings.strategies}


def setup_grades(settings) -> dict[str, dict]:
    """Each setup's library grade now, re-read only when the paper ledger or the library's night changed: the one grade the
    priority list, the options lane's alerts (LaneDeps.grades) and the Desk read."""
    from ideas import my_strategies_day as day_store
    from ideas.ideas import my_strategies as my
    from ideas.config import trading_db_path
    from ideas.paper_ledger import PaperLedger, ledger_path
    path = ledger_path(trading_db_path())
    try:
        st = path.stat()
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        stamp = None
    view = my.library_view()
    key = (str(path), stamp, view.get("session"), view.get("built_at"), tuple(s.family for s in settings.strategies))
    if _grades["key"] != key:
        _grades.update(key=key, grades=library_grades(settings, day_store.ledger_rows(PaperLedger(path)), view))
    return _grades["grades"]


def backtest_now() -> dict[str, dict]:
    """The live setups the backtest-edge rule lists now. A setup file or ledger that cannot be read lists nothing (logged):
    priority is never assumed."""
    from ideas.ideas import my_strategies as my
    try:
        settings = my.load()
        return backtest_listed(settings, setup_grades(settings))
    except Exception:  # noqa: BLE001 - no backtest priority this pass, logged; every alert still alerts (D-013)
        _log.warning("priority_backtest_edge_unreadable", exc_info=True)
        return {}


def current(today: str, base: Path | None = None, backtest: dict[str, dict] | None = None) -> dict[str, dict]:
    """Today's priority: the backtest-edge setups (``backtest``, default ``backtest_now()``) and the scorecard folder's paper
    list, a setup on both keeping its paper entry ({} when neither lists anything)."""
    base = folder() if base is None else base
    paper = listed(_body(base / FILE_NAME), today) if base is not None else {}
    return {**(backtest_now() if backtest is None else backtest), **paper}


def family_of(item: dict | None) -> str | None:
    """The idea family of a Desk queue item (its payload's, else its own)."""
    if not isinstance(item, dict):
        return None
    pay = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    return pay.get("family") or item.get("family")


def entry_for(item: dict | None, priority: dict[str, dict] | None) -> dict | None:
    """The list entry of the item's family, None when it is not listed. Pure."""
    family = family_of(item)
    return (priority or {}).get(family) if family else None
