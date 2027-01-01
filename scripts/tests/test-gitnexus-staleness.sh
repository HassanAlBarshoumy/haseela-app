#!/usr/bin/env bash
# Proves the staleness check catches a stale index and passes a fresh one.
#   bash scripts/tests/test-gitnexus-staleness.sh
set -uo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
CHECK="$HERE/gitnexus-staleness.sh"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
fails=0

write_manifest() { printf '{\n  "commit": "%s",\n  "indexed_at": "2027-01-01T00:00:00Z"\n}\n' "$1" > "$2"; }

expect() { # name expected_code actual_code
  if [ "$2" = "$3" ]; then printf 'PASS %s\n' "$1"; else printf 'FAIL %s (expected exit %s, got %s)\n' "$1" "$2" "$3"; fails=$((fails+1)); fi
}

write_manifest "aaaaaaaa11111111111111111111111111111111" "$TMP/old.json"
bash "$CHECK" "$TMP/old.json" "bbbbbbbb22222222222222222222222222222222" >"$TMP/out1" 2>&1
expect "stale index is rejected" 1 $?
grep -q 'STALE' "$TMP/out1" && printf 'PASS stale message printed\n' || { printf 'FAIL stale message missing\n'; fails=$((fails+1)); }

write_manifest "bbbbbbbb22222222222222222222222222222222" "$TMP/fresh.json"
bash "$CHECK" "$TMP/fresh.json" "bbbbbbbb22222222222222222222222222222222" >"$TMP/out2" 2>&1
expect "fresh index is accepted" 0 $?

write_manifest "bbbbbbbb22222222222222222222222222222222" "$TMP/short.json"
bash "$CHECK" "$TMP/short.json" "bbbbbbbb" >"$TMP/out3" 2>&1
expect "short sha still matches" 0 $?

printf '{"no_commit": true}\n' > "$TMP/bad.json"
bash "$CHECK" "$TMP/bad.json" "bbbbbbbb2222" >/dev/null 2>&1
expect "manifest without a commit is an error" 2 $?

if [ "$fails" -ne 0 ]; then printf '\n%s test(s) failed\n' "$fails"; exit 1; fi
printf '\nall staleness tests passed\n'
