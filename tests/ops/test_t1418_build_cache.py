"""T-1418 (owner 22 Oct 2026: "faster builds with cached downloads"): every image recipe in deploy/docker/compose.yaml
installs its packages BEFORE it copies the source (a code-only change reuses the package layer) and keeps pip's / npm's
downloads in a BuildKit cache mount (never in the image), with the same requirement files and pins as before.
No Docker is called."""
import re
from pathlib import Path

import yaml

from stack_compose import feed_compose   # T-2123: the collector's own project

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8"))


def recipes() -> dict[str, str]:
    out = {"python (server, ideas, trades, market-data)": COMPOSE["x-python-defaults"]["build"]["dockerfile_inline"]}
    for name, svc in {**COMPOSE["services"], **feed_compose()["services"]}.items():
        build = svc.get("build") or {}
        if build.get("dockerfile_inline"):
            out[name] = build["dockerfile_inline"]
    return out


def lines(dockerfile: str) -> list[str]:
    """Logical Dockerfile instructions: comments dropped, backslash continuations joined."""
    out, cur = [], ""
    for raw in dockerfile.splitlines():
        l = raw.strip()
        if not l or l.startswith("#"):
            continue
        cur = f"{cur} {l}" if cur else l
        if cur.endswith("\\"):
            cur = cur[:-1].rstrip()
        else:
            out.append(cur)
            cur = ""
    return out


def test_every_service_build_is_one_of_the_four_recipes():
    built = {name for name, s in COMPOSE["services"].items() if s.get("build")}
    assert built == set(COMPOSE["services"])                      # every service is built from the commit
    # python, jobs (signal stack), web, ai, and the collector's own (T-2123: its own context, so its own recipe)
    assert len(set(recipes().values())) == 5


def test_packages_are_installed_before_the_source_is_copied_and_use_a_cache_mount():
    for name, df in recipes().items():
        ls = lines(df)
        # T-1749: the Python images take the source from their pruned `source` stage (COPY --from=source); the image
        # stage after it is the one checked
        stage = next((i for i, l in enumerate(ls) if re.match(r"FROM \S+ AS source$", l)), None)
        if stage is not None:
            ls = ls[next(i for i, l in enumerate(ls) if i > stage and l.startswith("FROM ")):]
        install = next(i for i, l in enumerate(ls) if re.search(r"pip install|npm ci", l))
        source = next(i for i, l in enumerate(ls) if re.match(r"COPY (\.|web/|--from=source /src) ", l))
        assert install < source, name
        assert ls[install].startswith("RUN --mount=type=cache,target=/root/.cache/pip ") or \
            ls[install].startswith("RUN --mount=type=cache,target=/root/.npm "), (name, ls[install])
        # a disabled pip cache would make the mount useless
        assert "PIP_NO_CACHE_DIR" not in df and "--no-cache-dir" not in df, name


def test_same_requirement_files_and_pins():
    py = recipes()["python (server, ideas, trades, market-data)"]
    # T-1570: installs may carry --root-user-action=ignore (silences pip's root warning); the pins stay the same
    py = py.replace(" --root-user-action=ignore", "")
    assert "COPY requirements/runtime.lock.txt /tmp/runtime.lock.txt" in py and "pip install -r /tmp/runtime.lock.txt" in py
    ls = recipes()["collector"].replace(" --root-user-action=ignore", "")
    assert "pip install -r /tmp/runtime.lock.txt" in ls and "-c /tmp/runtime.lock.txt -r /tmp/signal-engine.optional.txt" in ls
    web = recipes()["web"]
    assert "COPY web/package.json web/package-lock.json ./" in web and "npm ci" in web and "npm install" not in web
    ai = recipes()["ai"].replace(" --root-user-action=ignore", "")   # the locked dependencies first, then the package itself without re-resolving them
    assert "COPY requirements/runtime.lock.txt /tmp/aiad-runtime.lock.txt" in ai and "['project']['dependencies']" not in ai
    assert "--no-deps --no-build-isolation /opt/aiad" in ai
    jobs = recipes()["jobs"].replace(" --root-user-action=ignore", "")   # T-2123: the same pins as the collector
    assert "-c /tmp/runtime.lock.txt -r /tmp/signal-engine.optional.txt" in jobs
    assert COMPOSE["services"]["jobs"]["build"] == COMPOSE["x-signal-stack-build"]


def test_every_base_image_is_pinned_by_one_digest_per_base():
    """Pipeline 17 Nov 2026 (deploy fc2185c7 installed every package again in two images): the post-deploy cleanup removed
    the unused python:3.11-slim, the next build pulled the floating tag, which had moved upstream (e88e9763 -> 07d48240),
    and every dependency layer above it ran again. A digest keeps each layer keyed by the lock files alone; one digest
    per base across every recipe, so the Python images share their layers."""
    digests: dict[str, set[str]] = {}
    for name, df in recipes().items():
        for line in lines(df):
            if not line.startswith("FROM "):
                continue
            ref = line.split()[1]
            if "/" not in ref and ":" not in ref and "@" not in ref:
                continue   # a stage of the same recipe
            m = re.fullmatch(r"([a-z0-9._/-]+):[\w.-]+@sha256:([0-9a-f]{64})", ref)
            assert m, (name, line)
            digests.setdefault(m.group(1), set()).add(m.group(2))
    assert set(digests) == {"python", "node"}, digests
    assert all(len(d) == 1 for d in digests.values()), digests


def test_cleanup_keeps_the_pinned_bases():
    images = (ROOT / "deploy" / "docker" / "DeployImages.ps1").read_text(encoding="utf-8")
    cleanup = (ROOT / "deploy" / "docker" / "Daily-Cleanup.ps1").read_text(encoding="utf-8")
    assert "function Get-MmPinnedBaseIds" in images and r"FROM\s+\S+@sha256:([0-9a-f]{64})" in images
    loop = cleanup[cleanup.index("$pinnedBases = @(Get-MmPinnedBaseIds)"):cleanup.index("docker rmi $ref")]
    assert "if ($pinnedBases -contains" in loop and "continue" in loop


def test_next_build_keeps_its_compile_cache_in_a_cache_mount():
    build = [l for l in lines(recipes()["web"]) if l.endswith("npm run build")]
    assert build == ["RUN --mount=type=cache,target=/opt/mia/web/.next/cache npm run build"], build
