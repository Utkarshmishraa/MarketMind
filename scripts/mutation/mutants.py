"""Mutant catalogue for Agent N. Paths relative to mia/ of the c2a4309 archive. idx = which occurrence (0-based) when the
pattern is not unique."""
RG = "orchestrator/ideas/risk_gate.py"
RK = "orchestrator/risk.py"
PK = "orchestrator/ideas/picks.py"
EE = "orchestrator/ideas/early_exit.py"
RU = "signal_engine/rules.py"
OC = "signal_engine/outcomes.py"
LQ = "orchestrator/ideas/liquidity.py"
RB = "orchestrator/risk_budget.py"
OG = "orchestrator/option_guide.py"
AB = "orchestrator/alert_budget.py"

# module -> regex that selects the test files that exercise it (the fairest "does the suite catch it" measure)
MODULE_TESTS = {
    "risk_gate": r"risk_gate|idea_gate",
    "risk": r"RiskEngine|orchestrator\.risk\b|from orchestrator import .*\brisk\b",
    "picks": r"ideas\.picks|ideas import .*picks|PicksStore",
    "early_exit": r"early_exit",
    "rules": r"signal_engine\.rules|from \.\.rules|import rules|\brules\b.*evaluate",
    "outcomes": r"signal_engine\.outcomes|signal_engine import outcomes|from \.\.outcomes|import outcomes",
    "liquidity": r"ideas\.liquidity|import liquidity|build_quote|option_quote",
    "risk_budget": r"risk_budget",
    "option_guide": r"option_guide",
    "alert_budget": r"alert_budget",
}


def M(id, module, file, old, new, desc, idx=None):
    return dict(id=id, module=module, file=file, old=old, new=new, desc=desc, idx=idx)


