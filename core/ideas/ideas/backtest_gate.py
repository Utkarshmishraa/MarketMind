"""T-225 Batch 2: pre-inbox backtest gate verdict (docs/designs/T-225-backtest-gate.md section 3).

``evaluate(idea, event, regime_today, cache_row, config)`` is pure: it turns the idea's family, today's regime (as of
the previous close), the nightly gate cache (``backtest/core/gate_store.py``) and the ``risk.yaml
backtest_gate`` thresholds into a verdict ``ELIGIBLE`` or ``HOLD`` with named reason codes. It fails closed: a
missing cache, a stale or foreign-config cache, a missing regime input (NIFTY daily, India VIX, the symbol's own
daily bars), an UNPROVEN or unmapped family, a regime-ineligible family, a missing statistic or threshold and any
exception all give HOLD with a code, never ELIGIBLE.

``verdicts_for`` (impure, read-only) gathers those inputs once per ``IdeaStore.save_ideas`` call. The verdict is
computed when an entry event is first accepted and frozen into the event detail and the inbox payload; nothing
re-decides it later. In ``mode: advisory`` the verdict is stored and shown, and routing,
``PENDING_APPROVAL``, the T-198 risk gate and approvals are unchanged (``routing: UNCHANGED``).

Batch 3 (``mode: enforce`` only; see "enforce path" at the end of this module): an entry event whose verdict is not
ELIGIBLE / N/A is accepted as ``HELD_BACKTEST`` (never pending, takes no notification-budget slot, cannot be
approved unless ``allow_override``), later events of a held idea are held too, the NIFTY 09:30 index plan becomes
information only (``index_plan: info_only``) and pipeline ALERT decisions need a ``BACKTEST_GATE`` release gate.

T-1357 (``mode: enforce_negative``, owner 22 Oct 2026, the committed setting): an entry event whose verdict
carries a backtest expectancy after costs below zero is held (``HELD_BACKTEST``, the same holding path, approvable
with a written reason when ``allow_override``). T-2077 (owner 26 Oct 2026): so is a HOLD verdict with NO figure
(NO_CACHE, version mismatch, no cell), its hold reason "no backtest figure: <fault>". Only an entry with zero or
positive figures, the index plan and the release gates stay exactly as in advisory. T-1358 (owner, 22 Oct 2026): while the cache is built for an older config version, an entry
whose cell had a negative expectancy in that last complete run is held too, labelled 'previous build <v> (as of
<date>)'; an old figure never releases an entry or makes anything ELIGIBLE. Every such verdict (any mode) also names
that previous-build figure in its reason, so a card shows the last figure instead of a bare version mismatch.

T-2261 (``mode: advisory``, owner 29 Oct 2026 ~16:30 IST, D-011, the committed setting): "flip the switch today",
ALL FAMILIES. The verdict is computed, stored and shown on every card, nothing is ever HELD_BACKTEST, and the
Desk's Ready-to-take rule (desk_action.py) shows the verdict as an advisory line instead of blocking on it
(``advisory_mode``). Every other check still gates Ready.

Approval never waits on a backtest: the cache is opened read-only (an indexed SQLite lookup) and an absent cache
file is HOLD ``NO_CACHE``. Decision support only: nothing here sizes, approves, routes or places an order.
"""
from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from ideas.ideas.series import IST
from shared.contracts.money import rupees
from backtest.core import manifest
from backtest import model_bound   # T-2997: the MODELLED-premium upper-bound label (display only, not fingerprinted)
from backtest.core.gate_rules import ALL_MARKETS, finite, layer_type, screen_only, threshold_reasons   # T-1358: fingerprinted rules
from ideas import clock as clk

SCHEMA = 1
ELIGIBLE, HOLD, NOT_APPLICABLE = "ELIGIBLE", "HOLD", "N/A"
# T-2351: the old "shadow" mode (verdict shown, routing unchanged) is deleted: D-011 made advisory the one
# non-holding mode, and a config that still says shadow is refused as INVALID_MODE (fail closed).
MODES = ("off", "advisory", "enforce", "enforce_negative")
# T-1357 (owner, 22 Oct 2026): the modes that hold entry events. enforce holds every entry that is not ELIGIBLE;
# enforce_negative holds only an entry whose verdict carries a backtest expectancy after costs below zero.
HOLDING_MODES = ("enforce", "enforce_negative")
# T-2261 (owner 29 Oct 2026, D-011): advisory = verdict computed and shown, never a hold, and never a block of the
# Desk's Ready-to-take lane (desk_action.py reads advisory_mode()). Routing is unchanged (Batch 2).
ADVISORY = "advisory"
DIRECTION = {"CE": 1, "BUY": 1, "PE": -1, "SELL": -1}
from shared.contracts.kite_names import index_daily_key   # T-905: IdeaStore daily-bar key of an index (one home)
REQUIRED = ("min_trades", "min_sessions", "min_t_stat", "min_t1_rate", "min_expectancy_rupees", "min_expectancy_ci_low_rupees",
            "min_stressed_expectancy_rupees", "max_drawdown_r", "min_walk_forward_positive_share",
            "max_stats_age_sessions", "layers")
TEXT = {
    "INVALID_MODE": "backtest_gate.mode is not off / advisory / enforce / enforce_negative",
    "THRESHOLD_MISSING": "a risk.yaml backtest_gate threshold is missing",
    "UNKNOWN_KIND": "no deciding layer for this idea kind",
    "UNMAPPED_FAMILY": "family not in config/strategies.yaml",
    "UNPROVEN_FAMILY": "family is UNPROVEN (no published rule set)",
    "FAMILY_DISABLED": "family's strategy class is DISABLED",
    "REGIME_UNAVAILABLE": "NIFTY daily trend unavailable as of the previous close",
    "REGIME_STALE": "NIFTY daily bars do not include the previous session",
    "VIX_UNAVAILABLE": "India VIX unavailable as of the previous close",
    "VIX_STALE": "India VIX does not include the previous session",
    "ALIGNMENT_UNAVAILABLE": "symbol's own daily trend unavailable",
    "OWN_BARS_STALE": "symbol's own daily bars do not include the previous session",   # T-2270
    "REGIME_INELIGIBLE": "family not eligible in today's regime",
    "DIRECTION_FILTER_UNAVAILABLE": "trend filter (S1) needs more daily history",
    "DIRECTION_FILTER_DISAGREES": "trend filter (S1) disagrees with the idea's direction",
    "NO_CACHE": "no backtest gate cache",
    "LOOKUP_ERROR": "backtest gate cache could not be read",
    "NO_COMPLETE_RUN": "no completed backtest gate run",
    "CONFIG_VERSION_MISMATCH": "cache built for another config version",
    "CACHE_AFTER_DECISION": "cache covers the decision session (look-ahead)",
    "STALE": "cache older than max_stats_age_sessions",
    "NOT_CERTIFIED": "family x side has no holdout certification",
    "CERTIFICATION_FAILED": "family x side failed its holdout certification",
    "NOT_APPROVED": "certified, but no owner approval reference is recorded for this certification",
    "DEMOTED": "certified and approved, but its forward paper results decayed: demoted to PAPER (T-1589)",
    "MANIFEST_MISMATCH": "approved, but its code, settings, data or cost model changed since the approval (T-1263)",
    "WITHDRAWN": "the owner withdrew this approval (T-1263)",
    "SUSPENDED": "the owner suspended this approval (T-1263)",
    "ROLLED_BACK": "the owner rolled this approval back to an earlier one (T-1263)",
    "OWNER_ACTION_UNKNOWN": "an unknown owner action is recorded on this approval (T-1263)",
    "NO_CELL": "no regime-matched backtest cell (own or peer)",
    "INSUFFICIENT_TRADES": "too few regime-matched trades",
    "SYMBOL_CONTRADICTS": "symbol's own trades lose money in this regime",
    "REAL_OPTION_CONTRADICTS": "real-option trades lose money in this regime",
    "MODELLED_SCREEN_ONLY": "deciding layer is MODELLED (Black-Scholes premiums): a screen that can only hold",
    "T1_RATE_BELOW_MIN": "T1-before-stop rate below the minimum",
    "NEGATIVE_EXPECTANCY": "expectancy below the minimum",
    "CI_BELOW_MIN": "expectancy confidence bound below the minimum",
    "COST_STRESS_FAIL": "expectancy at stressed costs below the minimum",
    "DRAWDOWN_EXCEEDED": "max drawdown above the maximum",
    "WALK_FORWARD_FAIL": "too few positive walk-forward folds",
    "MISSING_STAT": "a required statistic is missing from the cell",
    "EVALUATION_ERROR": "backtest gate could not be evaluated",
}

log = logging.getLogger(__name__)

# T-2121 (funnel review 28 Oct: ~300 of 680 HOLD verdicts were data faults counted as evidence): what a verdict rests
# on. FIGURE: an evaluated cell with an expectancy after costs. DATA_FAULT: no figure because an input was missing,
# unreadable or built for other code (the codes below). NO_EVIDENCE: no figure although every input was there (no
# regime-matched cell, too few trades). ``data_faults`` lists every fault code of the verdict, figure or not.
FIGURE, NO_EVIDENCE, DATA_FAULT = "FIGURE", "NO_EVIDENCE", "DATA_FAULT"
DATA_FAULT_CODES = frozenset({
    "NO_CACHE", "LOOKUP_ERROR", "NO_COMPLETE_RUN", "CONFIG_VERSION_MISMATCH", "CACHE_AFTER_DECISION", "STALE",
    "REGIME_UNAVAILABLE", "REGIME_STALE", "VIX_UNAVAILABLE", "VIX_STALE", "ALIGNMENT_UNAVAILABLE",
    "OWN_BARS_STALE",   # T-2270: the symbol's own daily bars miss the previous session (REGIME_STALE is NIFTY's)
    "DIRECTION_FILTER_UNAVAILABLE", "MISSING_STAT", "THRESHOLD_MISSING", "INVALID_MODE", "UNKNOWN_KIND",
    "EVALUATION_ERROR"})


