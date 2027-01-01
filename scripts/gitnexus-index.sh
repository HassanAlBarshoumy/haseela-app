#!/usr/bin/env bash
# Download the prebuilt GitNexus index for the private app source and register it.
#
#   bash scripts/gitnexus-index.sh                  # latest successful run, current checkout
#   bash scripts/gitnexus-index.sh --run 53166517302
#   bash scripts/gitnexus-index.sh --repo /path/to/haseela
#
# The index is built by .github/workflows/gitnexus-index.yml (public repo, free
# minutes) and carries no source text. This script only moves it into place and
# repairs the absolute paths the runner recorded, so `gitnexus status/impact`
# accept it without any manual step.
#
# Token: needs a PAT that can read Actions artifacts of this public repo.
#   export GH_TOKEN=...   (or GITHUB_TOKEN, or pass --token-file PATH)
# The token is only used for the download request and never written anywhere.
#
# Requires: curl, tar, python3, and the gitnexus CLI (or npx with Node 22.18+).

set -euo pipefail

OWNER_REPO="${GITNEXUS_INDEX_REPO:-HassanAlBarshoumy/haseela-app}"
WORKFLOW="gitnexus-index.yml"
VERSION="${GITNEXUS_VERSION:-1.6.12}"
RUN_ID=""
REPO_DIR=""
TOKEN_FILE=""

while [ $# -gt 0 ]; do
  case "$1" in
    --run) RUN_ID="$2"; shift 2 ;;
    --repo) REPO_DIR="$2"; shift 2 ;;
    --token-file) TOKEN_FILE="$2"; shift 2 ;;
    --repo-slug) OWNER_REPO="$2"; shift 2 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

say() { printf '%s\n' "$*" >&2; }

CLI="${GITNEXUS_BIN:-}"
if [ -z "$CLI" ]; then
  if command -v gitnexus >/dev/null 2>&1; then CLI="gitnexus"
  else CLI="npx --yes gitnexus@$VERSION"; fi
fi


if [ -z "$REPO_DIR" ]; then
  REPO_DIR="$(git rev-parse --show-toplevel 2>/dev/null || true)"
fi
[ -n "$REPO_DIR" ] || { say "not in a git checkout; pass --repo PATH"; exit 1; }
cd "$REPO_DIR"

token() {
  if [ -n "$TOKEN_FILE" ]; then cat "$TOKEN_FILE"
  elif [ -n "${GH_TOKEN:-}" ]; then printf '%s' "$GH_TOKEN"
  elif [ -n "${GITHUB_TOKEN:-}" ]; then printf '%s' "$GITHUB_TOKEN"
  elif command -v gh >/dev/null 2>&1; then gh auth token 2>/dev/null || true
  fi
}
TOK="$(token)"
if [ -z "$TOK" ]; then
  say "no GitHub token (set GH_TOKEN, GITHUB_TOKEN, or run 'gh auth login'):"
  say "  the published index cannot be downloaded, so this checkout is indexed locally."
  say "  this takes a few minutes and needs no token."
  rm -rf .gitnexus
  # shellcheck disable=SC2086
  $CLI analyze --skip-agents-md --skip-skills --pdg . 2>&1 | grep -vE '"level"' | tail -3 || true
  [ -d .gitnexus ] || { say "local analysis produced no .gitnexus"; exit 1; }
  say "done: .gitnexus built locally for $REPO_DIR"
  exit 0
fi

api() { curl -fsSL -H "Authorization: Bearer $TOK" -H "Accept: application/vnd.github+json" "$@"; }

if [ -z "$RUN_ID" ]; then
  RUN_ID="$(api "https://api.github.com/repos/$OWNER_REPO/actions/workflows/$WORKFLOW/runs?status=success&per_page=1" \
    | python3 -c "import json,sys; r=json.load(sys.stdin)['workflow_runs']; print(r[0]['id'] if r else '')")"
  [ -n "$RUN_ID" ] || { say "no successful run of $WORKFLOW yet"; exit 1; }
fi
say "using run $RUN_ID"

ART_URL="$(api "https://api.github.com/repos/$OWNER_REPO/actions/runs/$RUN_ID/artifacts" \
  | python3 -c "import json,sys
arts=[a for a in json.load(sys.stdin)['artifacts'] if a['name']=='gitnexus-index']
print(arts[0]['archive_download_url'] if arts else '')")"
[ -n "$ART_URL" ] || { say "run $RUN_ID has no gitnexus-index artifact"; exit 1; }


TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
say "downloading artifact"
api -L "$ART_URL" -o "$TMP/art.zip"
( cd "$TMP" && unzip -q art.zip )
[ -f "$TMP/gitnexus-index.tar.gz" ] || { say "artifact has no gitnexus-index.tar.gz"; exit 1; }

HEAD_SHA="$(git rev-parse HEAD)"
if ! bash "$(dirname "$0")/gitnexus-staleness.sh" "$TMP/gitnexus-index.json" "$HEAD_SHA"; then
  say "refusing the published index: it was not built on this checkout"
  say "building locally instead (this takes a few minutes)"
  rm -rf .gitnexus
  # shellcheck disable=SC2086
  $CLI analyze --skip-agents-md --skip-skills --pdg . 2>&1 | grep -vE '"level"' | tail -3 || true
  [ -d .gitnexus ] || { say "local analysis produced no .gitnexus"; exit 1; }
  say "done: .gitnexus built locally for $REPO_DIR"
  exit 0
fi

rm -rf .gitnexus
mkdir -p .gitnexus
tar -xzf "$TMP/gitnexus-index.tar.gz" -C .gitnexus

# The runner records its own absolute paths; rewrite them to this checkout so
# the storage resolver treats the index as owned instead of foreign.
python3 - "$REPO_DIR" <<'PY'
import json, os, sys
root = sys.argv[1]
for name in ('meta.json', 'gitnexus.json'):
    p = os.path.join(root, '.gitnexus', name)
    if not os.path.exists(p):
        continue
    m = json.load(open(p, encoding='utf-8'))
    m['repoPath'] = root
    m['storagePath'] = os.path.join(root, '.gitnexus')
    json.dump(m, open(p, 'w', encoding='utf-8'))
    print('patched', name, '->', root)
PY

if [ -f "$TMP/gitnexus-index.json" ]; then
  python3 - "$TMP/gitnexus-index.json" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
s = m.get('stats', {})
print(f"index commit {m.get('commit','')[:8]} built {m.get('indexed_at')}: "
      f"{s.get('files')} files, {s.get('nodes')} nodes, {s.get('edges')} edges, "
      f"{s.get('processes')} flows, {s.get('embeddings')} embeddings")
PY
fi

# This index is built with PDG (statement-level blocks). Semantic search is
# off by design: the embeddings are not generated for these runs.
#
# shellcheck disable=SC2086
$CLI index . 2>&1 | grep -vE '"level"' || true
say "done: .gitnexus registered for $REPO_DIR"
