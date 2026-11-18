"""Owner 5 Nov 2026 (Backtest > Tuning, "the trader can't tell if a flaw hurts"): each flaw on the alert review board
carries an effect verdict: HURTS / HELPS only when the flagged alerts' target-1-first rate differs from the clear
alerts' after Holm across the testable flaws; TOO_FEW (no difference shown) when either side is below min_n.
Fails on the old code: board tags had no effect block."""
from backtest.baseline import two_proportion_p
from ideas import alert_review as ar
from ideas import alert_review_tags

CFG = {"min_n": 30, "ci_level": 0.95}


def cell(hits, n, min_n=30):
    ok = n >= min_n
    return {"status": "OK" if ok else "INSUFFICIENT_SAMPLE", "n": n, "hits": hits,
            "hit_rate": round(hits / n, 4) if ok else None}


def tag(name, tagged, untagged):
    return {"tag": name, "tagged": tagged, "untagged": untagged}


def test_every_flaw_has_a_short_plain_meaning():
    assert set(alert_review_tags.MEANING_SHORT) == set(alert_review_tags.TAGS)
    for tag, text in alert_review_tags.MEANING_SHORT.items():
        assert 0 < len(text.split()) <= 6, tag            # layout.json glanceWords
    row = ar.board([], {}, {"min_n": 30, "ci_level": 0.95, "bootstrap_samples": 10, "bootstrap_seed": 1})[0]
    assert row["meaning_short"] == alert_review_tags.MEANING_SHORT[row["tag"]] and row["meaning"] == alert_review_tags.TAGS[row["tag"]][2]


def test_two_proportion_p_matches_a_hand_computation():
    # 53/179 vs 133/307 (the live 5 Nov premium-only figures): pooled z = 2.999 -> p 0.0027
    assert abs(two_proportion_p(53, 179, 133, 307) - 0.0027) < 0.0002
    assert two_proportion_p(0, 0, 3, 10) is None
    assert two_proportion_p(0, 40, 0, 40) is None          # pooled rate 0: no test


def test_verdicts_hurts_no_clear_effect_and_too_few():
    tags = ar.effects([tag("A", cell(53, 179), cell(133, 307)),     # -13.7 pts, p 0.003: survives Holm over 4
                       tag("B", cell(30, 114), cell(82, 217)),      # -11.5 pts, p 0.036: x 2 after Holm, not
                       tag("E", cell(50, 100), cell(50, 100)),      # same rate
                       tag("C", cell(150, 300), cell(60, 300)),     # +30 pts: helps
                       tag("D", cell(5, 19), cell(181, 467))], CFG)  # 19 decided flagged: too few
    by = {t["tag"]: t["effect"] for t in tags}
    assert by["A"]["verdict"] == ar.HURTS and by["A"]["diff_pts"] == -13.7
    assert by["B"]["verdict"] == ar.NO_CLEAR_EFFECT and by["B"]["diff_pts"] == -11.5
    assert by["B"]["p_adjusted"] > 0.05
    assert by["C"]["verdict"] == ar.HELPS
    assert by["E"]["verdict"] == ar.NO_CLEAR_EFFECT and by["E"]["diff_pts"] == 0
    assert by["D"] == {**by["D"], "verdict": ar.TOO_FEW, "diff_pts": None, "p": None}
    assert "4 flaws" in by["A"]["basis"] and "target 1" in by["A"]["basis"]