def evidence_state(verdict: dict) -> tuple[str, list[str]]:
    """T-2121: (FIGURE / DATA_FAULT / NO_EVIDENCE, the verdict's data-fault codes in reason order)."""
    faults = [r["code"] for r in verdict.get("reasons") or [] if isinstance(r, dict) and r.get("code") in DATA_FAULT_CODES]
    if finite(verdict.get("expectancy")) is not None:
        return FIGURE, faults
    return (DATA_FAULT if faults else NO_EVIDENCE), faults


def label_evidence(verdict: dict) -> dict:
    verdict["evidence_state"], verdict["data_faults"] = evidence_state(verdict)
    return verdict


# ── pure evaluation ───────────────────────────────────────────────────────────────────────────────────────────

def subject(idea: dict) -> dict:
    """Cell coordinates of an idea: options are keyed by the NFO underlying and CE/PE, equity by symbol and side."""
    contract = idea.get("contract") or {}
    option = idea.get("kind") == "OPTION"
    symbol = str((contract.get("underlying") if option else None) or idea.get("symbol") or "")
    side = str(contract.get("option_type") if option else idea.get("side") or "")
    return {"symbol": symbol, "side": side, "family": idea.get("family"), "kind": idea.get("kind"),
            "daily_symbol": index_daily_key(symbol) or index_daily_key(str(idea.get("symbol"))) or str(idea.get("symbol"))}


def shrunk(n_own: int, own: float | None, n_peer_k: float, peer: float) -> float:
    """(n_own x own + k x peer) / (n_own + k), the same rule as backtest.core.stats.gate_cells."""
    if not n_own or own is None:
        return round(peer, 2)
    return round((n_own * own + n_peer_k * peer) / (n_own + n_peer_k), 2)


# T-2010: the figures a PEER fallback shrinks toward the symbol's own cell (one rule for all four)
SHRUNK_FIGURES = ("expectancy", "ci_low", "ci_high", "stressed_expectancy")


def _cell_view(row: dict | None) -> dict | None:
    if not row:
        return None
    keys = ("scope", "symbol", "family", "side", "regime_key", "layer", "n", "t1_rate", "expectancy", "ci_low",
            "ci_high", "p_value", "stressed_expectancy", "max_dd", "max_dd_r", "wf_positive_share", "wf_folds",
            "break_even_t1_rate", "from_session", "to_session", "symbols", "run_id")
    return {k: row.get(k) for k in keys if row.get(k) is not None}


