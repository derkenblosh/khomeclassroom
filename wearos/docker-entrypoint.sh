#!/bin/bash
set -euo pipefail
cd /src

# PLAY_PUBLIC=1 → empty host/token for first-run setup (Play Store builds).
# Otherwise default sideload host; override with WATCH_HOST.
if [[ "${PLAY_PUBLIC:-0}" == "1" ]]; then
  HOST=""
  TOKEN=""
else
  HOST="${WATCH_HOST:-khomeclassroom.duckdns.org}"
  TOKEN=""
  if [[ -f /secrets/watch_token ]]; then
    TOKEN="$(tr -d '\r\n' </secrets/watch_token)"
  fi
fi

{
  echo "sdk.dir=/opt/android-sdk"
  echo "watch.host=${HOST}"
  echo "watch.token=${TOKEN}"
  echo "watch.device=${WATCH_DEVICE:-Classroom-Watch}"
  if [[ -f /secrets/play.properties ]]; then
    # play.storePassword / play.keyAlias / play.keyPassword
    cat /secrets/play.properties
  fi
} > /src/local.properties

if [[ "${PLAY_PUBLIC:-0}" != "1" && -z "${TOKEN}" ]]; then
  echo "WARN: /secrets/watch_token missing; APK will be built without a watch token."
fi

exec "$@"
