"""T-3647 (owner 15 Nov 2026: every log the owner reads is user-understandable, raw detail in a debug file). Old code: the
QLoRA training log was the trainer's raw progress bars and dicts ({'loss': '0.0136', 'grad_norm': ...}). Now a plain line
per step group and per practice check, the early-stop and finish lines in words; the raw dicts go to debug.log only.
A fake trainer drives the callback words (no torch)."""
from __future__ import annotations

import json

from aiad.intelligence import pullback_lora_train, train_words


def _run(tmp_path, events, total, *, clock=False, seconds=600.0):
    say = train_words.Progress(tmp_path / "progress.txt", tmp_path / "debug.log", "run 7")
    words = train_words.TrainerWords(say, every=10, check_every=10)
    for step, logs in events:
        words.on_log(step, total, logs, elapsed_s=step * 6.0)
    words.finished(events[-1][0], total, seconds, clock=clock)
    shown = [line.split(" ", 1)[1] for line in (tmp_path / "progress.txt").read_text(encoding="utf-8").splitlines()]
    raw = [json.loads(line) for line in (tmp_path / "debug.log").read_text(encoding="utf-8").splitlines()]
    return shown, raw


def test_lora_log_steps_and_checks_are_plain_and_the_raw_dicts_go_to_debug(tmp_path, capsys):
    events = [(s, {"loss": 0.0136, "grad_norm": 0.41, "learning_rate": 0.0002, "epoch": 0.1}) for s in range(1, 11)]
    events += [(10, {"eval_loss": 0.0109, "eval_runtime": 12.3}), (20, {"loss": 0.0101, "grad_norm": 0.3}),
               (20, {"eval_loss": 0.0091}), (30, {"loss": 0.0099}), (30, {"eval_loss": 0.0097})]
    shown, raw = _run(tmp_path, events, total=942)
    assert shown == [
        "run 7: step 10 of 942 (1 %), about 93 min left, learning error 0.014, next practice check at step 20",
        "run 7: practice check at step 10: error 0.011 (the first check)",
        "run 7: step 20 of 942 (2 %), about 92 min left, learning error 0.010, next practice check at step 30",
        "run 7: practice check at step 20: error 0.009 (better than before, keep going)",
        "run 7: step 30 of 942 (3 %), about 91 min left, learning error 0.010, next practice check at step 40",
        "run 7: practice check at step 30: error 0.010 (not better than the best, 0.009 at step 20)",
        "run 7: stopped early at step 30 of 942: the practice checks stopped getting better in 10 min; best practice"
        " check at step 20, error 0.009"]
    printed = capsys.readouterr().out
    assert "{" not in printed and "grad_norm" not in printed and "'loss'" not in printed
    assert len(raw) == len(events) and raw[0] == {"step": 1, "loss": 0.0136, "grad_norm": 0.41, "learning_rate": 0.0002,
                                                  "epoch": 0.1}


def test_lora_log_finish_and_clock_stop_lines(tmp_path):
    shown, _ = _run(tmp_path, [(5, {"loss": 0.2}), (5, {"eval_loss": 0.18})], total=5, seconds=95)
    assert shown[-1] == "run 7: finished: 5 steps in 2 min; best practice check at step 5, error 0.18"
    clock_dir = tmp_path / "clock"
    clock_dir.mkdir()
    shown, _ = _run(clock_dir, [(3, {"loss": 0.3})], total=100, clock=True, seconds=30)
    assert shown[-1] == ("run 7: stopped at step 3 of 100 before the change freeze; saved, it continues with --resume in"
                         " 0 min; no practice check was made")


def test_lora_log_summary_line_has_words_and_units():
    m = {"optimizer_steps": 942, "train_seconds": 4680, "step_seconds_mean": 4.97, "best_validation_loss": 0.0091,
         "vram_peak_gib": 9.84, "stopped_for_clock": False}
    assert pullback_lora_train.summary_line(m, "/runs/r7") == (
        "training run r7: 942 steps in 78 min (4.97 s a step), best check error 0.009, peak graphics memory 9.84 GB;"
        " details in /runs/r7/manifest.json")
