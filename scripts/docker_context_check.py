"""The release gate's Docker contract check (owner 24 Oct 2026: the gate no longer builds the images; the deploy builds
them anyway, and `scripts/mm.ps1 deploy` refuses a commit without a passed gate).

What the gate's image build caught (T-979, 17 Oct: desk-format.js was not COPYed into the web image, so the deploy's
build failed) is checked here without Docker, in seconds: every COPY / ADD source of every image in
deploy/docker/compose.yaml must exist in the commit's own deploy build context (deploy/docker/run-docker.sh context),
relative to that image's build context folder. `COPY --from=<stage>` lines copy between build stages and are skipped.

    python scripts/docker_context_check.py --compose <compose.yaml> --context <unpacked context folder>
Prints one line per image and exit 0 (all present), 1 (a source is missing or an image has no context), 2 (bad input).
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shlex
import sys

import yaml

_CTX = re.compile(r"^\$\{MARKETMIND_DOCKER_CONTEXT[^}]*\}(?P<sub>/.*)?$")
_FLAG = re.compile(r"^--[a-z-]+(=.*)?$")


def copy_sources(dockerfile: str) -> list[str]:
    """The source paths of every COPY / ADD that reads the build context (continuation lines joined)."""
    text = re.sub(r"\\\n", " ", dockerfile)
    out: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        m = re.match(r"^(COPY|ADD)\s+(.*)$", line, re.I)
        if not m:
            continue
        rest = m.group(2).strip()
        if rest.startswith("["):
            args = json.loads(rest)
        else:
            args = shlex.split(rest)
        if any(a.startswith("--from") for a in args):
            continue
        args = [a for a in args if not _FLAG.match(a)]
        out += args[:-1]   # the last argument is the destination
    return out


def named_copy_sources(dockerfile: str, names) -> list[tuple[str, str]]:
    """T-3415: (context name, source) of every `COPY --from=<name>` whose name is one of the build's
    additional_contexts (a second deploy-context folder, e.g. ai's `core`); copies between stages are left out."""
    text = re.sub(r"\\\n", " ", dockerfile)
    out: list[tuple[str, str]] = []
    for raw in text.splitlines():
        m = re.match(r"^(COPY|ADD)\s+(.*)$", raw.strip(), re.I)
        if not m or m.group(2).strip().startswith("["):
            continue
        args = shlex.split(m.group(2).strip())
        name = next((a.split("=", 1)[1] for a in args if a.startswith("--from=")), None)
        if name in names:
            out += [(name, a) for a in [a for a in args if not _FLAG.match(a)][:-1]]
    return out


def check(compose_path: str, context_root: str) -> tuple[int, list[str]]:
    with open(compose_path, encoding="utf-8") as fh:
        compose = yaml.safe_load(fh) or {}
    lines: list[str] = []
    bad = 0
    for name, svc in sorted((compose.get("services") or {}).items()):
        build = (svc or {}).get("build")
        if not build:
            continue
        ctx = build.get("context", "") if isinstance(build, dict) else build
        m = _CTX.match(str(ctx))
        if not m:
            lines.append(f"{name}: build context {ctx!r} is not under MARKETMIND_DOCKER_CONTEXT")
            bad += 1
            continue
        folder = os.path.join(context_root, (m.group("sub") or "").lstrip("/"))
        if not os.path.isdir(folder):
            lines.append(f"{name}: build context folder {folder} missing")
            bad += 1
            continue
        inline = build.get("dockerfile_inline") if isinstance(build, dict) else None
        if inline is None:
            path = os.path.join(folder, build.get("dockerfile", "Dockerfile") if isinstance(build, dict) else "Dockerfile")
            if not os.path.isfile(path):
                lines.append(f"{name}: Dockerfile {path} missing")
                bad += 1
                continue
            with open(path, encoding="utf-8") as fh:
                inline = fh.read()
        sources = copy_sources(inline)
        missing = [s for s in sources if not glob.glob(os.path.join(folder, s.lstrip("/")))]
        extra = (build.get("additional_contexts") or {}) if isinstance(build, dict) else {}
        for cname, src in named_copy_sources(inline, set(extra)):
            em = _CTX.match(str(extra[cname]))
            base = os.path.join(context_root, (em.group("sub") or "").lstrip("/")) if em else None
            sources.append(src)
            if base is None or not glob.glob(os.path.join(base, src.lstrip("/"))):
                missing.append(f"{cname}:{src}")
        if missing:
            lines.append(f"{name}: COPY source(s) missing from the deploy context: {', '.join(missing)}")
            bad += 1
        else:
            lines.append(f"{name}: {len(sources)} COPY source(s) present")
    if not lines:
        lines.append("no image with a build section in the compose file")
        bad += 1
    return bad, lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--compose", required=True)
    ap.add_argument("--context", required=True)
    a = ap.parse_args(argv)
    if not os.path.isfile(a.compose) or not os.path.isdir(a.context):
        print(f"docker context check: missing {a.compose} or {a.context}")
        return 2
    bad, lines = check(a.compose, a.context)
    print("\n".join(lines))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