def evaluate(idea: dict, event: dict, regime_today: dict, cache_row: dict, config: dict) -> dict:
    """Pure verdict for one entry event. ``config``: {"gate": risk.yaml backtest_gate, "library": strategies.yaml,
    "peer": backtest.yaml gate_cache.peer, "ci_level": gate_cache.bootstrap.ci_level}. ``cache_row``: the cache
    bundle from :func:`cache_bundle` (status, run, freshness, own / peer / real-option cells, certification).
    Every failed condition adds a reason; the verdict is ELIGIBLE only when there is none."""
    gate = config.get("gate") or {}
    library = config.get("library") or {}
    mode = gate.get("mode", "off")
    who = subject(idea)
    reasons: list[dict] = []

    def hold(code: str, detail: str = "") -> None:
        reasons.append({"code": code, "detail": detail or TEXT.get(code, code)})

    out: dict[str, Any] = {
        "schema": SCHEMA, "mode": mode, "routing": "UNCHANGED", "thresholds": "UNCALIBRATED",
        "event_id": event.get("event_id"), "event_type": event.get("type"), "session": regime_today.get("session"),
        "family": who["family"], "symbol": who["symbol"], "side": who["side"], "kind": who["kind"],
        "config_version": cache_row.get("live_config_version"),
        "cache_config_version": (cache_row.get("run") or {}).get("config_version"),
        "run_id": (cache_row.get("run") or {}).get("run_id"),
        "cache_covered_through": cache_row.get("covered_through"), "cache_age_sessions": cache_row.get("age_sessions"),
        "ci_level": config.get("ci_level"),
    }
    if mode not in MODES:
        hold("INVALID_MODE", f"backtest_gate.mode {mode!r} is not one of {MODES}")
    if who["kind"] not in (gate.get("applies_to") or []):
        out.update(verdict=NOT_APPLICABLE, code=NOT_APPLICABLE, reason=f"kind {who['kind']} not in applies_to",
                   reasons=[])
        return out
    missing = [k for k in REQUIRED if gate.get(k) is None]
    if missing:
        hold("THRESHOLD_MISSING", f"risk.yaml backtest_gate missing {', '.join(missing)}")
    layer = (gate.get("layers") or {}).get(who["kind"])
    out["layer"] = layer
    out["evidence"] = layer_type(layer)          # honest-data label: MODELLED / REAL_OPTION / EQUITY
    # T-2997: a MODELLED deciding layer's figures are an upper bound of the recorded premiums (6 Nov benchmark); a
    # label only (the layer already only holds, step 5), carried to the Desk's past-results line by hold_figures
    out["upper_bound"] = model_bound.upper_bound(layer)
    if not layer:
        hold("UNKNOWN_KIND", f"backtest_gate.layers has no layer for {who['kind']}")

    # 1. family eligible: mapped, proven, regime-eligible, direction filter agrees
    families, classes = library.get("families") or {}, library.get("classes") or {}
    family = families.get(who["family"])
    klass = classes.get((family or {}).get("class")) if family else None
    if family is None:
        hold("UNMAPPED_FAMILY", f"{who['family']} is not in config/strategies.yaml")
    elif family.get("status") in ("UNPROVEN", "PROVEN") or (klass or {}).get("status") in ("UNPROVEN", "PROVEN"):
        hold("UNPROVEN_FAMILY", f"{who['family']} is UNPROVEN (class {family.get('class')})")
    elif family.get("status") == "DISABLED" or (klass or {}).get("status") == "DISABLED":
        hold("FAMILY_DISABLED", f"{who['family']} class {family.get('class')} is DISABLED")
    trend, vol, align = regime_today.get("market_trend"), regime_today.get("market_vol"), regime_today.get("alignment")
    market = f"{trend}|{vol}"
    out["regime"] = {"market_trend": trend, "market_vol": vol, "alignment": align, "market_regime": market,
                     "regime_key": f"{market}|{align}", "as_of_previous_close": regime_today.get("previous_session"),
                     "vix_percentile": regime_today.get("vix_percentile"), "s1_direction": regime_today.get("s1_direction")}
    if regime_today.get("vix_source"):
        out["regime"]["vix_source"] = regime_today["vix_source"]
    regime_ok = True
    for code in regime_today.get("codes") or []:
        hold(code, (regime_today.get("details") or {}).get(code, ""))   # T-2121: which VIX sources were tried
        regime_ok = False
    if trend in (None, "UNAVAILABLE") and "REGIME_UNAVAILABLE" not in (regime_today.get("codes") or []):
        hold("REGIME_UNAVAILABLE")
        regime_ok = False
    if vol in (None, "UNAVAILABLE") and not {"VIX_UNAVAILABLE", "VIX_STALE"} & set(regime_today.get("codes") or []):
        hold("VIX_UNAVAILABLE")
        regime_ok = False
    if align in (None, "UNAVAILABLE") and "ALIGNMENT_UNAVAILABLE" not in (regime_today.get("codes") or []):
        hold("ALIGNMENT_UNAVAILABLE")
        regime_ok = False
    if family is not None and klass is not None and regime_ok:
        if market not in (klass.get("eligible_regimes") or []):
            hold("REGIME_INELIGIBLE", f"{who['family']} {who['side']} not eligible in {market}")
        if align in (family.get("ineligible_alignment") or []):
            hold("REGIME_INELIGIBLE", f"{who['family']} {who['side']} not eligible when {align} the symbol's trend")
    if family is not None and family.get("direction_filter"):
        s1, direction = regime_today.get("s1_direction"), DIRECTION.get(who["side"], 0)
        if s1 is None:
            hold("DIRECTION_FILTER_UNAVAILABLE", f"{family['direction_filter']} needs more daily history")
        elif s1 != direction:
            hold("DIRECTION_FILTER_DISAGREES",
                 f"{family['direction_filter']} is {({1: 'long', -1: 'short'}).get(s1, 'flat')}; idea is {who['side']}")

    # 2. cache usable: present, readable, completed, same config version, before the decision, fresh
    status = cache_row.get("status")
    run = cache_row.get("run")
    cache_ok = False
    if status == "NO_CACHE":
        hold("NO_CACHE", cache_row.get("detail") or TEXT["NO_CACHE"])
    elif status != "OK":
        hold("LOOKUP_ERROR", cache_row.get("detail") or TEXT["LOOKUP_ERROR"])
    elif not run:
        hold("NO_COMPLETE_RUN")
    elif not cache_row.get("live_config_version") or run.get("config_version") != cache_row.get("live_config_version"):
        hold("CONFIG_VERSION_MISMATCH",
             f"cache {run.get('config_version')} vs live {cache_row.get('live_config_version')}")
    else:
        covered, session = cache_row.get("covered_through"), regime_today.get("session")
        age, max_age = cache_row.get("age_sessions"), finite(gate.get("max_stats_age_sessions"))
        if not covered or not session:
            hold("STALE", "cache coverage or decision session unknown")
        elif covered >= session:
            hold("CACHE_AFTER_DECISION", f"cache covers {covered}, decision session {session}")
        elif age is None or max_age is None or age > max_age:
            hold("STALE", f"cache {age} sessions old > {gate.get('max_stats_age_sessions')}")
        else:
            cache_ok = True

    # 3. family x side certified (one-time holdout over every eligible market type, backtest/core/certify.py)
    cert = cache_row.get("certification")
    if cache_ok:
        if not cert:
            hold("NOT_CERTIFIED", f"{who['family']} {who['side']} {market} {layer} has no certification")
        elif cert.get("verdict") != "CERTIFIED":
            hold("CERTIFICATION_FAILED", f"{who['family']} {who['side']} {market}: {cert.get('verdict')}")
        elif not str(cert.get("approval_ref") or "").strip():
            # T-1152 (MASTER-SPEC 11.10): CERTIFIED is statistical evidence, not a promotion; ELIGIBLE also needs the
            # owner's approval reference recorded next to the certification (certify approve, manual only)
            hold("NOT_APPROVED", f"{who['family']} {who['side']} {market} {layer} is CERTIFIED without an owner "
                                 "approval reference")
        elif demoted_after(cache_row.get("demotion"), cert):
            # T-1589: an automatic demotion newer than the owner's approval holds (tighten fast); only a new
            # certification and a new owner approval releases it again (loosen slowly). The approval row is untouched.
            hold("DEMOTED", f"{who['family']} {who['side']} demoted {cache_row['demotion'].get('session')}: "
                            f"{cache_row['demotion'].get('reason')}")
        elif (changed := manifest.mismatch(cert, cache_row.get("manifest_now"))):
            # T-1263: the approval is bound to one evidence manifest; stricter only (no digest = as before)
            hold("MANIFEST_MISMATCH", f"{who['family']} {who['side']} approval {cert.get('approval_ref')}: {changed}")
        elif (owner := manifest.action_hold(cache_row.get("approval_action"), cert)):
            hold(*owner)   # T-1263: owner withdraw / suspend / rollback, newer than the approval
    out["certification"] = ({k: cert.get(k) for k in ("verdict", "evaluated_at", "market_regime", "layer",
                                                       "approval_ref")}
                            if cert else None)
    demotion = cache_row.get("demotion")
    out["demotion"] = ({k: demotion.get(k) for k in ("demoted_at", "session", "reason")} if demotion else None)

    # 4. regime-matched cell meets every minimum (own cell, else shrunk peer)
    own, peer, real = cache_row.get("own"), cache_row.get("peer"), cache_row.get("real_option")
    out["cell"] = {"own": _cell_view(own), "peer": _cell_view(peer), "real_option": _cell_view(real),
                   "peer_source": None, "source": None}
    if cache_ok and not missing:
        min_trades = int(gate["min_trades"])
        fallback = gate.get("peer_fallback") or {}
        n_own = int((own or {}).get("n") or 0)
        stats: dict | None = None
        if own and n_own >= min_trades:
            stats = dict(own)
            out["cell"]["source"] = "SYMBOL"
        elif fallback.get("enabled") and peer and int(peer.get("n") or 0) > 0 and finite(peer.get("expectancy")) is not None:
            k = finite((config.get("peer") or {}).get("shrinkage_k"))
            if k is None:
                hold("THRESHOLD_MISSING", "backtest.yaml gate_cache.peer.shrinkage_k missing")
            else:
                stats = dict(peer)
                # T-2010: the interval and the stressed figure are shrunk by the same rule as the expectancy, so the
                # verdict's figures describe one cell (before, only the expectancy moved and could leave its interval)
                for key in SHRUNK_FIGURES:
                    if finite(peer.get(key)) is not None:
                        stats[key] = shrunk(n_own, finite((own or {}).get(key)), k, float(peer[key]))
                stats["n"] = int(peer["n"])
                out["cell"]["source"] = "PEER"
                out["cell"]["peer_source"] = f"PEER:{cache_row.get('peer_kind')}={cache_row.get('peer_name')} (n {peer['n']})"
                veto = fallback.get("own_veto_min_trades")
                if veto is None:
                    hold("THRESHOLD_MISSING", "backtest_gate.peer_fallback.own_veto_min_trades missing")
                elif n_own >= int(veto) and (finite((own or {}).get("expectancy")) or 0.0) < 0:
                    hold("SYMBOL_CONTRADICTS", f"own n {n_own}, expectancy {own.get('expectancy')} < 0")
        if stats is None:
            if own and n_own:
                hold("INSUFFICIENT_TRADES", f"own n {n_own} < {min_trades} and no peer cell")
            else:
                hold("NO_CELL", f"no {layer} cell for {who['symbol']} {who['family']} {who['side']} {market}|{align}")
        else:
            n = int(stats.get("n") or 0)
            out.update({"n": n, "expectancy": finite(stats.get("expectancy")), "ci_low": finite(stats.get("ci_low")),
                        "ci_high": finite(stats.get("ci_high")), "t1_rate": finite(stats.get("t1_rate")),
                        "break_even_t1_rate": finite(stats.get("break_even_t1_rate")),
                        "stressed_expectancy": finite(stats.get("stressed_expectancy")),
                        "max_dd": finite(stats.get("max_dd")), "max_dd_r": finite(stats.get("max_dd_r")),
                        "wf_positive_share": finite(stats.get("wf_positive_share")),
                        "wf_folds": stats.get("wf_folds"), "sessions": finite(stats.get("sessions"))})
            for code, detail in threshold_reasons(stats, gate, min_trades):
                hold(code, detail)
        if who["kind"] == "OPTION" and real:
            veto_n = gate.get("real_option_veto_min_trades")
            if veto_n is None:
                hold("THRESHOLD_MISSING", "backtest_gate.real_option_veto_min_trades missing")
            elif int(real.get("n") or 0) >= int(veto_n) and (finite(real.get("expectancy")) or 0.0) < 0:
                hold("REAL_OPTION_CONTRADICTS", f"real option n {real.get('n')}, expectancy {real.get('expectancy')} < 0")

    # 5. a MODELLED deciding layer can only hold (T-497): listed after every other reason so the first code stays
    #    the most specific one, and present whenever the deciding layer is modelled.
    if screen_only(layer):
        hold("MODELLED_SCREEN_ONLY", f"{layer} is modelled evidence; only real-option evidence can make an option "
                                     "idea ELIGIBLE")
    verdict = HOLD if reasons else ELIGIBLE
    if verdict == ELIGIBLE and out.get("n") is None:   # never ELIGIBLE without an evaluated cell
        hold("NO_CELL")
        verdict = HOLD
    out.update(verdict=verdict, code=reasons[0]["code"] if reasons else ELIGIBLE,
               reason=reasons[0]["detail"] if reasons else "regime-matched backtest meets every minimum",
               reasons=reasons)
    # T-1358 (owner, 22 Oct 2026): on a version mismatch, the same cells of the LAST COMPLETE run (built for the older
    # version) are evaluated by the same rules and attached as ``older_version``. Information and the enforce_negative
    # hold only: this verdict stays HOLD CONFIG_VERSION_MISMATCH and carries no figure of its own, so an old figure
    # never releases an entry or makes anything ELIGIBLE. P02 (live 23 Oct: every card read only "cache <v> vs live
    # <v>" all afternoon after in-session deploys, because the figure sat in older_version, which no card view
    # carries): the mismatch reason and the verdict's reason name that figure, labelled 'previous build <v>'.
    prior = cache_row.get("prior")
    old_version = (run or {}).get("config_version")
    if (isinstance(prior, dict) and old_version and prior.get("live_config_version") == old_version
            and any(r["code"] == "CONFIG_VERSION_MISMATCH" for r in reasons)):
        old = evaluate(idea, event, regime_today, {**prior, "prior": None}, config)
        if finite(old.get("expectancy")) is not None:
            older = {**hold_figures(old), "config_version": old_version, "verdict": old.get("verdict"),
                     "code": old.get("code")}
            older["label"] = older_version_label(older)
            out["older_version"] = older
            line = previous_build_text(older)
            for r in reasons:
                if r["code"] == "CONFIG_VERSION_MISMATCH":
                    r["detail"] = f"{r['detail']}; {line}"
            out["reason"] = (reasons[0]["detail"] if reasons[0]["code"] == "CONFIG_VERSION_MISMATCH"
                             else f"{out['reason']}; {line}")
    return label_evidence(out)


def error_verdict(idea: dict, event: dict, exc: BaseException | str, mode: str | None = None) -> dict:
    """HOLD EVALUATION_ERROR: what any failure while gathering inputs or evaluating becomes."""
    who = subject(idea)
    detail = exc if isinstance(exc, str) else f"{type(exc).__name__}"
    return {"schema": SCHEMA, "mode": mode, "routing": "UNCHANGED", "thresholds": "UNCALIBRATED",
            "event_id": event.get("event_id"), "event_type": event.get("type"), "family": who["family"],
            "symbol": who["symbol"], "side": who["side"], "kind": who["kind"], "verdict": HOLD,
            "code": "EVALUATION_ERROR", "reason": f"{TEXT['EVALUATION_ERROR']} ({detail})",
            "reasons": [{"code": "EVALUATION_ERROR", "detail": f"{TEXT['EVALUATION_ERROR']} ({detail})"}],
            "evidence_state": DATA_FAULT, "data_faults": ["EVALUATION_ERROR"]}


