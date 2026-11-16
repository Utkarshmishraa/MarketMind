"""The one random-number rule of the quant engine (audit 16 Nov 2026, section 4.1). SIMULATED work only.

* Every run starts from ONE integer seed; NumPy's ``default_rng`` (PCG64) is the only generator.
* Independent streams come from ``SeedSequence(seed).spawn(k)``, one child per fixed block of paths (block index, never
  worker index), so a result does not depend on how many workers ran it. NumPy, "Parallel Random Number Generation",
  https://numpy.org/doc/stable/reference/random/parallel.html (retrieved 2026-11-16): SeedSequence spawning is the
  recommended way; ``root_seed + worker_id`` is warned against.
* ``keyed_seed`` derives a reproducible seed for one named cell from (seed, key), independent of the order cells run.
"""
from __future__ import annotations

from hashlib import sha256
from typing import Iterator

import numpy as np

GENERATOR = "PCG64"


def generator(seed) -> np.random.Generator:
    """A seeded Generator. ``seed``: an int, a SeedSequence or an existing Generator (returned as is). None is refused:
    an unseeded figure cannot be reproduced."""
    if isinstance(seed, np.random.Generator):
        return seed
    if seed is None:
        raise ValueError("a seed is required: every simulated figure must be reproducible")
    if isinstance(seed, np.random.SeedSequence):
        return np.random.default_rng(seed)
    return np.random.default_rng(int(seed))


def keyed_seed(seed: int, key: str) -> int:
    """The seed of one named cell: sha256('<seed>|<key>') cut to 64 bits."""
    return int(sha256(f"{int(seed)}|{key}".encode()).hexdigest()[:16], 16)


def streams(seed: int, k: int) -> list[np.random.Generator]:
    """``k`` statistically independent Generators spawned from one root seed."""
    return [np.random.default_rng(child) for child in np.random.SeedSequence(int(seed)).spawn(int(k))]


def path_blocks(seed: int, n_paths: int, block: int = 4096) -> Iterator[tuple[np.random.Generator, int]]:
    """(generator, paths in this block) for consecutive fixed-size blocks of ``n_paths``: block i always uses spawn
    child i, so the same seed gives the same paths whatever the chunking of the work around it."""
    n_paths, block = int(n_paths), max(1, int(block))
    count = -(-n_paths // block)
    for i, g in enumerate(streams(seed, count)):
        yield g, min(block, n_paths - i * block)


def describe(seed: int, scheme: str = "SeedSequence.spawn per path block") -> dict:
    return {"seed_entropy": int(seed), "generator": GENERATOR, "spawn_scheme": scheme, "numpy_version": np.__version__}
