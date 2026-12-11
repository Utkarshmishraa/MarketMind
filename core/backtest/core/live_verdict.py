"""T-3591: the live backtest verdict, evaluated in the jobs container and written for the ideas service to read.

Moved from ``ideas/ideas/backtest_gate.py`` (T-3377: the ideas process runs no backtest code). ``evaluate(idea,
event, regime_today, cache_row, config)`` is pure: it turns the idea's family, the session's regime (as of the previous
close), the nightly gate cache (``backtest/core/gate_store.py``) and the ``risk.yaml backtest_gate`` thresholds into a
verdict ``ELIGIBLE`` or ``HOLD`` with named reason codes. It fails closed: a missing cache, a stale or foreign-config
cache, a missing regime input (NIFTY daily, India VIX, the symbol's own daily bars), an UNPROVEN or unmapped family, a
regime-ineligible family, a missing statistic or threshold and any exception all give HOLD with a code, never ELIGIBLE.

``write`` (the jobs step ``backtest_verdicts``, after the night's backtest_run, backtest_certify and stale rebuild)
evaluates every kind x family x side x symbol for the NEXT session from the backtest's own cache (NIFTY 50, India VIX
and each symbol's daily bars, the gate cells, certifications, demotions and owner actions) and writes the verdict file
of ``shared.contracts.backtest_verdict``: one file per kind x family x side, the manifest last. A verdict is a label
on the card; it never blocks an alert (D-013) and nothing here sizes, approves, routes or places an order.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import shared.session
from shared.contracts import backtest_verdict as bv
from shared.contracts.backtest_verdict import (ELIGIBLE, HOLD, MODES, NOT_APPLICABLE, SCHEMA, TEXT, hold_figures,
                                               label_evidence, older_version_label, previous_build_text, subject)
from backtest import model_bound   # T-2997: the MODELLED-premium upper-bound label (display only, not fingerprinted)
from backtest.core import manifest
from backtest.core.gate_rules import ALL_MARKETS, finite, layer_type, screen_only, threshold_reasons   # T-1358: fingerprinted rules

IST = shared.session.IST
DIRECTION = {"CE": 1, "BUY": 1, "PE": -1, "SELL": -1}
REQUIRED = ("min_trades", "min_sessions", "min_t_stat", "min_t1_rate", "min_expectancy_rupees", "min_expectancy_ci_low_rupees",
            "min_stressed_expectancy_rupees", "max_drawdown_r", "min_walk_forward_positive_share",
            "max_stats_age_sessions", "layers")
SIDES = {"EQUITY": ("BUY", "SELL"), "OPTION": ("CE", "PE")}   # the sides of each idea kind (subject())

log = logging.getLogger(__name__)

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


# ── regime inputs (as of the previous close; same functions as the backtest) ──────────────────────────────────

def trading_day(day: date, calendar=None) -> bool:
    """Is or may ``day`` be an NSE session, for the previous-session and age COUNTS (T-956: shared.session's counting
    rule on the session engine's schedule; an UNKNOWN weekday counts, so staleness is never under-stated)."""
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
    from backtest.selection.regime import atr_percentile, vix_state
    from shared.contracts.daily_trend import before, trend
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
                 demotion: Callable[..., dict | None] | None = None,
                 approval_action: Callable[..., dict | None] | None = None,
                 manifest_now: dict | None = None) -> dict:
    """Own cell, peer cell (sector with >= min_peers symbols, else the volatility bucket) and the certification for
    one idea. ``lookup(symbol, family, side, regime_key, layer)`` reads one cell of the live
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
    bundle["certification"] = certification(fam, side, ALL_MARKETS, layer)   # T-1584: one per family x side
    bundle["demotion"] = demotion(fam, side) if demotion else None            # T-1589: the family ladder
    bundle["approval_action"] = approval_action(fam, side, ALL_MARKETS, layer) if approval_action else None   # T-1263
    bundle["manifest_now"] = manifest_now
    return bundle


# ── the nightly writer (jobs step backtest_verdicts) ─────────────────────────────────────────────────────────────

RISK_PATH = Path(__file__).resolve().parents[2] / "config" / "risk.yaml"
EXIT_WORDS = {"managed_exit": "managed exit", "t1_or_stop": "T1 or stop"}   # T-2421: the exit a figure judges


def gate_settings(path: Path | None = None) -> dict:
    """risk.yaml backtest_gate as read (T-878: every threshold a fixed value). Raises when unreadable: the job then
    fails and the reader finds no fresh file ("not available"), never a guessed verdict."""
    from config_cache import load_yaml
    block = (load_yaml(path or RISK_PATH) or {}).get("backtest_gate")
    if not isinstance(block, dict):
        raise ValueError("risk.yaml backtest_gate is not a mapping")
    return dict(block)


def judged_exit_words() -> str:
    """T-2421 (owner 30 Oct 2026: certify what the card tells the trader to do): the plain name of the exit the figures
    judge (validation.yaml labelling.certify_exit through backtest.core.stats certify_exit), stamped on the manifest."""
    from backtest.core.stats import certify_exit
    from backtest.splits import load_validation
    try:
        exit_name = certify_exit(load_validation())
    except ValueError as exc:   # a broken setting is named on the card, never hidden
        return f"exit setting invalid: {exc}"
    return EXIT_WORDS.get(exit_name, exit_name)


def _sectors(root: Path | None, gate_cache: dict) -> dict[str, str]:
    rel = (gate_cache.get("peer") or {}).get("sector_catalogue")
    if root is None or not rel:
        return {}
    try:
        rows = json.loads((Path(root) / rel).read_text(encoding="utf-8")).get("rows") or []
    except (OSError, ValueError):
        return {}
    return {str(r["symbol"]).strip(): str(r.get("industry") or "").strip() for r in rows if r.get("symbol")}


class _Cells:
    """Every cell and certification of one config version, read once (the night evaluates thousands of subjects)."""

    def __init__(self, reader, version: str | None) -> None:
        self.reader, self.version = reader, version
        self.rows = {(c["symbol"], c["family"], c["side"], c["regime_key"], c["layer"]): c
                     for c in (reader.cells(version) if version else [])}
        self._certs: dict[tuple, dict | None] = {}

    def lookup(self, symbol, family, side, key, layer):
        return self.rows.get((symbol, family, side, key, layer))

    def certification(self, family, side, market, layer):
        k = (family, side, market, layer)
        if k not in self._certs:
            self._certs[k] = self.reader.certification(family, side, market, layer, self.version)
        return self._certs[k]


def evaluate_all(session: date, gate: dict, *, bt: dict, library: dict, selection: dict, root: Path | None,
                 reader, run: dict | None, status: str, detail: str | None, live_version: str | None,
                 manifest_now: dict | None, cache, symbols: list[str], now: datetime,
                 judged_exit: str | None = None) -> dict[str, dict[str, dict]]:
    """{file name: {symbol: verdict}} for every kind in applies_to x family x side x symbol, for ``session``. One
    subject's failure is that subject's EVALUATION_ERROR, never the file's. Each verdict names the exit its figures
    judge (``judged_exit``, T-2421), so the card's line says it whatever a later night writes."""
    from backtest.core.data import nse_symbol
    gate_cache = bt.get("gate_cache") or {}
    config = {"gate": gate, "library": library, "peer": gate_cache.get("peer") or {},
              "ci_level": (gate_cache.get("bootstrap") or {}).get("ci_level")}
    stats_cfg, fetch = bt.get("stats") or {}, bt.get("fetch") or {}
    nifty = cache.daily(stats_cfg.get("regime_benchmark", "NIFTY 50")) if cache is not None else []
    vix_symbol = fetch.get("vix_symbol")
    try:   # T-2121: an unreadable VIX is stated on every verdict, never swallowed into "no bars"
        vix, why = (cache.daily(vix_symbol) if cache is not None and vix_symbol else []), "no bars"
    except Exception as exc:  # noqa: BLE001 - named in each verdict (VIX_UNAVAILABLE)
        vix, why = [], f"unreadable ({type(exc).__name__})"
    vix_missing = None if vix else f"{TEXT['VIX_UNAVAILABLE']} ({VIX_SOURCE}: {why} for {vix_symbol})"
    sectors = _sectors(root, gate_cache)
    live = _Cells(reader, live_version) if status == "OK" and reader is not None else None
    built_for = (run or {}).get("config_version")
    older = _Cells(reader, built_for) if live is not None and built_for and built_for != live_version else None
    families = sorted(set(library.get("families") or {}) | {k[1] for k in (live.rows if live else {})}
                      | {k[1] for k in (older.rows if older else {})})
    own_bars: dict[str, list] = {}
    out: dict[str, dict[str, dict]] = {}
    for kind in gate.get("applies_to") or []:
        layer = (gate.get("layers") or {}).get(kind)
        for family in families:
            for side in SIDES.get(kind, ()):
                verdicts = out.setdefault(bv.file_name(kind, family, side), {})
                for symbol in symbols:
                    idea = {"kind": kind, "symbol": symbol, "side": side, "family": family,
                            "contract": {"underlying": symbol, "option_type": side} if kind == "OPTION" else None}
                    event = {"event_id": None, "type": None}
                    try:
                        who = subject(idea)
                        bar_symbol = nse_symbol(symbol, bt) if kind == "OPTION" else symbol
                        if bar_symbol not in own_bars:
                            own_bars[bar_symbol] = cache.daily(bar_symbol) if cache is not None else []
                        regime = regime_for(session, nifty, vix, own_bars[bar_symbol], side, selection, library,
                                            family, None, gate_cache)
                        regime["vix_source"] = VIX_SOURCE
                        if vix_missing and "VIX_UNAVAILABLE" in regime["codes"]:
                            regime["details"] = {"VIX_UNAVAILABLE": vix_missing}
                        if live is not None:
                            sector = sectors.get(who["daily_symbol"]) or sectors.get(who["symbol"])
                            bundle = cache_bundle(live.lookup, run, live_version, who, regime, layer, gate,
                                                  config["peer"], sector, live.certification, session, None,
                                                  reader.latest_demotion, reader.latest_approval_action, manifest_now)
                            if older is not None:   # T-1358: the same cells of the last complete run, at its version
                                bundle["prior"] = cache_bundle(older.lookup, run, built_for, who, regime, layer, gate,
                                                               config["peer"], sector, older.certification, session)
                        else:
                            bundle = {"status": status, "detail": detail, "run": None,
                                      "live_config_version": live_version}
                        verdict = evaluate(idea, event, regime, bundle, config)
                    except Exception as exc:  # noqa: BLE001 - this subject's verdict says so (fail closed)
                        verdict = bv.error_verdict(idea, event, exc, gate.get("mode"))
                    verdict["evaluated_at"] = now.isoformat()
                    if judged_exit:
                        verdict["judged_exit"] = judged_exit
                    for key in ("event_id", "event_type"):
                        verdict.pop(key, None)   # the reader stamps the event's own
                    verdicts[symbol] = verdict
    return out


