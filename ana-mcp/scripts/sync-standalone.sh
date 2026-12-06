#!/usr/bin/env bash
#
# Publish this folder to the standalone mirror repo.
#
#   ./scripts/sync-standalone.sh
#   MIRROR_REPO=you/other-repo ./scripts/sync-standalone.sh
#
# ai_projects/ana-mcp is the source of truth; smkalle/ana-mcp is a mirror.
# This copies the folder over a fresh clone of the mirror, commits if anything
# changed, and pushes. Requires `gh auth login` or working git credentials.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MIRROR_REPO="${MIRROR_REPO:-smkalle/ana-mcp}"
MIRROR_BRANCH="${MIRROR_BRANCH:-main}"
NAME="$(git -C "$ROOT" config user.name 2>/dev/null || echo 'ana-mcp bot')"
EMAIL="$(git -C "$ROOT" config user.email 2>/dev/null || echo 'noreply@example.com')"
REV="$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown)"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "==> cloning $MIRROR_REPO"
git clone --depth 1 --branch "$MIRROR_BRANCH" \
  "https://github.com/$MIRROR_REPO.git" "$TMP/mirror" >/dev/null 2>&1

echo "==> syncing $ROOT -> mirror"
if command -v rsync >/dev/null 2>&1; then
  rsync -a --delete --exclude '.git/' "$ROOT/" "$TMP/mirror/"
else
  (cd "$TMP/mirror" && find . -mindepth 1 -maxdepth 1 -not -name .git -exec rm -rf {} +)
  (cd "$ROOT" && tar --exclude=.git -cf - .) | (cd "$TMP/mirror" && tar -xf -)
fi

cd "$TMP/mirror"
git add -A
if git diff --cached --quiet; then
  echo "==> already in sync, nothing to publish"
  exit 0
fi

git -c user.name="$NAME" -c user.email="$EMAIL" \
  commit -q -m "Mirror ai_projects/ana-mcp @ $REV"
echo "==> pushing"
git push -q origin "HEAD:$MIRROR_BRANCH"
echo "==> published $(git rev-parse --short HEAD) to $MIRROR_REPO"
