#!/bin/sh
# Deploys one commit of Plumb into /opt/plumb. CI's deploy job calls it over SSH from the
# self-hosted runner, through a forced command, so the commit comes from an untrusted caller:
# it's only deployed if it is the current tip of main.
#
#   plumb-deploy <sha>
set -eu

REPO=SimsJM/plumb
DIR=/opt/plumb
sha=${1:-}

case $sha in *[!0-9a-f]* | "") echo "Not a commit SHA: '$sha'" >&2; exit 2 ;; esac
[ ${#sha} -eq 40 ] || { echo "Not a full 40-character SHA: $sha" >&2; exit 2; }

exec 9>/run/plumb-deploy.lock
flock 9

# Also stops an older run that finished CI late from overwriting a newer deploy.
tip=$(curl -fsS -H 'Accept: application/vnd.github.sha' "https://api.github.com/repos/$REPO/commits/main")
[ "$sha" = "$tip" ] || { echo "$sha isn't the tip of main ($tip); not deploying."; exit 0; }

healthy() {
  for _ in $(seq 30); do
    curl -fsS http://127.0.0.1:8080/healthz >/dev/null 2>&1 && return 0
    sleep 2
  done
  return 1
}

echo "Deploying $sha"
cd "$DIR"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
curl -fsSL "https://codeload.github.com/$REPO/tar.gz/$sha" -o "$tmp/src.tgz"

# Back up the database with SQLite's own backup, so a WAL-mode copy is consistent.
docker exec plumb python -c "import sqlite3; sqlite3.connect('/data/plumb.db').backup(sqlite3.connect('/data/plumb.db.bak-predeploy'))"
docker tag plumb:local plumb:prev
# Every rebuild leaves the old image and its build cache behind, which filled a 4 GB disk in a
# day. plumb:local and plumb:prev are tagged, so only the untagged leftovers go.
docker image prune -f >/dev/null
docker builder prune -f >/dev/null

# Replace only tracked files; .env, config.yml, docker-compose.yml and data/ aren't in the repo.
rm -rf src tests docs scripts deploy .github
tar -xzf "$tmp/src.tgz" --strip-components=1

if docker compose up -d --build && healthy; then
  echo "$sha" >.deployed-sha
  echo "Deployed $sha"
else
  echo "Deploy of $sha failed its health check; rolling back to plumb:prev" >&2
  docker tag plumb:prev plumb:local
  docker compose up -d
  exit 1
fi