MUTANTS = [
    M("SANITY", "risk_gate", RG, "ok = rr >= limit", "ok = rr >= limit and False", "sanity: R:R gate never passes"),
    # ---- risk_gate.py
    M("G01", "risk_gate", RG, "ok = rr >= limit", "ok = rr > limit", "R:R boundary: equal to minimum now fails"),
    M("G02", "risk_gate", RG, "ok = risk <= limit", "ok = risk < limit", "per-trade risk boundary"),
    M("G03", "risk_gate", RG, "ok = risk <= remaining", "ok = risk < remaining", "daily-loss-remaining boundary"),
    M("G04", "risk_gate", RG, "remaining = round(limit - loss, 2)", "remaining = round(limit + loss, 2)", "daily loss added instead of subtracted"),
    M("G05", "risk_gate", RG, "ok = at.time() <= cutoff", "ok = at.time() < cutoff", "last-entry cut-off boundary"),
    M("G06", "risk_gate", RG, "ok = at >= opens", "ok = at > opens", "opening-window boundary"),
    M("G07", "risk_gate", RG, "ok = taken < limit", "ok = taken <= limit", "max trades per day off-by-one"),
    M("G08", "risk_gate", RG, "ok = since >= minutes", "ok = since > minutes", "cooldown boundary"),
    M("G09", "risk_gate", RG, "bid <= 0 or ask < bid:\n        return _check(\"bid_ask_spread\"", "ask < bid:\n        return _check(\"bid_ask_spread\"", "spread check accepts bid<=0"),
    M("G10", "risk_gate", RG, "spread = round((ask - bid) / ((ask + bid) / 2) * 100, 2)", "spread = round((ask - bid) / bid * 100, 2)", "spread over bid instead of mid"),
    M("G11", "risk_gate", RG, "ok = spread <= limit", "ok = spread < limit", "spread boundary"),
    M("G12", "risk_gate", RG, "ok = value >= limit", "ok = value > limit", "min volume/OI boundary"),
    M("G13", "risk_gate", RG, "chase = round((ltp - entry) / entry * 100, 2)", "chase = round((entry - ltp) / entry * 100, 2)", "premium chase direction flipped"),
    M("G14", "risk_gate", RG, "verdict = \"BLOCK\" if failed else \"UNAVAILABLE\" if missing else \"PASS\"", "verdict = \"UNAVAILABLE\" if missing else \"BLOCK\" if failed else \"PASS\"", "UNAVAILABLE outranks BLOCK"),
    M("G15", "risk_gate", RG, "banned = symbol in ban.get(\"symbols\", set())", "banned = False", "ban list never blocks"),
    M("G16", "risk_gate", RG, "if not ban or not ban.get(\"loaded\"):", "if not ban:", "ban list not-loaded treated as loaded (5 Oct incident)"),
    M("G17", "risk_gate", RG, "when.date() == at.date() and when < at", "when.date() == at.date() and when <= at", "same-instant event counted as earlier (_day_events)", 0),
    M("G18", "risk_gate", RG, "return round(abs(levels[0] - levels[1]) * lot * lots, 2)", "return round(abs(levels[0] - levels[1]) * lot, 2)", "lots multiplier dropped"),
    M("G19", "risk_gate", RG, "net += (event[\"price\"] - entry) * lot * lots", "net += (entry - event[\"price\"]) * lot * lots", "realised P&L sign flipped"),
    M("G20", "risk_gate", RG, "ok = chase <= limit", "ok = chase < limit", "premium chase boundary"),
    M("G21", "risk_gate", RG, "if entry is None or stop is None or entry == stop:", "if entry is None or stop is None:", "entry==stop no longer rejected"),
    # ---- risk.py
    M("R01", "risk", RK, "if self._stats.trades_taken >= max_trades:", "if self._stats.trades_taken > max_trades:", "max trades off-by-one"),
    M("R02", "risk", RK, "if self._stats.consecutive_losses >= max_consec:", "if self._stats.consecutive_losses > max_consec:", "consecutive-loss limit off-by-one"),
    M("R03", "risk", RK, "if self._stats.daily_loss_rupees >= float(max_rupees):", "if self._stats.daily_loss_rupees > float(max_rupees):", "daily loss limit boundary"),
    M("R04", "risk", RK, "if elapsed < cooldown:", "if elapsed <= cooldown:", "cooldown boundary"),
    M("R05", "risk", RK, "if ctx.bid_ask_spread_pct > max_spread:", "if ctx.bid_ask_spread_pct >= max_spread:", "spread boundary"),
    M("R06", "risk", RK, "if ctx.option_volume < min_vol:", "if ctx.option_volume <= min_vol:", "volume boundary"),
    M("R07", "risk", RK, "if ctx.option_oi < min_oi:", "if ctx.option_oi <= min_oi:", "OI boundary"),
    M("R08", "risk", RK, "if ctx.minutes_to_close < 15:", "if ctx.minutes_to_close < 5:", "last-15-minutes rule weakened"),
    M("R09", "risk", RK, "if levels_ok and not stop < premium < target:", "if levels_ok and not stop < premium:", "target ordering check dropped"),
    M("R10", "risk", RK, "elif m[\"value\"] < min_rr:", "elif m[\"value\"] <= min_rr:", "min R:R boundary"),
    M("R11", "risk", RK, "planned = (premium - stop) * quantity if levels_ok", "planned = (stop - premium) * quantity if levels_ok", "planned risk sign flipped"),
    M("R12", "risk", RK, "if planned > remaining:", "if planned >= remaining:", "daily remaining boundary"),
    M("R13", "risk", RK, "if now_ist > cutoff_dt:", "if now_ist >= cutoff_dt:", "last-entry cutoff boundary"),
    M("R14", "risk", RK, "if now_ist < avoid_until:", "if now_ist <= avoid_until:", "high-vol avoid window boundary"),
    M("R15", "risk", RK, "remaining = max_day - self._stats.daily_loss_rupees", "remaining = max_day + self._stats.daily_loss_rupees", "daily loss added to the remaining"),
    M("R16", "risk", RK, "if ctx.direction_strength == \"WEAK\":", "if ctx.direction_strength == \"WEAKX\":", "WEAK direction no longer blocks"),
    M("R17", "risk", RK, "planned > max_trade:\n            out.append((\"RISK_PER_TRADE_EXCEEDED\"", "planned >= max_trade:\n            out.append((\"RISK_PER_TRADE_EXCEEDED\"", "per-trade rupee boundary"),
    # ---- picks.py lifecycle
    M("P01", "picks", PK, "if s * (ltp - lv[\"stop\"]) <= 0:", "if s * (ltp - lv[\"stop\"]) < 0:", "PRE: stop touched exactly not invalid", 0),
    M("P02", "picks", PK, "if s * (ltp - lv[\"stop\"]) <= 0:", "if s * (ltp - lv[\"stop\"]) < 0:", "OPEN: stop touched exactly not a STOP", 1),
    M("P03", "picks", PK, "if s * (ltp - level) >= 0:", "if s * (ltp - level) > 0:", "trigger needs strictly beyond level"),
    M("P04", "picks", PK, "or s * (ltp - t) < 0:", "or s * (ltp - t) <= 0:", "target needs strictly beyond"),
    M("P05", "picks", PK, "return 1 if side == \"BUY\" else -1", "return 1 if side == \"SELL\" else -1", "BUY/SELL direction swapped"),
    M("P06", "picks", PK, "round(entry * (1 + side_sign(side) * buffer_pct / 100), 4)", "round(entry * (1 - side_sign(side) * buffer_pct / 100), 4)", "entry buffer applied the wrong way"),
    M("P07", "picks", PK, "/ atr > cfg[\"max_gap_atr\"]:", "/ atr >= cfg[\"max_gap_atr\"]:", "chase limit boundary"),
    M("P08", "picks", PK, "if already >= cfg[\"max_triggered\"]:", "if already > cfg[\"max_triggered\"]:", "max triggered picks off-by-one"),
    M("P09", "picks", PK, "if tnow >= cfg[\"last_entry\"]:", "if tnow > cfg[\"last_entry\"]:", "last-entry boundary"),
    M("P10", "picks", PK, "if closed is None or s * (closed - level) < 0:", "if closed is None:", "close-confirmation ignores direction"),
    M("P11", "picks", PK, "return round(abs(t1 - entry) / abs(entry - stop), 2)", "return round(abs(entry - stop) / abs(t1 - entry), 2)", "R:R inverted"),
    M("P12", "picks", PK, "if tnow >= cfg[\"session_end\"]:", "if tnow > cfg[\"session_end\"]:", "OPEN: session end boundary", 1),
    M("P13", "picks", PK, "side_sign(side) * (level - ltp)) / atr", "side_sign(side) * (ltp - level)) / atr", "distance-to-level sign flipped"),
    # ---- early_exit.py
    M("E01", "early_exit", EE, "if bar.ts + step <= now and", "if bar.ts <= now and", "forming (unfinished) bar treated as closed"),
    M("E02", "early_exit", EE, "if usign * (last.close - level) > 0:", "if usign * (last.close - level) >= 0:", "invalidation: close exactly on level"),
    M("E03", "early_exit", EE, "return round(trade[\"sign\"] * (price - trade[\"entry\"]) / trade[\"risk\"], 2)", "return round((price - trade[\"entry\"]) / trade[\"risk\"], 2)", "short trades: R sign lost"),
    M("E04", "early_exit", EE, "if trade[\"sign\"] * (price - trade[\"stop\"]) <= 0:", "if trade[\"sign\"] * (price - trade[\"stop\"]) < 0:", "price exactly at stop"),
    M("E05", "early_exit", EE, "if distance > risk * cfg[\"within_pct\"] / 100:", "if distance >= risk * cfg[\"within_pct\"] / 100:", "near-stop boundary"),
    M("E06", "early_exit", EE, "<= now < last_exit:", "<= now <= last_exit:", "time-stop window end inclusive"),
    M("E07", "early_exit", EE, "closes[i]) < 0 for i in range(k)):", "closes[i]) <= 0 for i in range(k)):", "flat close counted as adverse"),
    M("E08", "early_exit", EE, "if len(sess) < n + 1:", "if len(sess) < n:", "one bar short allowed", 0),
    M("E09", "early_exit", EE, "if len(sess) < cfg[\"min_bars\"]:", "if len(sess) <= cfg[\"min_bars\"]:", "min bars boundary"),
    M("E10", "early_exit", EE, "ranges[i + 1] > ranges[i]", "ranges[i + 1] >= ranges[i]", "range expansion not strict"),
    M("E11", "early_exit", EE, "b.volume > cfg[\"volume_ratio_min\"] * average", "b.volume >= cfg[\"volume_ratio_min\"] * average", "volume ratio boundary"),
    M("E12", "early_exit", EE, "short = (quantity is not None and quantity < 0)", "short = (quantity is not None and quantity > 0)", "position side inverted"),
    # ---- signal_engine/outcomes.py
    M("O01", "outcomes", OC, "if adverse >= 1.0:", "if adverse > 1.0:", "stop touched exactly not a stop"),
    M("O02", "outcomes", OC, "if adverse >= 1.0:", "if adverse >= 1.0 and not favour >= t1:", "stop-first tie rule dropped"),
    M("O03", "outcomes", OC, "adverse = ((entry - b.l) if long else (b.h - entry)) / risk", "adverse = ((entry - b.c) if long else (b.c - entry)) / risk", "stop uses close not low/high"),
    M("O04", "outcomes", OC, "favour = ((b.h - entry) if long else (entry - b.l)) / risk", "favour = ((b.c - entry) if long else (entry - b.c)) / risk", "target uses close not high/low"),
    M("O05", "outcomes", OC, "long = side == \"CE\"", "long = side == \"PE\"", "CE/PE direction swapped"),
    M("O06", "outcomes", OC, "entry_at <= to_ist(b.ts_open) < exit_at", "entry_at < to_ist(b.ts_open) < exit_at", "first bar at entry time dropped"),
    M("O07", "outcomes", OC, "if r1_m is None and favour >= t1:", "if r1_m is None and favour > t1:", "1R boundary"),
    M("O08", "outcomes", OC, "((last.c - entry) if long else (entry - last.c)) / risk", "((entry - last.c) if long else (last.c - entry)) / risk", "time-exit R sign flipped"),
    M("O09", "outcomes", OC, "to_ist(last.ts_open) + timedelta(minutes=1) >= exit_at", "to_ist(last.ts_open) >= exit_at", "incomplete session counted COMPLETE less/more"),
    M("O10", "outcomes", OC, "if side not in (\"CE\", \"PE\") or not risk > 0:", "if side not in (\"CE\", \"PE\") or risk < 0:", "zero risk accepted"),
    # ---- signal_engine/rules.py
    M("S01", "rules", RU, "ok = s * (b.c - e200) > 0", "ok = s * (b.c - e200) >= 0", "close==EMA200 passes"),
    M("S02", "rules", RU, "s * (rsi60 - lvl) > 0", "s * (rsi60 - lvl) >= 0", "RSI==level passes"),
    M("S03", "rules", RU, "<= t <= parse_hhmm(rules_cfg.window.end)", "<= t < parse_hhmm(rules_cfg.window.end)", "window end exclusive"),
    M("S04", "rules", RU, "b.v > ratio * ma", "b.v >= ratio * ma", "volume ratio boundary"),
    M("S05", "rules", RU, "a >= floor_,", "a > floor_,", "ATR floor boundary"),
    M("S06", "rules", RU, "ok = s * (prev_sn.rsi14 - cl) <= 0 and", "ok = s * (prev_sn.rsi14 - cl) < 0 and", "RSI cross prev-bar boundary"),
    M("S07", "rules", RU, "in_cd = cd_until is not None and ts < cd_until", "in_cd = cd_until is not None and ts <= cd_until", "cooldown boundary"),
    M("S08", "rules", RU, "return b.l <= sn.ema44 + tol and b.l >= sn.ema44 - pierce", "return b.l <= sn.ema44 + tol", "CE: pierce limit dropped"),
    M("S09", "rules", RU, "if s < 0 and rules_cfg.rsi.pe_zone_mirror:", "if s > 0 and rules_cfg.rsi.pe_zone_mirror:", "PE/CE RSI zone swapped"),
    M("S10", "rules", RU, "inval = min(highs_lows) if s > 0 else max(highs_lows)", "inval = max(highs_lows) if s > 0 else min(highs_lows)", "invalidation extreme swapped"),
    M("S11", "rules", RU, "pos >= bc.close_in_range_min", "pos > bc.close_in_range_min", "close-in-range boundary"),
    M("S12", "rules", RU, "body >= bc.body_atr_min * a", "body > bc.body_atr_min * a", "body/ATR boundary"),
    M("S13", "rules", RU, "s * (b.c - ctx.pdc) > 0", "s * (b.c - ctx.pdc) >= 0", "close==PDC passes"),
    M("S14", "rules", RU, "\"big_candle\", \"rsi_cross\", \"volume\", \"atr\"", "\"big_candle\", \"rsi_cross\", \"atr\"", "volume condition removed from trigger"),
    M("S15", "rules", RU, "return b.h >= sn.ema44 - tol and b.h <= sn.ema44 + pierce", "return b.h >= sn.ema44 - tol", "PE: pierce limit dropped"),
    # ---- liquidity.py
    M("L01", "liquidity", LQ, "if age > _env_float(\"IDEAS_QUOTE_MAX_AGE_SECONDS\", 60.0):", "if age >= _env_float(\"IDEAS_QUOTE_MAX_AGE_SECONDS\", 60.0):", "staleness boundary"),
    M("L02", "liquidity", LQ, "if age > _env_float(\"IDEAS_QUOTE_MAX_AGE_SECONDS\", 60.0):", "if False:", "stale chain accepted"),
    M("L03", "liquidity", LQ, "out[\"volume_lots\"] < lim[\"min_volume_lots\"]", "out[\"volume_lots\"] <= lim[\"min_volume_lots\"]", "volume boundary"),
    M("L04", "liquidity", LQ, "out[\"oi_lots\"] < lim[\"min_oi_lots\"]", "out[\"oi_lots\"] <= lim[\"min_oi_lots\"]", "OI boundary"),
    M("L05", "liquidity", LQ, "out[\"spread_pct\"] > lim[\"max_spread_pct\"]", "out[\"spread_pct\"] >= lim[\"max_spread_pct\"]", "spread boundary"),
    M("L06", "liquidity", LQ, "round(units_oi / lot, 2)", "round(units_oi, 2)", "T-345 regression: OI units not converted to lots"),
    M("L07", "liquidity", LQ, "bid <= 0 or ask < bid:\n        return no(", "ask < bid:\n        return no(", "zero bid accepted"),
    M("L08", "liquidity", LQ, "if chain.get(\"source\") not in _LIVE:", "if False:", "non-live chain source accepted"),
    # ---- risk_budget.py
    M("B01", "risk_budget", RB, "if not lo <= pct <= hi:", "if not lo < pct <= hi:", "risk pct lower bound exclusive"),
    M("B02", "risk_budget", RB, "by_risk = int(budget_rs // all_in)", "by_risk = round(budget_rs / all_in)", "lots rounded up instead of floored"),
    M("B03", "risk_budget", RB, "\"DOES_NOT_FIT\" if fit < 1", "\"DOES_NOT_FIT\" if fit < 0", "zero lots reported as FITS"),
    M("B04", "risk_budget", RB, "return round(1 / p_lb - 1, 4)", "return round(1 / p_lb, 4)", "break-even R:R off by one"),
    M("B05", "risk_budget", RB, "p_lb - (1 - p_lb) / reward_risk", "p_lb - (1 - p_lb) * reward_risk", "Kelly formula wrong"),
    M("B06", "risk_budget", RB, "daily = round(one_r * k, 2)", "daily = round(one_r + k, 2)", "daily limit = 1R + k"),
    M("B07", "risk_budget", RB, "eff_trade = min(", "eff_trade = max(", "effective per-trade ceiling uses max"),
    M("B08", "risk_budget", RB, "return max(0.0, (centre - margin) / d)", "return max(0.0, (centre + margin) / d)", "Wilson lower bound becomes upper"),
    # ---- option_guide.py
    M("G_OG1", "option_guide", OG, "return _cdf(d1) if side == \"CE\" else _cdf(d1) - 1.0", "return _cdf(d1) if side == \"PE\" else _cdf(d1) - 1.0", "CE/PE delta swapped"),
    M("OG02", "option_guide", OG, "risk_delta = abs(delta) * move * lot", "risk_delta = move * lot", "delta ignored in risk"),
    M("OG03", "option_guide", OG, "risk_reprice = max(0.0, ask - at_stop) * lot", "risk_reprice = max(0.0, leg[\"bid\"] - at_stop) * lot", "reprice risk from bid not ask"),
    M("OG04", "option_guide", OG, "base = max(risk_delta, risk_reprice)", "base = min(risk_delta, risk_reprice)", "conservative risk uses min"),
    M("OG05", "option_guide", OG, "if years <= 0 or vol <= 0:", "if years < 0 or vol <= 0:", "expiry-day price boundary"),
    M("OG06", "option_guide", OG, "bid is not None and ask is not None and bid > 0 and ask >= bid", "bid is not None and ask is not None and ask >= bid", "zero bid two-sided"),
    M("OG07", "option_guide", OG, "if abs(delta) < cfg[\"flags\"][\"delta_low\"]:", "if abs(delta) <= cfg[\"flags\"][\"delta_low\"]:", "delta flag boundary"),
    M("OG08", "option_guide", OG, "daily - max(0.0, realised_loss) - max(0.0, open_risk))", "daily - max(0.0, realised_loss))", "open risk ignored in remaining budget"),
    M("OG09", "option_guide", OG, "below = sum(1 for v in history if v <= current)", "below = sum(1 for v in history if v < current)", "IV percentile rank boundary"),
    M("OG10", "option_guide", OG, "rank >= cfg[\"flags\"][\"iv_percentile_high\"]", "rank > cfg[\"flags\"][\"iv_percentile_high\"]", "IV percentile flag boundary"),
    M("OG11", "option_guide", OG, "if not start <= event[\"date\"] <= end:", "if not start <= event[\"date\"] < end:", "event window end exclusive"),
    M("OG12", "option_guide", OG, "(leg[\"ask\"] - leg[\"bid\"]) / 2.0", "(leg[\"bid\"] - leg[\"ask\"]) / 2.0", "slippage bid/ask swapped"),
    # ---- alert_budget.py
    M("A01", "alert_budget", AB, "window[0] <= moment < window[1]", "window[0] <= moment <= window[1]", "quiet window end inclusive"),
    M("A02", "alert_budget", AB, "\"green\" if count <= cfg[\"green_max\"]", "\"green\" if count < cfg[\"green_max\"]", "green boundary"),
    M("A03", "alert_budget", AB, "if not cfg[\"green_max\"] < cfg[\"amber_max\"] <= cfg[\"flood_threshold\"]:", "if not cfg[\"green_max\"] <= cfg[\"amber_max\"] <= cfg[\"flood_threshold\"]:", "threshold validation weakened"),
    M("A04", "alert_budget", AB, "(at - group[\"last\"]).total_seconds() <= window", "(at - group[\"last\"]).total_seconds() < window", "grouping window boundary"),
    M("A05", "alert_budget", AB, "if (tier != CRITICAL and group and", "if (group and", "CRITICAL alerts may be grouped (hidden)"),
    M("A06", "alert_budget", AB, "while times[left] <= at - span:", "while times[left] < at - span:", "rolling window boundary"),
    M("A07", "alert_budget", AB, "return bool(event) and event not in cfg[\"entry_events\"]", "return bool(event) and event in cfg[\"entry_events\"]", "entry ideas treated as alerts"),
]

