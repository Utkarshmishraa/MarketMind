"""GET /api/signals/atm-signals: the live ATM +- 2 signal table at the top of the Signal Radar tab.

Shape (from atm_signals_table.js): {"success", "data": [one entry per index]} with technical_indicators, atm_corridor_summary,
strikes_matrix rows (call / put / signal) and best_buyer_trade / best_seller_trade / top_recommendation. The original used
PineScript OTT and ADX; here OTT is Anil Ozeksi's published Optimized Trend Tracker and ADX is Wilder's (see signals.py).
Signals are decision support computed from recorded Kite snapshots; they are not orders and not approvals.
"""
from __future__ import annotations

import asyncio
from datetime import date

from fastapi import FastAPI

from insight_data import signals as sg
from insight_data.options import years_to_expiry
from insight_data.signals_api import labels

SYMBOLS = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")
BADGE = {1: "badge-bull", -1: "badge-bear", 0: "badge-neutral"}


def _side(model, k, side, ott_cfg):
    c = model["_ch"][k][side]
    r = sg.READING.get((side, c["buildup"]))
    bars = model["_opt_bars"].get((k, side), [])
    st = sg.ott_state([b[3] for b in bars], ott_cfg["period"], ott_cfg["percent"], ott_cfg["min_bars"]) if bars else {"above": None}
    return {"ltp": c["ltp"], "pchange": c["price_pct"], "oi": c["oi"], "oi_formatted": sg.fmt_qty(c["oi"]), "oi_chg": c["oi_chg"],
            "oi_chg_formatted": sg.fmt_qty(c["oi_chg"], True), "buildup": c["buildup"],
            "buildup_badge": BADGE[r[0] if r else 0], "reading": r[1] if r else None, "iv": c["iv"],
            "opt_above_ott": st["above"], "opt_distance": st["distance"] if st["above"] else None,
            "ott_state": st.get("state")}


def _signal(model, cfg, k, call, put, sm):
    a = cfg["atm_signals"]
    score, spot = sm["score"], model["spot"]
    bull_min, bear_max = a["buy_score_min"], 100 - a["buy_score_min"]
    action = "NEUTRAL"
    # T-372: a buy rule needs FRESH buying (OI rising with the premium); covering is closing, not a directional agreement
    if call["opt_above_ott"] and score >= bull_min and call["buildup"] == "LONG_BUILDUP":
        action = "BUY_CE"
    elif put["opt_above_ott"] and score <= bear_max and put["buildup"] == "LONG_BUILDUP":
        action = "BUY_PE"
    elif score >= a["sell_score_min"] and k < spot and put["buildup"] == "SHORT_BUILDUP":
        action = "SELL_PE"
    elif score <= 100 - a["sell_score_min"] and k > spot and call["buildup"] == "SHORT_BUILDUP":
        action = "SELL_CE"
    tqs = score if action in ("NEUTRAL", "BUY_CE", "SELL_PE") else round(100 - score, 1)
    out = {"action": action, "tqs_score": tqs, "strike_score": score,
           # T-372: a score band, not conviction. The key `conviction` stays for the unmodified frontend.
           "score_band": "NEUTRAL" if action == "NEUTRAL" else "HIGH" if tqs >= 85 else "MEDIUM" if tqs >= 70 else "LOW",
           "conviction": "NEUTRAL" if action == "NEUTRAL" else "HIGH" if tqs >= 85 else "MEDIUM" if tqs >= 70 else "LOW",
           "meaning": "`conviction` is an alias of `score_band` (a band of the uncalibrated score); it is not conviction and not a probability",
           "label": "Rule match (unvalidated)" if action != "NEUTRAL" else "No rule match",
           "score_note": "Score (uncalibrated): the strike score aligned with the trade side; not a probability or conviction"}
    if action == "NEUTRAL":
        out["reason"] = f"No rule met (strike score {score})"
        return out
    leg = call if action.endswith("CE") else put
    b = cfg["buyer"]
    out.update(role="BUYER" if action.startswith("BUY") else "SELLER", action_label=f"{action.replace('_', ' ')} {k:g}",
               reason=f"Strike score {score}; {leg['reading'] or leg['buildup']}; option "
                      f"{'above' if leg['opt_above_ott'] else 'under'} its OTT")
    if out["role"] == "BUYER":
        out.update(target_price=round(leg["ltp"] * (1 + b["target1_pct"] / 100), 2),
                   stop_loss_price=round(leg["ltp"] * (1 - b["stop_pct"] / 100), 2))
    else:
        out.update(net_credit=leg["ltp"], target_price=round(leg["ltp"] * (1 - cfg["seller"]["target_decay_pct"] / 100), 2))
    return out


