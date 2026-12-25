#!/bin/bash -p
# Installs or updates the server version. Run on the server: sudo bash install.sh <claudebridge.tgz> [data.tgz]
# data/ and projects/ stay as they are; data.tgz (tools/server_data.py) is only taken while no keys are saved.
set -euo pipefail
umask 022
root=${ROOT:-/DATA/Apps/ModelEngines/ClaudeBridge}
package=$(readlink -f "${1:-}") data=${2:+$(readlink -f "$2")}
fail() { echo "$1"; exit 1; }
[ "$(id -u)" = 0 ] || fail "Run this with sudo."
[ -f "$package" ] || fail "Give the package: install.sh <claudebridge.tgz> [data.tgz]"

mkdir -p "$root"
cd "$root"
stage=$(mktemp -d "$root/.install-XXXXXX")
trap 'rm -rf "${stage:?}"' EXIT
tar -xzf "$package" --no-same-owner --no-same-permissions -C "$stage"
[ -f "$stage/Dockerfile" ] && [ -d "$stage/src" ] || fail "The package is not ClaudeBridge."
for name in "$stage"/* "$stage/.dockerignore"; do
  target=$(basename "$name")
  case $target in data|projects) continue ;; esac
  rm -rf "${root:?}/$target"
  mv "$name" "$root/$target"
done

bridge=data/home/.claude-bridge
mkdir -p "$bridge" data/config projects
if [ -n "$data" ]; then
  if [ -e "$bridge/routers.json" ]; then
    echo "Saved keys exist already, so the data package was not used."
  else
    tar -xzf "$data" --no-same-owner -C data
    echo "Moved the saved keys and settings in."
  fi
fi
chown -R 1000:1000 data
chown 1000:1000 projects
chmod 700 data

export DOCKER_CONFIG="$stage/docker"  # /root is read-only on ZimaOS
mkdir "$DOCKER_CONFIG"
echo "Building the image. The first time takes several minutes; each step shows here."
docker compose --progress plain build 2>&1 | tee "$stage/log" | { grep --line-buffered -E '^#[0-9]+ \[' || true; } || { tail -n 30 "$stage/log"; fail "The build failed. Nothing was restarted."; }
docker compose up -d 2>&1 | tail -n 3
for _ in $(seq 30); do
  if docker exec claudebridge curl -fsS -o /dev/null http://127.0.0.1:29654/health 2>/dev/null; then
    echo "ClaudeBridge is up."
    docker logs claudebridge 2>&1 | grep "Setup code" | tail -n 1 || true
    exit 0
  fi
  sleep 2
done
fail "Installed, but it does not answer yet. Look at: sudo docker logs claudebridge"