VIX_SOURCE = "backtest Kite cache"


def _atomic_write(path: Path, raw: bytes) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(raw)
    os.replace(tmp, path)


def write(session: date, now: datetime | None = None, *, gate: dict | None = None, cache=None,
          symbols: tuple[str, ...] = ()) -> dict:
    """Evaluate and write the verdict file for the session after ``session`` (the chain's session). Returns the
    manifest. Read-only on the gate cache and the bar cache; no Kite call, no order. ``gate`` / ``cache``: the
    risk.yaml backtest_gate block and the daily-bar cache (``.daily(symbol)``) when given, else read here. The
    subjects: every symbol of the sector catalogue and of the cells (live and last complete version), plus
    ``symbols``."""
    from backtest.core import data_root, gate_store, load_config as backtest_config
    from backtest.core.data import Cache
    from backtest.selection import load_config as selection_config
    now = now or datetime.now(timezone.utc)
    target = shared.session.next_session(session)
    gate = gate if gate is not None else gate_settings()
    if gate.get("mode", "off") not in MODES:
        raise ValueError(f"backtest_gate.mode {gate.get('mode')!r} is not one of {MODES}")
    bt = backtest_config()
    root = data_root(bt)
    if root is None:
        raise FileNotFoundError("no backtest data root")
    library, selection = gate_store.load_strategies(), selection_config()
    live_version = gate_store.current_version()
    manifest_now = manifest.current_parts(live_version, gate_store.current_inputs())
    path = gate_store.store_path(root, bt)
    reader, run, status, detail = None, None, "OK", None
    if not path.is_file():
        status, detail = "NO_CACHE", f"no gate cache at {path}"
    else:
        try:
            reader = gate_store.GateStore(path, read_only=True)
            run = reader.latest_run("COMPLETE")
        except Exception as exc:  # noqa: BLE001 - every verdict says LOOKUP_ERROR
            status, detail = "LOOKUP_ERROR", f"gate cache unreadable ({type(exc).__name__})"
    gate_cache = bt.get("gate_cache") or {}
    subjects = set(_sectors(root, gate_cache)) | set(symbols)
    if reader is not None and status == "OK":
        for version in {live_version, (run or {}).get("config_version")} - {None}:
            subjects |= {c["symbol"] for c in reader.cells(version) if ":" not in str(c["symbol"])}
    words = judged_exit_words()
    files = evaluate_all(target, gate, bt=bt, library=library, selection=selection, root=root, reader=reader,
                         run=run, status=status, detail=detail, live_version=live_version, manifest_now=manifest_now,
                         cache=cache if cache is not None else Cache(root, bt), symbols=sorted(subjects), now=now,
                         judged_exit=words)
    return save(root, files, bv.manifest(target.isoformat(), gate, now.isoformat(), live_version, words, {},
                                         built_for_session=session.isoformat(), symbols=len(subjects),
                                         cache_status=status, cache_run=(run or {}).get("run_id")))


