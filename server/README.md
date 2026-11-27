# Classroom desks

Remote **screen grid + take control** for student Windows PCs you administer, plus **Edge kiosk** with an allow-list and parent approval for new sites.

First target: **DESKTOP-6RJFNJ4**, signed in as **Kaleb.Daniel.koenig@outlook.com**.

This is ordinary remote administration (like MeshCentral / school lab software). The agent is visible in Apps and as “Classroom Desk Agent”. It is not hidden spyware.

## What you get

| Need | How |
|------|-----|
| See screens on a grid, click for full screen, take control | [MeshCentral](https://meshcentral.com/) at `https://<CLASSROOM_HOST>/` |
| Works at home and away | Agent makes an **outbound HTTPS** connection (school Wi‑Fi usually allows 443). Same DuckDNS name on LAN via AdGuard split-horizon |
| Edge-only kiosk | Windows Assigned Access (Pro) for Kaleb’s account |
| School sites only | Edge `URLAllowlist` / `URLBlocklist` |
| New site → alert → allow always / allow once / ask each time / block | Portal at `/gate/` + admin page at `/gate/admin/` (optional Home Assistant phone buttons) |

Kiosk off = normal Windows desktop. Kiosk on = that account only runs Edge, starting at the school-site portal. The PC checks the server about once a minute.

## Do not send these in chat

- Microsoft / Outlook passwords
- MFA codes or authenticator screenshots
- Recovery keys

Sign in **on the PC**, in **MeshCentral’s own webpage**, or in **Home Assistant**. I only need a DuckDNS hostname and a one-time elevated install on the student PC.

## You still need to provide

1. **Sit at DESKTOP-6RJFNJ4** signed in as **your admin Microsoft account**, with an elevated PowerShell, once.
2. Optional: extra school sites beyond the defaults (Classroom, Docs, Drive, Khan, Canvas, Clever, IXL, …).
3. Optional: Home Assistant companion notify entity if you want phone buttons (`notify.mobile_app_…`).

Hostname in use: **khomeclassroom.duckdns.org**.

## Deploy on docker-svr

```bash
bash /home/james/docker/classroom/deploy.sh
```

From this Windows repo (after the files are on SVR):

```powershell
ssh -i $env:USERPROFILE\.ssh\svr_docker svr "bash /home/james/docker/classroom/deploy.sh"
```

Open MeshCentral, **create your account immediately**, then set `MESH_ALLOW_NEW_ACCOUNTS=false` in `.env` and re-run `deploy.sh`.

## Student PC (one-time)

1. In MeshCentral: **My Account → Add device group** named `Students` → download the **Windows Mesh Agent**.
2. Copy `deploy/classroom/windows` to the PC (USB or `\\192.168.11.11\…` if you share it).
3. Elevated PowerShell:

```powershell
cd C:\path\to\windows
.\Install-Classroom.ps1 `
  -ClassroomHost "YOURNAME.duckdns.org" `
  -DeviceToken "<DEVICE_TOKEN from svr .env>" `
  -AdminToken "<admin_token file on svr>" `
  -StudentAccount "Kaleb.Daniel.koenig@outlook.com" `
  -MeshAgentPath "C:\Users\...\Downloads\meshagent.exe"
```

Kaleb must have signed into Windows at least once (Assigned Access needs that profile).

## Day to day

- **Watch / control:** `https://<CLASSROOM_HOST>/` → device **DESKTOP-6RJFNJ4** → **Desktop**. MeshCentral’s device list is the grid; click a card for full screen and mouse/keyboard.
- **Kiosk on/off:** `https://<CLASSROOM_HOST>/gate/admin/` (admin token) or `Enable-Kiosk.ps1` / `Disable-Kiosk.ps1` on the PC. The student session is signed off so kiosk (or the desktop) can start.
- **Site request:** student uses the portal “Ask to use this site”. You get the admin page (and HA, if configured). Choices:
  - **Allow always** — added to Edge allow-list
  - **Allow once** — two hours, then they must ask again
  - **Ask each time** — not permanently allowed; each visit needs a request (session still granted for two hours after you approve)
  - **Block** — permanently denied

After an allow-list change, Edge is restarted on the kiosk so the new policy applies.

## Layout on disk

| Path | Role |
|------|------|
| `deploy/classroom/` | This stack (repo) |
| `/home/james/docker/classroom/` | Live copy on SVR |
| `/home/james/.config/classroom/` | Secrets, MeshCentral data, SQLite, tokens |
| `C:\Program Files\Classroom\` | Scripts + `config.json` on the student PC |

## Notes

- Windows **Home** cannot do Assigned Access kiosk; this PC is **Pro**.
- Kiosk uses **fullscreen Edge**, not InPrivate public-browsing, so school Google login can persist.
- YouTube and the open web are **not** on the default allow-list.
- If Assigned Access rejects the Microsoft account, say so — fallback is a local kiosk account (Edge still used; Windows login would change).
