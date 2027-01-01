#!/usr/bin/env bash
# Is the index built on the same commit as the code?
#
#   bash scripts/gitnexus-staleness.sh <manifest.json|-> <commit>
#
# <manifest.json> is gitnexus-index.json (the artifact manifest); "-" reads stdin.
# <commit> is the code commit to compare against (default: git rev-parse HEAD).
# Exit: 0 fresh, 1 stale, 2 unreadable manifest.
set -euo pipefail

man="${1:?usage: gitnexus-staleness.sh <manifest.json|-> [commit]}"
head="${2:-$(git rev-parse HEAD 2>/dev/null || true)}"
[ -n "$head" ] || { echo "no commit to compare against" >&2; exit 2; }

if [ "$man" = "-" ]; then body="$(cat)"; else
  [ -f "$man" ] || { echo "manifest not found: $man" >&2; exit 2; }
  body="$(cat "$man")"
fi

idx="$(printf '%s' "$body" | sed -n 's/.*"commit"[[:space:]]*:[[:space:]]*"\([0-9a-fA-F]\{7,40\}\)".*/\1/p' | head -n1)"
built="$(printf '%s' "$body" | sed -n 's/.*"indexed_at"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -n1)"
[ -n "$idx" ] || { echo "manifest has no commit field" >&2; exit 2; }

short() { printf '%s' "$1" | cut -c1-8; }
echo "index commit: $(short "$idx")${built:+ (built $built)}"
echo "code commit : $(short "$head")"

case "$head" in
  "$idx"*) echo "verdict: fresh"; exit 0 ;;
esac
case "$idx" in
  "$head"*) echo "verdict: fresh"; exit 0 ;;
esac
echo "verdict: STALE — the index was built on $(short "$idx"), the code is at $(short "$head")"
exit 1