# ── regime inputs (as of the previous close; same functions as the backtest) ──────────────────────────────────

def trading_day(day: date, calendar=None) -> bool:
    """Is or may ``day`` be an NSE session, for the previous-session and age COUNTS (T-956: shared.session's counting
    rule on the session engine's schedule; an UNKNOWN weekday counts, so staleness is never under-stated)."""
    import shared.session
    sched = getattr(calendar, "schedule", None)
    return sched.may_be_session(day) if sched is not None else shared.session.may_be_session(day)


def previous_session(day: date, calendar=None) -> date:
    probe = day - timedelta(days=1)
    for _ in range(20):
        if trading_day(probe, calendar):
            return probe
        probe -= timedelta(days=1)
    return probe


def s1_direction(bars_before: list, params: dict) -> int | None:
    """S1 time-series momentum (strategies.yaml S1_TSMOM params): +1 when every lookback return is positive and the
    last close is above its SMA, -1 for the mirror image, 0 when mixed; None when there is too little history."""
    lookbacks = params.get("lookback_sessions")
    lookbacks = [int(x) for x in (lookbacks if isinstance(lookbacks, list) else [lookbacks]) if x is not None]
    sma_n = params.get("sma_sessions")
    if not lookbacks or sma_n is None:
        return None
    sma_n = int(sma_n)
    if len(bars_before) < max(max(lookbacks) + 1, sma_n):
        return None
    closes = [b.close for b in bars_before]
    last, sma = closes[-1], sum(closes[-sma_n:]) / sma_n
    signs = {(1 if last > closes[-1 - n] else -1 if last < closes[-1 - n] else 0) for n in lookbacks}
    if signs == {1} and last > sma:
        return 1
    if signs == {-1} and last < sma:
        return -1
    return 0


def regime_for(session: date, nifty: list, vix: list, own: list, side: str, selection: dict, library: dict,
               family: str | None, calendar=None, gate_cache: dict | None = None) -> dict:
    """Today's regime cell inputs, strictly from bars before ``session`` (backtest.selection.regime)."""
    from backtest.selection.regime import atr_percentile, before, trend, vix_state
    cfg = selection["regime"]
    prev = previous_session(session, calendar)
    codes: list[str] = []
    nifty_before = before(nifty, session)
    state = trend(nifty_before, selection) if nifty_before else {"trend": "UNAVAILABLE"}
    if state["trend"] != "UNAVAILABLE" and nifty_before[-1].session != prev:
        codes.append("REGIME_STALE")
    vix_before = before(vix, session)
    vstate = vix_state(vix, session, selection)
    if vstate["vix_status"] == "UNAVAILABLE":
        codes.append("VIX_UNAVAILABLE")
    elif vix_before[-1].session != prev:
        codes.append("VIX_STALE")
    own_before = before(own, session)
    if len(own_before) < int(cfg["own_ema_slow"]):
        alignment = "UNAVAILABLE"
        codes.append("ALIGNMENT_UNAVAILABLE")
    else:
        from shared.contracts.indicators import ema
        closes = [b.close for b in own_before]
        fast, slow = ema(closes, cfg["own_ema_fast"])[-1], ema(closes, cfg["own_ema_slow"])[-1]
        sign = 1 if closes[-1] > fast > slow else -1 if closes[-1] < fast < slow else 0
        direction = DIRECTION.get(side, 0)
        alignment = "NEUTRAL" if sign == 0 or direction == 0 else "ALIGNED" if sign == direction else "AGAINST"
        if own_before[-1].session != prev:
            # T-2270: the symbol's OWN bars are stale (REGIME_STALE is NIFTY's): its own code and plain words
            codes.append("OWN_BARS_STALE")
    fam = (library.get("families") or {}).get(family or "") or {}
    s1 = None
    if fam.get("direction_filter"):
        params = ((library.get("classes") or {}).get(fam["direction_filter"]) or {}).get("params") or {}
        s1 = s1_direction(own_before, params)
    atr_cfg = (gate_cache or {}).get("atr") or {}
    pct = (atr_percentile(own_before, int(atr_cfg["percentile_lookback"]), int(atr_cfg["period"]))
           if atr_cfg and own_before else None)
    edges = atr_cfg.get("bucket_edges") or []
    bucket = f"VOL{1 + sum(pct >= float(e) for e in edges)}" if pct is not None and edges else None
    return {"session": session.isoformat(), "previous_session": prev.isoformat(), "market_trend": state["trend"],
            "market_vol": vstate["vix_status"], "vix_percentile": vstate.get("vix_percentile"),
            "alignment": alignment, "s1_direction": s1, "vol_bucket": bucket, "codes": sorted(set(codes))}


# ── cache bundle (read-only GateStore lookups) ────────────────────────────────────────────────────────────────

def covered_through(run: dict, close: time | None = None) -> str | None:
    """Last session the run's cells can include: the day before ``as_of`` when the run was as of a date, else the
    finish date (IST), or the day before it when the run finished before the close. ``close`` None = when that day's
    official close is known from config/session_schedule.yaml (T-360: 15:30 pre-CAS, 15:35 CAS era; no row: not yet)."""
    if run.get("as_of"):
        return (date.fromisoformat(str(run["as_of"])[:10]) - timedelta(days=1)).isoformat()
    if not run.get("finished_at"):
        return None
    done = datetime.fromisoformat(str(run["finished_at"])).astimezone(IST)
    if close is None:
        import shared.session
        close = shared.session.load().official_close_known_at(done.date(), "CM_CAS")
    complete = close is not None and done.time().replace(tzinfo=None) >= close
    return (done.date() if complete else done.date() - timedelta(days=1)).isoformat()


def age_sessions(covered: str | None, session: date, calendar=None) -> int | None:
    """1 when the cache includes the previous session; +1 for every session between its coverage and today."""
    if not covered:
        return None
    day, gap = date.fromisoformat(covered) + timedelta(days=1), 0
    while day < session:
        gap += trading_day(day, calendar)
        day += timedelta(days=1)
    return 1 + gap


def demoted_after(demotion: dict | None, cert: dict | None) -> bool:
    """T-1589: does this demotion apply to this approved certification? Yes when it is newer than the approval, or
    when the approval time is unknown (fail closed)."""
    if not demotion:
        return False
    approved_at = str((cert or {}).get("approved_at") or "")
    return not approved_at or str(demotion.get("demoted_at") or "") > approved_at


def cache_bundle(lookup: Callable[..., dict | None], run: dict | None, live_version: str | None, who: dict,
                 regime: dict, layer: str | None, gate: dict, peer_cfg: dict, sector: str | None,
                 certification: Callable[..., dict | None], session: date, calendar=None,
                 real_layer: str | None = None, demotion: Callable[..., dict | None] | None = None,
                 approval_action: Callable[..., dict | None] | None = None,
                 manifest_now: dict | None = None) -> dict:
    """Own cell, peer cell (sector with >= min_peers symbols, else the volatility bucket), real-option cell and the
    certification for one idea. ``lookup(symbol, family, side, regime_key, layer)`` reads one cell of the live
    config version; nothing is computed here."""
    covered = covered_through(run) if run else None
    bundle = {"status": "OK", "run": run, "live_config_version": live_version, "covered_through": covered,
              "age_sessions": age_sessions(covered, session, calendar) if covered else None}
    if not layer or regime.get("alignment") in (None, "UNAVAILABLE"):
        return bundle
    market = f"{regime['market_trend']}|{regime['market_vol']}"
    key = f"{market}|{regime['alignment']}"
    fam, side = who["family"], who["side"]
    bundle["own"] = lookup(who["symbol"], fam, side, key, layer)
    min_peers = int(peer_cfg.get("min_peers", 0) or 0)
    if sector:
        row = lookup(f"SECTOR:{sector}", fam, side, key, layer)
        if row and int(row.get("symbols") or 0) >= min_peers:
            bundle.update(peer=row, peer_kind="sector", peer_name=sector)
    if "peer" not in bundle and regime.get("vol_bucket"):
        row = lookup(f"BUCKET:{regime['vol_bucket']}", fam, side, key, layer)
        if row:
            bundle.update(peer=row, peer_kind="bucket", peer_name=regime["vol_bucket"])
    if who["kind"] == "OPTION" and real_layer:
        bundle["real_option"] = lookup(who["symbol"], fam, side, key, real_layer)
    bundle["certification"] = certification(fam, side, ALL_MARKETS, layer)   # T-1584: one per family x side
    bundle["demotion"] = demotion(fam, side) if demotion else None            # T-1589: the family ladder
    bundle["approval_action"] = approval_action(fam, side, ALL_MARKETS, layer) if approval_action else None   # T-1263
    bundle["manifest_now"] = manifest_now
    return bundle


# ── live inputs, gathered once per save_ideas call ────────────────────────────────────────────────────────────

_vix_cache: dict[str, Any] = {"key": None, "bars": None, "at": 0.0}
_vix_lock = threading.Lock()


def _vix_bars(root: Path | None, config: dict) -> list:
    """India VIX daily bars from the backtest's own Kite cache (read-only; re-read at most every 300 s)."""
    if root is None:
        return []
    from backtest.core.data import Cache
    symbol = (config.get("fetch") or {}).get("vix_symbol")
    if not symbol:
        return []
    key = f"{root}|{symbol}"
    with _vix_lock:
        if _vix_cache["key"] == key and clk.monotonic() - _vix_cache["at"] < 300:
            return _vix_cache["bars"]
        bars = Cache(root, config).daily(symbol)
        _vix_cache.update(key=key, bars=bars, at=clk.monotonic())
        return bars