IND = "orchestrator/indicators.py"
CND = "orchestrator/candles.py"
MODULE_TESTS.update({"indicators": r"orchestrator\.indicators|orchestrator import indicators|compute_snapshot|run_analysis",
                     "candles": r"orchestrator\.candles|CandleManager|CandleBuffer"})
MUTANTS += [
    M("I01", "indicators", IND, "alpha = 2.0 / (period + 1)", "alpha = 2.0 / period", "EMA smoothing factor wrong (ema)", 0),
    M("I02", "indicators", IND, "seed = sum(closes[:period]) / period", "seed = closes[0]", "EMA series seeded with first close (C-MED class)"),
    M("I03", "indicators", IND, "sum(((c.high + c.low + c.close) / 3.0) * c.volume for c in candles)", "sum(c.close * c.volume for c in candles)", "VWAP uses close not typical price", 0),
    M("I04", "indicators", IND, "if total_vol == 0:\n        return None", "if total_vol < 0:\n        return None", "VWAP: zero volume no longer returns None (A-001 class)"),
    M("I05", "indicators", IND, "if len(candles) < period:\n        return None\n    closes", "if len(candles) < period - 1:\n        return None\n    closes", "EMA warm-up gate weakened"),
    M("I06", "indicators", IND, "abs(candles[i].low - prev_c),", "abs(candles[i].high - prev_c),", "true range ignores the low gap"),
    M("I07", "indicators", IND, "current = (current * (period - 1) + tr) / period", "current = (current * period + tr) / (period + 1)", "ATR smoothing wrong (atr)", 0),
    M("K01", "candles", CND, "MAX_SIZE = 300", "MAX_SIZE = 100", "candle buffer shrunk from 300 to 100 (EMA200 window class C-001)"),
    M("K02", "candles", CND, "is_closed=close_time_utc <= now,", "is_closed=True,", "forming candle flagged closed (F-002 class)"),
    M("K03", "candles", CND, "confirmed = [c for c in self._sorted() if c.is_closed]\n        return confirmed[-n:]", "confirmed = [c for c in self._sorted()]\n        return confirmed[-n:]", "closed() returns the forming candle too (F-002 class)"),
]

