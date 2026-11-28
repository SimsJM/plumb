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

# Free space, in KB, on the filesystem holding Docker's data. A full disk once surfaced only as
# "sqlite3 disk I/O error".
disk_line() { { df -Pk /var/lib/docker 2>/dev/null || df -Pk /; } | tail -n 1; }
avail_kb() { disk_line | awk '{print $4}'; }
prune() {
  # Every rebuild leaves the old image and its build cache behind, which filled a 4 GB disk in a
  # day. plumb:local and plumb:prev are tagged, so only the untagged leftovers go. Pruning drops
  # the build cache, so the next build is a full one; that is fine.
  docker image prune -f >/dev/null
  docker builder prune -f >/dev/null
}

echo "Deploying $sha"
cd "$DIR"
if [ "$(avail_kb)" -lt 1048576 ]; then
  echo "Less than 1 GB free for Docker; pruning old images first."
  prune
  if [ "$(avail_kb)" -lt 1048576 ]; then
    echo "Deploy refused: still under 1 GB free after pruning. Free some disk space on the container." >&2
    echo "Filesystem 1K-blocks Used Available Capacity Mounted on" >&2
    disk_line >&2
    exit 1
  fi
fi
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
curl -fsSL "https://codeload.github.com/$REPO/tar.gz/$sha" -o "$tmp/src.tgz"

# Back up the database with SQLite's own backup, so a WAL-mode copy is consistent.
docker exec plumb python -c "import sqlite3; sqlite3.connect('/data/plumb.db').backup(sqlite3.connect('/data/plumb.db.bak-predeploy'))"
docker tag plumb:local plumb:prev
prune

# Replace only tracked files; .env, config.yml, docker-compose.yml and data/ aren't in the repo.
# The old tree is kept in $tmp so a failed pre-flight can put it back.
tracked="src tests docs scripts deploy .github"
tar -czf "$tmp/old.tgz" --exclude=./data --exclude=./.env --exclude=./config.yml \
  --exclude=./docker-compose.yml --exclude=./.deployed-sha .
# shellcheck disable=SC2086
rm -rf $tracked
tar -xzf "$tmp/src.tgz" --strip-components=1

# Pre-flight: build the new image without touching the running container, then run its config
# check against the real mounts and .env. `run` publishes no ports (no --service-ports), so it
# can't clash with the running container's port 8080.
if ! docker compose build plumb || ! out=$(docker compose run --rm --no-deps -T plumb plumb --check 2>&1); then
  echo "Deploy refused: Plumb config check failed for $sha. The running container was not touched." >&2
  echo "${out:-the image failed to build}" >&2
  # Put the previous source tree and image tag back, so a later manual `compose up` is the old one.
  # shellcheck disable=SC2086
  rm -rf $tracked
  tar -xzf "$tmp/old.tgz"
  docker tag plumb:prev plumb:local
  exit 1
fi

if docker compose up -d --build && healthy; then
  echo "$sha" >.deployed-sha
  echo "Deployed $sha"
else
  echo "Deploy of $sha failed its health check; rolling back to plumb:prev" >&2
  docker compose logs --tail 40 plumb >&2 || true
  docker tag plumb:prev plumb:local
  docker compose up -d
  exit 1
fi
