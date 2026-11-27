#!/usr/bin/env bash
# Poll the Pixel Watch over wireless ADB. Banned browsers/mail: uninstall user
# apps, disable/hide system apps. Keep Watchtastic on the current release APK.
set -u
POLL="${WATCH_BAN_POLL_SECONDS:-15}"
BANNED_FILE="${BANNED_FILE:-/config/watch_banned_packages}"
PENDING_FILE="${PENDING_FILE:-/config/watch_pending_uninstall}"
REQUIRED_PKG="org.khome.classroom.watch"
WATCHTASTIC_PKG="${WATCHTASTIC_PKG:-com.watchtastic}"
WATCHTASTIC_VERSION="${WATCHTASTIC_VERSION:-1.5.0}"
WATCHTASTIC_APK="${WATCHTASTIC_APK:-/opt/watchtastic/Watchtastic-${WATCHTASTIC_VERSION}-release.apk}"
STATE_DIR="${WATCH_BAN_STATE_DIR:-/config/watch-ban-state}"
SIDELOAD_SCRIPT="${WATCH_SIDELOAD_SCRIPT:-/scripts/sideload-apks.sh}"
DESIRED_FILE="${WATCH_DEBUG_FILE:-/config/watch_sideload/desired}"
QUEUE_DIR="${WATCH_SIDELOAD_DIR:-/config/watch_sideload/queue}"
ACTIVE_POLL="${WATCH_BAN_ACTIVE_POLL:-10}"
HA_URL="${HA_URL:-http://192.168.11.11:8123}"
HA_NOTIFY_SERVICE="${HA_NOTIFY_SERVICE:-notify.notify}"
HA_TOKEN_FILE="${HA_TOKEN_FILE:-/secrets/ha_token}"
ADMIN_URL="${WATCH_BAN_ADMIN_URL:-https://khomeclassroom.duckdns.org/gate/admin/}"

mkdir -p "$STATE_DIR"
log() {
  echo "$(date -Is 2>/dev/null || date) $*" | tee -a "$STATE_DIR/watch-ban.log" >/proc/1/fd/1 2>/dev/null || echo "$(date) $*" >> "$STATE_DIR/watch-ban.log"
}
log "watch-ban started poll=${POLL}s"

