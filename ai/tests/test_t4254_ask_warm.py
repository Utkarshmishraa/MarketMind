"""T-4254 (owner 20 Nov 2026): the local model was unloaded at ~00:30 to free RAM and the first Ask after it passed its deadline,
so only MarketMind's code sentences were shown. An Ask now loads the model first when it is not resident and waits for it (bounded).
Old code: no ensure_warm, the Ask ran against a cold model. The warmer and the clock are fakes (no Ollama, no sleeping)."""
from __future__ import annotations

from aiad.api.model_warm import ASK_WARM_WAIT_S, ensure_warm


class FakeWarmer:
    def __init__(self, states):
        self.states = list(states)
        self.starts = 0

    def state(self):
        word = self.states.pop(0) if len(self.states) > 1 else self.states[0]
        return {"state": word}

    def start(self):
        self.starts += 1
        return True, {}


class Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


def run(warmer, wait=ASK_WARM_WAIT_S):
    clock = Clock()
    return ensure_warm(warmer, wait, sleep=clock.sleep, clock=clock.now), clock.t


def test_a_resident_model_is_left_alone():
    warmer = FakeWarmer(["loaded"])
    assert run(warmer) == ("loaded", 0.0) and warmer.starts == 0


def test_a_cold_model_is_loaded_and_waited_for():
    warmer = FakeWarmer(["idle", "loading", "loading", "loaded"])
    word, waited = run(warmer)
    assert word == "loaded" and warmer.starts == 1 and 0 < waited < ASK_WARM_WAIT_S


def test_the_wait_is_bounded_and_the_ask_then_runs_anyway():
    warmer = FakeWarmer(["idle"])
    word, waited = run(warmer, wait=5.0)
    assert word == "idle" and warmer.starts == 1 and waited >= 5.0


def test_no_ollama_means_nothing_to_warm():
    warmer = FakeWarmer(["unavailable"])
    assert run(warmer) == ("unavailable", 0.0) and warmer.starts == 0


def test_a_failing_warmer_never_fails_the_ask():
    class Broken:
        def state(self):
            raise RuntimeError("ps failed")

    assert ensure_warm(Broken(), 1.0, sleep=lambda s: None) == "unknown"