# stage 1: only the module's own test files (what the author wrote for it); stage 2 (STAGE=2) = every test file referencing it
OWNER = {
    "risk_gate": ["orchestrator/tests/test_idea_risk_gate.py"],
    "risk": ["orchestrator/tests/test_risk_entry_evidence.py", "orchestrator/tests/test_stock_risk.py",
             "orchestrator/tests/test_t220_index_risk.py", "orchestrator/tests/test_risk_today.py",
             "orchestrator/tests/test_daily_risk_state.py"],
    "picks": ["orchestrator/tests/test_picks.py"],
    "early_exit": ["orchestrator/tests/test_early_exit.py"],
    "rules": ["signal_engine/tests/test_rules.py"],
    "outcomes": ["signal_engine/tests/test_outcomes.py"],
    "liquidity": ["orchestrator/tests/test_liquidity_quote.py"],
    "risk_budget": ["orchestrator/tests/test_risk_budget.py"],
    "option_guide": ["orchestrator/tests/test_option_guide.py"],
    "alert_budget": ["orchestrator/tests/test_alert_budget.py"],
}
OWNER.update({"indicators": ["signal_engine/tests/test_indicators.py", "orchestrator/tests/test_review_regressions.py"],
              "candles": ["orchestrator/tests/test_review_regressions.py", "orchestrator/tests/test_day_replay.py"]})

