"""T-1591 (quant review 24 Oct 2026 #12): dated red-flag FACTS for positional stock ideas, never a score.

A positional stock idea (kind EQUITY, horizon FLASH up to 10 sessions or SHORT_TERM up to 3 months, config/ideas.yaml)
is held across results and surveillance changes, so its card lists the red flags the app already knows, each with
its date and source, and says which flags it cannot know. Information only (D-006, D-008, D-009): no gate, approval,
alert, sound or ranking reads it, and nothing is summed into a number.

From existing sources only (nothing here downloads anything):
* RESULTS in the holding window: the card's own event check (orchestrator.ideas.event_check: the nightly NSE event
  calendar and board meetings, market_events), with the result date and its source. Unreadable or stale = unknown.
* F&O BAN: the exchange F&O ban list the risk gate reads (orchestrator.ideas.ban_gate.status), with the list's date;
  a previous day's list is said as such; no list = unknown.

Not collected yet (each needs a new NSE download: an owner decision before anything is fetched): promoter pledge,
NSE ASM / GSM surveillance membership, loss-making company (quarterly financials). They are listed as NOT COLLECTED,
never as "no flag".
"""
from __future__ import annotations

POSITIONAL_HORIZONS = ("FLASH", "SHORT_TERM")
NOT_COLLECTED = (
    ("PLEDGE", "Promoter pledge", "not collected: needs the NSE pledged-shares data (a new download, owner decision)"),
    ("SURVEILLANCE", "NSE ASM / GSM list", "not collected: needs the NSE surveillance lists (a new download, owner decision)"),
    ("LOSS_MAKING", "Loss-making company", "not collected: needs quarterly financials (a new download, owner decision)"),
)


def applies(kind: str | None, horizon: str | None) -> bool:
    return str(kind or "").upper() == "EQUITY" and str(horizon or "").upper() in POSITIONAL_HORIZONS


def results_facts(event_check: dict | None) -> tuple[list[dict], str | None]:
    """(dated RESULTS flags in the window, the reason the results are unknown or None)."""
    if not isinstance(event_check, dict):
        return [], "results date unknown: the event check did not run for this card"
    flags = [{"kind": "RESULTS", "date": e.get("date"), "text": f"{e.get('label') or 'Financial results'} on {e.get('date')}",
              "source": ", ".join(e.get("sources") or []) or None, "source_url": e.get("source_url") or None}
             for e in event_check.get("events") or [] if isinstance(e, dict) and e.get("kind") == "RESULTS"]
    if flags:
        return flags, None
    cover = next((c for c in event_check.get("coverage") or [] if isinstance(c, dict) and c.get("kind") == "RESULTS"), {})
    if cover.get("state") in ("UNAVAILABLE", "NOT_APPLICABLE"):   # unreadable, stale, not covered: never "no results"
        return [], f"results date unknown: {cover.get('reason') or 'the event sources do not cover this stock'}"
    return [], None


def ban_facts(symbol: str | None, ban: dict | None) -> tuple[list[dict], str | None]:
    """(an F&O BAN flag, the reason the ban state is unknown or None)."""
    sym = str(symbol or "").upper().strip()
    if not isinstance(ban, dict) or ban.get("basis") in (None, "NONE"):
        return [], "F&O ban unknown: no ban list of the last trading days"
    if sym in (ban.get("symbols") or ()):
        day = ban.get("basis_date")
        label = "" if ban.get("basis") == "TODAY" else f" ({ban.get('label') or 'previous day list'})"
        return [{"kind": "FO_BAN", "date": day, "text": f"in the NSE F&O ban list of {day}{label}",
                 "source": "NSE F&O ban list (ban_gate)", "source_url": None}], None
    if ban.get("basis") != "TODAY":
        return [], f"F&O ban: not in the list of {ban.get('basis_date')}, today's list is not loaded yet"
    return [], None


def facts(*, symbol: str | None, kind: str | None, horizon: str | None, event_check: dict | None,
          ban: dict | None) -> dict | None:
    """The card's red-flag block, or None when the idea is not a positional stock idea."""
    if not applies(kind, horizon):
        return None
    results, results_unknown = results_facts(event_check)
    banned, ban_unknown = ban_facts(symbol, ban)
    flags = results + banned
    unknown = [u for u in (results_unknown, ban_unknown) if u]
    # k is unique per card (the Desk keys its rows by it), label is what the row says
    lines = [{"k": f"Red flag {i + 1}", "label": "Red flag", "v": f["text"]} for i, f in enumerate(flags)]
    if not flags:
        lines.append({"k": "Red flags", "label": "Red flags", "v": "none known from the results calendar and the F&O ban "
                      "list" + ("" if not unknown else " (some unknown, below)")})
    lines += [{"k": f"Unknown {i + 1}", "label": "Unknown", "v": u} for i, u in enumerate(unknown)]
    lines += [{"k": key, "label": label, "v": text} for key, label, text in NOT_COLLECTED]
    return {"information_only": True, "horizon": str(horizon).upper(), "flags": flags,
            "unknown": unknown, "not_collected": [k for k, _, _ in NOT_COLLECTED], "lines": lines,
            "basis": "FACTS ONLY: dated flags with their source, never a score; changes no gate, alert or approval"}
