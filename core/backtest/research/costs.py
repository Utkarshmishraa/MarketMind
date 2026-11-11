"""The backtest-side reader of config/costs.yaml (MM-MVP-024): the fee schedule of a trade date and where every rate of
it comes from. SIMULATED research use only.

The rates and the arithmetic stay where they are: ``option_charges.load_costs`` is the one reader of the file,
``option_charges.schedule_for`` picks the dated schedule (T-1157 / T-2496) and ``option_charges.round_trip`` is the one
charges formula (guard ideas/tests/test_t955_option_charges.py). This module adds only the provenance a report needs:
each of the seven parts (brokerage, STT, exchange charge, IPFT, SEBI fee, stamp duty, GST) with its value on that date,
its primary source (URL, title, retrieved date: NSE / SEBI / exchange / broker documents, D-004) and VALIDATED, or
UNVALIDATED with the reason when no primary source was read for it.

The current schedule's sources are cited in costs.yaml's header comments (read 9 Oct 2026, T-295); they are restated
here as data, and backtest/tests/test_mvp_research.py checks every URL below is still cited in costs.yaml, so the two
cannot drift apart silently. Earlier windows carry their own ``sources`` and ``unvalidated`` lists in the file.
"""
from __future__ import annotations

from datetime import date

PARTS = ("brokerage", "stt", "exchange", "ipft", "sebi", "stamp_duty", "gst")
VALIDATED, UNVALIDATED = "VALIDATED", "UNVALIDATED"

_Z = {"url": "https://zerodha.com/charges", "title": "Zerodha charges (broker tariff; the page carries no date)",
      "retrieved": "2026-10-09"}
_NTX = {"url": "https://nsearchives.nseindia.com/content/circulars/FA73061.pdf",
        "title": "NSE/FA/73061 (27 Feb 2026): transaction charges and IPFT from 1 Mar 2026", "retrieved": "2026-10-09"}
_STT = {"url": "https://nsearchives.nseindia.com/content/circulars/FATAX73524.pdf",
        "title": "NSE/FATAX/73524 (31 Mar 2026): STT under the Finance Act 2026 from 1 Apr 2026",
        "retrieved": "2026-10-09"}
_BSE = {"url": "https://www.bseindia.com/markets/MarketInfo/DispNewNoticesCirculars.aspx?page=20240927-37",
        "title": "BSE notice 20240927-37 (27 Sep 2024): equity derivative transaction charges from 1 Oct 2024",
        "retrieved": "2026-10-09"}
_STAMP = {"url": "https://www.nseindia.com/static/invest/first-time-investor-stamp-duty-charges-taxes",
          "title": "NSE: stamp duty charges (buyer pays; options 0.003 %)", "retrieved": "2026-10-09"}
_SEBI = {"url": "https://www.sebi.gov.in/acts/stockreg1.pdf",
         "title": "SEBI (Stock Brokers) Regulations, Schedule III: turnover fee Rs 10 per crore", "retrieved": "2026-10-09"}

# The current schedule (costs.yaml top-level rates): sources per part. GST is the one part read from the broker page
# only (costs.yaml: "GST 18 % and its base ... [Z] only (broker tariff) - not re-checked at CBIC"): a tax rate needs
# the tax authority's own text, so it is UNVALIDATED until someone reads it there.
CURRENT_SOURCES: dict[str, dict] = {
    "brokerage": {"status": VALIDATED, "sources": [_Z]},
    "stt": {"status": VALIDATED, "sources": [_STT]},
    "exchange": {"status": VALIDATED, "sources": [_NTX, _BSE]},
    "ipft": {"status": VALIDATED, "sources": [_NTX, _Z]},
    "sebi": {"status": VALIDATED, "sources": [_SEBI]},
    "stamp_duty": {"status": VALIDATED, "sources": [_STAMP]},
    "gst": {"status": UNVALIDATED, "sources": [_Z],
            "reason": "rate and base read on the broker's tariff page only; not re-checked at CBIC"},
}

# costs.yaml ``unvalidated`` names -> the part they belong to (stt.exercised_pct_of_intrinsic is not charged: a long
# option here is always sold before expiry, never exercised)
_UNVALIDATED_PART = {"brokerage": "brokerage", "stamp_duty": "stamp_duty", "gst": "gst", "sebi": "sebi",
                     "exchange.ipft_rupees_per_crore": "ipft", "ipft": "ipft", "stt": "stt", "exchange": "exchange"}
_OVERRIDE_PART = {"stt": ("stt",), "exchange": ("exchange", "ipft"), "sebi": ("sebi",), "stamp_duty": ("stamp_duty",),
                  "gst": ("gst",), "brokerage": ("brokerage",)}


def load(path=None) -> dict:
    """config/costs.yaml through the one reader (option_charges.load_costs)."""
    from option_charges import load_costs
    return load_costs(path)


