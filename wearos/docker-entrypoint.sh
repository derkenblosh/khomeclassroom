#!/bin/bash
set -euo pipefail
cd /src

HOST="${WATCH_HOST:-khomeclassroom.duckdns.org}"
TOKEN=""
if [[ -f /secrets/watch_token ]]; then
  TOKEN="$(tr -d '\r\n' </secrets/watch_token)"
fi

cat > /src/local.properties <<EOF
sdk.dir=/opt/android-sdk
watch.host=${HOST}
watch.token=${TOKEN}
watch.device=${WATCH_DEVICE:-Classroom-Watch}
EOF

if [[ -z "${TOKEN}" ]]; then
  echo "WARN: /secrets/watch_token missing; APK will be built without a watch token."
fi

exec "$@"
