import sys
sys.path.insert(0, r"C:\DONOTDELETE\MarketMind\mia")
from datetime import datetime, date
from orchestrator import option_guide as og
IST = og.IST
cfg = og.load_config()
print("rate", cfg["model"]["risk_free_rate"])
now = datetime(2026, 10, 13, 14, 5, tzinfo=IST)
f = og.time_facts(expiry=date(2026, 10, 13), now=now, cfg=cfg, product="MIS", strike=25000, side="CE", spot=25000, iv_pct=12, lot=65, one_r=3000)
print({k: f[k] for k in ("expires_today", "minutes_to_plan_exit", "minutes_to_mis_square_off", "minutes_to_fo_close", "theta_to_plan_exit_rupees_per_lot", "theta_to_plan_exit_rupees_per_lot_calendar", "theta_to_plan_exit_r", "model_premium_now", "unavailable")})
now = datetime(2026, 10, 7, 14, 5, tzinfo=IST)
f = og.time_facts(expiry=date(2026, 10, 13), now=now, cfg=cfg, product="NRML", strike=25000, side="CE", spot=25000, iv_pct=12, lot=65, one_r=3000)
print({k: f[k] for k in ("dte_calendar", "dte_trading", "theta_per_day_points", "theta_to_plan_exit_rupees_per_lot", "theta_to_plan_exit_rupees_per_lot_calendar", "model_premium_now", "mis_note")})
