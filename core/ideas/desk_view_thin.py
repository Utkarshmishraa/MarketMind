"""T-4006 part 3 (owner 17 Nov 2026: "no alerts on Fin NIFTY and other index entire day... check why"): an index whose
option ideas are cut because the contract's quote did not change must not look like silence. One line per index, from
the rows' own reasons: the lane ends a read with 'too thin a contract' (ideas.option_lane.check.THIN_CONTRACT) when a
quote stayed old; this module counts those rows per index for the session in hand and says so once. No number of its
own: a count of rows and the time of the latest, nothing else. Pure; every word goes through the Desk's ``plain``.
Decision support only: the lane's gate stays closed, nothing here loosens or orders anything."""
from __future__ import annotations

from typing import Any

from ideas.desk_view_words import _parse
from ideas.ideas.option_lane.check import THIN_CONTRACT
from shared.contracts.kite_names import INDEX_LABELS
from shared.session import IST

INDEX_OPTIONS = "index_options"


def thin_indices(rows: list[dict], as_of: Any, plain=lambda s, n=None: s) -> list[dict]:
    """[{underlying, label, n, at, text}] one per index, most rows first, for the index option rows of the as_of
    session whose reason says the contract is too thin; [] when none does (nothing is invented)."""
    now = _parse(as_of)
    day = now.astimezone(IST).date() if now is not None else None
    found: dict[str, list] = {}
    for row in rows:
        if row.get("idea_kind") != INDEX_OPTIONS or not row.get("underlying") or THIN_CONTRACT not in str(row.get("why") or ""):
            continue
        at = _parse(row.get("at"))
        if day is not None and (at is None or at.astimezone(IST).date() != day):
            continue
        found.setdefault(str(row["underlying"]), []).append(at)
    out = []
    for under, times in found.items():
        label = INDEX_LABELS.get(under, under)
        last = max((t for t in times if t is not None), default=None)
        n = len(times)
        when = f" (latest at {last.astimezone(IST):%H:%M})" if last else ""
        text = (f"{label}: this index's options are too thin today. {n} of its option ideas were not alerted because a "
                f"contract's quote had not changed{when}.")
        out.append({"underlying": under, "label": label, "n": n, "at": last.isoformat() if last else None,
                    "text": plain(text, 400)})
    return sorted(out, key=lambda x: (-x["n"], x["label"]))
