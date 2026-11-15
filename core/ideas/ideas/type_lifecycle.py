"""T-2642 (owner mandate Part 8.2): the ONE lifecycle stage of an idea type (family + side + segment kind, as the
paper ledger keys it: paper_scores.type_key), computed only from facts that already exist:

* backtest evidence: the nightly backtest's family rows (ideas/backtest_summary: trades per family x gate side and the
  holdout certification; T-2901: a family with no development-session trade, as the INTRADAY option families, gives a
  RECENT_ONLY row of its last 60 tested sessions instead, judged against the certification minimum). An option-buy type reads the family's CE / PE rows, an equity type its own side's row; an
  option-sell type has no backtest model, so it has no backtest evidence;
* the paper record: paper_scores.type_records (T-2688: LIVE-DATA PAPER OUTCOME rows only, never a MODELLED one);
* the proven rule: card_readiness.type_proof (T-2878, owner 5 Nov 2026: the ONE proof verdict; never a second copy).

Ladder (each stage needs the one before it, so an untested type can never jump to PROVEN):
  RESEARCH               no backtest evidence for the type (a paper record alone does not move it on)
  BACKTESTED             backtest evidence, no priced paper idea yet
  PAPER TESTING          paper ideas, fewer than the proof minimum (card_readiness.type_proof_min_ideas)
  PROVEN                 card_readiness.type_proof holds (minimum reached, rupee AND R mean after costs positive,
                         T-2766: enough trading days, no day too large a share, the session-clustered bootstrap
                         lower bound of the rupee mean above zero, the backtest makes money after costs). A type at
                         RESEARCH (no backtest evidence) is never proven, so never Ready, whatever its paper record
  READY FOR USER REVIEW  PROVEN and the family's backtest holdout is CERTIFIED: the owner's review / approval is next
WATCH (off the ladder): the minimum is reached but type_proof fails (it names the failing condition).
An unreadable input gives no stage (``state`` None, the reason in words), never a guess.

Information only: the Desk's take-or-watch rule stays card_readiness (T-2688) and the backtest gate is unchanged
(D-006); nothing here gates, sizes, approves or orders anything. Pure: the caller passes every input.
"""
from __future__ import annotations

RESEARCH, BACKTESTED, PAPER_TESTING, PROVEN, READY = (
    "RESEARCH", "BACKTESTED", "PAPER TESTING", "PROVEN", "READY FOR USER REVIEW")
WATCH = "WATCH"
# T-2901: a family row from the last run's recent sessions only (ideas/backtest_summary.recent_only_rows): the family
# has no development-session trade, so its figure is holdout-only and is judged against the certification minimum
RECENT_ONLY = "RECENT_ONLY"
FO_LIST_MONTHLY, STORED_DAILY_SURVIVORS = "FO_LIST_MONTHLY", "STORED_DAILY_SURVIVORS"   # T-2756: trade labels (backtest.core)
CURRENT_LIST_SURVIVORSHIP = "CURRENT_LIST_SURVIVORSHIP"   # backtest.core.engine.FO_CURRENT: today's F&O list for a past day
# T-3128: the bases whose stocks are only the ones still listed today (backtest.core.engine: a monthly-list stock that
# has left today's NFO catalogue replays only where bars and a dated lot exist, T-3127; the stored-daily universe and today's list are
# blind to delisted stocks), so a figure on them is a survivors-only figure
SURVIVOR_BASES = (FO_LIST_MONTHLY, STORED_DAILY_SURVIVORS, CURRENT_LIST_SURVIVORSHIP)
LADDER = (RESEARCH, BACKTESTED, PAPER_TESTING, PROVEN, READY)
STATES = LADDER + (WATCH,)
OPTION_GATE_SIDES = ("CE", "PE")


def type_of_backtest_row(row: dict) -> tuple[str, str, str] | None:
    """The idea type a backtest family row tests: a CE / PE row an option buy, a BUY / SELL row equity."""
    from ideas.paper_scores import type_key
    side = str(row.get("side") or "").upper()
    if side in OPTION_GATE_SIDES:
        return type_key(row.get("family"), "BUY", "OPTION")
    if side in ("BUY", "SELL"):
        return type_key(row.get("family"), side, "EQUITY")
    return None


MEASURED = "MEASURED"   # T-3365: a by_row split with the sample (backtest.model_bound / haircut_split)


