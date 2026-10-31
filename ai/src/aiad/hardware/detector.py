"""HardwareDetector (AI-010): explicit, side-effect-free snapshots.

Unknown telemetry is None, never 0. Memory is in bytes.
"""
from __future__ import annotations

import csv
import io
import os
import platform
import re
import shutil
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import psutil
from pydantic import BaseModel, Field

from aiad.security.env import build_child_env

MIB = 1024 * 1024
Runner = Callable[[list[str], float], str]
Environment = Literal["windows", "wsl", "linux", "macos", "other"]


class CpuInfo(BaseModel):
    model: str | None = None
    physical_cores: int | None = None
    logical_cores: int | None = None
    utilization_percent: float | None = None   # T-2451: the CpuWindow mean, not one sample


# T-2451: one 0.2 s CPU sample above the limit refused AI work. The load a snapshot reports is the mean of this
# process's samples of the last CPU_WINDOW_SECONDS (at most CPU_WINDOW_SAMPLES), so a short spike is smoothed.
CPU_WINDOW_SECONDS = 30.0
CPU_WINDOW_SAMPLES = 5


class CpuWindow:
    def __init__(self, seconds: float = CPU_WINDOW_SECONDS, size: int = CPU_WINDOW_SAMPLES,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._seconds, self._size, self._clock = seconds, size, clock
        self._samples: deque[tuple[float, float]] = deque()
        self._lock = threading.Lock()

    def add(self, percent: float) -> float:
        """Record one sample; the mean of the samples still inside the window (this one included)."""
        now = self._clock()
        with self._lock:
            self._samples.append((now, float(percent)))
            while self._samples and (now - self._samples[0][0] > self._seconds or len(self._samples) > self._size):
                self._samples.popleft()
            return round(sum(p for _, p in self._samples) / len(self._samples), 1)


CPU_WINDOW = CpuWindow()


class RamInfo(BaseModel):
    total: int | None = None
    available: int | None = None
    used: int | None = None


class GpuInfo(BaseModel):
    vendor: str
    name: str
    index: int
    vram_total: int | None = None
    vram_used: int | None = None
    vram_free: int | None = None
    utilization_percent: float | None = None
    driver_version: str | None = None
    cuda_driver_version: str | None = None
    source: str


class HardwareSnapshot(BaseModel):
    taken_at: datetime
    environment: Environment
    # This detector sees the host it runs on; where the inference runtime runs is verified elsewhere.
    inference_location: Literal["same_host", "unverified"] = "unverified"
    # Where the Ollama daemon's memory lives relative to the RAM measured here (T-221): "local" = this OS,
    # "windows_host" = WSL measuring the VM while Ollama is served from Windows, "unknown" = not determined.
    ollama_host: Literal["local", "windows_host", "unknown"] = "unknown"
    cpu: CpuInfo
    ram: RamInfo
    gpus: list[GpuInfo] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)


# Under WSL the NVIDIA tools live in /usr/lib/wsl/lib, which is not on a systemd service's PATH.
_WSL_NVIDIA = Path("/usr/lib/wsl/lib/nvidia-smi")


def default_runner(cmd: list[str], timeout: float) -> str:
    if cmd and cmd[0] == "nvidia-smi" and shutil.which("nvidia-smi") is None and _WSL_NVIDIA.exists():
        cmd = [str(_WSL_NVIDIA), *cmd[1:]]
    res = subprocess.run(
        cmd, capture_output=True, text=True, timeout=timeout, env=build_child_env(), check=True
    )
    return res.stdout


def detect_environment() -> Environment:
    system = platform.system().lower()
    if system == "windows":
        return "windows"
    if system == "linux":
        if "microsoft" in platform.release().lower() or "WSL_DISTRO_NAME" in os.environ:
            return "wsl"
        return "linux"
    if system == "darwin":
        return "macos"
    return "other"


def _mib_to_bytes(value: str) -> int | None:
    try:
        return int(float(value.strip())) * MIB
    except ValueError:
        return None


def _to_float(value: str) -> float | None:
    try:
        return float(value.strip())
    except ValueError:
        return None


