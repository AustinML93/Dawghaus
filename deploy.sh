#!/bin/bash
# DawgHaus deploy/update script for OMV and Linux servers.
# Pulls latest code, refreshes images, recreates containers. Safe to run repeatedly.
# Live state in data/ is not in git, and this script never touches it.
#
# Usage: ./deploy.sh

set -euo pipefail
cd "$(dirname "$0")"

# Everything runs inside main() so bash has read the whole script before
# git pull replaces this file underneath it.
main() {
  echo "=== DawgHaus 🐺 — Deploy / Update ==="

  # Never stash: that is how siren counts and votes used to disappear.
  if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
    echo "STOP: tracked files were edited on this box. Nothing was changed."
    git status --short --untracked-files=no
    echo "Commit those edits in the repo, or 'git checkout -- <file>' to drop them, then re-run."
    exit 1
  fi

  echo "[1/4] Pulling latest code..."
  git pull --ff-only
  git log --oneline -3 | sed 's/^/      /'

  echo "[2/4] Pulling base images..."
  docker compose pull

  echo "[3/4] Recreating containers..."
  # --force-recreate is required: nginx.conf is a single-file bind mount, and
  # git pull replaces the file (new inode), so a plain restart keeps serving the
  # OLD config. Recreating re-binds the mount to the current file.
  docker compose up -d --force-recreate

  echo "[4/4] Status:"
  docker compose ps
  echo "Running on http://localhost:1889   Logs: docker compose logs -f   Bow down. 🐺"
}

main "$@"
exit