def row_haircut(bench: dict | None, family: str | None, side: str | None) -> dict | None:
    """T-3365: the haircut of one backtest row (FAMILY|SIDE) as {rs_per_trade, basis, key, trades}, None when the
    benchmark cannot be read (the proof rule then fails closed). A MEASURED split (enough trades and sessions,
    backtest.tools.haircut_split, parsed by backtest.model_bound.benchmark) larger than the pooled figure is the row's figure; a THIN, missing or smaller split
    keeps the pooled figure (a haircut never loosens the proof rule on an in-sample split), named UNCALIBRATED when
    the row has no measured split of its own."""
    if not bench:
        return None
    pooled = bench.get("model_gain_rs_per_trade")
    if not isinstance(pooled, (int, float)) or isinstance(pooled, bool) or not pooled >= 0:
        return None
    pooled = float(pooled)
    key = f"{family}|{side}"
    cell = (bench.get("by_row") or {}).get(key)
    if cell and cell.get("basis") == MEASURED and float(cell["model_gain_rs_per_trade"]) > pooled:
        return {"rs_per_trade": float(cell["model_gain_rs_per_trade"]), "basis": MEASURED, "key": key,
                "trades": cell.get("trades")}
    return {"rs_per_trade": pooled, "key": key, "trades": (cell or {}).get("trades"),
            "basis": "POOLED" if cell and cell.get("basis") == MEASURED else "POOLED_UNCALIBRATED"}


def _haircut(priced: list[dict], weight: int) -> dict:
    """T-3009 (owner decision 6 Nov 2026 05:30 IST): a backtest figure from MODELLED option prices counts for the proof
    only after a haircut of the measured modelled-price bias per modelled trade (the 6 Nov option-pricing benchmark:
    the model gave Rs 180 a trade more than the recorded premiums; ONE config value, backtest.yaml
    modelled_premium_benchmark.model_gain_rs_per_trade, which every MODELLED row carries in ``upper_bound.benchmark``).
    A row's modelled trades are its ``modelled_trades`` (all its trades when it has an upper bound and no count).
    T-3365: each row is cut by its own figure (``row_haircut``: the row's measured FAMILY|SIDE gap when
    that split has the sample and is larger than the pooled one, else the pooled figure, never below it).
    -> {modelled_trades, haircut_rs_per_trade (the modelled-trade-weighted cut), haircut_basis (one per modelled
    row), expectancy_after_haircut_rs}: the trade-weighted net per trade with every modelled trade cut by its row's
    haircut; with no modelled trade the figure is unchanged (recorded prices); with modelled trades and no readable
    benchmark it is None (fails closed)."""
    modelled, cut_total, stamps, bases = 0, 0.0, set(), []
    total = 0.0
    for f in priced:
        trades = int(f["trades"])
        total += float(f["expectancy_rs"]) * trades
        bound = f.get("upper_bound") if isinstance(f.get("upper_bound"), dict) else None
        count = f.get("modelled_trades")
        mine = min(int(count), trades) if count is not None else (trades if bound else 0)
        if mine <= 0:
            continue
        modelled += mine
        bench = (bound or {}).get("benchmark")
        got = row_haircut(bench, f.get("family"), f.get("side"))   # T-3365: the row's own measured figure
        stamps.add((bench.get("measured_on"), bench.get("model_gain_rs_per_trade")) if got else None)
        if got:
            cut_total += got["rs_per_trade"] * mine
            bases.append(got)
    if not weight:
        return {"modelled_trades": modelled, "haircut_rs_per_trade": None, "expectancy_after_haircut_rs": None}
    if not modelled:
        return {"modelled_trades": 0, "haircut_rs_per_trade": None,
                "expectancy_after_haircut_rs": round(total / weight, 2)}
    if None in stamps or len(stamps) != 1:   # unreadable, or rows built from two different benchmarks: fail closed
        return {"modelled_trades": modelled, "haircut_rs_per_trade": None, "expectancy_after_haircut_rs": None}
    return {"modelled_trades": modelled, "haircut_rs_per_trade": round(cut_total / modelled, 2),
            "haircut_basis": bases, "expectancy_after_haircut_rs": round((total - cut_total) / weight, 2)}


def backtest_evidence(key: tuple, families: list[dict]) -> dict | None:
    """{trades, expectancy_rs, certified, approved} of the backtest rows that test this type, None when none has a
    trade. ``expectancy_rs``: the trade-weighted net rupees per modelled trade after modelled costs of the rows that
    state one (None when none does). T-3009: plus ``_haircut``'s modelled_trades, haircut_rs_per_trade and
    expectancy_after_haircut_rs (the figure the proof rule judges)."""
    rows = [f for f in families if type_of_backtest_row(f) == tuple(key) and int(f.get("trades") or 0) > 0]
    if not rows:
        return None
    long_run = [f for f in rows if f.get("basis") != RECENT_ONLY]
    rows = long_run or rows   # T-2901: a long-run row wins; recent-only rows stand in only when none exists
    priced = [f for f in rows if f.get("expectancy_rs") is not None]
    weight = sum(int(f["trades"]) for f in priced)
    out = {"trades": sum(int(f["trades"]) for f in rows),
           "expectancy_rs": (round(sum(float(f["expectancy_rs"]) * int(f["trades"]) for f in priced) / weight, 2)
                             if weight else None),
           "certified": any(f.get("certification") == "CERTIFIED" for f in rows),
           "approved": any(f.get("approval") == "APPROVED" for f in rows), "basis": None,
           # T-2997: rows from MODELLED option prices are an upper bound of the recorded prices (the rows' own words)
           "upper_bound": next((f["upper_bound"]["text"] for f in rows
                                if isinstance(f.get("upper_bound"), dict) and f["upper_bound"].get("text")), None)}
    out.update(_haircut(priced, weight))
    if not long_run:
        counts: dict[str, int] = {}
        for f in rows:
            for basis, n in (f.get("evidence_basis") or {}).items():
                counts[basis] = counts.get(basis, 0) + int(n)
        out.update(basis=RECENT_ONLY, sessions=min(int(f.get("sessions") or 0) for f in rows),
                   enough=all(f.get("enough") is True for f in rows), minimum=rows[0].get("minimum"), evidence_basis=counts)
    return out