def symbol_entry(model: dict, cfg: dict) -> dict:
    head = labels(model, cfg)
    base = {"symbol": model["symbol"], "spot_price": model.get("spot"), "atm_strike": model.get("atm"),
            "lot_size": model.get("lot_size"), "technical_indicators": {"ott_state": "INSUFFICIENT_DATA"},
            "atm_corridor_summary": {}, "strikes_matrix": [], "best_buyer_trade": None, "best_seller_trade": None,
            "top_recommendation": {}, "bot_status": "NOT_APPLICABLE: signals only, no trading bot in this build",
            "excluded_strikes": [], **{k: head[k] for k in ("provider", "source", "computed", "status", "reason", "note",
                                                              "snapshot_first", "snapshot_last", "snapshots_used", "timestamp")}}
    if "_last" not in model:
        return base
    ott_cfg, adx_cfg = cfg["ott"], cfg["adx"]
    last, step, atm, spot = model["_last"], model["step"], model["atm"], model["spot"]
    u = sg.ott_state([b[3] for b in model["_spot_bars"]], ott_cfg["period"], ott_cfg["percent"], ott_cfg["min_bars"])
    adx = sg.adx_value(model["_spot_bars"], adx_cfg["period"])
    tech = {"ott_state": u["state"] or "INSUFFICIENT_DATA", "ott_value": None if u["state"] is None else round(u["ott"], 2),
            "adx": adx, "velocity": None if adx is None else "STRONG" if adx >= adx_cfg["strong_at"] else
            "MODERATE" if adx >= adx_cfg["moderate_at"] else "WEAK",
            "bars": len(model["_spot_bars"]), "adx_status": "OK" if adx is not None else
            f"INSUFFICIENT_DATA: needs {2 * adx_cfg['period'] + 1} bars, have {len(model['_spot_bars'])}",
            "ott_status": "OK" if u["state"] else f"INSUFFICIENT_DATA: needs {u.get('needed')} bars, have {u['bars']}"}
    rows, excluded, ratio = [], [], cfg["atm_signals"]["writer_ratio"]
    n = int(cfg["atm_signals"]["steps"])
    keys = sorted(k for k in last.rows if abs(k - atm) <= n * step + 1e-9)
    for k in keys:
        call, put = _side(model, k, "CE", ott_cfg), _side(model, k, "PE", ott_cfg)
        sm = sg.strike_model(model, k, cfg)
        ce_oi, pe_oi = call["oi"], put["oi"]
        if None in (call["ltp"], put["ltp"], call["pchange"], put["pchange"], sm["score"]) or not ce_oi or pe_oi is None:
            excluded.append({"strike": k, "reason": "needs LTP and window price change on both legs, call OI > 0 and a score"})
            continue
        d_ce, d_pe = call["oi_chg"], put["oi_chg"]
        pcr = round(pe_oi / ce_oi, 2)
        row = {"strike": k, "step_tag": "ATM" if k == atm else f"ATM{round((k - atm) / step):+d}", "dist_from_spot": round(k - spot, 1),
               "call": call, "put": put, "oi_diff": pe_oi - ce_oi, "oi_diff_formatted": sg.fmt_qty(pe_oi - ce_oi, True),
               "oi_chg_diff": None if d_ce is None or d_pe is None else d_pe - d_ce,
               "oi_chg_diff_formatted": sg.fmt_qty(None if d_ce is None or d_pe is None else d_pe - d_ce, True),
               "strike_pcr": pcr, "writer_bias": "BULLISH_SUPPORT" if pcr >= ratio else "BEARISH_RESISTANCE" if pcr <= 1 / ratio else "BALANCED",
               "dominant_writer": "PUT OI SHARE HIGHER" if pcr >= ratio else "CALL OI SHARE HIGHER" if pcr <= 1 / ratio else "BALANCED OI",
               "writer_bias_note": "Legacy key name (the frontend colours by it): it means put-OI-heavy / call-OI-heavy, not support or resistance", "dominant_writer_note": "Strike PCR (put OI / call OI) only; it does not observe who wrote the options",
               "signal": _signal(model, cfg, k, call, put, sm)}
        rows.append(row)
    base.update(strikes_matrix=rows, excluded_strikes=excluded, technical_indicators=tech)
    if rows:
        ce_t, pe_t = sg._sum(r["call"]["oi"] for r in rows), sg._sum(r["put"]["oi"] for r in rows)
        dce, dpe = sg._sum(r["call"]["oi_chg"] for r in rows), sg._sum(r["put"]["oi_chg"] for r in rows)
        base["atm_corridor_summary"] = {
            "total_corridor_oi_formatted": sg.fmt_qty((ce_t or 0) + (pe_t or 0)), "total_call_oi_chg": dce, "total_put_oi_chg": dpe,
            "total_call_oi_chg_formatted": sg.fmt_qty(dce, True), "total_put_oi_chg_formatted": sg.fmt_qty(dpe, True),
            "corridor_oi_diff": pe_t - ce_t, "corridor_oi_diff_formatted": sg.fmt_qty(pe_t - ce_t, True),
            "corridor_oi_chg_diff": None if dce is None or dpe is None else dpe - dce,
            "corridor_oi_chg_diff_formatted": sg.fmt_qty(None if dce is None or dpe is None else dpe - dce, True),
            "corridor_pcr": sg._ratio(pe_t, ce_t), "corridor_pcr_window": f"ATM+-{n} strikes"}
        base["pcr_by_window"] = sg.pcr_windows(last.rows, atm, step)
    lot, years = model.get("lot_size"), None
    try:
        years = years_to_expiry(date.fromisoformat(model["expiry"]), last.at)
    except (ValueError, TypeError):
        pass
    buyers = [r for r in rows if r["signal"].get("role") == "BUYER"]
    sellers = [r for r in rows if r["signal"].get("role") == "SELLER"]
    if buyers:
        r = max(buyers, key=lambda x: x["signal"]["tqs_score"])
        ce = r["signal"]["action"] == "BUY_CE"
        leg = r["call"] if ce else r["put"]
        base["best_buyer_trade"] = {
            "strike": r["strike"], "strike_label": f"{r['strike']:g} {'CE' if ce else 'PE'}", "option_type": "CE" if ce else "PE",
            "oi_formatted": leg["oi_formatted"], "oi_chg": leg["oi_chg"], "oi_chg_formatted": leg["oi_chg_formatted"],
            "option_ott_confirmed": bool(leg["opt_above_ott"]),
            "rule_match": "Option price above its OTT line (rule match, unvalidated; not a confirmation)",
            "ltp": leg["ltp"], "target1_price": r["signal"]["target_price"],
            "stop_loss_price": r["signal"]["stop_loss_price"], "tqs_score": r["signal"]["tqs_score"]}
    if sellers and lot and years:
        best = None
        for r in sorted(sellers, key=lambda x: -x["signal"]["tqs_score"]):
            ce = r["signal"]["action"] == "SELL_CE"
            leg = r["call"] if ce else r["put"]
            theta = sg.theta_per_day(spot, r["strike"], years, leg["iv"], ce)
            if theta is not None:
                best = {"strike": r["strike"], "strike_label": f"{r['strike']:g} {'CE' if ce else 'PE'}", "option_type": "CE" if ce else "PE",
                        "oi_formatted": leg["oi_formatted"], "oi_chg": leg["oi_chg"], "oi_chg_formatted": leg["oi_chg_formatted"],
                        "option_ott_confirmed": bool(leg["opt_above_ott"]),
                        "rule_match": "Option price above its OTT line (rule match, unvalidated; not a confirmation)",
                        "ltp": leg["ltp"],
                        "net_credit_inr": round(leg["ltp"] * lot, 2), "daily_theta_inr": round(theta * lot, 2),
                        "tqs_score": r["signal"]["tqs_score"]}
                break
        base["best_seller_trade"] = best
    picks = [t for t in (base["best_buyer_trade"], base["best_seller_trade"]) if t]
    if picks:
        top = max(picks, key=lambda t: t["tqs_score"])
        base["top_recommendation"] = {"role": "BUYER" if top is base["best_buyer_trade"] else "SELLER", "strike": top["strike_label"],
                                      "label": "Highest-scoring rule match (unvalidated; the score is uncalibrated, not a probability)"}
    return base


def install(app: FastAPI, model_for, cfg: dict) -> None:
    @app.get("/api/signals/atm-signals")
    async def atm_signals():
        models = await asyncio.gather(*[model_for(s, 2) for s in SYMBOLS])
        entries = [symbol_entry(m, cfg) for m in models]
        ok = [e for e in entries if e["status"] != "INSUFFICIENT_DATA"]
        return {"success": True, "data": entries, "provider": "KITE", "computed": True,
                "source": "KITE_LIVE" if any(e["source"] == "KITE_LIVE" for e in ok) else "KITE_CLOSED",
                "status": "OK" if len(ok) == len(entries) else "PARTIAL" if ok else "INSUFFICIENT_DATA",
                "timestamp": max((e["timestamp"] for e in ok if e.get("timestamp")), default=None),
                "definitions": "docs/OPERATIONS.md#insight-computed-analytics"}
