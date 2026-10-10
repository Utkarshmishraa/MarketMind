#!/usr/bin/env bash
# T-506 (D-34): archive -- never delete -- what the retired second Insight copy left behind on a machine:
#   1. untracked compare runs under <suite>/evidence/insight-reference/ (written by the retired mia-insight-compare
#      timer; they keep the deployed checkout dirty), and
#   2. backup copies of the retired unit files in /etc/systemd/system (mia-insight-reference.service.bak-*, ...).
# Each item is COPIED into the archive, every file's sha256 is written to MANIFEST.sha256 and checked against the
# original, and only after that check passes is the original removed from its old place. Files tracked by git are
# never touched. Running it again when nothing is left is a no-op (exit 0).
#
#   sudo bash scripts/archive-retired-insight.sh            # dry run: lists what would be archived, changes nothing
#   sudo bash scripts/archive-retired-insight.sh --apply    # archive
#
# Overrides (tests): MM_SUITE_DIR (default /opt/marketmind), MM_UNIT_DIR (default /etc/systemd/system),
# MM_RETIRED_ARCHIVE (default /var/lib/marketmind/retired/insight-reference).
set -euo pipefail

SUITE_DIR="${MM_SUITE_DIR:-/opt/marketmind}"
UNIT_DIR="${MM_UNIT_DIR:-/etc/systemd/system}"
ARCHIVE_ROOT="${MM_RETIRED_ARCHIVE:-/var/lib/marketmind/retired/insight-reference}"
EVIDENCE_REL="evidence/insight-reference"
APPLY=0
case "${1:-}" in
  --apply) APPLY=1 ;;
  ""|--dry-run) ;;
  *) echo "usage: $0 [--dry-run|--apply]" >&2; exit 2 ;;
esac

command -v git >/dev/null || { echo "ARCHIVE: FAILED (git not found)" >&2; exit 1; }
command -v sha256sum >/dev/null || { echo "ARCHIVE: FAILED (sha256sum not found)" >&2; exit 1; }
[ -d "$SUITE_DIR/.git" ] || [ -f "$SUITE_DIR/.git" ] || { echo "ARCHIVE: FAILED ($SUITE_DIR is not a git checkout)" >&2; exit 1; }

# Untracked top-level entries under evidence/insight-reference (git prints a directory once, with a trailing '/').
mapfile -t EVIDENCE < <(git -C "$SUITE_DIR" -c core.quotepath=off ls-files --others --directory -- "$EVIDENCE_REL" \
  | sed 's#/$##' | sort)
# Backup copies of the retired unit files (the units themselves are removed by the installers, T-594).
mapfile -t UNIT_BAKS < <(find "$UNIT_DIR" -maxdepth 1 \( -name 'mia-insight-reference.service.bak*' \
  -o -name 'mia-insight-compare.service.bak*' -o -name 'mia-insight-compare.timer.bak*' \) -printf '%f\n' 2>/dev/null | sort)

total=$(( ${#EVIDENCE[@]} + ${#UNIT_BAKS[@]} ))
if [ "$total" -eq 0 ]; then
  echo "ARCHIVE: NOTHING TO DO (no untracked $EVIDENCE_REL entries, no retired unit backups in $UNIT_DIR)"
  exit 0
fi
echo "Retired Insight copy: $total item(s) to archive into $ARCHIVE_ROOT/<time>/"
for e in "${EVIDENCE[@]}"; do echo "  evidence  $SUITE_DIR/$e"; done
for u in "${UNIT_BAKS[@]}"; do echo "  unit-bak  $UNIT_DIR/$u"; done
if [ "$APPLY" -ne 1 ]; then echo "ARCHIVE: DRY RUN (nothing changed; re-run with --apply)"; exit 0; fi

DEST="$ARCHIVE_ROOT/$(date +%Y%m%dT%H%M%S)"
[ -e "$DEST" ] && { echo "ARCHIVE: FAILED ($DEST already exists; run again in a second)" >&2; exit 1; }
install -d -m 0750 "$DEST/evidence" "$DEST/systemd"

# Copy (preserving modes, owners and times), then hash the copies, then verify the originals against the hashes.
for e in "${EVIDENCE[@]}"; do cp -a -- "$SUITE_DIR/$e" "$DEST/evidence/"; done
for u in "${UNIT_BAKS[@]}"; do cp -a -- "$UNIT_DIR/$u" "$DEST/systemd/"; done
( cd "$DEST" && find evidence systemd -type f -print0 | sort -z | xargs -0 -r sha256sum ) > "$DEST/MANIFEST.sha256"
{
  echo "T-506 (D-34) archive of the retired second Insight copy"
  echo "created: $(date -Is)  host: $(hostname)  suite: $SUITE_DIR  suite HEAD: $(git -C "$SUITE_DIR" rev-parse --short HEAD 2>/dev/null || echo unknown)"
  echo "evidence/ = untracked entries of $SUITE_DIR/$EVIDENCE_REL ; systemd/ = backups from $UNIT_DIR"
  echo "restore: cp -a evidence/* $SUITE_DIR/$EVIDENCE_REL/   (verify first: sha256sum -c MANIFEST.sha256)"
} > "$DEST/README.txt"

# Verify the ORIGINALS match the manifest (same relative layout under a mapping of evidence/ and systemd/).
verify_fail=0
while IFS= read -r line; do
  sum="${line%%  *}"; rel="${line#*  }"
  case "$rel" in
    evidence/*) src="$SUITE_DIR/$EVIDENCE_REL/${rel#evidence/}" ;;
    systemd/*)  src="$UNIT_DIR/${rel#systemd/}" ;;
    *) verify_fail=1; continue ;;
  esac
  got="$(sha256sum -- "$src" 2>/dev/null | cut -d' ' -f1 || true)"
  [ "$got" = "$sum" ] || { echo "  mismatch: $src" >&2; verify_fail=1; }
done < "$DEST/MANIFEST.sha256"
if [ "$verify_fail" -ne 0 ]; then
  echo "ARCHIVE: FAILED (copy did not verify; originals left in place, partial copy kept at $DEST)" >&2
  exit 1
fi
files=$(wc -l < "$DEST/MANIFEST.sha256")

# Only now take the originals out of their old place (the verified copy in $DEST is the archive).
for e in "${EVIDENCE[@]}"; do rm -rf -- "${SUITE_DIR:?}/$e"; done
for u in "${UNIT_BAKS[@]}"; do rm -f -- "${UNIT_DIR:?}/$u"; done
echo "ARCHIVE: OK ($total item(s), $files file(s) verified by sha256) -> $DEST"