VIX_SOURCE_CACHE = "backtest Kite cache"
VIX_SOURCE_STORE = "idea store Kite daily bars (INDIA_VIX)"


def vix_series(store, root: Path | None, config: dict) -> tuple[list, str | None, str | None]:
    """T-2121 (funnel review 28 Oct: 70 VIX_UNAVAILABLE verdicts, all on 15 Oct, when the backtest's own Kite cache held
    no India VIX yet; the read error was also swallowed into an empty list): India VIX daily bars for today's regime
    cell as (bars, source, why_missing). The backtest cache first (the series the cells were built on); when it holds
    none or cannot be read, the idea store's INDIA_VIX daily bars (the same Kite daily closes the cards' VIX context
    reads, kept with NIFTY by the daily scan). Nothing found: ([], None, the plain reason with each source tried)."""
    from ideas.ideas.vix_context import DAILY_KEY
    tried: list[str] = []
    try:
        bars = _vix_bars(root, config)
        if bars:
            return bars, VIX_SOURCE_CACHE, None
        tried.append(f"{VIX_SOURCE_CACHE}: no bars" if root is not None else f"{VIX_SOURCE_CACHE}: no data root")
    except Exception as exc:  # noqa: BLE001 - stated in the verdict, then the next source is read
        tried.append(f"{VIX_SOURCE_CACHE}: unreadable ({type(exc).__name__})")
    try:
        bars = list(store.daily_bars(DAILY_KEY) or [])
        if bars:
            return bars, VIX_SOURCE_STORE, None
        tried.append(f"{VIX_SOURCE_STORE}: no bars")
    except Exception as exc:  # noqa: BLE001 - stated in the verdict (VIX_UNAVAILABLE with this reason)
        tried.append(f"{VIX_SOURCE_STORE}: unreadable ({type(exc).__name__})")
    return [], None, f"{TEXT['VIX_UNAVAILABLE']} ({'; '.join(tried)})"


def _sectors(root: Path | None, gate_cache: dict) -> dict[str, str]:
    rel = (gate_cache.get("peer") or {}).get("sector_catalogue")
    if root is None or not rel:
        return {}
    try:
        rows = json.loads((Path(root) / rel).read_text(encoding="utf-8")).get("rows") or []
    except (OSError, ValueError):
        return {}
    return {str(r["symbol"]).strip(): str(r.get("industry") or "").strip() for r in rows if r.get("symbol")}


def load_settings() -> dict:
    """risk.yaml backtest_gate and idea_gate.entry_events as one evaluation config. T-878: the gate block is returned
    as read; every threshold, the drawdown one included (``max_drawdown_r``, in R), is a fixed risk.yaml value.
    Nothing is derived from the owner's capital or a personal daily budget, and no capital snapshot / SQLite is read."""
    from ideas.ideas.risk_gate import load_config as risk_config
    risk, _ = risk_config()
    global _last_entry_events
    entry_events = (risk.get("idea_gate") or {}).get("entry_events") or []
    if entry_events:
        _last_entry_events = tuple(str(e) for e in entry_events)
    return {"gate": dict(risk["backtest_gate"]) if isinstance(risk.get("backtest_gate"), dict) else {},
            "entry_events": entry_events}


# T-889: the entry events last read from risk.yaml idea_gate.entry_events (default = its value on 17 Oct 2026), so a
# fail-closed screen still knows which new events to hold when risk.yaml cannot be read.
_last_entry_events: tuple[str, ...] = ("NEW_IDEA", "IDEA", "ACTIVATED", "WATCHLIST")


# T-2011 (P0, expert review 26 Oct: 25 APPROACHING notices went out as PENDING_APPROVAL, 5 for ideas whose entry was
# held later): the pre-entry notices get the same verdict and hold as an entry, so a held idea's notice is quiet
# information (HELD_BACKTEST), never an alert. WATCHLIST is also in risk.yaml idea_gate.entry_events today; naming it
# here keeps it gated whatever that list says (fail closed).
PRE_ENTRY_NOTICES = frozenset({"APPROACHING", "WATCHLIST"})


def gated_events(settings: dict) -> set[str]:
    """The one set of event types the gate evaluates and may hold: risk.yaml idea_gate.entry_events plus the
    pre-entry notices (T-2011). Used by verdicts_for and by the store's holds_for call."""
    return {str(e) for e in settings.get("entry_events") or []} | PRE_ENTRY_NOTICES


def fallback_settings() -> dict:
    """T-889: the settings a fail-closed caller uses when risk.yaml is unreadable and enforce_mode() says enforce:
    every listed type is held unless it has an ELIGIBLE verdict (holds_for gives HOLD EVALUATION_ERROR to new entry
    events without a verdict). Never used to release anything."""
    return {"gate": {"mode": "enforce", "applies_to": ["OPTION", "EQUITY", "INDEX_PLAN"]},
            "entry_events": list(_last_entry_events)}


def verdicts_for(store, items: list[tuple[Any, Any]], now: datetime | None = None, calendar=None) -> dict[str, dict]:
    """Verdicts for new entry events: ``items`` = [(Idea, IdeaEvent)]. Read-only; never raises. Returns
    {event_id: verdict}; an empty dict when the gate is off (nothing is stored then)."""
    try:
        settings = load_settings()
    except Exception as exc:  # unreadable risk.yaml: the gate's own mode is unknown -> record nothing new
        log.warning("backtest_gate_config_unreadable error=%s", type(exc).__name__)
        return {}
    gate = settings["gate"]
    mode = gate.get("mode", "off")
    if not gate or mode == "off":
        return {}
    entry = gated_events(settings)
    wanted = [(i, e) for i, e in items if e.type in entry]
    if not wanted:
        return {}
    out: dict[str, dict] = {}
    try:
        from backtest.core import data_root, load_config as backtest_config
        from backtest.core import gate_store
        from backtest.selection import load_config as selection_config
        if calendar is None:
            from ideas.session import MarketSessionEngine
            calendar = MarketSessionEngine()
        library = gate_store.load_strategies()
        bt = backtest_config()
        gate_cache = bt.get("gate_cache") or {}
        selection = selection_config()
        root = data_root(bt)
        live_version = gate_store.current_version()   # T-1719: the one memoised gate version
        manifest_now = manifest.current_parts(live_version, gate_store.current_inputs())   # T-1263: memoised too
        path = gate_store.store_path(root, bt) if root is not None else None
        config = {"gate": gate, "library": library, "peer": gate_cache.get("peer") or {},
                  "ci_level": (gate_cache.get("bootstrap") or {}).get("ci_level")}
        reader, run, status, detail = None, None, "OK", None
        if path is None or not path.is_file():
            status, detail = "NO_CACHE", f"no gate cache at {path or 'any configured data root'}"
        else:
            try:
                reader = gate_store.GateStore(path, read_only=True)
                run = reader.latest_run("COMPLETE")
            except Exception as exc:
                status, detail = "LOOKUP_ERROR", f"gate cache unreadable ({type(exc).__name__})"
        vix, vix_source, vix_missing = vix_series(store, root, bt)
        sectors = _sectors(root, gate_cache)
        nifty = store.daily_bars("NIFTY_50")
        own_cache: dict[str, list] = {}
        intraday = _intraday_inputs(store)   # T-1354: the current regime snapshot, once per call
    except Exception as exc:
        log.warning("backtest_gate_inputs_failed error=%s", type(exc).__name__)
        return {e.event_id: error_verdict(_idea_dict(i), _event_dict(e), exc, mode) for i, e in wanted}

    for idea, event in wanted:
        idea_d, event_d = _idea_dict(idea), _event_dict(event)
        try:
            who = subject(idea_d)
            session = event.at.astimezone(IST).date() if event.at.tzinfo else event.at.date()
            if who["daily_symbol"] not in own_cache:
                own_cache[who["daily_symbol"]] = store.daily_bars(who["daily_symbol"])
            regime = regime_for(session, nifty, vix, own_cache[who["daily_symbol"]], who["side"], selection,
                                library, who["family"], calendar, gate_cache)
            regime["vix_source"] = vix_source
            if vix_missing and "VIX_UNAVAILABLE" in regime["codes"]:
                regime["details"] = {"VIX_UNAVAILABLE": vix_missing}
            layer =(gate.get("layers") or {}).get(who["kind"])
            if status == "OK" and reader is not None:
                def lookup(symbol, family, side, key, lay, _r=reader, _v=live_version):
                    return _r.cell(symbol, family, side, key, lay, _v)

                def certification(family, side, market, lay, _r=reader, _v=live_version):
                    return _r.certification(family, side, market, lay, _v)
                sector = sectors.get(who["daily_symbol"]) or sectors.get(who["symbol"])
                bundle = cache_bundle(lookup, run, live_version, who, regime, layer, gate,
                                      config["peer"], sector, certification, session, calendar,
                                      gate.get("real_option_layer"), reader.latest_demotion,
                                      reader.latest_approval_action, manifest_now)
                built_for = (run or {}).get("config_version")
                if built_for and built_for != live_version:
                    # T-1358: the same cells of the last complete run, read at the version it was built for
                    def old_lookup(symbol, family, side, key, lay, _r=reader, _v=built_for):
                        return _r.cell(symbol, family, side, key, lay, _v)

                    def old_certification(family, side, market, lay, _r=reader, _v=built_for):
                        return _r.certification(family, side, market, lay, _v)
                    bundle["prior"] = cache_bundle(old_lookup, run, built_for, who, regime, layer, gate,
                                                   config["peer"], sector, old_certification, session, calendar,
                                                   gate.get("real_option_layer"))
            else:
                bundle = {"status": status, "detail": detail, "run": None, "live_config_version": live_version}
            verdict = evaluate(idea_d, event_d, regime, bundle, config)
            verdict["evaluated_at"] = (now or clk.now()).isoformat()
            label_intraday(verdict, intraday, now or clk.now())
            out[event.event_id] = verdict
        except Exception as exc:
            out[event.event_id] = error_verdict(idea_d, event_d, exc, mode)
        done = out[event.event_id]
        log_verdict(event.event_id, idea_d.get("family"), done["verdict"], done["code"], mode, now or clk.now(),
                    reason=done.get("reason"), symbol=done.get("symbol"), policy_version=done.get("config_version"))
    return out


