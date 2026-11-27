#!/usr/bin/env bash
# Deploy MeshCentral + site-request gate on Docker-SVR.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
DEST="${DEST:-/home/james/docker/classroom}"
CFG="${CFG:-/home/james/.config/classroom}"
EDGE="${EDGE:-/home/james/docker/edge}"
CADDY="${CADDY:-${EDGE}/Caddyfile}"
MARKER="# classroom-desks"

mkdir -p "$CFG/meshcentral-data" "$CFG/meshcentral-files" "$CFG/meshcentral-backups" "$DEST"
chmod 700 "$CFG"

if [[ ! -f "$CFG/.env" ]]; then
  cp "$ROOT/env.example" "$CFG/.env"
  chmod 600 "$CFG/.env"
  echo "Created $CFG/.env from env.example"
fi

# shellcheck disable=SC1091
set -a
# docker compose reads KEY=VAL; comments and blanks are fine
# shellcheck disable=SC1090
source "$CFG/.env"
set +a

if [[ -z "${CLASSROOM_HOST:-}" || "$CLASSROOM_HOST" == CHANGE-ME.duckdns.org ]]; then
  echo "Set CLASSROOM_HOST in $CFG/.env to a DuckDNS hostname (example: khomeclassroom.duckdns.org)"
  exit 1
fi

if [[ -z "${DEVICE_TOKEN:-}" ]]; then
  DEVICE_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
  if grep -q '^DEVICE_TOKEN=' "$CFG/.env"; then
    sed -i "s|^DEVICE_TOKEN=.*|DEVICE_TOKEN=${DEVICE_TOKEN}|" "$CFG/.env"
  else
    printf '\nDEVICE_TOKEN=%s\n' "$DEVICE_TOKEN" >>"$CFG/.env"
  fi
  echo "Generated DEVICE_TOKEN"
fi

if [[ -z "${MESH_SESSION_KEY:-}" ]]; then
  MESH_SESSION_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
  if grep -q '^MESH_SESSION_KEY=' "$CFG/.env"; then
    sed -i "s|^MESH_SESSION_KEY=.*|MESH_SESSION_KEY=${MESH_SESSION_KEY}|" "$CFG/.env"
  else
    printf '\nMESH_SESSION_KEY=%s\n' "$MESH_SESSION_KEY" >>"$CFG/.env"
  fi
  echo "Generated MESH_SESSION_KEY"
fi

touch "$CFG/ha_token"
chmod 600 "$CFG/ha_token" "$CFG/.env"
if [[ ! -s "$CFG/watch_token" ]]; then
  python3 -c 'import secrets; print(secrets.token_urlsafe(24))' >"$CFG/watch_token"
  chmod 600 "$CFG/watch_token"
  echo "Generated watch token at $CFG/watch_token"
fi
if [[ ! -s "$CFG/phone_token" ]]; then
  python3 -c 'import secrets; print(secrets.token_urlsafe(24))' >"$CFG/phone_token"
  chmod 600 "$CFG/phone_token"
  echo "Generated phone token at $CFG/phone_token"
fi

