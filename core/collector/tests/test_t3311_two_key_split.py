"""T-3311 (owner 12 Nov 2026, a second Kite account): the capture plan spreads the ranked contracts over two API keys'
WebSocket quotas (Kite: 3 connections per key, 3000 instruments per connection), best-ranked on the first key, no
contract on two keys. Pure planner, mocked instruments; no Kite."""
from __future__ import annotations

from collector import instruments as ins


def _inst(token: int, tier: str) -> ins.Instrument:
    return ins.Instrument(f"NFO:{tier}{token}", token, "NFO", "NFO-OPT", f"{tier}{token}", "NIFTY", "OPT",
                          "2026-11-17", 24000.0, "CE", 75, 0.05)


def _ranked(counts: dict) -> dict:
    token, out = 0, {}
    for tier in ins.TIERS:
        out[tier] = []
        for _ in range(counts.get(tier, 0)):
            token += 1
            out[tier].append(_inst(token, tier))
    return out


def test_t3311_two_keys_split_the_plan_without_overlap_best_ranked_first():
    ranked = _ranked({"index_near_atm": 7, "stock_near_atm": 5, "futures": 3, "other_options": 9})
    # key A: 2 extra connections (the engine holds its third); key B: all 3; 4 contracts per connection
    a, b = ins.split_across_keys(ranked, [2, 3], 4)
    assert [len(x) for x in a] == [4, 4] and [len(x) for x in b] == [4, 4, 4]
    tokens_a = [i.token for x in a for i in x]
    tokens_b = [i.token for x in b for i in x]
    assert not set(tokens_a) & set(tokens_b)                        # never streamed (and stored) twice
    assert tokens_a == list(range(1, 9))                            # index near the money first, on the primary key
    assert tokens_b == list(range(9, 21))                           # the rest continue on the second key
    assert ins.split_across_keys(ranked, [2], 4)[0] == ins.cut(ranked, 2, 4)   # one key: the plan it always was


def test_t3311_each_key_keeps_kite_limits():
    ranked = _ranked({"other_options": 20000})
    a, b = ins.split_across_keys(ranked, [9, 9], 99999)            # asked for more than Kite allows
    assert len(a) == 3 and len(b) == 3                              # 3 connections per API key
    assert all(len(x) == 3000 for x in a + b)                       # 3000 instruments per connection
    assert ins.split_across_keys(ranked, [0, 2], 10)[0] == []       # a key with no room gets nothing
    duplicated = {t: list(v) for t, v in ranked.items()}
    duplicated["futures"] = ranked["other_options"][:5]             # a contract ranked in two tiers is planned once
    flat = [i.token for key in ins.split_across_keys(duplicated, [3, 3], 3000) for x in key for i in x]
    assert len(flat) == len(set(flat))