# T-2056: a HELD entry event is never saved, so every live pass re-derives it and asks for its verdict again (by
# design: a rebuilt cache may release it). Live 26 Oct: 3,889 verdict log rows for ~290 events (one event 80 times,
# every 5 minutes). The verdict is logged when it is new or changed for that event; the memo is per IST session.
_verdict_log_lock = threading.Lock()
_verdict_log: dict[str, Any] = {"session": None, "seen": {}}


GATE_OUTCOME = {ELIGIBLE: "PASS", HOLD: "BLOCK"}   # T-2593: the line's word; N/A stays N/A (the gate does not apply)


def log_verdict(event_id: str, family: str | None, verdict: str, code: str, mode: str, now: datetime, *,
                reason: str | None = None, symbol: str | None = None, policy_version: str | None = None) -> bool:
    """Log one backtest_gate_verdict unless this event already logged the same (verdict, code, mode) this session.
    Returns whether a line was written. T-2593 (spec 16, target logs): the line says PASS or BLOCK (``outcome``; in the
    shadow mode a BLOCK holds nothing, ``mode`` says which), why (``reason``, the verdict's own reason), the strategy
    (``family``, ``symbol``) and the policy version it was judged with (``policy_version``: the live version of the
    gate's versioned config, risk.yaml included)."""
    session = now.astimezone(IST).date()
    key = (verdict, code, mode)
    with _verdict_log_lock:
        if _verdict_log["session"] != session:
            _verdict_log.update(session=session, seen={})
        if _verdict_log["seen"].get(event_id) == key:
            return False
        _verdict_log["seen"][event_id] = key
    log.info("backtest_gate_verdict", extra={"log_event": "backtest_gate_verdict", "log_fields": {
        "event_id": event_id, "outcome": GATE_OUTCOME.get(verdict, verdict), "family": family, "symbol": symbol,
        "verdict": verdict, "code": code, "reason": reason, "mode": mode, "policy_version": policy_version}})
    return True


def _intraday_inputs(store) -> tuple[dict | None, dict]:
    """T-1354: (current regime snapshot block, intraday_regime settings); a missing source reads as no snapshot."""
    from ideas.ideas import intraday_regime
    try:
        source = getattr(store, "regime_source", None)
        snapshot = source() if source else None
    except Exception:  # noqa: BLE001 - a label input: unreadable = no snapshot (said so on the verdict)
        snapshot = None
    return snapshot, intraday_regime.settings()


def label_intraday(verdict: dict, intraday: tuple[dict | None, dict], now: datetime) -> dict:
    """T-1354 (live 22 Oct: every verdict said RANGE|NORMAL_VOL as of 21 Oct close while the live snapshot said
    BREAKDOWN_FORMING): the verdict names the regime its cells were read with (the previous close, ``basis``) and the
    current intraday regime with its age (``intraday``: CURRENT_INTRADAY, or STALE with the previous close named), and
    whether the two disagree. A label only: the cells, the verdict and its routing are unchanged (the cells were built
    on the daily classification; re-keying them on an intraday label would read cells of another meaning)."""
    from ideas.ideas import intraday_regime
    regime = verdict.get("regime")
    if not isinstance(regime, dict):
        return verdict
    snapshot, cfg = intraday
    now_view = intraday_regime.current(snapshot, now, cfg, {"market_trend": regime.get("market_trend"),
                                                            "session": regime.get("as_of_previous_close")})
    regime["basis"] = intraday_regime.PREVIOUS_CLOSE
    regime["intraday"] = now_view
    regime["intraday_disagrees"] = (now_view.get("basis") == intraday_regime.CURRENT
                                    and now_view.get("trend") != regime.get("market_trend"))
    return verdict


def _idea_dict(idea) -> dict:
    return {"kind": idea.kind, "symbol": idea.symbol, "side": idea.side, "family": idea.family,
            "contract": idea.contract, "idea_id": idea.idea_id}


def _event_dict(event) -> dict:
    return {"event_id": event.event_id, "type": event.type, "at": event.at.isoformat()}


# ── enforce path (T-225 Batch 3; risk.yaml backtest_gate.mode "enforce", and T-1357 "enforce_negative") ────────
#
# Nothing below changes anything in mode off / advisory: every entry point returns "not enforcing" first, and the
# callers then take exactly the Batch 2 path. enforce_negative (owner, 22 Oct 2026, docs/DECISIONS.md) uses the same
# holding path but holds only an entry whose verdict carries a negative expectancy after costs, or (T-2077) no figure
# at all; an entry with zero or positive figures keeps the advisory routing (pending, sound), and the index plan and
# the pipeline release gate stay as in advisory.

from ideas.inbox import HELD_BACKTEST, INFO_ONLY  # noqa: E402  (one definition: the inbox owns statuses)

RELEASED = "RELEASED"


_last_mode: str | None = None    # T-878: the last backtest_gate.mode read successfully in this process


def enforce_mode(settings: dict | None = None) -> bool:
    """True when risk.yaml backtest_gate.mode holds entry events (``HOLDING_MODES``: ``enforce``, or T-1357
    ``enforce_negative``). T-878: fails CLOSED. When the config cannot be read, True if the last mode read in this
    process was a holding mode or no mode was ever read, False only when the last known mode was off / advisory; a
    warning ``backtest_gate_config_unreadable`` is logged. ``verdicts_for`` still records nothing on an unreadable
    config (no verdict is invented)."""
    global _last_mode
    try:
        gate = (settings if settings is not None else load_settings())["gate"]
        if not isinstance(gate, dict):
            raise TypeError("backtest_gate is not a mapping")
    except Exception as exc:
        log.warning("backtest_gate_config_unreadable error=%s last_mode=%s", type(exc).__name__, _last_mode)
        return _last_mode is None or _last_mode in HOLDING_MODES
    _last_mode = str(gate.get("mode", "off"))
    return _last_mode in HOLDING_MODES


def advisory_mode(settings: dict | None = None) -> bool:
    """T-2261 (owner 29 Oct 2026, D-011): True when risk.yaml backtest_gate.mode is ``advisory``: the backtest verdict
    is shown on every card but never holds it or keeps it out of Ready to take. Fails CLOSED: an unreadable risk.yaml
    (risk_gate.load_config gives {}) or any other mode is False, so the backtest blocks Ready as before."""
    try:
        gate = (settings if settings is not None else load_settings())["gate"]
    except Exception as exc:  # noqa: BLE001 - unreadable config: the backtest keeps blocking Ready (fail closed)
        log.warning("backtest_gate_config_unreadable error=%s", type(exc).__name__)
        return False
    return isinstance(gate, dict) and gate.get("mode") == ADVISORY


@dataclass
class Screen:
    """The gate's routing for one batch of ideas, computed once and used by the budget and by ``save_ideas``.
    ``verdicts``: new entry events -> frozen verdict; ``holds``: new event_id -> hold record; ``held_ideas``: ideas
    whose entry is held (they take no notification-budget slot)."""
    enforce: bool
    verdicts: dict[str, dict] = field(default_factory=dict)
    holds: dict[str, dict] = field(default_factory=dict)
    held_ideas: set[str] = field(default_factory=set)

    def merge(self, other: "Screen") -> "Screen":
        return Screen(self.enforce or other.enforce, {**self.verdicts, **other.verdicts},
                      {**self.holds, **other.holds}, self.held_ideas | other.held_ideas)


NEGATIVE_EXPECTANCY_HOLD = "NEGATIVE_EXPECTANCY_AFTER_COSTS"   # T-1357 hold code (mode enforce_negative)
# T-1357: the compact figures a held card carries (payload.backtest_hold.figures), so the Desk's "Held by backtest"
# section shows them without any arithmetic in the browser. They are the verdict's own deciding statistics: the
# symbol's cell, or the shrunk peer cell the verdict used (figures.source SYMBOL / PEER).
HOLD_FIGURES = ("family", "symbol", "side", "kind", "layer", "evidence", "n", "sessions", "t1_rate",
                "break_even_t1_rate", "expectancy", "stressed_expectancy", "ci_low", "ci_high", "run_id", "evaluated_at",
                "upper_bound")   # T-2997: the MODELLED upper-bound label
# T-2010 (expert review 26 Oct, SONACOMS 10:14: expectancy +17, interval -360..-86, stressed -365 went out as an
# actionable alert): the figures that hold an entry in enforce_negative when any is below zero, in the order a hold
# names them. Fail closed: a positive point estimate never outweighs a negative upper bound or stressed figure.
NEGATIVE_FIGURES = (("expectancy", "backtest expectancy after costs"),
                    ("ci_high", "backtest upper confidence bound of the expectancy after costs"),
                    ("stressed_expectancy", "backtest stressed expectancy (costs x2)"))


