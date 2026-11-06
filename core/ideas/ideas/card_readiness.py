"""T-2690 / T-2692 (2 Nov 2026 alerts-vs-trades review, local-data/reviews/2026-11-02-alerts-vs-trades.txt): when an
entry card is too late, too close to the plan exit or built on old levels to be "Ready to take". Alert-quality rules
(fail closed), never the backtest gate (D-006).

Live 2 Nov: KEI 3900 CE ACTIVATED for the 14:46 bar was re-offered as decidable at 15:00 when a side-cap slot freed:
14 min after its bar, 15 min before the 15:15 plan exit, on levels computed at 12:24 (142 min old); the owner bought it
at +5.2% and lost. CGPOWER's activation reached the inbox 34 min after its bar, NTPC 16, UPL 14.

* ``missed``: a card shown (put up, or re-offered by the side cap) more than ``monitoring.max_entry_age_minutes``
  (config/ideas.yaml, the ONE entry-age limit that ideas/ideas/entries.py applies at save time too) after its signal
  bar closed is "Missed - arrived N min late", never ready. Unreadable times count as too late.
* ``near_plan_exit``: no card is ready within ``card_readiness.plan_exit_buffer_minutes`` of the plan exit
  (lifecycle.plan_exit_time: early_exit.yaml time_stop.last_exit_ist via shared.session, 15:15 today). A day with no
  plan exit time (schedule unknown) fails closed.
* ``levels_age``: the levels were computed at ``detail.level_inputs.at``; older than
  ``card_readiness.levels_max_age_minutes`` at the card's activation, the card says "levels are N min old".
* ``unproven`` (T-2688, owner decision 2 Nov 2026 night): an idea type (family + side + segment kind) is WATCH ONLY
  until ``type_proof`` holds (T-2878, owner decision 5 Nov 2026 10:55): its paper record (the ONE paper ledger,
  ideas/paper_ledger.py, read by paper_scores.type_records) holds at least ``card_readiness.type_proof_min_ideas``
  priced paper ideas whose mean net per lot after costs is above ``card_readiness.type_proof_min_mean_net_rupees`` AND
  whose mean net R after costs is positive, AND the type's backtest makes money after costs, AND (T-2766, owner 6 Nov
  2026) the ideas span enough trading days, no day dominates and the session-clustered bootstrap lower bound of the
  rupee mean is above zero (a type still at Research, with no backtest evidence, is never proven). Cards keep their full
  details and stay paper-traded; a type that becomes proven is ready again after the next ledger build. A ledger or
  backtest that cannot be read proves nothing (fails closed). Not the backtest gate (D-006): the gate mode is unchanged.
* ``against_day`` (T-2952, owner decision 5 Nov 2026 16:10, no shadow mode): every OPTION card carries ``nifty_day``,
  "With the NIFTY day: yes / no", the T-2737 H4 rule (market_now.with_day) stamped at its bar close from NIFTY bars
  closed by then. A card not with the day (or not checked: fails closed) is never Ready - verified, even when its type
  is proven; it stays Being tested on paper with that reason.
* ``no_backtest_support`` (T-2961, research batch 6 Nov 2026, local-data/reviews/2026-11-06-research-batch.txt section
  6): NIFTY BANK opening-range (INTRADAY_*) and STAGED index cards carry the visible verification line "No backtest
  support since BANKNIFTY weekly options ended (Nov 2024, NSE/FAOP/64506)": every one of 12 candidate fixes lost in the
  holdout, and the loss sits after the last BANKNIFTY weekly expiry (13 Nov 2024, NSE/FAOP/64506, 10 Oct 2024,
  https://archives.nseindia.com/content/circulars/FAOP64506.pdf, retrieved 2026-10-30, the citation of
  config/backtest.yaml weekly_expiries): holdout +0.014 R a trade before, -0.134 R after. Such a card is never Ready -
  verified (the proof rule already keeps it out); it is never hidden and stays Being tested on paper.

The thresholds are UNCALIBRATED house values (no exchange or broker source defines them), registered in
core/config/settings_registry.yaml. Pure: the caller passes ``now`` (ideas.clock) and the settings."""
from __future__ import annotations

from datetime import date, datetime

from ideas.clock import ist_hhmm
from shared.contracts.money import rupees
from ideas.ideas.series import IST

