#!/usr/bin/env bash
# Generate a versioned release note from non-merge commits since the previous CalVer tag.
set -euo pipefail
repo="$(git rev-parse --show-toplevel)"
version="${1:-}"
target="${2:-HEAD}"
output="${3:-$repo/docs/releases/$version.md}"
[[ "$version" =~ ^[0-9]{4}\.[0-9]{2}\.[0-9]{2}-[0-9]+$ ]] || { echo "Usage: release-notes.sh YYYY.MM.DD-N [commit] [output]" >&2; exit 2; }
target="$(git -C "$repo" rev-parse --verify "$target^{commit}")"
pattern='[0-9][0-9][0-9][0-9].[0-9][0-9].[0-9][0-9]-[0-9]*'
previous=""
while IFS= read -r candidate; do
  [ -n "$candidate" ] || continue
  [ "$candidate" = "$version" ] && continue
  earliest="$(printf '%s\n%s\n' "$candidate" "$version" | sort -V | head -1)"
  if [ "$earliest" = "$candidate" ]; then previous="$candidate"; break; fi
done < <(git -C "$repo" tag --merged "$target" --list "$pattern" --sort=-version:refname)
if [ -n "$previous" ]; then
  range="$previous..$target"
  previous_line="Previous CalVer tag: $previous"
else
  range="$target"
  previous_line="Previous CalVer tag: none"
fi
commits="$(git -C "$repo" log --no-merges --format='- %s (%h)' "$range")"
mkdir -p "$(dirname "$output")"
tmp="$(mktemp "${output}.XXXXXX")"
trap 'rm -f -- "$tmp"' EXIT
{
  printf '# MarketMind %s\n\n' "$version"
  printf '%s\n' "$previous_line"
  printf 'Release commit: %s\n\n' "${target:0:12}"
  printf '## Changes\n\n'
  printf '%s\n' "${commits:- - No non-merge commits in this range.}"
} > "$tmp"
if [ -e "$output" ]; then
  if cmp -s "$tmp" "$output"; then exit 0; fi
  echo "Refusing to replace existing release note: $output" >&2
  exit 1
fi
mv -- "$tmp" "$output"
trap - EXIT
printf 'Generated %s\n' "$output"