def recent_words(ev: dict | None) -> str:
    """T-2756: the words beside a recent-only backtest figure: it may count toward the sample with its label, so the label
    says how many of its trades stand on the monthly F&O list or on the survivors-only universe. "" for a long-run figure."""
    if (ev or {}).get("basis") != RECENT_ONLY:
        return ""
    counts = ev.get("evidence_basis") or {}
    notes = []
    if counts.get(FO_LIST_MONTHLY):
        notes.append(f"{counts[FO_LIST_MONTHLY]:,} on a monthly F&O list, a join or exit can be up to a month off, "
                     "stocks since dropped from F&O unseen")
    if counts.get(STORED_DAILY_SURVIVORS):
        notes.append(f"{counts[STORED_DAILY_SURVIVORS]:,} on stocks still held today, delisted ones unseen, never certifies")
    if counts.get(CURRENT_LIST_SURVIVORSHIP):
        notes.append(f"{counts[CURRENT_LIST_SURVIVORSHIP]:,} on today's F&O list, stocks since dropped unseen")
    if survivor_trades(ev):   # T-3128: the one stated label of a survivors-only figure
        notes.append(f"{survivor_trades(ev):,} of {int(ev.get('trades') or 0):,} trades are survivor trades")
    return f" (recent sessions only{': ' + '; '.join(notes) if notes else ''})"


def survivor_trades(ev: dict | None) -> int:
    """T-3128: how many of a recent-only figure's trades stand on a survivors-only basis (SURVIVOR_BASES); 0 for a
    long-run figure, whose gate cells carry no basis counts (they leave the stored-daily survivors out,
    backtest.core.stats.certifying_rows)."""
    if (ev or {}).get("basis") != RECENT_ONLY:
        return 0
    counts = ev.get("evidence_basis") or {}
    return sum(int(counts.get(b) or 0) for b in SURVIVOR_BASES)


def _ideas(n: int) -> str:
    return f"{n} idea{'' if n == 1 else 's'}"


def stage(key: tuple, families: list[dict] | None, records: dict | None, cfg: dict | None) -> dict:
    """{type, label, state, text, paper_n, need, mean_net_rupees, backtest_trades, survivor_trades (T-3128)}.``families`` None = the backtest
    could not be read; ``records`` None = the paper record could not be read; ``cfg`` None = the rule could not be read
    (card_readiness.settings)."""
    from ideas.ideas import card_readiness
    from shared.contracts.money import rupees
    key = tuple(key)
    out = {"type": list(key), "label": card_readiness.type_label(key), "state": None, "paper_n": None, "need": None,
           "mean_net_rupees": None, "mean_net_r": None, "backtest_trades": None, "proven": False,
           "survivor_trades": None}
    if cfg is None:
        return {**out, "text": "Stage unknown: the proof rule could not be read"}
    if families is None:
        return {**out, "text": "Stage unknown: the backtest evidence could not be read"}
    if records is None:
        return {**out, "text": "Stage unknown: the paper record could not be read"}
    proof = card_readiness.type_proof(key, records, families, cfg)   # T-2878: the ONE proof verdict
    need, n, mean = proof["need"], proof["n"], proof["mean_net_rupees"]
    ev = proof["backtest"]
    bound = f". {ev['upper_bound']}" if (ev or {}).get("upper_bound") else ""   # T-2997: MODELLED = an upper bound
    out.update(paper_n=n, need=need, mean_net_rupees=mean, mean_net_r=proof["mean_net_r"],
               backtest_trades=(ev or {}).get("trades"), proven=proof["proven"], survivor_trades=survivor_trades(ev))
    avg = f", {rupees(float(mean))} avg" if mean is not None else ""
    if ev is None:
        tail = f" (paper: {_ideas(n)}{avg}, not counted until backtested)" if n else ""
        return {**out, "state": RESEARCH, "text": f"Research: no backtest evidence yet{tail}"}
    # T-3128: every stage on a recent-only figure states its basis (a Proven on survivor trades says so)
    recent = recent_words(ev)
    if n == 0:
        return {**out, "state": BACKTESTED, "text": f"Backtested: {ev['trades']:,} modelled trades{recent}; no paper "
                                                    f"idea yet{bound}"}
    if proof["proven"]:
        if ev["certified"]:
            approval = "owner approved" if ev["approved"] else "awaiting the owner's approval"
            return {**out, "state": READY, "text": f"Ready for your review: {proof['figures']}, backtest certified, "
                                                   f"{approval}{recent}{bound}"}
        return {**out, "state": PROVEN, "text": f"Proven: {proof['figures']} (backtest not certified yet){recent}{bound}"}
    if n >= need and mean is not None:
        return {**out, "state": WATCH, "text": f"Watch: {proof['figures']}, but {proof['failing']}{recent}{bound}"}
    return {**out, "state": PAPER_TESTING, "text": f"Paper testing: {n} of {need} ideas{avg}"}