SETTINGS_KEY = "card_readiness"


def settings(params: dict | None) -> dict:
    """{max_age_s, plan_exit_buffer_minutes, levels_max_age_minutes, type_proof_min_ideas,
    type_proof_min_mean_net_rupees, type_proof_min_sessions, type_proof_max_session_share, type_proof_ci_level,
    type_proof_bootstrap_samples, type_proof_bootstrap_seed, params}. Raises (KeyError / TypeError / ValueError) when a value is missing or out
    of range: the caller fails closed."""
    from ideas.ideas.entries import max_entry_age_s
    params = params or {}
    block = params[SETTINGS_KEY]
    out = {"max_age_s": max_entry_age_s(params), "params": params}
    for key in ("plan_exit_buffer_minutes", "levels_max_age_minutes"):
        value = float(block[key])
        if not value > 0:
            raise ValueError(f"config/ideas.yaml {SETTINGS_KEY}.{key} must be > 0, got {block[key]!r}")
        out[key] = value
    need = int(block["type_proof_min_ideas"])
    if need < 1:
        raise ValueError(f"config/ideas.yaml {SETTINGS_KEY}.type_proof_min_ideas must be >= 1, got {need!r}")
    out["type_proof_min_ideas"] = need
    out["type_proof_min_mean_net_rupees"] = float(block["type_proof_min_mean_net_rupees"])
    # T-2766 (owner decision 6 Nov 2026): trading-day spread and the session-clustered bootstrap lower bound
    days = int(block["type_proof_min_sessions"])
    share = float(block["type_proof_max_session_share"])
    level = float(block["type_proof_ci_level"])
    samples = int(block["type_proof_bootstrap_samples"])
    if days < 1 or not 0 < share <= 1 or not 0 < level < 1 or samples < 100:
        raise ValueError(f"config/ideas.yaml {SETTINGS_KEY}: type_proof_min_sessions >= 1, 0 < "
                         "type_proof_max_session_share <= 1, 0 < type_proof_ci_level < 1 and "
                         f"type_proof_bootstrap_samples >= 100, got {days!r}, {share!r}, {level!r}, {samples!r}")
    out.update(type_proof_min_sessions=days, type_proof_max_session_share=share, type_proof_ci_level=level,
               type_proof_bootstrap_samples=samples, type_proof_bootstrap_seed=int(block["type_proof_bootstrap_seed"]))
    return out


def type_records(trading_db) -> dict | None:
    """T-2688: the paper record of every idea type (paper_scores.type_records_of the trading database's ledger); None
    when the ledger is not built or cannot be read (nothing is proven: every type stays watch only)."""
    import logging
    import sqlite3

    from ideas.paper_ledger import PaperLedger, ledger_path
    from ideas.paper_scores import type_records_of
    if trading_db is None:
        return None
    try:
        return type_records_of(PaperLedger(ledger_path(trading_db)))
    except FileNotFoundError:   # not built yet (a new machine, a test store): nothing is proven
        return None
    except sqlite3.Error:
        logging.getLogger(__name__).warning("idea_type_record_unreadable", exc_info=True)
        return None


def idea_type(idea: dict | None, pay: dict | None) -> tuple[str, str, str]:
    """The card's idea type as the paper ledger keys it (paper_scores.type_key), from its idea, else its payload."""
    from ideas.paper_scores import type_key
    idea, pay = idea or {}, pay or {}
    return type_key(idea.get("family") or pay.get("family"), idea.get("side") or pay.get("side"),
                    idea.get("kind") or pay.get("kind"))


PROOF_LABEL = "LIVE-DATA PAPER OUTCOME + MODELLED backtest"
PROOF_RULE = ("{need}+ paper ideas over {days}+ trading days (no day over {share:.0%} of them) whose rupee average and "
              "R average after costs are both positive, the low end of the {level:.0%} range of the rupee average "
              "above zero, and a backtest of the type that makes money after costs")


def proof_rule(cfg: dict) -> str:
    """PROOF_RULE in words with the configured thresholds (T-2766)."""
    return PROOF_RULE.format(need=cfg["type_proof_min_ideas"], days=cfg["type_proof_min_sessions"],
                             share=cfg["type_proof_max_session_share"], level=cfg["type_proof_ci_level"])


