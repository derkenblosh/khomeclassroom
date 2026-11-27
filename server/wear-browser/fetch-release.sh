#!/usr/bin/env bash
# Download Samsung Internet for Wear OS (armeabi-v7a) through gluetun.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
OUT="$ROOT/apk"
VERSION="${WATCH_BROWSER_VERSION:-5.0.00.9}"
EXPECTED_SHA="${WATCH_BROWSER_SHA256:-c34b5401f8ec839901c817594ff946c2273c19a6194380d11c4cd7dd1ac81456}"
APK_NAME="SamsungInternet-Wear-${VERSION}.apk"
URL="${WATCH_BROWSER_URL:-https://download.apk.now/apks/samsung-internet-browser-wear-os/500009000/samsung-internet-browser-wear-os-5-0-00-9-android-apk-download.apk}"
PATH="$HOME/.local/bin:$PATH"

if ! command -v with-vpn >/dev/null; then
  echo "with-vpn missing at $HOME/.local/bin/with-vpn" >&2
  exit 1
fi

mkdir -p "$OUT"
cd "$OUT"

if [[ -f "$APK_NAME" ]]; then
  have="$(sha256sum "$APK_NAME" | awk '{print $1}')"
  if [[ "$have" == "$EXPECTED_SHA" ]]; then
    echo "Already have $APK_NAME ($EXPECTED_SHA)"
    exit 0
  fi
  echo "Existing APK hash mismatch; re-downloading"
  rm -f "$APK_NAME"
fi

echo "Downloading $URL"
with-vpn curl -fL --retry 3 --retry-delay 2 -A "Mozilla/5.0" -o "$APK_NAME" "$URL"
have="$(sha256sum "$APK_NAME" | awk '{print $1}')"
if [[ "$have" != "$EXPECTED_SHA" ]]; then
  echo "SHA256 mismatch: got $have expected $EXPECTED_SHA" >&2
  rm -f "$APK_NAME"
  exit 1
fi
echo "$EXPECTED_SHA" > "${APK_NAME}.sha256"
echo "OK $OUT/$APK_NAME"
