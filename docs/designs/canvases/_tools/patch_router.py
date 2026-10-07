from pathlib import Path
p = Path(r"C:\DONOTDELETE\MarketMind\mia\orchestrator\ideas\router.py")
t = p.read_text(encoding="utf-8")


def rep(old, new, count=1):
    global t
    assert t.count(old) == count, (t.count(old), old[:120])
    t = t.replace(old, new)


rep('''    async def personal_positions_today() -> tuple[dict | None, str | None]:
        """T-362 / D-006 ADVISORY guardrails only: the user's own positions (Tracker personal read, status=all),
        cached 30 s. Never used for a gate decision."""''', '''    async def personal_positions_today() -> tuple[dict | None, str | None]:
        """The user's own positions (Tracker personal read, status=all), cached 30 s: ADVISORY guardrails, the daily
        budget and the exposure facts (T-400). Never used for a gate decision."""''')
rep('''    async def _sizing_budget(risk: dict):
        """(risk_budget config, computed budget) for the information-only sizing block; None when unreadable."""
        try:
            from orchestrator import risk_budget as rb, risk_budget_router as rbr
            cfg = rb.load_config()
            equity, source, note = rb.resolve_equity(cfg)
            if equity is None:
                equity, source, note = rb.resolve_equity(cfg, await rbr._fetch(cfg))
            return cfg, rb.build_budget(cfg, risk, equity, source, note)
        except Exception:  # noqa: BLE001 - the cards load without it
            return None''', '''    async def _sizing_budget(risk: dict):
        """(risk_budget config, computed budget, daily budget block) for the information-only sizing block (T-400:
        1R from Kite start-of-day cash, 1R available from the daily budget); None when unreadable."""
        try:
            from orchestrator import risk_budget_router as rbr
            cfg, budget = await rbr.current_budget()
            body, why = await personal_positions_today()
            legs, reason = rbr.legs_from_tracker(body) if body is not None else (None, why)
            return cfg, budget, rbr.day_block(budget, legs, reason)
        except Exception:  # noqa: BLE001 - the cards load without it
            return None''')
rep('''                        sizing_budget = sizing_budget or await _sizing_budget(risk)   # T-323: display only, never decides
                        if sizing_budget:
                            from orchestrator import risk_budget as _rb
                            item["sizing"] = _rb.item_sizing(sizing_budget[1], sizing_budget[0], subject, item.get("backtest"))
                        guard_cfg = guard_cfg or guardrails.load()
                        if guard_cfg.get("enabled") is True:   # D-006: ADVISORY only, never part of the verdict
                            positions, why = await personal_positions_today()
                            item["guardrails"] = guardrails.evaluate(guard_cfg, positions, now or datetime.now(IST),
                                                                     _one_lot_risk(subject), why)''', '''                        sizing_budget = sizing_budget or await _sizing_budget(risk)   # T-323: display only, never decides
                        if sizing_budget:
                            from orchestrator import risk_budget as _rb
                            q = item.get("liquidity") if isinstance(item.get("liquidity"), dict) else {}
                            bid, ask = q.get("bid"), q.get("ask")
                            spread = (ask - bid) if all(isinstance(v, (int, float)) and not isinstance(v, bool)
                                                        for v in (bid, ask)) and ask >= bid > 0 else None
                            item["sizing"] = _rb.item_sizing(sizing_budget[1], sizing_budget[0], subject,
                                                             item.get("backtest"), daily=sizing_budget[2],
                                                             rr_basis=str((risk.get("entry") or {}).get("rr_basis")
                                                                          or "t1").lower(), spread=spread)
                            item["risk_day"] = sizing_budget[2]
                            await _attach_card_facts(item, subject, idea, sizing_budget, now)
                        guard_cfg = guard_cfg or guardrails.load()
                        if guard_cfg.get("enabled") is True:   # D-006: ADVISORY only, never part of the verdict
                            positions, why = await personal_positions_today()
                            item["guardrails"] = guardrails.evaluate(guard_cfg, positions, now or datetime.now(IST), why)''')
rep('''    def _one_lot_risk(subject: dict) -> float | None:
        """Rupees from entry to stop for one lot (advisory guardrails display); None when unknown."""
        contract = subject.get("contract") if isinstance(subject.get("contract"), dict) else {}
        entry, stop, lot = subject.get("entry"), subject.get("stop"), contract.get("lot_size")
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (entry, stop, lot)) or lot <= 0:
            return None
        return round(abs(entry - stop) * lot, 2)
''', '''    og_cache: dict[str, Any] = {"cfg": None}

    async def _attach_card_facts(item: dict, subject: dict, idea: dict | None, sizing_budget: tuple, now) -> None:
        """T-400.6-8: stop against volatility, option time facts and related positions (information only)."""
        from orchestrator import option_guide
        from orchestrator.ideas import card_risk
        try:
            og_cache["cfg"] = og_cache["cfg"] or option_guide.load_config()
            body, why = await personal_positions_today()
            open_items = None if body is None else [p for p in body.get("items") or []
                                                     if isinstance(p, dict) and p.get("status") == "OPEN"]
            facts = await card_risk.card_facts(service, subject=subject, idea=idea, budget=sizing_budget[1],
                                               cfg=sizing_budget[0], og_cfg=og_cache["cfg"], day=sizing_budget[2],
                                               positions=open_items, positions_reason=why,
                                               sizing=item.get("sizing"), now=now or datetime.now(IST))
            item.update(facts)
        except Exception:  # noqa: BLE001 - display only
            pass
''')
rep('''        # Limits the approval cards check against; read from risk.yaml, never duplicated in the dashboard.
        # T-362 / D-006: the rupee limits are the user's OPTIONAL ADVISORY guardrails (config/guardrails.yaml): null
        # while the guardrails are off; they never block (limits_enforcement says so).
        from orchestrator import guardrails
        guard = guardrails.load()
        on = guard.get("enabled") is True
        limits = {"max_daily_loss_rupees": guard.get("daily_loss_rupees") if on else None,
                  "max_risk_per_trade_rupees": guard.get("per_trade_loss_rupees") if on else None,
                  "limits_enforcement": "ADVISORY", "guardrails_enabled": on,''', '''        # Limits the approval cards check against; read from risk.yaml, never duplicated in the dashboard.
        # T-400: there is no rupee ceiling. The per-trade figure is the computed 1R (Kite start-of-day cash x your
        # risk_pct) and the daily one the computed daily budget; both ADVISORY (D-006), null when unknown.
        from orchestrator import guardrails, risk_budget_router
        guard = guardrails.load()
        on = guard.get("enabled") is True
        try:
            _, budget = await risk_budget_router.current_budget()
        except Exception:  # noqa: BLE001 - unknown stays unknown
            budget = {}
        limits = {"one_r_rupees": budget.get("one_r"), "daily_budget_rupees": budget.get("daily_budget_rupees"),
                  "risk_pct": budget.get("risk_pct"), "daily_limit_r": budget.get("daily_limit_r"),
                  "capital_source": budget.get("equity_source"), "unavailable": budget.get("unavailable") or {},
                  "limits_enforcement": "ADVISORY", "guardrails_enabled": on,''')
p.write_text(t, encoding="utf-8")
print("ok")
