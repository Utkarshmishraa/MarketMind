#!/usr/bin/env bash
# Promote develop to main (user, 8 Oct 2026): after a major feature, or once develop is 10 commits ahead of main, the
# head of GitHub's develop goes through the FULL release gate (the pre-push hook runs it for main), is pushed to main
# and product-review-2026-10, and is deployed with `marketmind update <sha>` (only after GitHub's main shows the SHA).
# Run from Git Bash in the repository:  bash scripts/promote-main.sh [--no-deploy]
# The change freeze still applies: `marketmind update` refuses 08:15-15:45 on trading days (hotfix lane: --force-reason).
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
git fetch -q origin
sha="$(git rev-parse origin/develop)"
ahead="$(git rev-list --count origin/main..origin/develop)"
echo "develop is $ahead commit(s) ahead of main; promoting ${sha:0:7} (full release gate runs now, ~10-15 min)"
[ "$ahead" -gt 0 ] || { echo "Nothing to promote."; exit 0; }
git push origin "$sha:refs/heads/main" "$sha:refs/heads/product-review-2026-10"
[ "$(git ls-remote origin refs/heads/main | cut -c1-40)" = "$sha" ] || { echo "main is not at ${sha:0:7}: NOT deployed."; exit 1; }
if [ "${1:-}" = "--no-deploy" ]; then echo "Promoted ${sha:0:7} to main (not deployed)."; exit 0; fi
if [ -n "${WSL_DISTRO_NAME:-}" ]; then sudo marketmind update "$sha"
else MSYS_NO_PATHCONV=1 wsl.exe -d Ubuntu-22.04 -u root -- marketmind update "$sha"; fi
source "$(dirname "$0")/deployed-marker.sh"
write_deployed_marker "$sha" PASS
echo "Recorded deployed SHA ${sha:0:7} in /opt/marketmind/.deployed."