def type_proof(key: tuple, records: dict | None, families: list[dict] | None, cfg: dict) -> dict:
    """T-2878 (owner decision 5 Nov 2026 10:55): THE proof verdict of one idea type, read by every reader (the card
    reason, the Desk's proven-types line, the idea-type stages, the research report). Proven ONLY when ALL hold:

    * n >= ``type_proof_min_ideas`` priced LIVE-DATA paper ideas (paper_scores.type_records: T-2688's count; a
      MODELLED, replayed or test row never counts, so new evidence is verified before it counts);
    * their mean net rupees per lot after costs is above ``type_proof_min_mean_net_rupees`` AND their mean net R after
      costs is above zero (the same rows);
    * T-2766 (owner decision 6 Nov 2026, local-data/reviews/2026-11-05-proof-rule.txt A + B): the ideas come from at
      least ``type_proof_min_sessions`` trading days, no one day holds more than ``type_proof_max_session_share`` of
      them, and the lower end of the session-clustered ``type_proof_ci_level`` bootstrap interval of their rupee mean
      (paper_scores.clustered_lower_bound: whole days resampled, ``type_proof_bootstrap_samples`` resamples, seed
      ``type_proof_bootstrap_seed``) is above ``type_proof_min_mean_net_rupees``. A record without its days fails
      closed. The card names each failing check in words ("only 7 trading days so far (needs 10)");
    * the backtest supports it: the backtest family rows that test the type (type_lifecycle.backtest_evidence) exist
      and their trade-weighted net rupees per modelled trade after modelled costs is positive. A missing, unreadable or
      losing backtest proves nothing (fails closed). T-2901: a type whose backtest has trades only in recent (holdout)
      sessions (type_lifecycle.RECENT_ONLY: the INTRADAY option families) also needs that sample to reach the
      certification minimum (risk.yaml backtest_gate min_trades / min_sessions); below it, or unknown, it fails closed.
      T-3009 (owner decision 6 Nov 2026 05:30 IST): trades on MODELLED option prices count only after the measured
      modelled-price bias per trade is taken off (type_lifecycle._haircut: backtest.yaml modelled_premium_benchmark,
      Rs 180 a trade on 6 Nov); the card says "backtest (modelled prices, ₹180/trade haircut) supports it" or "does not
      support it after the haircut"; an unreadable haircut fails closed; recorded-price rows are unchanged. The
      backtest rows carry no R average, so only the rupee figure is cut (the R check reads the live-data paper record).

    -> {type, proven, why (the card's one-line reason, None when proven), line (the proven type in words), figures,
    failing, n, need, mean_net_rupees, mean_net_r, backtest, label}. Pure."""
    from ideas.ideas.type_lifecycle import RECENT_ONLY, backtest_evidence
    key = tuple(key)
    need = cfg["type_proof_min_ideas"]
    out = {"type": list(key), "proven": False, "why": None, "line": None, "figures": None, "failing": None, "n": 0,
           "need": need, "mean_net_rupees": None, "mean_net_r": None, "backtest": None, "label": PROOF_LABEL,
           "sessions": None, "max_session_share": None, "lower_bound_rupees": None}
    if records is None:
        return {**out, "n": None, "why": f"Type not proven yet: its paper record could not be read (needs {need}+ "
                                         "paper ideas)"}
    rec = records.get(key) or {}
    n, rs, r = int(rec.get("n") or 0), rec.get("mean_net_rupees"), rec.get("mean_net_r")
    out.update(n=n, mean_net_rupees=rs, mean_net_r=r)
    ev = backtest_evidence(key, families) if families is not None else None
    out["backtest"] = ev
    if n < need or rs is None:
        return {**out, "why": f"Type not proven yet: {n} of {need} paper ideas"}
    figures = f"{n} paper ideas, {'R average unknown' if r is None else f'{float(r):+.2f} R'}, " \
              f"{rupees(float(rs), signed=True)} avg"
    fails = []
    if not float(rs) > cfg["type_proof_min_mean_net_rupees"]:
        fails.append("the rupee average after costs is not positive")
    if r is None:
        fails.append("the R average could not be read")
    elif not float(r) > 0:
        fails.append("the R average after costs is not positive")
    fails.extend(_spread_fails(rec, n, float(rs) > cfg["type_proof_min_mean_net_rupees"], cfg, out))
    if families is None:
        fails.append("the backtest could not be read")
    elif ev is None:
        fails.append("the backtest does not support it yet (no backtest of this type, so its lifecycle is still Research)")
    elif ev.get("expectancy_rs") is None:
        fails.append(f"the backtest does not support it yet ({ev['trades']:,} modelled trades, no result after costs)")
    elif ev.get("modelled_trades") and ev.get("expectancy_after_haircut_rs") is None:
        fails.append("the backtest does not support it yet (modelled prices, and the modelled-price haircut could not "
                     "be read)")
    elif ev.get("modelled_trades") and not float(ev["expectancy_after_haircut_rs"]) > 0:
        fails.append(f"the backtest ({_haircut_words(ev)}) does not support it after the haircut "
                     f"({ev['trades']:,} modelled trades, {rupees(float(ev['expectancy_rs']), signed=True)} per trade "
                     f"after costs, {rupees(float(ev['expectancy_after_haircut_rs']), signed=True)} after the haircut)")
    elif not float(ev["expectancy_rs"]) > 0:
        fails.append(f"the backtest does not support it yet ({ev['trades']:,} modelled trades, "
                     f"{rupees(float(ev['expectancy_rs']), signed=True)} per trade after costs)")
    elif ev.get("basis") == RECENT_ONLY and ev.get("enough") is not True:
        least = ev.get("minimum") or {}
        need_text = (f"needs {least['min_trades']:,} trades over {least['min_sessions']} sessions"
                     if "min_trades" in least and "min_sessions" in least else "the sample minimum is unknown")
        fails.append(f"the backtest does not support it yet (recent sessions only: {ev['trades']:,} modelled trades "
                     f"over {ev.get('sessions') or 0} sessions, {need_text})")
    out["figures"] = figures
    if fails:
        failing = " and ".join(fails) if len(fails) < 3 else ", ".join(fails[:-1]) + " and " + fails[-1]
        return {**out, "failing": failing, "why": f"Type not proven yet: {figures}, but {failing}"}
    backtest = (f"backtest ({_haircut_words(ev)}) supports it: "
                f"{rupees(float(ev['expectancy_after_haircut_rs']), signed=True)} per trade after the haircut"
                if ev.get("modelled_trades") else f"backtest {rupees(float(ev['expectancy_rs']), signed=True)} per trade")
    return {**out, "proven": True,
            "line": (f"Type proven: {figures} over {out['sessions']} trading days (low end of the "
                     f"{cfg['type_proof_ci_level']:.0%} range {rupees(float(out['lower_bound_rupees']), signed=True)}); "
                     f"{backtest} over {ev['trades']:,} modelled trades"
                     + (" (recent sessions only)" if ev.get("basis") == RECENT_ONLY else "")
                     # T-2997: a MODELLED-premium backtest figure is an upper bound of the recorded prices
                     + (f". {ev['upper_bound']}" if ev.get("upper_bound") else ""))}