def save(root: Path, files: dict[str, dict[str, dict]], record: dict) -> dict:
    """Write each family file atomically, drop files no longer evaluated, then the manifest (with every file's
    sha256) last: a reader that meets a half-written set finds a digest mismatch and says "not available"."""
    folder = bv.folder(root)
    folder.mkdir(parents=True, exist_ok=True)
    digests = {}
    for name, verdicts in files.items():
        raw = json.dumps(verdicts, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
        _atomic_write(folder / name, raw)
        digests[name] = bv.content_digest(raw)
    for stale in folder.glob("*.json"):
        if stale.name not in digests and stale.name != bv.MANIFEST:
            stale.unlink()
    record = {**record, "files": dict(sorted(digests.items()))}
    _atomic_write(folder / bv.MANIFEST, json.dumps(record, sort_keys=True, indent=1).encode())
    return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m backtest.core.live_verdict",
                                     description="write the next session's live backtest verdicts (T-3591)")
    parser.add_argument("--session", required=True, help="the chain's session (YYYY-MM-DD); verdicts are for the next")
    args = parser.parse_args(argv)
    from shared.observability.client import configure
    own = not logging.getLogger().handlers   # a host that set up its logging already (pytest) keeps it
    if own:
        configure("BACKTEST")
    try:
        record = write(date.fromisoformat(args.session))
        log.info("backtest_verdicts_written session=%s files=%s symbols=%s cache=%s", record["session"],
                 len(record["files"]), record["symbols"], record["cache_status"])
        from shared.contracts import batch_result
        batch_result.report(len(record["files"]), detail=f"verdicts for {record['session']}: {record['symbols']} "
                                                         f"symbols, gate cache {record['cache_status']}")
    except (FileNotFoundError, ValueError) as exc:
        log.error("backtest_verdicts_config_error error=%s", exc)
        return 2
    finally:
        if own:
            configure("BACKTEST").close()
    print(json.dumps({"session": record["session"], "files": len(record["files"]), "symbols": record["symbols"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
