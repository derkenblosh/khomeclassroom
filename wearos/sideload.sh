#!/usr/bin/env bash
# Sideload Classroom Watch. Always remove the old package first so a new
# signing key can replace it. testOnly APKs can have device admin stripped via ADB.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
ADB="${ADB:-$HOME/bin/adb}"
if [[ ! -x "$ADB" ]]; then
  ADB=/home/james/docker/android-tools/adb
fi
APK="${SIDELOAD_APK:-$ROOT/app/build/outputs/apk/debug/app-debug.apk}"
PKG="org.khome.classroom.watch"
ADMIN="$PKG/.AdminReceiver"

usage() {
  cat <<EOF
Usage:
  bash sideload.sh                         # replace on currently connected devices
  bash sideload.sh WATCH_IP:CONNECT_PORT   # adb connect, then replace
  bash sideload.sh pair WATCH_IP:PAIR_PORT # wireless pairing (code on the watch)
  bash sideload.sh uninstall [SERIAL]
  bash sideload.sh devices

APK (override with SIDELOAD_APK=...):
  $APK
EOF
}

if [[ ! -x "$ADB" ]]; then
  echo "adb wrapper missing. On docker-svr: bash /home/james/docker/android-tools/install-host.sh" >&2
  exit 1
fi

serial=""
cmd="${1:-install}"
case "$cmd" in
  -h|--help|help)
    usage
    exit 0
    ;;
  devices)
    "$ADB" devices -l
    exit 0
    ;;
  pair)
    shift
    if [[ $# -lt 1 ]]; then
      echo "Need PAIR_IP:PORT from the watch Wireless debugging screen." >&2
      exit 1
    fi
    exec "$ADB" pair "$1"
    ;;
  uninstall)
    serial="${2:-}"
    ;;
  install)
    ;;
  *:*)
    echo "Connecting $cmd ..."
    "$ADB" connect "$cmd"
    serial="$cmd"
    ;;
  *)
    usage >&2
    exit 1
    ;;
esac

adb_s() {
  if [[ -n "$serial" ]]; then
    "$ADB" -s "$serial" "$@"
  else
    "$ADB" "$@"
  fi
}

STOCK_DIALERS=(
  com.google.android.dialer
  com.google.android.apps.wearable.phone
)

enable_stock_dialers() {
  local p
  for p in "${STOCK_DIALERS[@]}"; do
    adb_s shell pm enable --user 0 "$p" >/dev/null 2>&1 || true
  done
}

claim_dialer_role() {
  adb_s shell cmd role add-role-holder android.app.role.CALL_SCREENING "$PKG" >/dev/null 2>&1 || true
  adb_s shell cmd role add-role-holder --user 0 android.app.role.CALL_SCREENING "$PKG" >/dev/null 2>&1 || true
  adb_s shell cmd role add-role-holder android.app.role.DIALER "$PKG" >/dev/null 2>&1 || true
  adb_s shell cmd role add-role-holder --user 0 android.app.role.DIALER "$PKG" >/dev/null 2>&1 || true
  adb_s shell telecom set-default-dialer "$PKG" >/dev/null 2>&1 || true
}

hide_stock_incoming_ui() {
  local holders
  holders="$(adb_s shell cmd role get-role-holders android.app.role.DIALER 2>/dev/null || true)"
  if [[ "$holders" != *"$PKG"* ]]; then
    echo "DIALER role is not $PKG yet ($holders). Leaving stock Phone enabled."
    return 0
  fi
  local p
  for p in "${STOCK_DIALERS[@]}"; do
    adb_s shell pm disable-user --user 0 "$p" >/dev/null 2>&1 || true
  done
}

strip_and_uninstall() {
  enable_stock_dialers
  adb_s shell dpm remove-active-admin "$ADMIN" >/dev/null 2>&1 || true
  adb_s uninstall "$PKG" >/dev/null 2>&1 || true
}

if [[ "$cmd" == "uninstall" ]]; then
  strip_and_uninstall
  echo "Uninstalled $PKG (or it was not present)."
  exit 0
fi

if [[ ! -f "$APK" ]]; then
  echo "APK not found: $APK" >&2
  echo "Build first: cd $ROOT && bash build-apk.sh" >&2
  exit 1
fi

REL="${APK#/home/james/docker/}"
if [[ "$REL" != "$APK" ]]; then
  CONTAINER_APK="/work/$REL"
else
  CONTAINER_APK="$APK"
fi

echo "Removing previous $PKG if present (signature mismatch is expected)..."
strip_and_uninstall
echo "Installing $APK (testOnly replace)"
adb_s install -t -r "$CONTAINER_APK"
adb_s shell pm grant "$PKG" android.permission.WRITE_SECURE_SETTINGS >/dev/null 2>&1 || true
adb_s shell pm grant "$PKG" android.permission.READ_PHONE_STATE >/dev/null 2>&1 || true
adb_s shell pm grant "$PKG" android.permission.READ_CALL_LOG >/dev/null 2>&1 || true
adb_s shell pm grant "$PKG" android.permission.CALL_PHONE >/dev/null 2>&1 || true
adb_s shell pm grant "$PKG" android.permission.ANSWER_PHONE_CALLS >/dev/null 2>&1 || true
adb_s shell pm grant "$PKG" android.permission.READ_CONTACTS >/dev/null 2>&1 || true
adb_s shell pm grant "$PKG" android.permission.WRITE_CONTACTS >/dev/null 2>&1 || true
adb_s shell pm grant "$PKG" android.permission.POST_NOTIFICATIONS >/dev/null 2>&1 || true
adb_s shell pm grant "$PKG" android.permission.ACCESS_NOTIFICATION_POLICY >/dev/null 2>&1 || true
adb_s shell appops set "$PKG" GET_USAGE_STATS allow >/dev/null 2>&1 || true
claim_dialer_role
hide_stock_incoming_ui
adb_s shell settings put global call_twinning_state 0 >/dev/null 2>&1 || true
adb_s shell settings put system vibrate_when_ringing 0 >/dev/null 2>&1 || true
echo
echo "DIALER:     $(adb_s shell cmd role get-role-holders android.app.role.DIALER 2>/dev/null | tr -d '\r')"
echo "SCREENING:  $(adb_s shell cmd role get-role-holders android.app.role.CALL_SCREENING 2>/dev/null | tr -d '\r')"
echo "On the watch: open PhoneJr to call out or add contacts. Incoming calls stay on the line but should not show a screen."
