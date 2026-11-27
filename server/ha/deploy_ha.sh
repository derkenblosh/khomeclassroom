#!/usr/bin/env bash
# Optional: merge classroom HA package + automation into the live Home Assistant config.
set -euo pipefail
HA="${HA:-/home/james/docker/automation/homeassistant/config}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$ROOT/ha"

mkdir -p "$HA/packages"
cp -a "$SRC/classroom_kiosk.yaml" "$HA/packages/"
sed -i 's/\r$//' "$HA/packages/classroom_kiosk.yaml"

python3 <<'PY'
from pathlib import Path
import re
auto_path = Path("/home/james/docker/automation/homeassistant/config/automations.yaml")
src = Path("/home/james/docker/classroom/ha/classroom_kiosk_automations.yaml").read_text()
aid = "classroom_site_request_action"
t = auto_path.read_text() if auto_path.exists() else ""
t = re.sub(rf"(?ms)^- id: {re.escape(aid)}\n.*?(?=^- id: |\Z)", "", t)
t = re.sub(r"\n{3,}", "\n\n", t).rstrip() + "\n"
idx = src.find("- id:")
auto_path.write_text(t + "\n" + src[idx:])
print("merged automation", aid)
PY

echo "Reload HA automations / restart Home Assistant, then fill input_text.classroom_host and classroom_admin_token."
