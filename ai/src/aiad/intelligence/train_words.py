"""Plain-words progress lines of a training or scoring run (owner rule, T-3623 round 3). Standard library only.

Every line names the run and says where it is in words a trader reads, for example
"Track B run D: step 200 of 470 (43 %), about 17 min left, learning error 0.21, next practice check at step 250". The lines go to
the console and ``progress.txt``; the raw numbers go to a separate ``debug.log``.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any


def step_line(name: str, step: int, total: int, elapsed_s: float, error: float, next_check: int | None) -> str:
    left = elapsed_s / step * (total - step) if step else None
    parts = [f"{name}: step {step} of {total} ({round(100 * step / total)} %)"]
    if left is not None:
        parts.append("less than a minute left" if left < 60 else f"about {round(left / 60)} min left")
    parts.append(f"learning error {error:.2f}")
    parts.append(f"next practice check at step {next_check}" if next_check else "last step")
    return ", ".join(parts)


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
