#!/bin/bash
# Build a Play-ready release AAB with empty gate host/token (first-run setup).
# Requires play-release.keystore + play.* in local.properties.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
IMAGE=classroom-android-build:local

cd "$ROOT"
if [[ ! -f play-release.keystore ]]; then
  echo "Missing play-release.keystore — generate upload key first." >&2
  exit 1
fi
if ! grep -q '^play.storePassword=' local.properties 2>/dev/null; then
  echo "Missing play.storePassword in local.properties" >&2
  exit 1
fi

PLAY_PROPS=$(mktemp)
trap 'rm -f "$PLAY_PROPS"' EXIT
grep -E '^play\.' local.properties > "$PLAY_PROPS"

docker build -t "$IMAGE" -f Dockerfile.android .

docker run --rm --network host \
  -e PLAY_PUBLIC=1 \
  -e GRADLE_USER_HOME=/gradle-home \
  -e "GRADLE_OPTS=-Dorg.gradle.daemon=false -Dorg.gradle.jvmargs=-Xmx3g" \
  -v "$ROOT":/src \
  -v classroom-wearos-gradle:/gradle-home \
  -v "$PLAY_PROPS":/secrets/play.properties:ro \
  -v "$ROOT/play-release.keystore":/src/play-release.keystore:ro \
  "$IMAGE" gradle --no-daemon bundleRelease

AAB="$ROOT/app/build/outputs/bundle/release/app-release.aab"
echo
echo "AAB: $AAB"
ls -la "$AAB"
echo "Upload this to Play Console once Create app is unlocked."