PL = "orchestrator/pipeline.py"
MODULE_TESTS["pipeline"] = r"orchestrator\.pipeline|run_analysis|units_to_lots"
OWNER["pipeline"] = ["orchestrator/tests/test_review_regressions.py", "orchestrator/tests/test_risk_entry_evidence.py",
                     "orchestrator/tests/test_contract_facts_refresh.py", "orchestrator/tests/test_credential_refresh.py"]
MUTANTS += [
    M("PL1", "pipeline", PL, "option_oi, option_volume = units_to_lots(metrics['open_interest'], facts.lot_size), units_to_lots(metrics['volume'], facts.lot_size)",
      "option_oi, option_volume = metrics['open_interest'], metrics['volume']", "T-345 regression: call site feeds UNITS to the lot-denominated risk limits"),
    M("PL2", "pipeline", PL, 'closed = candle_manager.latest_closed("5m", 300)', 'closed = candle_manager.buffer("5m").latest(300)',
      "pipeline indicators use the forming candle (F-002 class)"),
    M("PL3", "pipeline", PL, "session_candles = [c for c in closed if c.open_time >= session_open_utc]", "session_candles = [c for c in closed]",
      "VWAP over all history instead of today's session"),
]

RT = "orchestrator/ideas/router.py"
MODULE_TESTS["router"] = r"ideas\.router|build_router|/approve"
OWNER["router"] = ["orchestrator/tests/test_liquidity_quote.py", "orchestrator/tests/test_idea_risk_gate.py",
                   "orchestrator/tests/test_t335_invalid_levels.py"]
