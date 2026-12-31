#!/bin/sh
# Runs a command in the development container, for example:
#   scripts/raidcloud/dev.sh uv run pytest tests/raidcloud
# DEV_DOCKER_ARGS adds docker options (a network, a mount, environment).
set -eu
cd "$(dirname "$0")/../.."
cache="${XDG_CACHE_HOME:-$HOME/.cache}/raidcloud-uploader-dev"
mkdir -p "$cache"
image=raidcloud-uploader-dev
docker image inspect "$image" >/dev/null 2>&1 || docker build -t "$image" scripts/raidcloud
# shellcheck disable=SC2086
exec docker run --rm --init -u "$(id -u):$(id -g)" -v "$PWD":/src -v "$cache":/work \
  -e QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-offscreen}" ${DEV_DOCKER_ARGS:-} "$image" "$@"