def _spread_fails(rec: dict, n: int, mean_passes: bool, cfg: dict, out: dict) -> list[str]:
    """T-2766 (owner decision 6 Nov 2026, local-data/reviews/2026-11-05-proof-rule.txt A + B): the trading-day and
    confidence checks of a type record with the minimum reached, in plain words (empty = they hold). Sets
    ``out``'s sessions, max_session_share and lower_bound_rupees. A record without its days fails closed. The lower
    bound is judged only when the rupee average itself passes (a negative average already names the failure)."""
    from ideas.paper_scores import clustered_lower_bound
    days = rec.get("sessions")
    if not isinstance(days, dict) or not days:
        return ["its trading days could not be read"]
    counts = {s: len(v) for s, v in days.items()}
    biggest = max(counts.values())
    share = biggest / n if n else 1.0
    out.update(sessions=len(counts), max_session_share=round(share, 4))
    fails = []
    need_days, most = cfg["type_proof_min_sessions"], cfg["type_proof_max_session_share"]
    if len(counts) < need_days:
        fails.append(f"only {len(counts)} trading day{'' if len(counts) == 1 else 's'} so far (needs {need_days})")
    if share > most:
        fails.append(f"one trading day holds {biggest} of the {n} ideas ({share:.0%}; at most {most:.0%} allowed)")
    if not mean_passes:
        return fails
    low = clustered_lower_bound(days, cfg["type_proof_bootstrap_samples"], cfg["type_proof_ci_level"],
                                cfg["type_proof_bootstrap_seed"])
    out["lower_bound_rupees"] = low
    level = f"{cfg['type_proof_ci_level']:.0%}"
    if low is None:
        fails.append(f"its {level} range of the rupee average could not be worked out (needs 2+ trading days)")
    elif not low > cfg["type_proof_min_mean_net_rupees"]:
        fails.append(f"it is not yet sure to make money: the low end of its {level} range is "
                     f"{rupees(low, signed=True)} per idea after costs (needs above {rupees(cfg['type_proof_min_mean_net_rupees'])})")
    return fails


