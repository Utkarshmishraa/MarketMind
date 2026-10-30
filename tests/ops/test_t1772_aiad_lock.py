"""T-1772: the AIAD image installs a hash-pinned lock built from aiad/pyproject.toml, so one commit always builds the
same packages (before: pip resolved pyproject's open ranges at build time). No Docker is called."""
import re
import tomllib
from pathlib import Path

import yaml
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[2]
LOCK = ROOT / "aiad" / "requirements" / "runtime.lock.txt"
PIN = re.compile(r"^([A-Za-z0-9._-]+)==([^\s\\]+)\s*\\?$")


def locked() -> dict[str, tuple[str, int]]:
    """{canonical name: (version, number of hashes)} from the pip-compile output."""
    out, name = {}, None
    for raw in LOCK.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        m = PIN.match(line)
        if m:
            name = canonicalize_name(m.group(1))
            out[name] = (m.group(2), 0)
        elif line.startswith("--hash=sha256:") and name:
            out[name] = (out[name][0], out[name][1] + 1)
        elif line and not line.startswith("#"):
            assert False, f"unexpected lock line (every requirement is name==version with hashes): {raw!r}"
    return out


def test_every_locked_package_is_pinned_with_hashes():
    pins = locked()
    assert pins, "empty lock"
    assert all(n_hashes >= 1 for _, n_hashes in pins.values()), pins


def test_every_pyproject_dependency_is_locked_inside_its_range():
    deps = tomllib.loads((ROOT / "aiad" / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]
    pins = locked()
    for dep in map(Requirement, deps):
        name = canonicalize_name(dep.name)
        assert name in pins, f"{dep.name} is in pyproject.toml but not in the lock: regenerate it"
        assert dep.specifier.contains(pins[name][0], prereleases=True), f"lock {name}=={pins[name][0]} outside {dep}"


def test_ai_image_installs_only_the_hashed_lock():
    compose = yaml.safe_load((ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8"))
    ai = re.sub(r"\\\n\s*", "", compose["services"]["ai"]["build"]["dockerfile_inline"])
    assert "COPY requirements/runtime.lock.txt /tmp/aiad-runtime.lock.txt" in ai
    install = next(l for l in ai.splitlines() if "-r /tmp/aiad-runtime.lock.txt" in l)
    assert "--require-hashes" in install and "--only-binary=:all:" in install
    assert "pip install --root-user-action=ignore --no-deps --no-build-isolation /opt/aiad" in ai   # never re-resolves
    # 30 Oct: the build backend is hash-locked too (no isolated download of a floating setuptools at build time)
    assert "COPY requirements/build.lock.txt /tmp/aiad-build.lock.txt" in ai
    build = next(l for l in ai.splitlines() if "-r /tmp/aiad-build.lock.txt" in l)
    assert "--require-hashes" in build and "--only-binary=:all:" in build
    lock = (ROOT / "aiad" / "requirements" / "build.lock.txt").read_text(encoding="utf-8")
    assert re.search(r"^setuptools==[\d.]+ \\\n\s+--hash=sha256:[0-9a-f]{64}$", lock, re.M)
    assert "aiad-requirements.txt" not in ai and "['project']['dependencies']" not in ai
    context = (ROOT / "deploy" / "docker" / "context-paths.txt").read_text(encoding="utf-8").split()
    assert "aiad/requirements" in context   # the lock reaches the build context