def stages(families: list[dict] | None, records: dict | None, cfg: dict | None) -> list[dict]:
    """The stage of every idea type that has backtest evidence or a paper record, in type order."""
    keys = {tuple(k) for k in (records or {})}
    keys |= {k for k in (type_of_backtest_row(f) for f in families or []) if k is not None}
    return [stage(k, families, records, cfg) for k in sorted(keys)]


# ── reads (impure): the Backtest page route and the Desk's monitor ──────────────────────────────────────────────────
def rule() -> dict | None:
    """card_readiness.settings of the loaded params, None when unreadable (no stage is then shown, stated)."""
    import logging

    from ideas.ideas import card_readiness
    from shared.contracts.ideas_params import load_params
    try:
        return card_readiness.settings(load_params())
    except Exception:  # noqa: BLE001 - unreadable rule: stated in every row
        logging.getLogger(__name__).warning("type_lifecycle_rule_unreadable", exc_info=True)
        return None


def families_of(summary: dict | None) -> list[dict] | None:
    """The family rows of a backtest summary answer (T-2901: the long-run rows, then the recent-only rows of families
    without one); None when it states a read failure or is missing."""
    if not isinstance(summary, dict) or summary.get("state") not in ("OK", "OLDER_VERSION", "EMPTY"):
        return None
    return list(summary.get("families") or []) + list(summary.get("recent_only_families") or [])


def rule_text(cfg: dict | None) -> str:
    """The ladder rule in words; the proof thresholds come from the one rule (card_readiness.proof_rule, T-2766)."""
    from ideas.ideas import card_readiness
    proof = card_readiness.proof_rule(cfg) if cfg is not None else "the proof rule could not be read"
    return ("Each stage needs the one before it: an idea type without backtest evidence stays Research whatever its "
            f"paper record. Proven is the Desk's one proof rule ({proof}); modelled, replayed and test numbers never "
            "count as paper proof.")


def view(trading_db, backtest_source) -> dict:
    """Every idea type's stage, for the Backtest page's details drawer (T-3273: ideas/backtest_view.py; ``backtest_source``:
    the page's kept backtest answer, passed in so this module never imports the backtest reads; the
    paper ledger's type records; the T-2688 rule). Read only."""
    from ideas.ideas import card_readiness
    try:
        families = families_of(backtest_source())
    except Exception:  # noqa: BLE001 - unreadable backtest: stated in every row
        families = None
    cfg = rule()
    return {"label": "LIVE-DATA PAPER OUTCOME", "backtest_label": "MODELLED / SYNTHETIC", "ladder": list(LADDER),
            "off_ladder": WATCH, "rule": rule_text(cfg), "decision_support_only": True,
            "types": stages(families, card_readiness.type_records(trading_db), cfg)}


_KEPT: dict = {"families": None}


def remember_families(families: list[dict]) -> None:
    """The Backtest page's last kept family rows (ideas/backtest_summary._kept_page hands them here), so the Desk's
    monitor reads backtest evidence without ever building a backtest answer (or importing the backtest reads)."""
    _KEPT["families"] = list(families)


def kept_families() -> list[dict] | None:
    """The backtest family rows the page route last kept (None before the start-up warm: the backtest is then
    unreadable for the proof rule, which fails closed)."""
    return _KEPT["families"]


def desk_stages(records: dict | None, cfg: dict | None) -> dict:
    """{'FAMILY|SIDE|KIND': stage} for the Desk's card evidence, from the backtest answer the page route last kept.
    None kept yet (before the start-up warm): every stage says the backtest evidence could not be read."""
    return {"|".join(s["type"]): s for s in stages(kept_families(), records, cfg)}