def negative_expectancy(verdict: dict | None) -> float | None:
    """T-1357: the verdict's expectancy after costs (rupees per lot, the deciding cell: own, else the shrunk peer the
    verdict used) when it is a number below zero; None otherwise (no evaluated cell, unknown, zero or positive)."""
    if not isinstance(verdict, dict):
        return None
    value = finite(verdict.get("expectancy"))
    return value if value is not None and value < 0 else None


def negative_figure(verdict: dict | None) -> tuple[str, float] | None:
    """T-2010: the first of NEGATIVE_FIGURES (expectancy, upper bound, stressed) that is a number below zero, as
    (label, value); None when none is (no evaluated cell, unknown, zero or positive figures)."""
    if not isinstance(verdict, dict):
        return None
    for key, label in NEGATIVE_FIGURES:
        value = finite(verdict.get(key))
        if value is not None and value < 0:
            return label, value
    return None


def hold_figures(verdict: dict) -> dict:
    """T-1357: the compact numbers of a held card (HOLD_FIGURES plus the cell source, regime and the cache's as-of
    session); a missing figure is left out, never invented."""
    out = {k: verdict.get(k) for k in HOLD_FIGURES if verdict.get(k) is not None}
    cell = verdict.get("cell") if isinstance(verdict.get("cell"), dict) else {}
    regime = verdict.get("regime") if isinstance(verdict.get("regime"), dict) else {}
    for key, value in (("source", cell.get("source")), ("peer_source", cell.get("peer_source")),
                       ("regime_key", regime.get("regime_key")), ("as_of", verdict.get("cache_covered_through"))):
        if value is not None:
            out[key] = value
    return out


def older_negative_expectancy(verdict: dict | None) -> float | None:
    """T-1358 (owner, 22 Oct 2026): on a CONFIG_VERSION_MISMATCH verdict, the expectancy after costs of the same cells
    in the last complete run (built for the older version, ``verdict.older_version``) when it is below zero; None
    otherwise. Used only to HOLD in enforce_negative, never to release or to make anything ELIGIBLE."""
    if not isinstance(verdict, dict) or not isinstance(verdict.get("older_version"), dict):
        return None
    if not any(isinstance(r, dict) and r.get("code") == "CONFIG_VERSION_MISMATCH" for r in verdict.get("reasons") or []):
        return None
    value = finite(verdict["older_version"].get("expectancy"))
    return value if value is not None and value < 0 else None


def older_version_label(older: dict) -> str:
    """'previous build <v> (as of <date>)': stated on every verdict and hold that shows an older run's figure."""
    return f"previous build {older.get('config_version')} (as of {older.get('as_of') or 'unknown'})"


def _rate_text(figures: dict) -> str:
    """', T1 59% vs break-even 71%' when both rates are numbers, else ''."""
    t1, be = finite(figures.get("t1_rate")), finite(figures.get("break_even_t1_rate"))
    return f", T1 {t1:.0%} vs break-even {be:.0%}" if t1 is not None and be is not None else ""


def previous_build_text(older: dict) -> str:
    """P02: the previous-build figure as the verdict states it (its label, n, expectancy after costs, stressed, T1
    vs break-even), and that it never releases anything. A missing figure is left out, never invented."""
    ex, st = finite(older.get("expectancy")), finite(older.get("stressed_expectancy"))
    parts = f"n {older.get('n')}" if older.get("n") is not None else ""
    if ex is not None:
        parts += (", " if parts else "") + f"expectancy after costs {ex:,.0f} rupees per lot"
    if st is not None:
        parts += f" (stressed {st:,.0f})"
    return (f"{older.get('label') or older_version_label(older)}: {parts}{_rate_text(older)}; "
            "not yet rebuilt for the running code, so this figure never releases an idea")


def hold_record(entry_event_id: str, verdict: dict, mode: str = "enforce") -> dict:
    """The payload.backtest_hold record of a held event. In mode enforce_negative (T-1357) its code and reason name
    the rule that held it (NEGATIVE_EXPECTANCY_AFTER_COSTS, with the figure), not the verdict's first HOLD reason.
    T-1358: when the hold rests on the older version's figure (the cache is not yet rebuilt for the running code),
    the figures are that run's, and the reason and ``older_version`` carry 'previous build <v> (as of <d>)'."""
    record = {"gate": "BACKTEST", "status": HELD_BACKTEST, "held_by_event_id": entry_event_id, "mode": mode,
              "code": verdict.get("code"), "reason": verdict.get("reason"), "figures": hold_figures(verdict)}
    figure = negative_figure(verdict)
    (what, value), label = figure or ("backtest expectancy after costs", None), None
    if mode == "enforce_negative" and value is None and older_negative_expectancy(verdict) is not None:
        older = verdict["older_version"]
        value, label = older_negative_expectancy(verdict), older.get("label") or older_version_label(older)
        record["figures"] = {k: v for k, v in older.items() if k not in ("verdict", "code", "label")}
        record["older_version"] = {"config_version": older.get("config_version"), "as_of": older.get("as_of"),
                                   "label": label}
    if mode == "enforce_negative" and value is not None:
        figures = record["figures"]
        record.update(code=NEGATIVE_EXPECTANCY_HOLD,
                      reason=f"{what} {value:,.0f} rupees per lot is negative "
                             f"(n {figures.get('n')}{_rate_text(figures)})" + (f"; {label}" if label else ""))
    elif mode == "enforce_negative" and no_figure(verdict):
        state, faults = evidence_state(verdict)   # T-2077: held for having no figure, the fault named
        record.update(code=NO_FIGURE_HOLD, reason=no_figure_reason(verdict), evidence_state=state, data_faults=faults)
    return record


def lost_money_line(figures: dict) -> str | None:
    """'this setup lost money - 604 past trades, −₹322 each on average' for a negative expectancy, else None (the one
    text of a losing backtest figure: the held card's line and the advisory hold's line)."""
    ex = finite(figures.get("expectancy"))
    if ex is None or ex >= 0:
        return None
    trades = f"{figures['n']} past trades, " if figures.get("n") is not None else ""
    return f"this setup lost money - {trades}{rupees(ex)} each on average"


def hold_plain_line(hold: dict | None) -> str:
    """T-2000 (owner 26 Oct): the held card's backtest line in plain words, from its own payload.backtest_hold figures
    (hold_record): "Backtest: this setup lost money - 604 past trades, −₹322 each on average". A missing figure is
    left out, never invented; a hold without a negative figure says it was held and why."""
    hold = hold if isinstance(hold, dict) else {}
    figures = hold.get("figures") if isinstance(hold.get("figures"), dict) else {}
    ex = finite(figures.get("expectancy"))
    if (text := unavailable_text(None, hold)) is not None:   # T-2121: a data fault or a previous build's figure
        return text
    if hold.get("code") == NEGATIVE_EXPECTANCY_HOLD and (lost := lost_money_line(figures)) is not None:
        return f"Backtest: {lost}"
    return f"Backtest: held back by the past-results check ({hold.get('reason') or hold.get('code') or 'no reason recorded'})"


EXIT_WORDS = {"managed_exit": "managed exit", "t1_or_stop": "T1 or stop"}   # T-2421: the exit a figure judges


def judged_exit_words() -> str:
    """T-2421 (owner 30 Oct 2026: certify what the card tells the trader to do): the plain name of the exit the backtest
    figures judge, from the one switch (validation.yaml labelling.certify_exit through backtest.core.stats
    certify_exit), read once per change of the file. A figure built under another setting never reaches a card as a
    figure: the setting is in the backtest version, so such a figure reads "Backtest not available" (T-2121)."""
    from config_cache import memo_by_stat
    from backtest.core.stats import certify_exit
    from backtest.splits import VALIDATION_PATH, load_validation

    def words() -> str:
        try:
            exit_name = certify_exit(load_validation())
        except ValueError as exc:   # a broken setting is named on the card, never hidden
            return f"exit setting invalid: {exc}"
        return EXIT_WORDS.get(exit_name, exit_name)
    return memo_by_stat("backtest_gate.judged_exit_words", [VALIDATION_PATH], words)


NO_FIGURE_HOLD = "NO_BACKTEST_FIGURE"   # T-2077 hold code (mode enforce_negative)
# T-2077: the plain words of the fault that left a held card without a figure; other codes use the reason's detail
FAULT_TEXT = {
    "CONFIG_VERSION_MISMATCH": "the backtest results were built for an older code version (rebuilt after the close)",
    "NO_CACHE": "no backtest results on this machine yet",
    "NO_COMPLETE_RUN": "no backtest run has finished yet",
    "LOOKUP_ERROR": "the backtest results could not be read",
    "STALE": "the backtest results are too old",
    "VIX_UNAVAILABLE": "India VIX history unavailable, so today's market cell is unknown",
    "EVALUATION_ERROR": "the backtest check could not run",
    # T-2121: every other data-fault code in plain words too (no internal code ever reaches a card)
    "CACHE_AFTER_DECISION": "the backtest results already include today's session, so they are not used",
    "REGIME_UNAVAILABLE": "NIFTY daily history unavailable, so today's market cell is unknown",
    "REGIME_STALE": "the daily bars miss the previous session, so today's market cell is uncertain",
    "VIX_STALE": "India VIX misses the previous session, so today's market cell is uncertain",
    "ALIGNMENT_UNAVAILABLE": "too little daily history for this symbol to place it in a market cell",
    "OWN_BARS_STALE": "this symbol's own daily prices are out of date (they miss the previous session)",   # T-2270
    "DIRECTION_FILTER_UNAVAILABLE": "too little daily history for the trend filter",
    "MISSING_STAT": "a past-results figure is missing from the backtest cell",
    "THRESHOLD_MISSING": "a backtest check setting is missing",
    "INVALID_MODE": "the backtest check setting is invalid",
    "UNKNOWN_KIND": "this kind of idea has no backtest layer",
}
UNAVAILABLE = "Backtest not available"   # T-2121: the one prefix of a verdict that rests on missing or faulty data