load_pkg_file() {
  local file="$1"
  [[ -f "$file" ]] || return 0
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%%#*}"
    line="${line//$'\r'/}"
    line="${line#"${line%%[![:space:]]*}"}"
    line="${line%"${line##*[![:space:]]}"}"
    [[ -z "$line" ]] && continue
    [[ "$line" == "$REQUIRED_PKG" || "$line" == "$WATCHTASTIC_PKG" ]] && continue
    BANNED+=("$line")
  done < "$file"
}

load_banned() {
  BANNED=()
  load_pkg_file "$BANNED_FILE"
  load_pkg_file "$PENDING_FILE"
  if [[ ${#BANNED[@]} -eq 0 ]]; then
    BANNED=(com.android.chrome)
  fi
}

pick_serial() {
  adb devices 2>/dev/null | awk '
    /_adb-tls-connect\._tcp/ { mdns=$1; next }
    /\tdevice($|[[:space:]])/ { print $1; exit }
    END { if (mdns != "") print mdns }
  '
}

notify_ha() {
  local title="$1" message="$2" tag="$3"
  local token=""
  if [[ -f "$HA_TOKEN_FILE" ]]; then
    token="$(tr -d '\r\n' < "$HA_TOKEN_FILE")"
  fi
  if [[ -z "$token" ]]; then
    echo "HA token missing; skip notify: $title" >&2
    return 1
  fi
  local domain="${HA_NOTIFY_SERVICE%%.*}"
  local name="${HA_NOTIFY_SERVICE#*.}"
  if [[ "$name" == "$HA_NOTIFY_SERVICE" ]]; then
    domain="notify"
    name="notify"
  fi
  local json="{\"title\":\"${title}\",\"message\":\"${message}\",\"data\":{\"tag\":\"${tag}\",\"importance\":\"high\",\"url\":\"${ADMIN_URL}\"}}"
  if ! wget -qO- --header="Authorization: Bearer ${token}" --header="Content-Type: application/json" \
    --post-data="$json" "${HA_URL%/}/api/services/${domain}/${name}" >/dev/null 2>&1; then
    echo "HA notify failed: $title" >&2
    return 1
  fi
  echo "HA notify sent: $title"
}

package_present() {
  local serial="$1" pkg="$2"
  local out
  out="$(adb -s "$serial" shell pm path "$pkg" 2>/dev/null || true)"
  case "$out" in
    package:*) return 0 ;;
    *) return 1 ;;
  esac
}

package_enabled() {
  local serial="$1" pkg="$2"
  adb -s "$serial" shell pm list packages -e 2>/dev/null | tr -d '\r' | grep -qx "package:${pkg}"
}

# Uninstall user apps; disable/hide anything that cannot be removed (Gmail, other system apps).
suppress_package() {
  local serial="$1" pkg="$2"
  adb -s "$serial" uninstall "$pkg" >/dev/null 2>&1 || true
  adb -s "$serial" shell pm uninstall --user 0 "$pkg" >/dev/null 2>&1 || true
  if ! package_present "$serial" "$pkg"; then
    return 0
  fi
  adb -s "$serial" shell pm disable-user --user 0 "$pkg" >/dev/null 2>&1 || true
  adb -s "$serial" shell pm hide --user 0 "$pkg" >/dev/null 2>&1 || true
  adb -s "$serial" shell cmd package hide --user 0 "$pkg" >/dev/null 2>&1 || true
  if package_enabled "$serial" "$pkg"; then
    return 1
  fi
  return 0
}

ensure_watchtastic() {
  local serial="$1"
  if [[ ! -f "$WATCHTASTIC_APK" ]]; then
    log "watchtastic apk missing: $WATCHTASTIC_APK"
    return 1
  fi
  local have=""
  if package_present "$serial" "$WATCHTASTIC_PKG"; then
    have="$(adb -s "$serial" shell dumpsys package "$WATCHTASTIC_PKG" 2>/dev/null \
      | awk -F= '/versionName/{gsub(/[\r ]/,"",$2); print $2; exit}')"
  fi
  if [[ -n "$have" && "$have" == "$WATCHTASTIC_VERSION"* ]]; then
    return 0
  fi
  log "installing watchtastic have=${have:-missing} want=$WATCHTASTIC_VERSION"
  local out
  out="$(adb -s "$serial" install -r -t "$WATCHTASTIC_APK" 2>&1)" || true
  if echo "$out" | grep -qiE 'Success'; then
    log "watchtastic installed $WATCHTASTIC_VERSION"
    return 0
  fi
  log "watchtastic install failed: ${out:0:200}"
  return 1
}

sideload_active() {
  if [[ -f "$DESIRED_FILE" ]] && [[ "$(tr -d ' \r\n' < "$DESIRED_FILE")" == "1" ]]; then
    return 0
  fi
  shopt -s nullglob
  local f
  for f in "$QUEUE_DIR"/*.meta; do
    grep -q '^status=queued$' "$f" 2>/dev/null && return 0
    grep -q '^status=installing$' "$f" 2>/dev/null && return 0
  done
  return 1
}

while true; do
  load_banned
  if [[ -x "$SIDELOAD_SCRIPT" || -f "$SIDELOAD_SCRIPT" ]]; then
    bash "$SIDELOAD_SCRIPT" || true
  fi
  serial="$(pick_serial)"
  if [[ -z "$serial" ]]; then
    log "no adb device"
    sleep "$POLL"
    continue
  fi
  ensure_watchtastic "$serial" || true
  for pkg in "${BANNED[@]}"; do
    [[ "$pkg" == "$REQUIRED_PKG" || "$pkg" == "$WATCHTASTIC_PKG" ]] && continue
    flag="$STATE_DIR/${pkg}.present"
    if package_present "$serial" "$pkg" && package_enabled "$serial" "$pkg"; then
      log "FOUND $pkg on $serial — hide/uninstall"
      if suppress_package "$serial" "$pkg"; then
        log "suppressed $pkg"
      else
        log "still enabled after hide: $pkg"
      fi
      if [[ ! -f "$flag" ]]; then
        notify_ha \
          "Pixel Watch: blocked app hidden" \
          "${pkg} was on the watch and has been uninstalled or hidden. It is never allowed." \
          "watch-ban-${pkg}"
        date -Is > "$flag"
        echo "$(date -Is) ALERT $pkg" >> "$STATE_DIR/alerts.log"
        log "ALERT $pkg"
      fi
    elif package_present "$serial" "$pkg"; then
      log "already hidden $pkg"
      rm -f "$flag"
    else
      rm -f "$flag"
    fi
  done
  required="$REQUIRED_PKG"
  reqflag="$STATE_DIR/required-missing.present"
  if ! package_present "$serial" "$required"; then
    log "REQUIRED APP MISSING $required"
    if [[ ! -f "$reqflag" ]]; then
      notify_ha \
        "Pixel Watch: Classroom Watch removed" \
        "Classroom Watch is missing. Uninstall is not allowed." \
        "watch-required-missing"
      date -Is > "$reqflag"
      echo "$(date -Is) ALERT missing $required" >> "$STATE_DIR/alerts.log"
    fi
  else
    rm -f "$reqflag"
  fi
  wtflag="$STATE_DIR/watchtastic-missing.present"
  if ! package_present "$serial" "$WATCHTASTIC_PKG"; then
    log "WATCHTASTIC MISSING $WATCHTASTIC_PKG"
    if [[ ! -f "$wtflag" ]]; then
      notify_ha \
        "Pixel Watch: Watchtastic missing" \
        "Watchtastic is not installed. It will be pushed when wireless debugging is on." \
        "watch-watchtastic-missing"
      date -Is > "$wtflag"
    fi
  else
    rm -f "$wtflag"
  fi
  if sideload_active; then
    sleep "$ACTIVE_POLL"
  else
    sleep "$POLL"
  fi
done
