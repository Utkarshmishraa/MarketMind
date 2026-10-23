"""T-831 follow-up (23 Oct 22:01 IST, live f314c097): the nightly paper_replay job failed with exit code 2 on every
session, "pre-registration docs/reviews/2026-10/t857-preregistration.md not found". The job refuses a candidate whose
pre-registration is missing, but the Docker build context carried only the UI's runtime docs, so the jobs image never
had the file. Every pre-registration a replay candidate names must be in the one context list and copied next to the
code by both runners."""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "deploy" / "docker"
sys.path.insert(0, str(ROOT / "mia"))

from orchestrator import paper_replay as pr  # noqa: E402


def _patterns() -> list[str]:
    lines = (DOCKER / "context-paths.txt").read_text(encoding="utf-8").splitlines()
    return [ln.strip()[3:] for ln in lines if ln.strip().startswith("re:")]


def test_every_candidate_preregistration_is_in_the_docker_context():
    docs = {c.preregistration for c in pr.CANDIDATES.values() if c.preregistration}
    assert docs, "no pre-registered candidates: the test would prove nothing"
    for doc in docs:
        assert (ROOT / doc).is_file(), doc
        assert any(re.search(p, doc) for p in _patterns()), f"{doc} is not in deploy/docker/context-paths.txt"


def test_both_runners_copy_the_reviews_next_to_the_code():
    sh = (DOCKER / "run-docker.sh").read_text(encoding="utf-8")
    assert 'cp -R "$root/docs/reviews" "$root/mia/docs/"' in sh
    ps = (DOCKER / "Run-Docker.ps1").read_text(encoding="utf-8")
    assert "Join-Path $contextRoot 'docs\\reviews') -Destination $miaDocs -Recurse" in ps


def test_the_image_layout_finds_the_preregistration(tmp_path):
    # the image: code at /opt/mia, REPO resolves to /opt (no docs), the context put docs/reviews under /opt/mia/docs
    opt, mia = tmp_path / "opt", tmp_path / "opt" / "mia"
    candidate = pr.CANDIDATES["t857-cap2-15m"]
    target = mia / candidate.preregistration
    target.parent.mkdir(parents=True)
    target.write_text((ROOT / candidate.preregistration).read_text(encoding="utf-8"), encoding="utf-8")
    pr.check_preregistration(candidate, opt, mia)
