"""GPU peak sampler: measures real VRAM/utilization during an inference window.

Generalized from the idea in the server's GpuSampler (not its code): sampling uses AIAD's own bounded,
environment-isolated nvidia-smi runner, a gentler default interval (each poll spawns a process),
unknown stays None, and failures degrade to "no samples" rather than raising.
"""
from __future__ import annotations

import threading
from types import TracebackType
from typing import Self

from pydantic import BaseModel

from aiad.hardware.detector import (
    _NVIDIA_QUERY,
    Runner,
    default_runner,
    parse_nvidia_smi,
)


class PeakUsage(BaseModel):
    samples: int = 0
    peak_vram_used_bytes: int | None = None
    peak_gpu_util_percent: float | None = None


class GpuPeakSampler:
    def __init__(self, runner: Runner = default_runner, interval: float = 0.5) -> None:
        self._runner = runner
        self._interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._vram: list[int] = []
        self._util: list[float] = []

    def _sample_once(self) -> None:
        try:
            gpus = parse_nvidia_smi(self._runner(_NVIDIA_QUERY, 5.0))
        except Exception:  # noqa: BLE001 - sampling is best-effort and must never break a run
            return
        used = [g.vram_used for g in gpus if g.vram_used is not None]
        util = [g.utilization_percent for g in gpus if g.utilization_percent is not None]
        with self._lock:
            if used:
                self._vram.append(max(used))
            if util:
                self._util.append(max(util))

    def _run(self) -> None:
        while not self._stop.is_set():
            self._sample_once()
            self._stop.wait(self._interval)

    def __enter__(self) -> Self:
        self._sample_once()  # baseline sample so very short runs still report something
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        self._sample_once()  # closing sample

    def result(self) -> PeakUsage:
        with self._lock:
            return PeakUsage(
                samples=len(self._vram),
                peak_vram_used_bytes=max(self._vram) if self._vram else None,
                peak_gpu_util_percent=max(self._util) if self._util else None,
            )
