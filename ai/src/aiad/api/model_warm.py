"""T-1221 (owner 22 Oct 2026): "a Start AI button. default should be on in market hours and need basis when required."

The board's Start AI button asks ai (through core's server and its ai client token) to load the local model now.
``ModelWarmer`` runs ``aiad.core.warm.warm`` (the same load as ``ai-router warm`` / ``mm ai on``: bounded keep-alive,
the model stays until the told session end (T-2459; the idle AIAD_KEEP_ALIVE when no end was told), then Ollama
unloads it by itself) on one background thread, so the request answers at once and the board shows Loading until Ollama reports the
model. State words: loaded | idle | loading | unavailable, with the time of the check.

Never stops or starts a container, never touches trading: it only loads a model into Ollama. One load at a time and
at most one start per WARM_MIN_INTERVAL_S (a second click inside that answers 429 with the current state).
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import httpx

from aiad.providers.ollama_discovery import DEFAULT_ENDPOINT

WARM_MIN_INTERVAL_S = 60.0
# T-1271: written by `mm ai off` (deploy/docker/AiMode.ps1) in the host folder mounted here as AIAD_DATA_DIR; the host
# watchdog leaves the model unloaded while it names today. Start AI is the owner turning AI back on, so it clears it.
MANUAL_OFF_NAME = "ai-manual-off"


def clear_manual_off(data_dir: Path) -> bool:
    """Remove the manual-off marker; True when one was there."""
    try:
        (data_dir / MANUAL_OFF_NAME).unlink()
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return False   # a read-only folder must not block the start; the watchdog then keeps the manual off


def gpu_placement(size: object, size_vram: object) -> tuple[int | None, str | None]:
    """T-2668 (owner 6 Nov 2026: "Ollama only on GPU"): the share of a loaded model in VRAM (Ollama /api/ps size_vram
    of size, whole percent, rounded down so 99.6 % never reads 100 %) and a plain warning when it is not all on the
    GPU. Unknown sizes -> (None, None): no claim either way."""
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        return None, None
    if not isinstance(size_vram, int) or isinstance(size_vram, bool) or size_vram < 0:
        return None, None
    if size_vram >= size:
        return 100, None
    percent = size_vram * 100 // size
    if percent == 0:
        return 0, "Local AI runs on main memory only (0% GPU): answers are slow and it uses host RAM"
    return percent, f"Local AI partly on main memory ({percent}% GPU): answers are slower and it uses host RAM"


def loaded_models(endpoint: str = DEFAULT_ENDPOINT, transport: httpx.BaseTransport | None = None,
                  timeout: float = 3.0) -> list[dict] | None:
    """Ollama's resident models (GET /api/ps) as [{name, expires_at, size, size_vram, gpu_percent, placement_warning}],
    or None when Ollama does not answer."""
    try:
        with httpx.Client(base_url=endpoint, timeout=timeout, transport=transport) as client:
            response = client.get("/api/ps")
        if response.status_code != 200:
            return None
        rows = (response.json() or {}).get("models") or []
    except (httpx.HTTPError, ValueError, AttributeError):
        return None
    out: list[dict] = []
    for m in rows:
        if not isinstance(m, dict):
            continue
        percent, warning = gpu_placement(m.get("size"), m.get("size_vram"))
        out.append({"name": str(m.get("name") or m.get("model") or ""), "expires_at": m.get("expires_at"),
                    "size": m.get("size"), "size_vram": m.get("size_vram"), "gpu_percent": percent,
                    "placement_warning": warning})
    return out


class ModelWarmer:
    def __init__(self, warm_fn: Callable[[], dict], ps_fn: Callable[[], list[dict] | None],
                 clock: Callable[[], float] = time.monotonic, now: Callable[[], datetime] = lambda: datetime.now(UTC),
                 min_interval: float = WARM_MIN_INTERVAL_S) -> None:
        self._warm_fn, self._ps_fn, self._clock, self._now = warm_fn, ps_fn, clock, now
        self._min_interval = min_interval
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._started_at: float | None = None
        self._last: dict | None = None   # the last finished load: {status, model?, detail?, at}

    def loading(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def state(self) -> dict:
        """loaded (a model is resident) | loading (a start is running) | idle (Ollama up, nothing loaded) |
        unavailable (Ollama does not answer). Always with checked_at (ISO, UTC)."""
        models = self._ps_fn()
        loading = self.loading()
        if models is None:
            word = "loading" if loading else "unavailable"
        elif models:
            word = "loaded"
        else:
            word = "loading" if loading else "idle"
        with self._lock:
            last = dict(self._last) if self._last else None
        body: dict = {"state": word, "models": models or [], "checked_at": self._now().isoformat(timespec="seconds")}
        if last:
            body["last_start"] = last
        if models is None:
            body["detail"] = "Ollama is not answering"
        # T-2668: a visible warning (not a refusal) when a loaded model is not all on the GPU
        warnings = [f"{m.get('name')}: {m['placement_warning']}" for m in models or [] if m.get("placement_warning")]
        if warnings:
            body["placement_warning"] = "; ".join(warnings)
        return body

    def start(self) -> tuple[bool, dict]:
        """Start one background load. (False, state) when one is running or the last start was under the interval."""
        with self._lock:
            busy = self._thread is not None and self._thread.is_alive()
            recent = self._started_at is not None and self._clock() - self._started_at < self._min_interval
            if busy or recent:
                refused = True
            else:
                refused = False
                self._started_at = self._clock()
                self._thread = threading.Thread(target=self._run, name="aiad-model-warm", daemon=True)
                self._thread.start()
        return (not refused), self.state()

    def _run(self) -> None:
        try:
            result = self._warm_fn()
        except Exception as exc:  # noqa: BLE001 - the board shows the failure in words; the thread must not die silently
            result = {"status": "error", "detail": f"{type(exc).__name__}: {exc}"[:300]}
        keep = {k: result[k] for k in ("status", "model", "detail", "keep_alive") if k in result}
        keep["at"] = self._now().isoformat(timespec="seconds")
        with self._lock:
            self._last = keep

    def join(self, timeout: float | None = None) -> None:   # tests
        thread = self._thread
        if thread is not None:
            thread.join(timeout)


# T-4254 (owner 20 Nov 2026: the first Ask after the model was unloaded to free RAM passed its deadline and was answered by code
# alone): an Ask loads the model first when it is not resident and waits for it, up to this long. A technical bound under the
# Ask's own 110 s, not a trading value.
ASK_WARM_WAIT_S = 45.0
ASK_WARM_POLL_S = 1.0


def ensure_warm(warmer: ModelWarmer, wait_s: float = ASK_WARM_WAIT_S, *, sleep: Callable[[float], None] = time.sleep,
                clock: Callable[[], float] = time.monotonic) -> str:
    """Make sure the local model is resident before an Ask runs (``ask on use``, the same load as the Start AI button).
    Returns the state word at the end: ``loaded`` at once or after the load; ``unavailable`` when Ollama does not answer
    (nothing to warm); ``idle`` / ``loading`` when the wait ran out (the Ask then runs and queues behind the load).
    Never raises: a failed read or start leaves the Ask to run as before."""
    try:
        word = warmer.state()["state"]
        if word in ("loaded", "unavailable"):
            return word
        warmer.start()   # refused while one load runs or ran under a minute ago: the wait below covers that load
        deadline = clock() + wait_s
        while clock() < deadline:
            sleep(ASK_WARM_POLL_S)
            word = warmer.state()["state"]
            if word in ("loaded", "unavailable"):
                break
        return word
    except Exception:  # noqa: BLE001 - warming is a courtesy to the Ask, never a reason for it to fail
        return "unknown"
