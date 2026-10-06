"""HTTP shapes for the computed Insight analytics (confluence, trade-guide decision, smart money).

The response shapes are the ones the original Insight frontend components read (option_confluence.js, signal_radar.js,
smart_money.js, api.js in insight-reference/source). Values come from `insight_data.signals.compute`; where the UI would
fall back to a made-up default for a missing value, the field carries an explicit status string instead, and rows the UI
cannot print without a number are left out and listed in `excluded_strikes`. HTTP stays 200 for INSUFFICIENT_DATA.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import date

from fastapi import FastAPI, Query

from insight_data import signals as sg
from insight_data.chain import market_session
from insight_data.kite import KiteError
from insight_data.options import years_to_expiry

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
            "session_date": model.get("session_day"), "used_live_chain": model.get("used_live_chain", False),
            "timestamp": model.get("snapshot_last"), "definitions": DOC, "uncalibrated": True,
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
    return f"{POSITION[(side, top)]} (Rs {classes[top] / 1e7:.2f} Cr)"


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

        def item(side, c):
            r = sg.READING.get((side, c["buildup"]))
            note = f"{r[1]} (OI {sg.fmt_qty(c['oi_chg'], True)}, price {c['price_pct']:+.1f}%)" if r else "No clear build-up over the window"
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
                           "interpretation": "; ".join(f"{c['label']}: {c['detail']}" for c in top) or "no component available",
                           "components": [{k2: c[k2] for k2 in ("id", "label", "value", "vote", "weight_pct", "status", "detail")}
                                          for c in sm["components"]]}})
    shown = model["groups"]
    label, cls = sg.bias_label(model.get("score"), cfg["bias_bands"])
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
        "confluence_score": model.get("score"), "overall_bias": label, "overall_bias_class": cls,
        "indicator_1": {"name": "AlphaTrend", "state": u.get("state") or "INSUFFICIENT_DATA", "position": u.get("position"),
                        "value": u.get("value")},
        "indicator_2": ind2,
        "indicator_3": {"name": "MaxPainGravity", "state": "INSUFFICIENT_DATA" if mp is None else
                        "ABOVE" if spot > mp else "BELOW" if spot < mp else "AT"},
        "indicator_4": {"name": "CorridorPosition", **({"per": per_spot} if per_spot is not None else {})},
        "strong_support": sup, "strong_resistance": res, "corridor_pcr": sg._ratio(pe_t, ce_t),
        "corridor_oi_chg_diff_formatted": sg.fmt_qty(None if d_pe is None or d_ce is None else d_pe - d_ce, True),
        "ce_positioning": _dominant(model, "CE", near_keys), "pe_positioning": _dominant(model, "PE", near_keys),
        "groups": shown, "components": _components(model)}
    return {"success": True, "symbol": model["symbol"], "spot_price": spot, "atm_strike": atm, "strike_step": step,
            "range": rng, "expiry": model["expiry"], "strikes": strikes, "excluded_strikes": excluded, "summary": summary,
            "change_basis": "OI and price change since the window start (config change_window), from recorded snapshots",
            **head}


# ── strategies for the trade guide ───────────────────────────────────────────────────────────────────────────
def _leg(rows, k, side):
    r = (rows.get(k) or {}).get(side) or {}
    return r if r.get("ltp") else None


def seller_strategy(model: dict, cfg: dict):
    """Defined-risk iron condor at the OI walls: sell the put at support and the call at resistance (nearest OTM when a wall
    is not OTM), buy wings `wing_steps` further out. All premiums are recorded LTPs; POP is a risk-neutral model value."""
    last, step, lot = model["_last"], model["step"], model.get("lot_size")
    if not lot:
        return None, "lot size unknown for this symbol"
    spot, rows = last.spot, last.rows
    gap = cfg["seller"]["short_min_otm_steps"] * step
    puts, calls = [k for k in rows if k <= spot - gap], [k for k in rows if k >= spot + gap]
    if not puts or not calls:
        return None, f"no strike at least {cfg['seller']['short_min_otm_steps']:g} steps out of the money in the recorded window"
    sup, res = model["walls"]["support_strike"], model["walls"]["resistance_strike"]
    sp = sup if sup is not None and sup <= spot - gap else max(puts)
    sc = res if res is not None and res >= spot + gap else min(calls)
    width = cfg["seller"]["wing_steps"] * step
    wp, wc = sp - width, sc + width
    legs = {"short_put": (sp, "PE"), "short_call": (sc, "CE"), "long_put": (wp, "PE"), "long_call": (wc, "CE")}
    got = {n: _leg(rows, k, s) for n, (k, s) in legs.items()}
    if any(v is None for v in got.values()):
        return None, "a leg strike is outside the recorded window or has no price"
    for n in ("short_put", "short_call"):
        if not got[n].get("oi") or not got[n].get("volume"):
            return None, f"{n} has no open interest or no traded volume (illiquid)"
    ivs = [got[n].get("iv") for n in legs]
    if any(v is None for v in ivs):
        return None, "implied volatility unavailable for a leg (no theta / probability without it)"
    credit = round(got["short_put"]["ltp"] + got["short_call"]["ltp"] - got["long_put"]["ltp"] - got["long_call"]["ltp"], 2)
    if credit <= 0 or credit >= width:
        return None, "net credit is not positive or not below the wing width"
    years = years_to_expiry(date.fromisoformat(model["expiry"]), last.at)
    be_lo, be_hi = sp - credit, sc + credit
    pop = sg.pop_between(spot, be_lo, be_hi, (got["short_put"]["iv"] + got["short_call"]["iv"]) / 2, years)
    theta = [sg.theta_per_day(spot, legs[n][0], years, got[n]["iv"], legs[n][1] == "CE") for n in legs]
    if pop is None or any(t is None for t in theta):
        return None, "model inputs incomplete (probability or theta)"
    daily = (theta[0] + theta[1] - theta[2] - theta[3]) * lot
    sc_cfg = cfg["seller"]
    return {
        "name": f"Iron condor {wp:g}/{sp:g} PE - {sc:g}/{wc:g} CE", "kind": "DEFINED_RISK_IRON_CONDOR",
        "action": f"Sell {sp:g} PE and {sc:g} CE; buy {wp:g} PE and {wc:g} CE (decision support, not an order)",
        "net_credit_pts": credit, "net_credit_inr": round(credit * lot, 2), "max_risk_inr": round((width - credit) * lot, 2),
        "daily_theta_decay_inr": round(daily, 2), "probability_of_profit_pct": round(pop * 100, 1),
        "safety_cushion": f"Distance to the short strikes (a reference, not protection): {(spot - sp) / spot * 100:.1f}% to {sp:g} PE / {(sc - spot) / spot * 100:.1f}% to {sc:g} CE; "
                          f"breakevens {be_lo:g} - {be_hi:g}",
        "breakevens": [round(be_lo, 2), round(be_hi, 2)],
        "target_rule": f"Exit at {sc_cfg['target_decay_pct']:g}% of the credit decayed",
        "stop_loss_rule": f"{sc_cfg['stop_credit_multiple']:g}x net credit loss or a close beyond a short strike",
        "seller_rationale": f"Short strikes: the OI walls (support {sup}, resistance {res}) when at least "
                            f"{sc_cfg['short_min_otm_steps']:g} steps out of the money, else the nearest such strike. Probability is a "
                            "risk-neutral lognormal estimate from implied volatility, not a forecast; theta is Black-Scholes.",
        "lot_size": lot, "legs": {n: {"strike": k, "side": s, "ltp": got[n]["ltp"], "bid": got[n].get("bid"),
                                      "ask": got[n].get("ask"), "iv": got[n]["iv"]} for n, (k, s) in legs.items()},
        "pop_basis": "RISK_NEUTRAL_LOGNORMAL", "theta_basis": "BLACK_SCHOLES_1_CALENDAR_DAY"}, None


def buyer_strategy(model: dict, cfg: dict):
    direction = model.get("direction")
    if direction not in ("BULLISH", "BEARISH"):
        return None, "no directional rule match (score inside the neutral band)"
    last, atm = model["_last"], model["atm"]
    side = "CE" if direction == "BULLISH" else "PE"
    leg = _leg(last.rows, atm, side)
    if not leg or not leg.get("oi") or not leg.get("volume") or leg.get("iv") is None:
        return None, f"ATM {side} has no price, open interest, volume or implied volatility"
    years = years_to_expiry(date.fromisoformat(model["expiry"]), last.at)
    delta = sg.delta_of(last.spot, atm, years, leg["iv"], side == "CE")
    theta = sg.theta_per_day(last.spot, atm, years, leg["iv"], side == "CE")
    if delta is None or theta is None:
        return None, "model inputs incomplete (delta/theta)"
    b, ltp, lot = cfg["buyer"], leg["ltp"], model.get("lot_size")
    drivers = sorted([c for c in model["components"] if c["vote"] is not None and c["vote"] * (1 if direction == "BULLISH" else -1) > 0],
                     key=lambda c: -(c["weight_pct"] or 0))[:2]
    return {
        "name": f"Long {atm:g} {side} ({'bullish' if side == 'CE' else 'bearish'})",
        "action": f"Buy {atm:g} {side} near {ltp:.2f} (decision support, not an order)", "ltp": ltp,
        "delta": round(delta, 3), "entry_zone": f"Rs {ltp:.2f}",
        "target1": f"Rs {ltp * (1 + b['target1_pct'] / 100):.1f} (+{b['target1_pct']:g}%)",
        "target2": f"Rs {ltp * (1 + b['target2_pct'] / 100):.1f} (+{b['target2_pct']:g}%)",
        "stop_loss": f"Rs {ltp * (1 - b['stop_pct'] / 100):.1f} (-{b['stop_pct']:g}%)",
        "risk_reward_ratio": f"1 : {b['target1_pct'] / b['stop_pct']:.2f}",
        "catalyst": "; ".join(f"{c['label']} ({c['value']})" for c in drivers) or "score-based",
        "buyer_rationale": f"Confluence {model['score']} ({direction}); premium at risk Rs {ltp * lot:,.0f} per lot; model decay "
                           f"Rs {theta * lot:,.0f}/day (the whole premium when expiry is within a day). Targets and stop are fixed percentage rules, not predictions."
        if lot else f"Confluence {model['score']} ({direction}); targets and stop are fixed percentage rules, not predictions.",
        "daily_theta_decay_inr": None if not lot else round(-theta * lot, 2), "lot_size": lot,
        "delta_basis": "BLACK_SCHOLES_FROM_RECORDED_IV"}, None


# ── /api/signals/decision ────────────────────────────────────────────────────────────────────────────────────
def decision_payload(model: dict, cfg: dict) -> dict:
    head = labels(model, cfg)
    if model["status"] == "INSUFFICIENT_DATA":
        why = model.get("reason") or "insufficient data"
        return {"success": True, "symbol": model["symbol"], "spot_price": model.get("spot"), "confluence_score": None,
                "direction": None, "operational_state": "INSUFFICIENT_DATA", "active_regime": "UNDETERMINED",
                "agreement_index": None, "market_certainty_pct": None, "regime_title": f"INSUFFICIENT DATA: {why}"[:160], "regime_description": why,
                "lot_size": model.get("lot_size"), "top_recommendation": {}, "seller_strategy": {}, "buyer_strategy": {},
                "factors": {"positioning_score": None, "price_action_score": None, "wall_proximity_score": None,
                            "straddle_decay_score": None}, "components": [], **head}
    g = model["groups"]
    seller, seller_why = seller_strategy(model, cfg)
    buyer, buyer_why = buyer_strategy(model, cfg)
    regime = model["regime"]
    dec = (model["straddle"] or {}).get("decay_pct")
    closed = model.get("source") == "KITE_CLOSED"
    n_ok = sum(1 for c in model["components"] if c["vote"] is not None)
    title = (f"Rule match (unvalidated): directional {model['direction']}, buyer-side rule" if regime == "BUYER_REGIME"
             else "Rule match (unvalidated): mixed or low-agreement readings, seller-side rule")
    desc = (f"Score (uncalibrated) {model['score']}/100 from {n_ok} of {len(model['components'])} components; agreement index "
            f"{model['agreement_index']} of 100; ATM straddle decay {'n/a' if dec is None else f'{dec}%'}. Uncalibrated weights; "
            "not a probability.")
    pick = (buyer if regime == "BUYER_REGIME" else seller) or seller or buyer
    return {"success": True, "symbol": model["symbol"], "spot_price": model["spot"], "atm_strike": model["atm"],
            "confluence_score": model["score"], "direction": model["direction"],
            "operational_state": "MARKET_CLOSED" if closed else "ACTIVE" if model["agreement_index"] >= cfg["regime"]["buyer_min_certainty_pct"] else "WATCH",
            "active_regime": regime, "agreement_index": model["agreement_index"], "agreement_note": AGREEMENT_NOTE,
            # Compatibility alias for the unmodified read-only Insight frontend, which still reads this key and prints
            # "certainty". It carries the SAME agreement index, never a certainty or probability.
            "market_certainty_pct": model["agreement_index"], "market_certainty_pct_is": "alias of agreement_index (not a probability)",
            "regime_title": title,
            "regime_description": desc, "lot_size": model.get("lot_size"), "lot_size_source": model.get("lot_size_source"),
            "top_recommendation": {"mode": "BUYER" if pick is buyer and buyer else "SELLER" if pick else None,
                                   "name": (pick or {}).get("name"), "reason": desc},
            "seller_strategy": seller or {}, "seller_strategy_status": "OK" if seller else f"UNAVAILABLE: {seller_why}",
            "buyer_strategy": buyer or {}, "buyer_strategy_status": "OK" if buyer else f"UNAVAILABLE: {buyer_why}",
            "factors": {"positioning_score": g["positioning"], "price_action_score": g["price_action"],
                        "wall_proximity_score": g["wall_proximity"], "straddle_decay_score": model["straddle_score"]},
            "factor_notes": {"scores": "0-100, 50 neutral; above 50 bullish. straddle_decay_score = 50 + 5 x straddle decay %, "
                                       "capped 0-100 (high = premium decaying: seller-friendly); it is a regime factor, "
                                       "not part of the directional score.",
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
    label = (f"{bias.title()} OI-change premium flow (price-direction weighted): bullish classes Rs {cr(f['bullish_inr'])} Cr vs bearish "
             f"Rs {cr(f['bearish_inr'])} Cr (SHORT_BUILDUP class, consistent with put writing {pw} Cr / call writing {cw} Cr; "
             f"ATM+-{cfg['analysis_steps']}, since {model['window_start'][11:16]})")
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

    async def model_for(symbol: str, show: int) -> dict:
        """compute() behind a 3-second cache: the UI polls every 2.5 s from every open tab."""
        key = (symbol.strip().upper(), show)
        hit = cache.get(key)
        if hit and time.monotonic() - hit[0] < 3.0:
            return hit[1]
        value = await _model(symbol, show)
        cache[key] = (time.monotonic(), value)
        return value

    async def _model(symbol: str, show: int) -> dict:
        cfg_now = cfg
        symbol = symbol.strip().upper()
        symbol_cfg = data.config(symbol)            # unknown symbol: KiteError INVALID -> 400
        live, lot, lot_src = None, symbol_cfg.get("lot_size"), "config/instruments.yaml (verified against Kite, fallback)"
        if market_session()["is_market_open"]:
            try:
                chain = await data.option_chain(symbol)
                live = sg.snap_from_chain(chain)
                if chain.get("lot_size"):
                    lot, lot_src = chain["lot_size"], "Kite instrument list"
            except (KiteError, KeyError, ValueError, TypeError) as exc:
                log.info("insight signals: live chain unavailable for %s (%s); using recorded snapshots", symbol, type(exc).__name__)
        return await asyncio.to_thread(sg.compute, store, symbol, cfg_now, live=live, lot_size=lot, lot_source=lot_src,
                                       show_steps=show, fallback_step=symbol_cfg.get("strike_step"))

    @app.get("/api/confluence/{symbol}")
    async def confluence(symbol: str, range: int = Query(2, ge=1, le=10)):
        return confluence_payload(await model_for(symbol, range), cfg, range)

    @app.get("/api/signals/decision/{symbol}")
    async def decision(symbol: str):
        return decision_payload(await model_for(symbol, 2), cfg)

    @app.get("/api/signals/smart-money/{symbol}")
    async def smart_money(symbol: str):
        return smart_money_payload(await model_for(symbol, 2), cfg)

    from insight_data import atm_api, history_api
    atm_api.install(app, model_for, cfg)
    history_api.install(app, store, cfg)
