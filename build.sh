#!/usr/bin/env bash
set -euo pipefail

if ! docker info >/dev/null 2>&1; then
  echo "Docker daemon is not running. Start Docker Desktop on macOS and retry." >&2
  exit 1
fi

mkdir -p dist

docker compose up --build

if [[ -f "dist/RobRunHelper.exe" ]]; then
  echo "Build succeeded: $(pwd)/dist/RobRunHelper.exe"
else
  echo "Build finished, but dist/RobRunHelper.exe was not found." >&2
  exit 1
fi