echo "==> DuckDNS: add ${CLASSROOM_HOST%%.duckdns.org} to SUBDOMAINS if missing"
if [[ -f "${EDGE}/.env" ]]; then
  CURRENT="$(grep '^SUBDOMAINS=' "${EDGE}/.env" | head -1 | cut -d= -f2- | tr -d '"' | tr -d "'")"
  CURRENT="${CURRENT:-derkenblosh,trikenfob}"
  NEED="${CLASSROOM_HOST%%.duckdns.org}"
  MERGED="$(printf '%s\n%s\n' "${CURRENT//,/$'\n'}" "${NEED}" | sed '/^$/d' | awk 'NF && !seen[$0]++' | paste -sd, -)"
  if [[ "${MERGED}" != "${CURRENT}" ]]; then
    if grep -q '^SUBDOMAINS=' "${EDGE}/.env"; then
      sed -i "s/^SUBDOMAINS=.*/SUBDOMAINS=${MERGED}/" "${EDGE}/.env"
    else
      echo "SUBDOMAINS=${MERGED}" >>"${EDGE}/.env"
    fi
    echo "    SUBDOMAINS -> ${MERGED}"
    (cd "${EDGE}" && docker compose up -d duckdns)
  else
    echo "    already present: ${CURRENT}"
  fi
else
  echo "    WARN: ${EDGE}/.env not found — add ${CLASSROOM_HOST%%.duckdns.org} to DuckDNS SUBDOMAINS manually"
fi

echo "==> LAN DNS split-horizon (hosts.lan + AdGuard rewrite)"
HOSTS_LAN="${HOME}/docker/dns/hosts.lan"
if [[ -f "${HOSTS_LAN}" ]] && ! grep -q "${CLASSROOM_HOST}" "${HOSTS_LAN}"; then
  echo "192.168.11.11  ${CLASSROOM_HOST}" >>"${HOSTS_LAN}"
  echo "    added ${CLASSROOM_HOST} to hosts.lan"
fi
if docker ps --format '{{.Names}}' | grep -qx adguardhome; then
  if ! docker exec adguardhome grep -q "domain: ${CLASSROOM_HOST}" /opt/adguardhome/conf/AdGuardHome.yaml 2>/dev/null; then
    docker cp adguardhome:/opt/adguardhome/conf/AdGuardHome.yaml /tmp/AdGuardHome.yaml
    python3 - "${CLASSROOM_HOST}" <<'PY'
import sys
from pathlib import Path
domain = sys.argv[1]
p = Path("/tmp/AdGuardHome.yaml")
text = p.read_text()
if f"domain: {domain}" in text:
    print("ALREADY")
    raise SystemExit(0)
anchor = (
    "    - domain: derkenblosh.duckdns.org\n"
    "      answer: 192.168.11.11\n"
    "      enabled: true\n"
)
insert = (
    anchor
    + f"    - domain: {domain}\n"
    + "      answer: 192.168.11.11\n"
    + "      enabled: true\n"
)
if anchor not in text:
    print("WARN: AdGuard rewrite anchor missing — add manually in UI")
    raise SystemExit(0)
p.write_text(text.replace(anchor, insert, 1))
print("INSERTED")
PY
    docker cp /tmp/AdGuardHome.yaml adguardhome:/opt/adguardhome/conf/AdGuardHome.yaml
    docker restart adguardhome
    echo "    AdGuard rewrite: ${CLASSROOM_HOST} -> 192.168.11.11"
  else
    echo "    AdGuard rewrite for ${CLASSROOM_HOST} already present"
  fi
fi

NEW_ACCOUNTS="${MESH_ALLOW_NEW_ACCOUNTS:-true}"
sed -e "s/__CLASSROOM_HOST__/${CLASSROOM_HOST}/g" \
    -e "s/__NEW_ACCOUNTS__/${NEW_ACCOUNTS}/g" \
    -e "s/__SESSION_KEY__/${MESH_SESSION_KEY}/g" \
    "$ROOT/config.json.template" >"$CFG/meshcentral-data/config.json"

cp -a "$ROOT/allowlist.default.json" "$CFG/allowlist.default.json"
if [[ "$(realpath "$ROOT")" != "$(realpath "$DEST")" ]]; then
  cp -a "$ROOT/compose.yaml" "$ROOT/config.json.template" "$ROOT/Caddyfile.snippet" "$ROOT/allowlist.default.json" "$ROOT/env.example" "$DEST/"
  cp -a "$ROOT/url-gate" "$DEST/"
  cp -a "$ROOT/windows" "$DEST/"
  cp -a "$ROOT/ha" "$DEST/"
  cp -a "$ROOT/deploy.sh" "$ROOT/README.md" "$DEST/" 2>/dev/null || cp -a "$ROOT/deploy.sh" "$DEST/"
fi

cd "$DEST"
export CLASSROOM_HOST MESH_ALLOW_NEW_ACCOUNTS HA_URL DEVICE_TOKEN MESH_SESSION_KEY
docker compose --env-file "$CFG/.env" up -d --build

if [[ -f "$CADDY" ]]; then
  snippet="$(sed "s/__CLASSROOM_HOST__/${CLASSROOM_HOST}/g" "$ROOT/Caddyfile.snippet")"
  if grep -q "$MARKER" "$CADDY"; then
    echo "Caddy already has the classroom site ($MARKER); leaving it in place."
  else
    {
      echo ""
      echo "$MARKER"
      echo "$snippet"
    } >>"$CADDY"
    echo "Appended classroom site to $CADDY"
  fi
  docker exec caddy caddy reload --config /etc/caddy/Caddyfile
else
  echo "WARNING: $CADDY not found. Add Caddyfile.snippet manually."
fi

sleep 2
docker ps --filter name=classroom- --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'

cat <<EOF

Classroom is up.

  MeshCentral (screen grid / remote control): https://${CLASSROOM_HOST}/
  Student portal / kiosk home:               https://${CLASSROOM_HOST}/gate/
  Admin (kiosk + site requests):             https://${CLASSROOM_HOST}/gate/admin/

  Admin token:  ${CFG}/admin_token
  Device token: DEVICE_TOKEN in ${CFG}/.env
  Watch token:  ${CFG}/watch_token
  Phone token:  ${CFG}/phone_token

Still needed (you do these; do not paste Microsoft passwords here):

  1. Open MeshCentral, create YOUR login, then set MESH_ALLOW_NEW_ACCOUNTS=false and re-run deploy.
  2. In MeshCentral: add device group "Students", download the Windows agent.
  3. On DESKTOP-6RJFNJ4 (admin account, elevated PowerShell):

       .\\Install-Classroom.ps1 -ClassroomHost "${CLASSROOM_HOST}" -DeviceToken "<DEVICE_TOKEN>" -AdminToken "<admin_token>" -MeshAgentPath "C:\\path\\to\\meshagent.exe"

  4. Turn kiosk on from the admin page.

EOF