def dated(day: date | str, costs: dict | None = None) -> tuple[dict, dict]:
    """(the costs to price a trade of ``day`` with, {"id", "basis"}) from option_charges.schedule_for: DATED inside a
    documented window, SCENARIO_CURRENT_FEES before the first one (never shown as historical)."""
    from option_charges import schedule_for
    costs = load() if costs is None else costs
    day = date.fromisoformat(day) if isinstance(day, str) else day
    return schedule_for(costs, day)


CRORE = 1e7


def _values(costs: dict) -> dict:
    """Each part's rate, read back from the one formula (option_charges.charges on one crore of premium per side), so
    no rate is read here (guard: ideas/tests/test_t955_option_charges.py)."""
    from option_charges import charges
    buy, sell, one = charges(CRORE, 0.0, costs, 0), charges(0.0, CRORE, costs, 0), charges(0.0, 0.0, costs, 1)
    if None in (buy, sell, one):
        return {p: None for p in PARTS}
    base = buy["brokerage"] + buy["exchange"] + buy["sebi"] + buy["ipft"]
    return {"brokerage": one["brokerage"], "stt": round(sell["stt"] / CRORE * 100, 6),
            "exchange": round(buy["exchange"] / CRORE * 100, 6), "ipft": buy["ipft"], "sebi": buy["sebi"],
            "stamp_duty": round(buy["stamp_duty"] / CRORE * 100, 6),
            "gst": round(buy["gst"] / base * 100, 4) if base else None}


UNITS = {"brokerage": "Rs per executed order", "stt": "% of sell premium", "exchange": "% of premium, each side (NSE)",
         "ipft": "Rs per crore of premium", "sebi": "Rs per crore of premium", "stamp_duty": "% of buy premium",
         "gst": "% of brokerage + exchange + SEBI + IPFT"}


def provenance(day: date | str, costs: dict | None = None) -> dict:
    """The schedule of ``day`` part by part: {"schedule", "basis", "as_of", "config_version", "parts": [{part, value,
    unit, status, sources, reason?}]}. A window's overridden part is VALIDATED by the window's own sources; a part the
    window lists as unvalidated is UNVALIDATED (it keeps today's value); any other part keeps today's value and source."""
    costs = load() if costs is None else costs
    priced, meta = dated(day, costs)
    day_s = day.isoformat() if isinstance(day, date) else str(day)
    window = next((h for h in ((costs.get("schedules") or {}).get("history") or [])
                   if h.get("id") == meta.get("id")), None)
    values = _values(priced)
    parts = []
    for part in PARTS:
        row = {"part": part, "value": values[part], "unit": UNITS[part], **CURRENT_SOURCES[part]}
        if window is not None:
            unval = {_UNVALIDATED_PART.get(u) for u in window.get("unvalidated") or []}
            overridden = {p for k in (window.get("overrides") or {}) for p in _OVERRIDE_PART.get(k, ())}
            if part in unval:
                row = {**row, "status": UNVALIDATED, "sources": [],
                       "reason": f"{meta['id']}: not re-read from a primary source; today's value carried"}
            elif part in overridden:
                row = {**row, "status": VALIDATED, "sources": list(window.get("sources") or []), "reason": None}
        if meta.get("basis") == "SCENARIO_CURRENT_FEES":
            row = {**row, "status": UNVALIDATED,
                   "reason": f"{day_s} is before the first documented schedule: today's rates as a scenario"}
        row.setdefault("reason", None)
        parts.append(row)
    return {"schedule": meta.get("id"), "basis": meta.get("basis"), "as_of": costs.get("as_of"),
            "config_version": costs.get("config_version"), "parts": parts}


def unvalidated_parts(day: date | str, costs: dict | None = None) -> list[str]:
    return [p["part"] for p in provenance(day, costs)["parts"] if p["status"] != VALIDATED]


def markdown(days: list[str], costs: dict | None = None) -> list[str]:
    """A report's cost table: one row per part for the schedules the ``days`` fall in."""
    costs = load() if costs is None else costs
    out, seen = [], set()
    for d in days:
        p = provenance(d, costs)
        if p["schedule"] in seen:
            continue
        seen.add(p["schedule"])
        out += [f"Fee schedule {p['schedule']} ({p['basis']}; costs.yaml as_of {p['as_of']}, version "
                f"{p['config_version']}), used for {', '.join(x for x in days if dated(x, costs)[1]['id'] == p['schedule'])}:",
                "", "| Part | Value | Unit | Status | Source (retrieved) |", "|---|---|---|---|---|"]
        for row in p["parts"]:
            src = "; ".join(f"[{s['title']}]({s['url']}) ({s['retrieved']})" for s in row["sources"]) or "-"
            why = f" ({row['reason']})" if row.get("reason") else ""
            out.append(f"| {row['part']} | {row['value']} | {row['unit']} | {row['status']}{why} | {src} |")
        out.append("")
    return out
