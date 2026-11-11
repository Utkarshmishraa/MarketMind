"""Scenario report tables (MM-MVP-025). SIMULATED.

Every table splits one set of simulated trades by one key - NIFTY's regime at the trigger, the execution model
(scenario), the instrument (index or stock option), the sector, the expiry (weekly or monthly, and which), the time of
day of the alert - and shows the outcome classes apart, the result after costs and the one drawdown
(research.metrics). Experimental and owner-approved strategies are never pooled in one row (``maturity``), and capped
and uncapped portfolio results are shown in separate tables by the caller.
"""
from __future__ import annotations

import re

from backtest.research import execution, metrics

INDEX_ROOTS = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX", "BANKEX", "NIFTYNXT50")
TIME_BANDS = ((555, 600, "09:15-10:00"), (600, 690, "10:00-11:30"), (690, 810, "11:30-13:30"),
              (810, 900, "13:30-15:00"), (900, 931, "15:00-15:30"))
_MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
_WEEK_MONTH = {**{str(i): i for i in range(1, 10)}, "O": 10, "N": 11, "D": 12}


def instrument(t: dict) -> str:
    return "index option" if str(t.get("symbol") or "").upper() in INDEX_ROOTS else "stock option"


def expiry(t: dict) -> str:
    """'monthly 26NOV' or 'weekly 2026-11-11' from the NSE tradingsymbol; 'unknown' when it does not parse."""
    contract, symbol = str(t.get("contract") or ""), str(t.get("symbol") or "")
    rest = contract[len(symbol):] if contract.startswith(symbol) else contract
    m = re.match(r"(\d{2})([A-Z]{3})\d", rest)
    if m and m.group(2) in _MONTHS:
        return f"monthly {m.group(1)}{m.group(2)}"
    w = re.match(r"(\d{2})([1-9OND])(\d{2})\d", rest)
    if w:
        return f"weekly 20{w.group(1)}-{_WEEK_MONTH[w.group(2)]:02d}-{w.group(3)}"
    return "unknown"


def expiry_kind(t: dict) -> str:
    return expiry(t).split(" ")[0]


def time_of_day(t: dict) -> str:
    stamp = str(t.get("fired_at") or t.get("bar_close_at") or "")
    try:
        minute = int(stamp[11:13]) * 60 + int(stamp[14:16])
    except ValueError:
        return "unknown"
    return next((name for lo, hi, name in TIME_BANDS if lo <= minute < hi), "unknown")


KEYS = {"regime": lambda t: t.get("regime") or "unknown", "instrument": instrument,
        "sector": lambda t: t.get("sector") or "unknown", "expiry": expiry_kind, "expiry contract month / week": expiry,
        "time of day": time_of_day, "maturity": lambda t: t.get("maturity") or "EXPERIMENTAL",
        "family": lambda t: t.get("family") or "unknown"}

HEAD = ("| {key} | Alerts | Target | Stop | Time + | Time - | Near flat | No data | ₹ after costs | ₹ a trade | "
        "Win (net > 0) | Max drawdown ₹ |\n|---|---|---|---|---|---|---|---|---|---|---|---|")


def _rs(v) -> str:
    return "-" if v is None else f"{v:,.0f}"


def row(name: str, trades: list[dict], days: list[str]) -> str:
    c = execution.classify_counts(trades)
    s = metrics.summary(trades, days)
    win = "-" if s["win"] is None else f"{s['win'] * 100:.0f} %"
    return (f"| {name} | {c['alerts']} | {c[execution.TARGET]} | {c[execution.STOP]} | {c[execution.TIME_POS]} | "
            f"{c[execution.TIME_NEG]} | {c[execution.TIME_FLAT]} | {c[execution.UNAVAILABLE]} | {_rs(s['total'])} | "
            f"{_rs(s['per_trade'])} | {win} | {_rs(s['max_dd'])} |")


def table(trades: list[dict], days: list[str], key: str) -> list[str]:
    fn = KEYS[key]
    groups: dict[str, list] = {}
    for t in trades:
        groups.setdefault(fn(t), []).append(t)
    ordered = sorted(groups.items(), key=lambda kv: -sum(x["net"] or 0 for x in kv[1]))
    return [HEAD.format(key=key[0].upper() + key[1:]), *[row(g, v, days) for g, v in ordered], ""]


def bootstrap_line(name: str, trades: list[dict], days: list[str]) -> str:
    b = metrics.bootstrap(trades, days)
    if not b["days"]:
        return f"| {name} | - | - | - | - |"
    return (f"| {name} | {_rs(b['total'])} | {_rs(b['total_lo'])} to {_rs(b['total_hi'])} | {_rs(b['day_mean'])} "
            f"({_rs(b['day_lo'])} to {_rs(b['day_hi'])}) | {b['p_positive'] * 100:.0f} % |")


BOOT_HEAD = ("| Set | ₹ total | 95 % interval (whole sessions resampled) | ₹ a day (interval) | Resamples above 0 |\n"
             "|---|---|---|---|---|")


def concentration_lines(trades: list[dict]) -> list[str]:
    out = ["| By | Groups | ₹ total | ₹ from the 5 best | Share | ₹ without them | The 5 best |", "|---|---|---|---|---|---|---|"]
    for name, key in (("day", "session"), ("stock / index", "symbol"), ("sector", KEYS["sector"]),
                      ("expiry", KEYS["expiry contract month / week"])):
        c = metrics.concentration(trades, key)
        share = "-" if c["share"] is None else f"{c['share'] * 100:.0f} %"
        best = ", ".join(f"{g} {_rs(v)}" for g, v in c["top"])
        out.append(f"| {name} | {c['groups']} | {_rs(c['total'])} | {_rs(c['top_sum'])} | {share} | "
                   f"{_rs(c['without_top'])} | {best} |")
    return out + [""]