def _haircut_words(ev: dict) -> str:
    """'modelled prices, ₹180/trade haircut' (T-3009)."""
    return f"modelled prices, {rupees(float(ev['haircut_rs_per_trade']))}/trade haircut"


def type_label(key: tuple) -> str:
    """'Staged breakout (option buy)': an idea type in plain words."""
    family, side, kind = key
    words = str(family).replace("_", " ").lower().capitalize()
    seg = " ".join(w for w in (str(kind).lower(), str(side).lower()) if w)
    return f"{words} ({seg})" if seg else words


def proven_types(records: dict | None, families: list[dict] | None, cfg: dict | None) -> dict:
    """{proven: [{type, label, n, mean_net_rupees, mean_net_r}], text}: the Desk's line naming the proven idea types,
    each judged by type_proof (T-2878: the same verdict as every card)."""
    if cfg is None or records is None:
        return {"proven": [], "text": "Proven idea types: unknown (the paper record could not be read); every card is "
                                      "watch only"}
    verdicts = [type_proof(key, records, families, cfg) for key in sorted(records)]
    proven = [{"type": v["type"], "label": type_label(v["type"]), "n": v["n"], "mean_net_rupees": v["mean_net_rupees"],
               "mean_net_r": v["mean_net_r"]} for v in verdicts if v["proven"]]
    if not proven:
        return {"proven": [], "text": f"Proven idea types: none yet (each needs "
                                      f"{proof_rule(cfg)}); every card is watch only"}
    return {"proven": proven, "text": "Proven idea types: " + ", ".join(
        f"{p['label']} {p['n']} ideas, {float(p['mean_net_r']):+.2f} R, {rupees(float(p['mean_net_rupees']), signed=True)} avg"
        for p in proven)}


def _when(value) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else None
    try:
        out = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return out if out.tzinfo else None


def lateness_minutes(bar_at, shown_at) -> float | None:
    """Minutes from the signal bar's close (``bar_at``: an entry event's ``at`` is already the bar close) to when the
    card was shown; None when either time cannot be read."""
    bar, shown = _when(bar_at), _when(shown_at)
    if bar is None or shown is None:
        return None
    return (shown - bar).total_seconds() / 60


def missed(bar_at, shown_at, cfg: dict) -> str | None:
    """'Missed - arrived N min late ...' when the card was shown more than the entry-age limit after its bar (or a time
    cannot be read: fails closed); None when it was on time."""
    late = lateness_minutes(bar_at, shown_at)
    limit = cfg["max_age_s"] / 60
    if late is None:
        return "Missed: the signal bar or the time it was shown could not be read"
    if late <= limit:
        return None
    return (f"Missed - arrived {late:.0f} min late (signal bar {ist_hhmm(_when(bar_at))}, shown "
            f"{ist_hhmm(_when(shown_at))}; cards older than {limit:g} min are not offered)")


def plan_exit_at(day: date, cfg: dict) -> datetime | None:
    """The plan exit of ``day`` as an IST datetime (lifecycle.plan_exit_time), None when it cannot be resolved."""
    from ideas.ideas.lifecycle import plan_exit_time
    try:
        t = plan_exit_time(cfg["params"], day)
    except Exception:  # noqa: BLE001 - no schedule row / unreadable spec: the caller fails closed
        return None
    return datetime.combine(day, t, IST) if t is not None else None


