from pathlib import Path
p = Path(r"C:\DONOTDELETE\MarketMind\scripts\settings_overview.py")
t = p.read_text(encoding="utf-8")


def rep(old, new, count=1):
    global t
    assert t.count(old) == count, (t.count(old), old[:120])
    t = t.replace(old, new)


rep('''LABELS = {"per_trade_loss": "Most one trade may lose", "daily_loss": "Most you may lose in a day", "max_trades": "Trades per day",''',
    '''LABELS = {"one_r": "1R (risk per trade)", "daily_budget": "Daily loss budget", "capital_base": "Capital base",
          "max_trades": "Trades per day",''')
rep('''def glance_text(data: dict | None = None) -> str:
    """The "Your limits at a glance" block (plain text, a few lines)."""
    data = data or overview()
    lines = ["  YOUR LIMITS AT A GLANCE (read-only; change them through the validated route, see `marketmind settings`)"]
    for g in data.get("glance", []):
        unit = f" {g['unit']}" if g.get("unit") and g["unit"] not in ("mode", "yes/no", "IST HH:MM", "block") else ""
        value = g["value"]
        lines.append(f"    {LABELS.get(g['tag'], g['label']):<28} {value}{unit if value not in ('not set',) else ''}")''',
    '''def _rupees(value: float) -> str:
    whole, _, frac = f"{abs(value):.2f}".partition(".")
    if len(whole) > 3:
        head, tail, groups = whole[:-3], whole[-3:], []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        whole = ",".join(([head] if head else []) + groups + [tail])
    return f"Rs {whole}.{frac}"


def live_budget(now=None) -> dict | None:
    """T-400: today's computed risk budget from the stored Kite start-of-day cash (the Orchestrator's capital snapshot,
    read through Repository.connect). None when no Orchestrator database exists here. Never calls Kite."""
    from datetime import datetime, timezone
    path = Path(os.getenv("ORCHESTRATOR_DB_PATH", "").strip() or data_dir() / "orchestrator.sqlite3")
    if not path.is_file():
        return None
    try:
        from orchestrator import capital_snapshot, risk_budget
        from orchestrator.storage import Repository
        capital_snapshot.bind(Repository(path))
        cfg = risk_budget.load_config()
        cap = capital_snapshot.capital(cfg, None, "Kite margins not read yet", now or datetime.now(timezone.utc))
        return risk_budget.build_budget(cfg, cap, "Kite margins not read yet")
    except Exception:  # noqa: BLE001 - the Morning Check must never fail on this block
        return None


def live_line(tag: str, budget: dict | None) -> str | None:
    """The live 1R / daily budget / capital base line (design 8: "your setting: X (recommended Y-Z)")."""
    if tag not in ("one_r", "daily_budget", "capital_base"):
        return None
    b = budget or {}
    why = (b.get("unavailable") or {}).get("base") or "Kite margins not read yet"
    setting = b.get("your_setting") or {}
    base, as_of = b.get("equity"), str(b.get("equity_as_of") or "")[11:16]
    if tag == "one_r":
        if b.get("one_r") is None:
            return f"UNAVAILABLE: {(b.get('unavailable') or {}).get('one_r') or why} ({setting.get('risk_pct') or 'risk_pct'})"
        return (f"{_rupees(b['one_r'])} = {setting.get('risk_pct')} of Kite start-of-day cash {_rupees(base)}"
                + (f" ({as_of})" if as_of else ""))
    if tag == "daily_budget":
        if b.get("daily_budget_rupees") is None:
            return f"UNAVAILABLE: {(b.get('unavailable') or {}).get('daily_budget_rupees') or why}"
        return (f"{_rupees(b['daily_budget_rupees'])} = {setting.get('daily_limit_r')}; "
                f"{setting.get('daily_budget_pct_of_base') or ''}").rstrip("; ")
    if base is None:
        return f"UNAVAILABLE: {why}"
    return f"{_rupees(base)} ({b.get('equity_source')}, first read {as_of or 'today'})"


def glance_text(data: dict | None = None, budget: dict | None = None) -> str:
    """The "Your limits at a glance" block (plain text, a few lines). 1R, the daily budget and the capital base are
    the live computed figures (T-400), or "UNAVAILABLE: Kite margins not read yet"; never a typed rupee number."""
    data = data or overview()
    budget = budget if budget is not None else live_budget()
    lines = ["  YOUR LIMITS AT A GLANCE (read-only; change them through the validated route, see `marketmind settings`)"]
    for g in data.get("glance", []):
        unit = f" {g['unit']}" if g.get("unit") and g["unit"] not in ("mode", "yes/no", "IST HH:MM", "block") else ""
        value = g["value"]
        live = live_line(g["tag"], budget)
        if live is not None:
            lines.append(f"    {LABELS.get(g['tag'], g['label']):<28} {live}")
            continue
        lines.append(f"    {LABELS.get(g['tag'], g['label']):<28} {value}{unit if value not in ('not set',) else ''}")''')
p.write_text(t, encoding="utf-8")
print("ok")
