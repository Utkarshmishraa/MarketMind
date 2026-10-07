from pathlib import Path
p = Path(r"C:\DONOTDELETE\MarketMind\mia\orchestrator\guardrails.py")
t = p.read_text(encoding="utf-8")


def rep(old, new):
    global t
    assert old in t, old[:100]
    t = t.replace(old, new)


rep('''The system creates alerts and tracks the user's trades; how many trades the user takes does not matter to it. The
user's personal limits (loss per trade, loss per day, trades per day, cooldown after a loss) are therefore never a
gate.''', '''The system creates alerts and tracks the user's trades; how many trades the user takes does not matter to it. The
user's personal limits (trades per day, cooldown after a loss) are therefore never a gate. T-400 (8 Oct 2026): the
per-trade and daily RUPEE rows are removed with the 1,500 / 2,500 test values; the per-trade figure is the computed 1R
and the daily figure the computed daily budget (orchestrator/risk_budget.py, orchestrator/daily_budget.py).''')
rep('''def evaluate(cfg: dict, positions: dict | None, now: datetime, card_one_lot_risk: float | None = None,
             source_reason: str | None = None) -> dict:
    """The advisory block for one card. `positions` = the Tracker /api/tracker/personal/positions?status=all body
    (None when it could not be read, with `source_reason`)."""''', '''def evaluate(cfg: dict, positions: dict | None, now: datetime, source_reason: str | None = None) -> dict:
    """The advisory block for one card. `positions` = the Tracker /api/tracker/personal/positions?status=all body
    (None when it could not be read, with `source_reason`)."""''')
rep('''    per_trade, daily = _limit(cfg, "per_trade_loss_rupees"), _limit(cfg, "daily_loss_rupees")
    trades_max, cooldown = _limit(cfg, "trades_per_day"), _limit(cfg, "cooldown_after_loss_minutes")
    checks = []
    if card_one_lot_risk is not None and per_trade is not None:
        over = card_one_lot_risk > per_trade
        checks.append(_row("card_risk", "This card, one lot", WARN if over else OK, round(card_one_lot_risk, 2), per_trade,
                           f"Rs {card_one_lot_risk:,.0f} to the stop for one lot "
                           f"{'is above' if over else 'is within'} your Rs {per_trade:,.0f} per-trade guardrail"))
    if not isinstance(positions, dict):
        why = source_reason or "your tracked trades could not be read"
        for name, label, limit in (("daily_loss", "Loss today", daily), ("trades_today", "Trades today", trades_max),
                                   ("trade_loss", "Largest loss on one trade today", per_trade),
                                   ("cooldown", "Since your last losing trade", cooldown)):''', '''    trades_max, cooldown = _limit(cfg, "trades_per_day"), _limit(cfg, "cooldown_after_loss_minutes")
    checks = []
    if not isinstance(positions, dict):
        why = source_reason or "your tracked trades could not be read"
        for name, label, limit in (("trades_today", "Trades today", trades_max),
                                   ("cooldown", "Since your last losing trade", cooldown)):''')
rep('''    if daily is not None:
        realised = _num(day.get("realised"))
        if realised is None:
            checks.append(_row("daily_loss", "Loss today", UNKNOWN, None, daily, "unknown: a closed leg has no realised figure"))
        else:
            loss = max(0.0, -realised)
            hit = loss >= daily
            checks.append(_row("daily_loss", "Loss today", WARN if hit else OK, round(loss, 2), daily,
                               f"realised loss today Rs {loss:,.0f} {'has reached' if hit else 'is below'} your Rs {daily:,.0f} daily guardrail"))
''', '')
rep('''    if per_trade is not None:
        losses = [-_num(i.get("realised")) for i in closed_today if _num(i.get("realised")) is not None and i["realised"] < 0]
        worst = max(losses, default=0.0)
        hit = worst > per_trade
        checks.append(_row("trade_loss", "Largest loss on one trade today", WARN if hit else OK, round(worst, 2), per_trade,
                           f"largest single-trade loss today Rs {worst:,.0f} {'is above' if hit else 'is within'} your Rs {per_trade:,.0f} guardrail"))
''', '')
p.write_text(t, encoding="utf-8")
print("ok")
