#!/bin/bash
# Build Classroom Watch APK on docker-svr.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
IMAGE=classroom-android-build:local
HOST="${WATCH_HOST:-khomeclassroom.duckdns.org}"
TOKEN_FILE="${WATCH_TOKEN_FILE:-/home/james/.config/classroom/watch_token}"

cd "$ROOT"
docker build -t "$IMAGE" -f Dockerfile.android .

ARGS=(
  --rm
  --network host
  -e WATCH_HOST="$HOST"
  -e GRADLE_USER_HOME=/gradle-home
  -e "GRADLE_OPTS=-Dorg.gradle.daemon=false -Dorg.gradle.jvmargs=-Xmx3g"
  -v "$ROOT":/src
  -v classroom-wearos-gradle:/gradle-home
)
if [[ -f "$TOKEN_FILE" ]]; then
  ARGS+=(-v "$TOKEN_FILE":/secrets/watch_token:ro)
fi

docker run "${ARGS[@]}" "$IMAGE" gradle --no-daemon assembleDebug

echo
echo "APK: $ROOT/app/build/outputs/apk/debug/app-debug.apk"
echo "Sideload from docker-svr (not the laptop):"
echo "  export PATH=\"\$HOME/bin:\$PATH\"   # first SSH session after install-host.sh"
echo "  bash $ROOT/sideload.sh WATCH_IP:CONNECT_PORT"
