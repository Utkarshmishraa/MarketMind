"""HTTP shapes for the computed Insight analytics (confluence, trade-guide decision, smart money).

The response shapes are the ones the original Insight frontend components read (option_confluence.js, signal_radar.js,
smart_money.js, api.js in the original Insight UI, removed by T-901; see git history). Values come from `market_data.signals.compute`; where the UI would
fall back to a made-up default for a missing value, the field carries an explicit status string instead, and rows the UI
cannot print without a number are left out and listed in `excluded_strikes`. HTTP stays 200 for INSUFFICIENT_DATA.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime

from fastapi import FastAPI, Query

from shared.contracts.money import rupee_crore   # T-2976: the one money formatter
from market_data import signals as sg
from market_data.chain import market_session
from market_data.kite import KiteError

log = logging.getLogger(__name__)
DOC = "docs/OPERATIONS.md#insight-computed-analytics"
# T-372: quadrant labels of price vs OI change; "consistent with" because nobody observed who traded.
POSITION = {("CE", "SHORT_BUILDUP"): "Consistent with call writing", ("CE", "LONG_BUILDUP"): "Consistent with call buying",
            ("CE", "SHORT_COVERING"): "Consistent with call short covering", ("CE", "LONG_UNWINDING"): "Consistent with call unwinding",
            ("PE", "SHORT_BUILDUP"): "Consistent with put writing", ("PE", "LONG_BUILDUP"): "Consistent with put buying",
            ("PE", "SHORT_COVERING"): "Consistent with put short covering", ("PE", "LONG_UNWINDING"): "Consistent with put unwinding"}
AGREEMENT_NOTE = ("Agreement index 0-100 = |score - 50| x 2 of the weighted votes: how one-sided the rule readings are. "
                  "Uncalibrated; NOT a probability, certainty or confidence.")


def labels(model: dict, cfg: dict) -> dict:
    """The honesty block every payload carries."""
    return {"provider": "KITE", "source": model.get("source", "KITE_CLOSED"), "computed": True,
            "status": model["status"], "reason": model.get("reason"), "note": model.get("note"),
            "snapshot_first": model.get("snapshot_first"), "snapshot_last": model.get("snapshot_last"),
            "window_start": model.get("window_start"), "snapshots_used": model.get("snapshots_used", 0),
            # T-898 (audit M18): what every OI / price change and build-up class here is measured against (same-day window)
            "change_basis": model.get("change_basis", sg.CHANGE_BASIS), "change_window": model.get("change_window"),
            "session_date": model.get("session_day"), "used_live_chain": model.get("used_live_chain", False),
            "timestamp": model.get("snapshot_last"), "definitions": DOC, "uncalibrated": True,
            # T-3999 / T-3980 / T-3981: the one freshness block (the chain's own when it was read: the same answer as
            # the option chain and its positions), whether the chain traded near the price, and why no direction is
            # said when one is withheld (a chain not live in session, or untraded near the price)
            "freshness": model.get("freshness"), "near_price": model.get("near_price"),
            "no_direction": model.get("no_direction"),
            # D-011 / T-372: Kite reports open interest and volume in UNITS (quantity = contracts x lot size), not contracts.
            "oi_unit": "units (quantity = contracts x lot size); not a contract count",
            "weights": {"groups": cfg["confluence_weights"], "components": cfg["component_weights"]}}


def _components(model: dict) -> list[dict]:
    return [{k: c[k] for k in ("id", "group", "label", "value", "vote", "weight_pct", "contribution_pct", "status", "reason", "detail")}
            for c in model.get("components", [])]


def _bias_of(vote):
    return "BULLISH" if vote and vote > 0 else "BEARISH" if vote and vote < 0 else "NEUTRAL"


def _tag(offset: int) -> str:
    return "ATM" if offset == 0 else f"ATM{offset:+d}"


def _dominant(model: dict, side: str, strikes) -> str:
    if not model.get("has_history"):
        return "INSUFFICIENT_DATA (needs >= 2 snapshots)"
    classes: dict = {}
    for k in strikes:
        c = model["_ch"][k][side]
        if c["buildup"] and c["oi_chg"] is not None and c["ltp"]:
            classes[c["buildup"]] = classes.get(c["buildup"], 0.0) + abs(c["oi_chg"]) * c["ltp"]
    if not classes:
        return "No clear positioning"
    top = max(classes, key=classes.get)
    return f"{POSITION[(side, top)]} ({rupee_crore(classes[top])})"


# ── /api/confluence ──────────────────────────────────────────────────────────────────────────────────────────
def confluence_payload(model: dict, cfg: dict, rng: int) -> dict:
    head = labels(model, cfg)
    if "_last" not in model:          # no usable chain: the UI only draws when success is true, so it prints the reason
        why = f"INSUFFICIENT_DATA: {model.get('reason')}"      # (a success=false reply would leave the previous symbol on screen)
        return {"success": True, "symbol": model["symbol"], "spot_price": model.get("spot"), "atm_strike": model.get("atm"),
                "strike_step": model.get("step"), "range": rng, "expiry": model.get("expiry"), "strikes": [],
                "excluded_strikes": [], "summary": {
                    "confluence_score": None, "overall_bias": "INSUFFICIENT_DATA", "overall_bias_class": "badge-neutral",
                    "indicator_1": {"name": "AlphaTrend", "state": "INSUFFICIENT_DATA"},
                    "indicator_2": {"name": "TrendDir", "state": "INSUFFICIENT_DATA"},
                    "indicator_3": {"name": "MaxPainGravity", "state": "INSUFFICIENT_DATA"}, "indicator_4": {"name": "CorridorPosition"},
                    "strong_support": None, "strong_resistance": None, "corridor_pcr": None,
                    "corridor_oi_chg_diff_formatted": "n/a", "ce_positioning": why, "pe_positioning": why, "components": []}, **head}
    last, step, atm = model["_last"], model["step"], model["atm"]
    near_keys = sorted(k for k in last.rows if abs(k - atm) <= rng * step + 1e-9)
    sup, res, mp, spot = model["walls"]["support_strike"], model["walls"]["resistance_strike"], model["max_pain"], last.spot
    strikes, excluded = [], []
    for k in near_keys:
        ch = model["_ch"][k]
        ce, pe = ch["CE"], ch["PE"]
        sm = sg.strike_model(model, k, cfg)
        if None in (ce["ltp"], pe["ltp"], ce["price_pct"], pe["price_pct"], sm["score"]) or not ce["oi"] or pe["oi"] is None:
            excluded.append({"strike": k, "reason": "needs LTP and window price change on both legs, call OI > 0 and a computable score"})
            continue
        score = sm["score"]
        label, cls = sg.bias_label(score, cfg["bias_bands"])
        voted = [c for c in sm["components"] if c["vote"] is not None]
        agree = sum(1 for c in voted if c["vote"] * (1 if score >= 50 else -1) > 0)
        top = sorted(voted, key=lambda c: -(c["weight_pct"] or 0) * abs(c["vote"]))[:2]
        against = sum(1 for c in voted if c["vote"] * (1 if score >= 50 else -1) < 0)
        signal = ("Mixed readings: no rule match" if label == "NEUTRAL" else
                  f"Score (uncalibrated): {label}; {agree} components for, {against} against, {len(voted) - agree - against} neutral")
        # T-3980 / T-3981 (live 19 Nov 2026: STRONG BEARISH per strike on 330-930 open puts of a chain that was not
        # live): no score and no directional word from a row of a chain that is not live, or from a strike whose own
        # call or put did not trade today; the row keeps its figures and says why (fail closed)
        quiet = sg.no_word(model, k)
        if quiet:
            score, label, cls, signal, top = None, quiet["word"], "badge-neutral", quiet["reason"], []

        def item(side, c):
            r = sg.READING.get((side, c["buildup"]))
            note = f"{r[1]} (OI {sg.fmt_qty(c['oi_chg'], True)}, price {c['price_pct']:+.1f}%)" if r else "No clear build-up over the window"
            if quiet:
                r, note = None, quiet["reason"]
            opt = model["_opt"].get((k, side), {})
            return {"oi": c["oi"], "oi_formatted": sg.fmt_qty(c["oi"]), "oi_chg": c["oi_chg"],
                    "oi_chg_formatted": sg.fmt_qty(c["oi_chg"], True), "ltp": c["ltp"], "pchange": c["price_pct"],
                    "price_chg": c["price_chg"], "volume": c["volume"], "volume_formatted": sg.fmt_qty(c["volume"]),
                    "iv": c["iv"], "buildup": c["buildup"], "bias": _bias_of(r[0] if r else 0), "interpretation": note,
                    "trend": {"alphatrend": opt.get("state"), "position": opt.get("position")}}
        u = model["underlying_alphatrend"]
        tr = model["underlying_trend"]
        per = None if sup is None or res is None or res <= sup else round(max(0.0, min(100.0, (k - sup) / (res - sup) * 100)), 1)
        ind2 = {"name": "TrendDir", "state": _bias_of(1 if (tr.get("strength") or 0) > 0.05 else -1 if (tr.get("strength") or 0) < -0.05 else 0)
                if tr.get("strength") is not None else "INSUFFICIENT_DATA",
                "detail": "n/a" if tr.get("strength") is None else f"{tr['strength']:+.2f}",
                "desc": "tanh((close - EMA) / ATR) of the underlying"}
        if tr.get("strength") is not None:
            ind2["strength"] = tr["strength"]
        strikes.append({
            "strike": k, "step_tag": _tag(round((k - atm) / step)), "distance_pts": round(k - spot, 1),
            "moneyness_ce": "ITM" if k < spot else "OTM", "moneyness_pe": "ITM" if k > spot else "OTM",
            "ce": item("CE", ce), "pe": item("PE", pe),
            "oi_diff": pe["oi"] - ce["oi"], "oi_diff_formatted": sg.fmt_qty(pe["oi"] - ce["oi"], True),
            "pcr": round(pe["oi"] / ce["oi"], 2),
            "indicators": {
                "ind1": {"name": "AlphaTrend", "state": u.get("position") if u.get("state") else "INSUFFICIENT_DATA",
                         "detail": f"{u['position']} {u['value']:.1f} ({u['state']})" if u.get("state") else "n/a"},
                "ind2": ind2,
                "ind3": {"name": "MaxPainGravity", "state": "INSUFFICIENT_DATA" if mp is None else "ABOVE" if k > mp else "BELOW" if k < mp else "AT",
                         "detail": "n/a" if mp is None else f"{k - mp:+g} vs MP {mp:g}"},
                "ind4": {"name": "CorridorPosition", "detail": "n/a" if per is None else f"{per:.0f}%",
                         **({"per": per} if per is not None else {})}},
            "confluence": {"score": score, "final_bias": label, "bias_class": cls, "signal": signal,
                           "interpretation": ("no reading from this row" if quiet else
                                              "; ".join(f"{c['label']}: {c['detail']}" for c in top) or "no component available"),
                           "components": [{k2: c[k2] for k2 in ("id", "label", "value", "vote", "weight_pct", "status", "detail")}
                                          for c in sm["components"]]}})
    shown = model["groups"]
    label, cls = sg.bias_label(model.get("score"), cfg["bias_bands"])
    # T-3980: a read missing a whole directional group (no option positions read: only the price trend voted) has no
    # combined score and no word; a read missing some directional parts is never called strong
    cov = sg.coverage(model.get("components", []))
    score_shown, partial_note = model.get("score"), None
    if cov["missing_groups"]:
        score_shown, label, cls = None, "PARTIAL", "badge-neutral"
        partial_note = (f"{cov['read']} of {cov['total']} parts read; nothing read for "
                        f"{', '.join(g.replace('_', ' ') for g in cov['missing_groups'])}, so no combined score")
    elif cov["directional_missing"] and label.startswith("STRONG "):
        label = label.removeprefix("STRONG ")
        partial_note = f"{cov['read']} of {cov['total']} parts read; a partial read is never called strong"
    # T-3980 / T-3981: a chain that is not live in session, or untraded near the price, gives no combined score and no
    # directional word at all (fail closed): the word names the state and the note says why
    silent = sg.no_word(model)
    if silent:
        score_shown, label, cls, partial_note = None, silent["word"], "badge-neutral", silent["reason"]
    rng_keys = [s["strike"] for s in strikes] or []
    pe_t = sg._sum(model["_last"].rows[k]["PE"].get("oi") for k in near_keys) if near_keys else None
    ce_t = sg._sum(model["_last"].rows[k]["CE"].get("oi") for k in near_keys) if near_keys else None
    d_pe = sg._sum(model["_ch"][k]["PE"]["oi_chg"] for k in near_keys) if model["has_history"] else None
    d_ce = sg._sum(model["_ch"][k]["CE"]["oi_chg"] for k in near_keys) if model["has_history"] else None
    u, tr = model["underlying_alphatrend"], model["underlying_trend"]
    ind2 = {"name": "TrendDir", "state": "INSUFFICIENT_DATA" if tr.get("strength") is None else _bias_of(
        1 if tr["strength"] > 0.05 else -1 if tr["strength"] < -0.05 else 0)}
    if tr.get("strength") is not None:
        ind2["strength"] = tr["strength"]
    per_spot = None if sup is None or res is None or res <= sup else round(max(0.0, min(100.0, (spot - sup) / (res - sup) * 100)), 1)
    summary = {
        "confluence_score": score_shown, "overall_bias": label, "overall_bias_class": cls,
        "components_read": cov["read"], "components_total": cov["total"], "partial_note": partial_note,
        "indicator_1": {"name": "AlphaTrend", "state": u.get("state") or "INSUFFICIENT_DATA", "position": u.get("position"),
                        "value": u.get("value")},
        "indicator_2": ind2,
        "indicator_3": {"name": "MaxPainGravity", "state": "INSUFFICIENT_DATA" if mp is None else
                        "ABOVE" if spot > mp else "BELOW" if spot < mp else "AT"},
        "indicator_4": {"name": "CorridorPosition", **({"per": per_spot} if per_spot is not None else {})},
        "strong_support": sup, "strong_resistance": res, "corridor_pcr": sg._ratio(pe_t, ce_t),
        "corridor_oi_chg_diff_formatted": sg.fmt_qty(None if d_pe is None or d_ce is None else d_pe - d_ce, True),
        "ce_positioning": silent["reason"] if silent else _dominant(model, "CE", near_keys),
        "pe_positioning": silent["reason"] if silent else _dominant(model, "PE", near_keys),
        "groups": shown, "components": _components(model)}
    return {"success": True, "symbol": model["symbol"], "spot_price": spot, "atm_strike": atm, "strike_step": step,
            "range": rng, "expiry": model["expiry"], "strikes": strikes, "excluded_strikes": excluded, "summary": summary,
            **head}


# ── no strategy suggestions (T-898) ──────────────────────────────────────────────────────────────────────────
# T-898 (audit M25b, lead decision 17 Oct 2026): the original radar's seller iron condor ("Sell ... PE and ... CE; buy ...")
# and buyer card ("Buy ... near ...") with targets, stops and a model POP were strategy suggestions with advice verbs on a
# decision-support page whose ideas are long options only. They are removed; the payload keys stay empty for the
# read-only reference frontend, with this status.
STRATEGY_REMOVED = ("REMOVED (T-898): no strategy suggestion, target, stop or probability on this decision-support page; "
                    "MarketMind never places, modifies or cancels an order")


# ── /api/signals/decision ────────────────────────────────────────────────────────────────────────────────────
def decision_payload(model: dict, cfg: dict) -> dict:
    head = labels(model, cfg)
    if model["status"] == "INSUFFICIENT_DATA":
        why = model.get("reason") or "insufficient data"
        return {"success": True, "symbol": model["symbol"], "spot_price": model.get("spot"), "confluence_score": None,
                "direction": None, "operational_state": "INSUFFICIENT_DATA", "active_regime": "UNDETERMINED",
                "agreement_index": None, "market_certainty_pct": None, "regime_title": f"INSUFFICIENT DATA: {why}"[:160], "regime_description": why,
                "lot_size": model.get("lot_size"), "top_recommendation": {}, "seller_strategy": {}, "buyer_strategy": {},
                "seller_strategy_status": STRATEGY_REMOVED, "buyer_strategy_status": STRATEGY_REMOVED,
                "factors": {"positioning_score": None, "price_action_score": None, "wall_proximity_score": None,
                            "straddle_decay_score": None}, "components": [], **head}
    g = model["groups"]
    regime = model["regime"]
    dec = (model["straddle"] or {}).get("decay_pct")
    closed = model.get("source") == "KITE_CLOSED"
    n_ok = sum(1 for c in model["components"] if c["vote"] is not None)
    bands = cfg["direction_bands"]
    # T-898: a reading, not a role or a strategy ("buyer-side rule" / "seller-side rule" named who should trade)
    title = (f"Rule readings ({sg.UNCALIBRATED}): one-sided, {model['direction']}" if regime == "BUYER_REGIME"
             else f"Rule readings ({sg.UNCALIBRATED}): mixed or low agreement")
    desc = (f"Score ({sg.UNCALIBRATED}) {model['score']}/100 from {n_ok} of {len(model['components'])} components; agreement index "
            f"{model['agreement_index']} of 100; ATM straddle decay {'n/a' if dec is None else f'{dec}%'}. Uncalibrated weights; "
            "not a probability.")
    # T-3980 / T-3981: no direction, no one-sided reading and never ACTIVE from a chain that is not live in session or
    # untraded near the price (fail closed); the title says why
    silent = sg.no_word(model)
    # T-4019 (hand-back of 17 Nov 2026: the decision and direction reads still scored on the price trend alone when no option
    # position was read): the confluence read's own coverage rule (T-3980) applies here too: a read missing a whole
    # directional group has no score, no direction and is never one-sided
    cov = sg.coverage(model.get("components", []))
    if not silent and cov["missing_groups"]:
        silent = {"reason": f"{cov['read']} of {cov['total']} parts read; nothing read for "
                            f"{', '.join(g.replace('_', ' ') for g in cov['missing_groups'])}, so no combined score and no direction"}
    if silent:
        title, desc, regime = f"No reading: {silent['reason']}"[:200], silent["reason"], "UNDETERMINED"
    return {"success": True, "symbol": model["symbol"], "spot_price": model["spot"], "atm_strike": model["atm"],
            "confluence_score": None if silent else model["score"], "direction": None if silent else model["direction"],
            "operational_state": "MARKET_CLOSED" if closed else "STALE" if model.get("source") == "KITE_STALE"
            else "WATCH" if silent
            else "ACTIVE" if model["agreement_index"] >= cfg["regime"]["buyer_min_certainty_pct"] else "WATCH",
            "active_regime": regime, "agreement_index": model["agreement_index"], "agreement_note": AGREEMENT_NOTE,
            # Compatibility alias for the unmodified read-only Insight frontend, which still reads this key and prints
            # "certainty". It carries the SAME agreement index, never a certainty or probability.
            "market_certainty_pct": model["agreement_index"], "market_certainty_pct_is": "alias of agreement_index (not a probability)",
            "regime_title": title,
            "regime_description": desc, "lot_size": model.get("lot_size"), "lot_size_source": model.get("lot_size_source"),
            "top_recommendation": {"mode": None, "name": None, "reason": desc},
            "seller_strategy": {}, "seller_strategy_status": STRATEGY_REMOVED,
            "buyer_strategy": {}, "buyer_strategy_status": STRATEGY_REMOVED,
            # T-898: the unsourced cut-offs the page prints, each flagged (no primary source; nothing fitted to outcomes)
            "cutoffs": {"direction_bullish_at_least": bands["bullish_at_least"], "direction_bearish_at_most": bands["bearish_at_most"],
                        "pcr_bullish_above": cfg["votes"]["pcr_bullish_above"], "pcr_bearish_below": cfg["votes"]["pcr_bearish_below"],
                        "status": sg.UNCALIBRATED},
            "factors": {"positioning_score": g["positioning"], "price_action_score": g["price_action"],
                        "wall_proximity_score": g["wall_proximity"], "straddle_decay_score": model["straddle_score"]},
            "factor_notes": {"scores": "0-100, 50 neutral; above 50 bullish. straddle_decay_score = 50 + 5 x straddle decay %, "
                                       "capped 0-100 (high = premium decaying); it is a regime factor, not part of the "
                                       "directional score. wall_proximity is not scored (T-898: largest-OI position and max "
                                       "pain are shown, not voted).",
                             "weights_pct": cfg["confluence_weights"]},
            "components": _components(model), **head}


# ── /api/signals/smart-money ─────────────────────────────────────────────────────────────────────────────────
def smart_money_payload(model: dict, cfg: dict) -> dict:
    head = labels(model, cfg)
    if model["status"] == "INSUFFICIENT_DATA" or not model.get("has_history") or model["flows"]["classified"] == 0:  # noqa
        why = model.get("reason") or ("needs >= 2 recorded snapshots of the session" if not model.get("has_history")
                                      else "no contract has both a price and an OI change")
        return {"success": True, "symbol": model["symbol"], "agreement_index": None, "conviction_score": None, "net_flow_cr": None,
                "pe_flow_cr": None, "ce_flow_cr": None, "bias": "INSUFFICIENT_DATA", "label": f"INSUFFICIENT DATA: {why}"[:200],
                **head, "status": "INSUFFICIENT_DATA", "reason": why}
    f = model["flows"]
    total = f["bullish_inr"] + f["bearish_inr"]
    dom = (f["bullish_inr"] - f["bearish_inr"]) / total if total else 0.0
    thr = cfg["votes"]["balance_threshold"]
    bias = "BULLISH" if dom >= thr else "BEARISH" if dom <= -thr else "NEUTRAL"
    cr = lambda x: round(x / 1e7, 2)  # noqa: E731
    pw, cw = cr(f["pe_writing_inr"]), cr(f["ce_writing_inr"])
    label = (f"{bias.title()} OI-change premium flow (price-direction weighted): bullish classes {rupee_crore(f['bullish_inr'])} vs bearish "
             f"{rupee_crore(f['bearish_inr'])} (SHORT_BUILDUP class, consistent with put writing {pw} Cr / call writing {cw} Cr; "
             f"ATM+-{cfg['analysis_steps']}, since {model['window_start'][11:16]})")
    silent = sg.no_word(model)   # T-3980 / T-3981: the flow figures stay; no directional word from this chain
    if silent:
        bias, label = silent["word"], f"No reading: {silent['reason']}"[:200]
    return {"success": True, "symbol": model["symbol"], "agreement_index": round(abs(dom) * 100),
            "agreement_note": "Agreement index 0-100 = |bullish - bearish| / (bullish + bearish) x 100 of the classed OI-change premium; "
                              "it is a split measure, not conviction and not a statement about institutions.",
            # Compatibility alias for the unmodified read-only frontend (it prints "conviction"); same number, not conviction.
            "conviction_score": round(abs(dom) * 100), "conviction_score_is": "alias of agreement_index (not conviction)",
            "net_flow_cr": cr(f["bullish_inr"] - f["bearish_inr"]), "pe_flow_cr": pw, "ce_flow_cr": cw, "bias": bias,
            "label": label, "bullish_flow_cr": cr(f["bullish_inr"]), "bearish_flow_cr": cr(f["bearish_inr"]),
            "by_class_cr": {k: cr(v) for k, v in sorted(f["by_class"].items())},
            "flow_definition": "sum over ATM+-N contracts of |OI change| x LTP (Rs), classed by build-up quadrant (price vs OI change); "
                               "agreement index = |bullish - bearish| / (bullish + bearish) x 100; neutral inside the balance threshold. "
                               "Build-up class names are consistent-with labels, not observed writing or institutional activity",
            "walls": model["walls"], "max_pain": model["max_pain"], "straddle": model["straddle"], "components": _components(model),
            **{k: v for k, v in head.items() if k not in ("status", "reason")}, "status": model["status"], "reason": model["reason"]}


# ── routes ───────────────────────────────────────────────────────────────────────────────────────────────────
def install(app: FastAPI, data, store, cfg: dict | None = None) -> None:
    cfg = cfg or sg.load_config()

    cache: dict = {}
    inflight: dict = {}
    # Cold models contend on SQLite and Python when several indices arrive together.
    # Serialize only model builds. Cache hits and live quote reads stay independent.
    compute_slot = asyncio.Semaphore(1)

    async def model_versions(symbols) -> tuple:
        """What the symbol's model is a pure function of, read cheaply (no compute): the stamp the model cache is keyed on.

        T-1973 / T-1985 (live 26-28 Oct: atm-signals 3.1-5.3 s in session against its 500 ms budget): in session the
        model sat behind a 3-second clock window, so every window recomputed every symbol whether or not anything had
        changed. Now the model is computed once per input, judged by the one session owner (chain.market_session ->
        shared.session):
        - market closed: (IST date, recorded-snapshot version): kept until a snapshot is recorded or pruned, the date
          changes (the "today" wording) or the market opens (T-1660);
        - market open: also the served chain's build (``built_at`` and its live/stale label: one quote batch) and the
          IST minute (the recorder's snapshot bar), so a model built from recorded snapshots alone still re-judges its
          freshness label once a minute while the live chain cannot be read."""
        syms = [str(s).strip().upper() for s in symbols]
        now = datetime.now(sg.IST)
        recorded = await asyncio.to_thread(store.chain_versions, syms)
        if not market_session(now)["is_market_open"]:
            return tuple(("closed", now.date().isoformat(), recorded[s]) for s in syms)

        async def batch(sym: str) -> tuple:
            try:
                chain = await data.option_chain_served(sym)
                return chain.get("built_at"), chain.get("source")
            except (KiteError, KeyError, ValueError, TypeError) as exc:
                return "unavailable", type(exc).__name__
        batches = await asyncio.gather(*[batch(s) for s in syms])
        return tuple(("open", now.date().isoformat(), recorded[s], b, now.strftime("%H:%M")) for s, b in zip(syms, batches))

    async def model_for(symbol: str, show: int, version: tuple | None = None) -> dict:
        """compute() behind a cache keyed on ``model_versions`` (pass it when already read), one computation per key at a
        time: concurrent callers of one key share one computation instead of each starting their own (T-1660)."""
        key = (symbol.strip().upper(), show)
        stamp = version if version is not None else (await model_versions([key[0]]))[0]
        hit = cache.get(key)
        if hit and hit[0] == stamp:
            return hit[1]
        task = inflight.get((key, stamp))
        if task is None:
            task = asyncio.ensure_future(_model(symbol, show))
            inflight[(key, stamp)] = task

            def _done(t, k=key, st=stamp):
                inflight.pop((k, st), None)
                if not t.cancelled() and t.exception() is None:
                    cache[k] = (st, t.result())
            task.add_done_callback(_done)
        return await asyncio.shield(task)

    async def _model(symbol: str, show: int) -> dict:
        cfg_now = cfg
        symbol = symbol.strip().upper()
        symbol_cfg = data.config(symbol)            # unknown symbol: KiteError INVALID -> 400
        live, lot, lot_src = None, symbol_cfg.get("lot_size"), "config/instruments.yaml (verified against Kite, fallback)"
        chain_label = None
        if market_session()["is_market_open"]:
            try:
                chain = await data.option_chain_served(symbol)   # T-951: the served chain, no inline Kite rebuild
                # T-1175: only a chain whose ATM band is fresh counts as live; a KITE_STALE one falls back to the
                # recorded snapshots (its max quote stamp could otherwise pass the live check below)
                live = sg.snap_from_chain(chain) if chain.get("source") == "KITE_LIVE" else None
                # T-3999: the chain's own freshness answer travels with the model (one block for chain and reads)
                chain_label = {"source": chain.get("source"), "freshness": chain.get("freshness")}
                if chain.get("lot_size"):
                    lot, lot_src = chain["lot_size"], "Kite instrument list"
            except (KiteError, KeyError, ValueError, TypeError) as exc:
                log.info("insight signals: live chain unavailable for %s (%s); using recorded snapshots", symbol, type(exc).__name__)
        async with compute_slot:
            return await asyncio.to_thread(sg.compute, store, symbol, cfg_now, live=live, lot_size=lot, lot_source=lot_src,
                                           show_steps=show, fallback_step=symbol_cfg.get("strike_step"),
                                           chain_label=chain_label)

    app.state.signal_model, app.state.signal_cfg = model_for, cfg   # T-1955: the option-context read shares it

    @app.get("/api/confluence/{symbol}")
    async def confluence(symbol: str, range: int = Query(2, ge=1, le=10)):
        return confluence_payload(await model_for(symbol, range), cfg, range)

    @app.get("/api/signals/decision/{symbol}")
    async def decision(symbol: str):
        return decision_payload(await model_for(symbol, 2), cfg)

    @app.get("/api/signals/smart-money/{symbol}")
    async def smart_money(symbol: str):
        return smart_money_payload(await model_for(symbol, 2), cfg)

    from market_data import atm_api, history_api
    atm_api.install(app, model_for, model_versions, cfg)
    history_api.install(app, store, cfg)

    async def warm(symbols=atm_api.SYMBOLS, show: int = 2) -> list[str]:
        """T-1670: fill the closed-market model cache for what the Options page opens first, so its first read after a
        deploy or restart is not the ~1.1 s computation. The page's atm-signals read computes atm_api.SYMBOLS at
        show 2, and its default index (NIFTY, web InsightScreen) reads decision / smart-money / confluence(range 2)
        with the same key. Goes through model_for itself (same cache, same in-flight sharing; no second compute path).
        Market closed only: the model then comes from the recorded snapshots alone (no Kite read, no login); with the
        market open the next quote batch changes the model's version before any reader. Returns the symbols warmed."""
        if market_session()["is_market_open"]:
            log.info("insight signals warm-up skipped: market open (the model follows each quote batch; nothing to keep)",
                     extra={"log_event": "insight_signal_warm_skipped", "log_fields": {"reason": "market_open"}})
            return []
        done, started = [], time.monotonic()
        for symbol in symbols:
            try:
                await model_for(symbol, show)
                done.append(symbol)
            except Exception as exc:    # one symbol's failure must not stop the others or the service; logged, not hidden
                log.warning("insight signals warm-up failed for %s (%s): the first read computes it instead", symbol,
                            type(exc).__name__, extra={"log_event": "insight_signal_warm_failed",
                                                       "log_fields": {"symbol": symbol, "error": type(exc).__name__}})
        log.info("insight signals warm-up done", extra={"log_event": "insight_signal_warm_done", "log_fields": {
            "symbols": ",".join(done), "duration_ms": round((time.monotonic() - started) * 1000)}})
        return done

    app.state.warm_signals = warm