def near_plan_exit(now: datetime, cfg: dict) -> str | None:
    """'Too close to the plan exit ...' within the buffer of the plan exit (or the plan exit cannot be read: fails
    closed); None otherwise. A plan that carries (no flat-by-close plan) has no plan exit: None."""
    if not (cfg["params"].get("plan_exit") or {}).get("flat_by_close"):
        return None
    day = now.astimezone(IST).date()
    exit_at = plan_exit_at(day, cfg)
    if exit_at is None:
        return "Too close to the plan exit: today's plan exit time could not be read"
    left = (exit_at - now).total_seconds() / 60
    buffer = cfg["plan_exit_buffer_minutes"]
    if left > buffer:
        return None
    return (f"Too close to the plan exit: {max(left, 0):.0f} min left before the {exit_at:%H:%M} plan exit "
            f"(no new entry inside {buffer:g} min)")


# T-2961: {index option root: (the families its cards come from, the line they carry)}. A research finding, not a
# tunable: changed only by a new study (the module docstring has its evidence).
NO_BACKTEST_SUPPORT = {
    "BANKNIFTY": (frozenset({"INTRADAY_BREAKOUT", "INTRADAY_BREAKDOWN", "STAGED_BREAKOUT", "STAGED_BREAKDOWN"}),
                  "No backtest support since BANKNIFTY weekly options ended (Nov 2024, NSE/FAOP/64506)"),
}


def backtest_support(idea: dict | None, pay: dict | None) -> str | None:
    """T-2961: the card's "no backtest support" line when its underlying index and family are in NO_BACKTEST_SUPPORT
    (the underlying in any alias form, shared.contracts.kite_names.index_root), else None."""
    from shared.contracts.kite_names import index_root
    idea, pay = idea or {}, pay or {}
    contract = pay.get("contract") if isinstance(pay.get("contract"), dict) else {}
    root = None
    for name in (idea.get("symbol"), pay.get("symbol"), contract.get("underlying"), contract.get("name")):
        if (root := index_root(name)) is not None:
            break
    rule = NO_BACKTEST_SUPPORT.get(root) if root else None
    family = str(idea.get("family") or pay.get("family") or "").upper()
    return rule[1] if rule and family in rule[0] else None


NOW_KEY = "readiness_now"   # the card annotation's facts at read time (router.mark_readiness), read by desk_action
ENTRY_EVENTS = ("IDEA", "ACTIVATED", "NEW_IDEA")


def _target_hit(idea: dict | None) -> str | None:
    """'Target 1 already hit at 13:45 ...' when the card's idea reached a target (live 2 Nov: HINDZINC bought 7 min
    after its TARGET 1 HIT alert)."""
    for e in (idea or {}).get("events") or []:
        kind = str((e or {}).get("type") or "").upper()
        if kind.startswith("TARGET") and kind.endswith("_HIT"):
            n = "".join(ch for ch in kind if ch.isdigit())
            when = _when(e.get("at"))
            return (f"Target{f' {n}' if n else ''} already hit{f' at {ist_hhmm(when)}' if when else ''}: the move "
                    "this card was for has happened")
    return None


_UNSET = object()


