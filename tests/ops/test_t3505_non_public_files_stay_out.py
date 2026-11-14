"""T-3505 (owner 13 Nov 2026): the GitHub repository is public by the owner's choice, so three kinds of file are kept on
the PC in the gitignored local-data/ folder and never committed again (no history rewrite, the owner's decision):

- the live machines list (machine names): local-data/live-machines.txt, read by shared.machine_role, the web server's
  components/system/server-config.js, deploy/docker/Run-Docker.ps1 and scripts/mm_policy.py (deploy/ops.conf);
- the reference alerts transcribed from a paid third-party signal channel: local-data/reference/reference_alerts.json,
  named by MIA_REFERENCE_ALERTS (backtest/reference.py; absent = the comparison is skipped, said in plain words);
- the personal-trade screenshots of the 9 Oct clarity design round: local-data/designs/2026-10-09-clarity-personal/.

This guard fails when any of them, a file of the same name anywhere, or a picture under a `personal` design folder is
tracked again."""
from __future__ import annotations

import subprocess
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
NEVER_TRACKED = {
    "deploy/live-machines.txt",
    "core/backtest/reference_alerts.json",
    "docs/designs/screens/2026-10-09-clarity/desk-tokens/after-desk-idea-vs-personal-1366.png",
    "docs/designs/screens/2026-10-09-clarity/desk-tokens/after-desk-position-steps-vs-personal-1366.png",
    "docs/designs/screens/2026-10-09-clarity/desk-tokens/after-desk-review-outcomes-vs-personal-1366.png",
    "docs/designs/screens/2026-10-09-clarity/desk-tokens/before-desk-idea-vs-personal-1366.png",
    "docs/designs/screens/2026-10-09-clarity/desk-tokens/before-desk-position-steps-vs-personal-1366.png",
    "docs/designs/screens/2026-10-09-clarity/desk-tokens/before-desk-review-outcomes-vs-personal-1366.png",
}
NEVER_NAMED = {"live-machines.txt", "reference_alerts.json"}
SKIP_PARTS = {".git", "node_modules", "local-data", ".claude"}


def non_public(paths: list[str]) -> list[str]:
    """The repo-relative paths that must not be in Git (T-3505), with the reason."""
    bad = []
    for rel in paths:
        p = PurePosixPath(rel)
        if rel in NEVER_TRACKED:
            bad.append(f"{rel}: moved to local-data/ (T-3505)")
        elif p.name in NEVER_NAMED:
            bad.append(f"{rel}: a {p.name} is kept in local-data/, never in the public repository")
        elif p.suffix.lower() == ".png" and rel.startswith("docs/designs/") and (
                "personal" in p.parts[:-1] or "personal" in p.name.lower()):
            bad.append(f"{rel}: a picture of the personal trades page stays in local-data/")
        elif rel.startswith("core/evidence/external_app/"):   # owner 13 Nov 2026: the paid channel's evidence stays on the PC
            bad.append(f"{rel}: third-party signal evidence stays in local-data/non-public/")
    return bad


def tracked_files() -> list[str]:
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True, check=False).stdout
    files = out.splitlines()
    if not files:   # an archive copy without git (scripts/guards.sh): the tree is exactly the tracked files
        files = [p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*")
                 if p.is_file() and not SKIP_PARTS.intersection(p.relative_to(ROOT).parts)]
    return files


def test_no_non_public_file_is_tracked_again():
    files = tracked_files()
    assert len(files) > 100, "the scan found almost no files: it would prove nothing"
    bad = non_public(files)
    assert not bad, "non-public files in the public repository (T-3505):\n" + "\n".join(bad)


def test_the_check_names_each_kind():
    flagged = non_public([
        "deploy/live-machines.txt", "scripts/live-machines.txt", "core/backtest/reference_alerts.json",
        "core/backtest/data/reference_alerts.json",
        "docs/designs/screens/2026-10-09-clarity/after/personal/personal-open_stop-390.png",
        "docs/designs/screens/2026-11-01/before/personal/x.PNG",
        "docs/designs/screens/2026-10-09-clarity/desk-tokens/after-desk-idea-vs-personal-1366.png",
    ])
    assert len(flagged) == 7
    assert non_public(["docs/designs/screens/2026-10-09-clarity/after/desk/v2-1366x768-idea.png",
                       "core/backtest/reference.py", "docs/designs/canvases/personal-trades/project/canvas.json"]) == []
