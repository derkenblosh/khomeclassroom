#!/usr/bin/env bash
# Install queued APKs when wireless ADB is up. Called from watch-ban.sh.
set -u
QUEUE_DIR="${WATCH_SIDELOAD_DIR:-/config/watch_sideload/queue}"
DESIRED_FILE="${WATCH_DEBUG_FILE:-/config/watch_sideload/desired}"
LAST_SERIAL_FILE="${WATCH_SIDELOAD_DIR:-/config/watch_sideload}/last_serial"

sideload_log() {
  echo "$(date -Is 2>/dev/null || date) $*"
}

pick_serial() {
  adb devices 2>/dev/null | awk '
    /_adb-tls-connect\._tcp/ { mdns=$1; next }
    /\tdevice($|[[:space:]])/ { print $1; exit }
    END { if (mdns != "") print mdns }
  '
}

meta_get() {
  local file="$1" key="$2"
  [[ -f "$file" ]] || return 0
  awk -F= -v k="$key" '$1==k { sub(/^[^=]+=/, ""); print; exit }' "$file"
}

meta_set() {
  local file="$1" key="$2" value="$3"
  local tmp="${file}.tmp"
  if [[ -f "$file" ]]; then
    awk -F= -v k="$key" -v v="$value" '
      BEGIN { found=0 }
      $1==k { print k "=" v; found=1; next }
      { print }
      END { if (!found) print k "=" v }
    ' "$file" > "$tmp"
  else
    printf '%s=%s\n' "$key" "$value" > "$tmp"
  fi
  mv -f "$tmp" "$file"
}

mkdir -p "$QUEUE_DIR"
queued=0
just_auto_off=0
shopt -s nullglob
for meta in "$QUEUE_DIR"/*.meta; do
  [[ "$(meta_get "$meta" status)" == "queued" ]] || continue
  queued=1
  serial="$(pick_serial)"
  if [[ -z "$serial" ]]; then
    sideload_log "apk queue waiting for adb"
    break
  fi
  printf '%s\n' "$serial" > "$LAST_SERIAL_FILE"
  id="$(basename "$meta" .meta)"
  apk="$QUEUE_DIR/${id}.apk"
  if [[ ! -f "$apk" ]]; then
    meta_set "$meta" status error
    meta_set "$meta" error "apk missing"
    sideload_log "missing apk for $id"
    continue
  fi
  meta_set "$meta" status installing
  meta_set "$meta" error ""
  sideload_log "installing $id on $serial"
  out="$(adb -s "$serial" install -r -t "$apk" 2>&1)" || true
  if echo "$out" | grep -qiE 'Success'; then
    meta_set "$meta" status ok
    sideload_log "installed $id"
    if [[ "$(meta_get "$meta" auto_off)" == "1" ]]; then
      just_auto_off=1
    fi
  else
    meta_set "$meta" status error
    meta_set "$meta" error "${out:0:400}"
    sideload_log "install failed $id: ${out:0:200}"
  fi
done

# Only auto-off after an install that happened in this pass. Do not keep
# rewriting desired=0 forever because an old job still has auto_off=1.
still_queued=0
for meta in "$QUEUE_DIR"/*.meta; do
  st="$(meta_get "$meta" status)"
  [[ "$st" == "queued" || "$st" == "installing" ]] && still_queued=1
done
if [[ "${just_auto_off:-0}" -eq 1 && "$still_queued" -eq 0 ]]; then
  mkdir -p "$(dirname "$DESIRED_FILE")"
  printf '0\n' > "$DESIRED_FILE"
  for meta in "$QUEUE_DIR"/*.meta; do
    if [[ "$(meta_get "$meta" status)" == "ok" && "$(meta_get "$meta" auto_off)" == "1" ]]; then
      meta_set "$meta" auto_off 0
    fi
  done
  sideload_log "auto-off wireless debug after successful installs"
fi