def annotate(item: dict, idea: dict | None, now: datetime, cfg: dict | None, near=_UNSET,
             records=_UNSET, families: list[dict] | None = None, proofs: dict | None = None) -> dict | None:
    """The read-time readiness facts of one entry card (None for any other row): {target_hit, missed, near_plan_exit,
    levels, nifty_day + against_day (option cards, T-2952), no_backtest_support (T-2961), unproven | proven} (absent keys pass; ``proven`` is the type's proof in words, never a check). ``cfg`` None
    (rules unreadable): {"unreadable": why}, which desk_action holds.
    ``near``: near_plan_exit(now, cfg) when the caller already worked it out for many cards (one schedule read).
    ``records``: type_records (None = unreadable: every type unproven); not passed = the type proof is not judged.
    ``families``: the backtest family rows (type_lifecycle.kept_families); None = unreadable: no type is proven.
    ``proofs``: a dict the caller keeps for ONE pass over many cards with the same records and families (owner 5 Nov:
    the type proof is a per-type answer, judged once per type per pass, never once per card)."""
    pay = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    if str(pay.get("event_type") or "").upper() not in ENTRY_EVENTS:
        return None
    if cfg is None:
        return {"unreadable": "Not takeable: the card readiness rules could not be read"}
    out: dict = {}
    if (hit := _target_hit(idea)) is not None:
        out["target_hit"] = hit
    # a card's first showing is aged when it is saved (entries.label_late_entries and IdeaStore.save_ideas: a late
    # entry never becomes a card); a card re-offered later by the side cap is aged here, at its re-offer time
    cap = pay.get("side_cap") if isinstance(pay.get("side_cap"), dict) else {}
    if cap.get("reopened_at") and (late := missed(item.get("event_at"), cap["reopened_at"], cfg)) is not None:
        out["missed"] = late
    if near is _UNSET:
        near = near_plan_exit(now, cfg)
    if near is not None:
        out["near_plan_exit"] = near
    detail = pay.get("detail") if isinstance(pay.get("detail"), dict) else None
    if (lv := levels_age(detail, item.get("event_at"), cfg)) is not None:
        out["levels"] = lv
    if is_option_card(idea, pay):   # T-2952: "With the NIFTY day: yes / no", a live verification check
        day = nifty_day(detail)
        # 5 Nov evening (inbox / Desk size budgets T-566): only {ok, detail} ride on every row; the words are built where
        # they are shown by market_now.day_fact (the one wording), so the row does not carry the same sentence twice
        out["nifty_day"] = {k: day[k] for k in DAY_KEYS if k in day}
        if day["ok"] is not True:
            out["against_day"] = day["text"]
    if (support := backtest_support(idea, pay)) is not None:   # T-2961: a visible verification line, never hidden
        out["no_backtest_support"] = support
    if records is not _UNSET:
        key = idea_type(idea, pay)
        proof = proofs.get(key) if proofs is not None else None
        if proof is None:
            proof = type_proof(key, records, families, cfg)   # T-2878: the one proof verdict
            if proofs is not None:
                proofs[key] = proof
        if proof["proven"]:
            if proof["line"]:
                out["proven"] = proof["line"]   # owner 5 Nov: the first words of "why verified"
        else:
            out["unproven"] = proof["why"]   # T-2688
    return out


def is_option_card(idea: dict | None, pay: dict | None) -> bool:
    """An option idea's card (its idea, else its payload, is of kind OPTION)."""
    kind = (idea or {}).get("kind") or (pay or {}).get("kind")
    return str(kind or "").upper() == "OPTION"


def nifty_day(detail: dict | None) -> dict:
    """T-2952 (owner decision 5 Nov 2026 16:10, no shadow mode): the card's "With the NIFTY day" check, {ok True |
    False | None, text}, as stamped at its bar close by market_now.day_verdict (the T-2737 H4 rule, bars closed by then
    only). A card without the stamp (shown before the rule, or the market-now fact missing) is unknown: never verified
    (fails closed)."""
    from ideas.ideas.market_now import KEY, WITH_DAY_KEY, day_fact
    market = detail.get(KEY) if isinstance(detail, dict) else None
    day = market.get(WITH_DAY_KEY) if isinstance(market, dict) else None
    if not isinstance(day, dict) or day.get("ok") not in (True, False, None) or not isinstance(day.get("detail"), str):
        return day_fact(None, "this card was not checked against the NIFTY day")
    return day_fact(day["ok"], day["detail"])


DAY_KEYS = ("ok", "detail")   # what a row carries; day_fact(ok, detail) gives answer and text


def levels_age(detail: dict | None, at, cfg: dict) -> dict | None:
    """{minutes, text, stale} of the card's levels at ``at`` (the activation), from ``detail.level_inputs.at``; None when
    the card does not say when its levels were computed. ``stale`` past ``levels_max_age_minutes``."""
    inputs = (detail or {}).get("level_inputs") if isinstance(detail, dict) else None
    made, when = _when((inputs or {}).get("at")), _when(at)
    if made is None or when is None:
        return None
    minutes = max(0.0, (when - made).total_seconds() / 60)
    stale = minutes > cfg["levels_max_age_minutes"]
    text = (f"Levels are {minutes:.0f} min old (computed {ist_hhmm(made)}, limit {cfg['levels_max_age_minutes']:g} min)"
            if stale else f"Levels computed {ist_hhmm(made)}")
    return {"minutes": round(minutes), "stale": stale, "text": text}