def parse_nvidia_smi(csv_text: str, cuda_version: str | None = None) -> list[GpuInfo]:
    """Parse nvidia-smi `--query-gpu=index,name,memory.total,memory.used,memory.free,
    utilization.gpu,driver_version --format=csv,noheader,nounits`."""
    gpus: list[GpuInfo] = []
    for row in csv.reader(io.StringIO(csv_text), skipinitialspace=True):
        parts = [p.strip() for p in row]
        if len(parts) < 7 or not parts[0].isdigit():
            continue
        gpus.append(
            GpuInfo(
                vendor="nvidia",
                index=int(parts[0]),
                name=parts[1],
                vram_total=_mib_to_bytes(parts[2]),
                vram_used=_mib_to_bytes(parts[3]),
                vram_free=_mib_to_bytes(parts[4]),
                utilization_percent=_to_float(parts[5]),
                driver_version=parts[6] or None,
                cuda_driver_version=cuda_version,
                source="nvidia-smi",
            )
        )
    return gpus


def _cuda_version(runner: Runner) -> str | None:
    try:
        out = runner(["nvidia-smi"], 5.0)
    except _PROBE_ERRORS:
        return None
    # Header wording varies by driver: "CUDA Version: 12.4" or "CUDA UMD Version: 13.3".
    m = re.search(r"CUDA(?: UMD)? Version:\s*([0-9.]+)", out)
    return m.group(1) if m else None


_PROBE_ERRORS = (OSError, subprocess.SubprocessError, ValueError)

OLLAMA_PORT = 11434
_PROC_TCP = (Path("/proc/net/tcp"), Path("/proc/net/tcp6"))
_TCP_LISTEN = "0A"


def _listening_ports(tables: tuple[Path, ...] = _PROC_TCP) -> set[int] | None:
    """Ports in LISTEN state in this Linux network namespace (all users; /proc/net/tcp needs no privileges).
    None when no table can be read. Windows listeners never appear here, even with mirrored networking."""
    ports: set[int] = set()
    read_any = False
    for table in tables:
        try:
            lines = table.read_text(encoding="ascii", errors="replace").splitlines()[1:]
        except OSError:
            continue
        read_any = True
        for line in lines:
            parts = line.split()
            if len(parts) > 3 and parts[3] == _TCP_LISTEN and ":" in parts[1]:
                try:
                    ports.add(int(parts[1].rsplit(":", 1)[1], 16))
                except ValueError:
                    continue
    return ports if read_any else None


def detect_ollama_host(environment: Environment, port: int = OLLAMA_PORT,
                       listening: Callable[[], set[int] | None] = _listening_ports) -> str:
    """Whether the Ollama daemon uses this OS's RAM. AIAD_OLLAMA_HOST=local|windows_host overrides; otherwise,
    under WSL, a loopback endpoint with no WSL listener on its port is served from Windows (mirrored
    networking). Outside WSL the loopback endpoint is this OS."""
    override = os.environ.get("AIAD_OLLAMA_HOST", "").strip().lower()
    if override in {"local", "windows_host"}:
        return override
    if environment != "wsl":
        return "local" if environment in {"windows", "linux", "macos"} else "unknown"
    ports = listening()
    if ports is None:
        return "unknown"
    return "local" if port in ports else "windows_host"

_NVIDIA_QUERY = [
    "nvidia-smi",
    "--query-gpu=index,name,memory.total,memory.used,memory.free,utilization.gpu,driver_version",
    "--format=csv,noheader,nounits",
]


def snapshot(runner: Runner = default_runner, cpu_sample_seconds: float = 0.2) -> HardwareSnapshot:
    missing: list[str] = []
    try:
        vm = psutil.virtual_memory()
        ram = RamInfo(total=vm.total, available=vm.available, used=vm.total - vm.available)
    except (psutil.Error, OSError):
        ram = RamInfo()
        missing.append("ram")
    try:
        util: float | None = CPU_WINDOW.add(psutil.cpu_percent(interval=cpu_sample_seconds))
    except (psutil.Error, OSError):
        util = None
        missing.append("cpu.utilization")
    cpu = CpuInfo(
        model=platform.processor() or None,
        physical_cores=psutil.cpu_count(logical=False),
        logical_cores=psutil.cpu_count(logical=True),
        utilization_percent=util,
    )
    gpus: list[GpuInfo] = []
    try:
        gpus = parse_nvidia_smi(runner(_NVIDIA_QUERY, 5.0), _cuda_version(runner))
    except FileNotFoundError:
        missing.append("gpu.nvidia: nvidia-smi not found")
    except _PROBE_ERRORS as exc:  # timeout, non-zero exit, no driver
        missing.append(f"gpu.nvidia: {type(exc).__name__}")
    environment = detect_environment()
    return HardwareSnapshot(
        taken_at=datetime.now(UTC),
        environment=environment,
        ollama_host=detect_ollama_host(environment),
        cpu=cpu,
        ram=ram,
        gpus=gpus,
        missing=missing,
    )
