"""Plain-words progress lines of a training or scoring run (owner rule, T-3623 round 3). Standard library only.

Every line names the run and says where it is in words a trader reads, for example
"Track B run D: step 200 of 470 (43 %), about 17 min left, learning error 0.21, next practice check at step 250". The lines go to
the console and ``progress.txt``; the raw numbers go to a separate ``debug.log``.

T-3647 (owner 15 Nov 2026: every log the owner reads is user-understandable): ``TrainerWords`` turns a trainer's raw log
dicts ({'loss': '0.0136', 'grad_norm': ...}) into one plain line per step group and one per practice check, and the
early-stop and finish lines; the raw dicts go to ``debug.log`` only. It holds no trainer import, so it is tested on a fake.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any


def error_text(error: float) -> str:
    """A loss as the owner reads it: two decimals, three below 0.1 (0.0136 -> 0.014, never a bare 0.01)."""
    return f"{error:.3f}" if abs(error) < 0.1 else f"{error:.2f}"


def step_line(name: str, step: int, total: int, elapsed_s: float, error: float, next_check: int | None) -> str:
    left = elapsed_s / step * (total - step) if step else None
    parts = [f"{name}: step {step} of {total} ({round(100 * step / total)} %)"]
    if left is not None:
        parts.append("less than a minute left" if left < 60 else f"about {round(left / 60)} min left")
    parts.append(f"learning error {error_text(error)}")
    parts.append(f"next practice check at step {next_check}" if next_check else "last step")
    return ", ".join(parts)


def check_line(step: int, error: float, best: dict[str, Any] | None) -> str:
    """'practice check at step 100: error 0.009 (better than before, keep going)'."""
    if best is None:
        verdict = "the first check"
    elif error < best["error"]:
        verdict = "better than before, keep going"
    else:
        verdict = f"not better than the best, {error_text(best['error'])} at step {best['step']}"
    return f"practice check at step {step}: error {error_text(error)} ({verdict})"


def finish_line(step: int, total: int, seconds: float, best: dict[str, Any] | None, *, early: bool, clock: bool) -> str:
    """The run's last line: why it ended, how long it took and its best practice check."""
    minutes = round(seconds / 60)
    if clock:
        head = f"stopped at step {step} of {total} before the change freeze; saved, it continues with --resume"
    elif early:
        head = f"stopped early at step {step} of {total}: the practice checks stopped getting better"
    else:
        head = f"finished: {step} steps"
    best_text = (f"; best practice check at step {best['step']}, error {error_text(best['error'])}" if best
                 else "; no practice check was made")
    return f"{head} in {minutes} min{best_text}"


class Progress:
    def __init__(self, progress: Path, debug: Path, name: str) -> None:
        self.progress, self.debug, self.name = Path(progress), Path(debug), name

    def _write(self, path: Path, text: str) -> None:
        with path.open("a", encoding="utf-8") as f:
            f.write(text + "\n")

    def line(self, text: str) -> None:
        msg = f"{time.strftime('%H:%M')} {self.name}: {text}"
        print(msg, flush=True)
        self._write(self.progress, msg)

    def step(self, step: int, total: int, elapsed_s: float, point: dict[str, Any], next_check: int | None) -> None:
        msg = f"{time.strftime('%H:%M')} " + step_line(self.name, step, total, elapsed_s, point["loss"], next_check)
        print(msg, flush=True)
        self._write(self.progress, msg)

    def raw(self, data: dict[str, Any]) -> None:
        self._write(self.debug, json.dumps(data, default=str))


class TrainerWords:
    """A trainer's log events in plain words: ``on_log`` with each raw log dict (a step's ``loss``, a practice check's
    ``eval_loss``, the run's closing ``train_runtime``). One step line every ``every`` steps, one line per practice check;
    every raw dict goes to the debug file."""

    def __init__(self, say: Progress, every: int, check_every: int) -> None:
        self.say, self.every, self.check_every = say, max(1, every), max(1, check_every)
        self.best: dict[str, Any] | None = None

    def next_check(self, step: int, total: int) -> int | None:
        nxt = (step // self.check_every + 1) * self.check_every
        return nxt if nxt <= total else None

    def on_log(self, step: int, total: int, logs: dict[str, Any], elapsed_s: float) -> None:
        self.say.raw({"step": step, **logs})
        if "eval_loss" in logs:
            error = float(logs["eval_loss"])
            self.say.line(check_line(step, error, self.best))
            if self.best is None or error < self.best["error"]:
                self.best = {"step": step, "error": error}
        elif "loss" in logs and (step % self.every == 0 or step == total):
            self.say.step(step, total, elapsed_s, {"loss": float(logs["loss"])}, self.next_check(step, total))

    def finished(self, step: int, total: int, seconds: float, *, clock: bool) -> None:
        self.say.line(finish_line(step, total, seconds, self.best, early=not clock and step < total, clock=clock))