MUTANTS += [
    M("RT1", "router", RT, "            if blocked:   # T-278/T-318", "            if False:   # T-278/T-318", "approval ignores the liquidity block"),
    M("RT2", "router", RT, "if len(reason) < minimum:", "if len(reason) <= minimum:", "override-reason minimum length boundary"),
    M("RT3", "router", RT, "if verdict.get(\"verdict\") == \"BLOCK\":", "if verdict.get(\"verdict\") == \"BLOCKX\":", "risk-gate BLOCK no longer needs an override in enforce mode"),
    M("RT4", "router", RT, "if \"INVALID_LEVELS\" in (annotated[0].get(\"blocked_by\") or []):", "if False:", "approval of incoherent levels allowed"),
]

RR = "orchestrator/reward_risk.py"
IS = "insight_data/signals.py"
MODULE_TESTS["reward_risk"] = r"reward_risk|rr_basis"
OWNER["reward_risk"] = ["orchestrator/tests/test_t220_index_risk.py", "orchestrator/tests/test_idea_risk_gate.py"]
MODULE_TESTS["insight_signals"] = r"insight_data|signals"
OWNER["insight_signals"] = ["insight_data/tests/test_signals.py", "insight_data/tests/test_history_views.py", "insight_data/tests/test_insight_data.py"]
MUTANTS += [
    M("RR1", "reward_risk", RR, 'or "t1").lower()', 'or "t2").lower()', "default R:R basis t1 -> t2"),
    M("RR2", "reward_risk", RR, "if len(rs) > 1 and rs[1] is not None:", "if len(rs) > 2 and rs[1] is not None:", "t2 basis ignores T2 when only two targets"),
    M("RR3", "reward_risk", RR, "value, used = round(sum(r for _, r in avail) / len(avail), 2), \"blended\"", "value, used = round(max(r for _, r in avail), 2), \"blended\"", "blended R:R uses max instead of mean"),
    M("RR4", "reward_risk", RR, "value, used = rs[0], \"T1\"", "value, used = rs[-1], \"T1\"", "t1 basis reads the last target"),
    M("RR5", "reward_risk", RR, "risk = abs(entry - stop)\n    out = []", "risk = abs(entry - stop) / 2\n    out = []", "R:R computed on half the risk"),
    M("IS1", "insight_signals", IS, "direction = READING[(side, c[\"buildup\"])][0]", "direction = -READING[(side, c[\"buildup\"])][0]", "build-up flow: every leg's direction flipped (D-001 class)"),
    M("IS2", "insight_signals", IS, "inr = abs(c[\"oi_chg\"]) * c[\"ltp\"]", "inr = abs(c[\"oi_chg\"])", "build-up flow weighted by OI only (premium ignored)"),
    M("IS3", "insight_signals", IS, "flow_dom = (flows[\"bullish_inr\"] - flows[\"bearish_inr\"]) / flow_total", "flow_dom = (flows[\"bearish_inr\"] - flows[\"bullish_inr\"]) / flow_total", "flow dominance sign flipped"),
    M("IS4", "insight_signals", IS, "{\"BULLISH\": -1, \"BEARISH\": 1, \"NEUTRAL\": 0}.get(atm_pe.get(\"state\"))", "{\"BULLISH\": 1, \"BEARISH\": -1, \"NEUTRAL\": 0}.get(atm_pe.get(\"state\"))", "ATM PE vote un-inverted"),
    M("IS5", "insight_signals", IS, "\"BULLISH\" if score >= gband[\"bullish_at_least\"]", "\"BULLISH\" if score > gband[\"bullish_at_least\"]", "direction band boundary"),
]