def verdict_faults(verdict: dict | None) -> list[str]:
    """T-2121: the data-fault codes of a stored verdict: its ``data_faults`` when recorded, else the fault codes of its
    reasons, else its own code when that is one (a verdict stored before ``data_faults`` existed)."""
    if not isinstance(verdict, dict):
        return []
    if isinstance(verdict.get("data_faults"), list):
        return [str(c) for c in verdict["data_faults"]]
    faults = [r["code"] for r in verdict.get("reasons") or [] if isinstance(r, dict) and r.get("code") in DATA_FAULT_CODES]
    return faults or ([verdict["code"]] if verdict.get("code") in DATA_FAULT_CODES else [])


def previous_build_hold(hold: dict | None) -> dict | None:
    """T-2121 (live 29 Oct: 97 held cards read "Backtest loses: −₹634/lot after costs" from the PREVIOUS build's cells
    while the running code had no figure): the older-version stamp of a hold whose figures are a previous build's
    (hold_record, T-1358), else None. Such figures are never a result of the running code."""
    if not isinstance(hold, dict):
        return None
    older = hold.get("older_version")
    return older if isinstance(older, dict) and older.get("config_version") else None


def previous_build_note(older: dict) -> str:
    """'previous build <v> (as of <d>): −₹634 / lot after costs, 114 past trades; not a result of the running code'."""
    ex = finite(older.get("expectancy"))
    parts = [f"{rupees(ex, signed=True)} / lot after costs"] if ex is not None else []
    if older.get("n") is not None:
        parts.append(f"{older['n']} past trades")
    return (f"{older.get('label') or older_version_label(older)}: {', '.join(parts) or 'no figure'}; "
            "not a result of the running code")


def unavailable_text(verdict: dict | None, hold: dict | None = None) -> str | None:
    """T-2121: "Backtest not available: <plain reason>" when the card has no backtest figure of the running code because
    an input was missing, unreadable or built for other code; the previous build's figure, when there is one, follows
    labelled as such. None when the verdict carries a figure of the running code or has no data fault (no regime-matched
    cell / too few trades is evidence, not a fault). Fails closed: a fault never becomes a figure or a pass."""
    verdict = verdict if isinstance(verdict, dict) else {}
    older_hold = previous_build_hold(hold)
    if finite(verdict.get("expectancy")) is not None and older_hold is None:
        return None
    faults = verdict_faults(verdict) or (verdict_faults(hold) if isinstance(hold, dict) else [])
    if not faults and older_hold is not None:
        faults = ["CONFIG_VERSION_MISMATCH"]   # figures of a previous build: the running code has none
    if not faults:
        return None
    text = f"{UNAVAILABLE}: {FAULT_TEXT.get(faults[0]) or TEXT.get(faults[0]) or 'an input was missing'}"
    older = verdict.get("older_version") if isinstance(verdict.get("older_version"), dict) else None
    if older is None and older_hold is not None:
        older = {**((hold or {}).get("figures") or {}), **older_hold}
    if older is not None and finite(older.get("expectancy")) is not None:
        text += f" ({previous_build_note(older)})"
    return text


def no_figure(verdict: dict | None) -> bool:
    """T-2077: a HOLD verdict without an expectancy after costs (a data fault, no cell, too few trades)."""
    return (isinstance(verdict, dict) and verdict.get("verdict") == HOLD
            and finite(verdict.get("expectancy")) is None)


def no_figure_reason(verdict: dict) -> str:
    """T-2077: "no backtest figure: <why>": the first data fault (plain words, then its detail), else the first reason
    (no regime-matched cell, too few trades, ...)."""
    reasons = [r for r in verdict.get("reasons") or [] if isinstance(r, dict)]
    first = next((r for r in reasons if r.get("code") in DATA_FAULT_CODES), reasons[0] if reasons else None)
    if first is None:
        return "no backtest figure: no reason recorded"
    code, detail = first.get("code"), str(first.get("detail") or "")
    plain = FAULT_TEXT.get(code)
    if plain is None:
        return f"no backtest figure: {detail or TEXT.get(code, code)}"
    return f"no backtest figure: {plain}" + (f" ({detail})" if detail and detail != TEXT.get(code) else "")


def _holds_entry(verdict: dict, mode: str) -> bool:
    """Does this new entry event's verdict hold its idea? enforce: anything not ELIGIBLE / N/A. enforce_negative
    (T-1357): a negative expectancy after costs, upper bound or stressed figure (T-2010, ``negative_figure``);
    T-1358: on a version mismatch, also the older run's negative figure (the old figure never releases anything);
    T-2077 (owner 26 Oct 2026): also a HOLD verdict with no figure at all (data fault, no cell): fails closed.
    Only a verdict with zero or positive figures keeps the advisory routing."""
    if mode == "enforce_negative":
        return (negative_figure(verdict) is not None or older_negative_expectancy(verdict) is not None
                or no_figure(verdict))
    return verdict.get("verdict") not in (ELIGIBLE, NOT_APPLICABLE)


def holds_for(ideas: list, verdicts: dict[str, dict], stored: dict[str, dict], known: set[str],
              entry_events: set[str], mode: str = "enforce") -> tuple[dict[str, dict], set[str]]:
    """Which new events are held (a holding mode only). Per idea, in event order: the first entry event whose
    verdict holds (``_holds_entry``) holds itself and every later event of that idea (a user is never sent a target
    or stop of a trade they were never offered). Already-saved events keep their routing: a saved entry event holds
    the idea only when it was itself saved as HELD_BACKTEST (its stored verdict says ``routing: HELD_BACKTEST``).
    A new entry event without a verdict gets HOLD EVALUATION_ERROR (added to ``verdicts``): it holds in both modes
    (fail closed; in enforce_negative as a verdict with no figure, T-2077). The new
    verdicts' ``routing`` is set to HELD_BACKTEST, else RELEASED (enforce) or UNCHANGED (enforce_negative: the
    advisory routing, exactly as before); ``verdicts`` is updated in place."""
    holds: dict[str, dict] = {}
    held_ideas: set[str] = set()
    released = "UNCHANGED" if mode == "enforce_negative" else RELEASED
    for idea in ideas:
        by: tuple[str, dict] | None = None
        for event in idea.events:
            new = event.event_id not in known
            if event.type in entry_events:
                if not new:
                    saved = stored.get(event.event_id)
                    if by is None and isinstance(saved, dict) and saved.get("routing") == HELD_BACKTEST:
                        by = (event.event_id, saved)
                else:
                    verdict = verdicts.get(event.event_id)
                    if not isinstance(verdict, dict):
                        verdict = verdicts[event.event_id] = error_verdict(
                            _idea_dict(idea), _event_dict(event), "no verdict recorded", mode)
                    if by is None and _holds_entry(verdict, mode):
                        by = (event.event_id, verdict)
                    verdict["routing"] = HELD_BACKTEST if by is not None else released
            if by is not None and new:
                holds[event.event_id] = hold_record(*by, mode)
        if by is not None:
            held_ideas.add(idea.idea_id)
    return holds, held_ideas


def index_plan_policy(settings: dict | None = None) -> str | None:
    """None = accept the NIFTY 09:30 index plan exactly as today (every mode except enforce, enforce_negative
    included (T-1357: everything but the negative families is unchanged), or INDEX_PLAN not in applies_to). In enforce the policy is always ``info_only`` (the only one implemented; any other value is treated
    as info_only, so the plan can never become pending): the plan has no idea_id, its family INDEX_LEVELS is
    UNPROVEN and never backtested, and a timestamped verdict in its payload would break the plan's idempotent
    re-accept every five minutes (design D4)."""
    try:
        settings = settings if settings is not None else load_settings()
    except Exception:   # T-889: fail closed, as enforce_mode() does for an unreadable risk.yaml
        return "info_only" if enforce_mode() else None
    if (not enforce_mode(settings) or settings["gate"].get("mode") != "enforce"
            or "INDEX_PLAN" not in (settings["gate"].get("applies_to") or [])):
        return None
    return "info_only"


def index_plan_marker() -> dict:
    """Static (no timestamp), so re-accepting the same plan stays idempotent."""
    reason = ("INDEX_LEVELS is UNPROVEN and has no backtest; the NIFTY 09:30 plan is information only "
              "(risk.yaml backtest_gate.index_plan: info_only, design D4)")
    return {"schema": SCHEMA, "mode": "enforce", "routing": INFO_ONLY, "verdict": HOLD, "code": "INDEX_PLAN_INFO_ONLY",
            "reason": reason, "family": "INDEX_LEVELS", "kind": "INDEX_PLAN", "symbol": "NIFTY",
            "thresholds": "UNCALIBRATED", "reasons": [{"code": "INDEX_PLAN_INFO_ONLY", "detail": reason}]}


