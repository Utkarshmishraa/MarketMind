"""T-2913 (owner pasted the Why-quiet table 5 Nov 12:40): its rows did not add up (INTRADAY_BREAKOUT 37 ideas vs 63 held
back; STAGED_BREAKOUT 153 vs 12 alerted + 142 held; STAGED_BREAKDOWN 13 vs 0 + 12). Root cause: 'ideas' counted the
stored ideas while 'held back' counted every notify-log idea id, including candidates held back before they were stored
(a duplicate option, attached to a live idea). Each row now carries ``setups`` (every candidate seen, once) and
``waiting`` (stored, no entry event yet): setups = alerted + held + waiting. Every row here is SIMULATED."""
from __future__ import annotations

from ideas import why_quiet as wq


def _family(name, stored, alerted, held, never_stored, reasons):
    """``stored`` ideas; ``alerted`` + ``held`` notify-log ids, the first ones of them stored ideas and the last
    ``never_stored`` only in the notify log; ``reasons``: the held reasons in order (cycled)."""
    ideas = [{"idea_id": f"{name}-{i}", "family": name, "entry_at": None} for i in range(stored)]
    logged = alerted + held
    ids = [f"{name}-{i}" for i in range(logged - never_stored)] + [f"{name}-x{i}" for i in range(never_stored)]
    notify = [{"idea_id": i, "family": name, "shown": 1, "reason": None} for i in ids[:alerted]]
    notify += [{"idea_id": i, "family": name, "shown": 0, "reason": reasons[k % len(reasons)]}
               for k, i in enumerate(ids[alerted:])]
    notify += [{"idea_id": ids[0], "family": name, "shown": int(alerted > 0), "reason": None if alerted else reasons[0]}]
    return ideas, notify   # the last row: a second entry event of one idea (counted once)


def test_every_row_reconciles_with_the_live_numbers():
    ideas, notify = [], []
    for fam in (_family("INTRADAY_BREAKOUT", 37, 0, 63, 33, ["duplicate", "follows_silenced_idea", "min_score"]),
                _family("STAGED_BREAKOUT", 153, 12, 142, 4, ["regime_against", "duplicate"]),
                _family("STAGED_BREAKDOWN", 13, 0, 12, 0, ["min_score"])):
        ideas += fam[0]
        notify += fam[1]
    rows = {r["family"]: r for r in wq.summarize(ideas, notify, {})}
    expected = {"INTRADAY_BREAKOUT": (37, 70, 0, 63, 7), "STAGED_BREAKOUT": (153, 157, 12, 142, 3),
                "STAGED_BREAKDOWN": (13, 13, 0, 12, 1)}
    for name, (stored, setups, alerted, held, waiting) in expected.items():
        row = rows[name]
        assert row["ideas"] == stored                       # unchanged meaning: the stored ideas
        assert row["setups"] == setups, (name, row)         # old code: no 'setups' (37 vs 63 could not add up)
        assert (row["alerted"], row["held"], row["waiting"]) == (alerted, held, waiting), (name, row)
        assert row["setups"] == row["alerted"] + row["held"] + row["waiting"]
        assert sum(row["held_by"].values()) == row["held"]
    # the served shape keeps every old field (the web reads them)
    assert {"family", "ideas", "alerted", "held", "held_by", "last_idea_at", "gate", "gate_text", "verdict"} \
        <= set(rows["STAGED_BREAKOUT"])


def test_a_card_hold_moves_an_alerted_setup_to_held_and_the_row_still_adds_up():
    ideas = [{"idea_id": f"s{i}", "family": "STAGED_BREAKOUT", "entry_at": None} for i in range(5)]
    notify = [{"idea_id": f"s{i}", "family": "STAGED_BREAKOUT", "shown": 1, "reason": None} for i in range(3)]
    [row] = wq.summarize(ideas, notify, {}, holds={"s0": "regime_against"})
    assert (row["setups"], row["alerted"], row["held"], row["waiting"]) == (5, 2, 1, 2)
    assert row["held_by"] == {"regime_against": 1}


def test_a_family_with_only_a_stored_idea_is_waiting():
    [row] = wq.summarize([{"idea_id": "a", "family": "STAGED", "entry_at": None}], [], {})
    assert (row["setups"], row["waiting"]) == (1, 1)
    assert row["verdict"] == "Ideas found, none at an entry yet"
