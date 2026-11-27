"""Classroom site-request portal and device poll API."""

from __future__ import annotations

import io
import logging
import os
import secrets
import threading
import zipfile
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .classify import classify_batch
from .site_classify import classify_sites
from .crx import build as build_crx
from .ha import load_token, notify_plain, notify_request, notify_youtube_request, notify_app_request
from .mesh import is_mesh_admin, list_mesh_devices
from .mesh_snap import get_snapshot_jpeg
from .pushutil import ensure_vapid, send_web_push
from .sites import ensure_favicon, fetch_page_title, host_from_pattern, pretty_site_name, safe_host
from .store import PHONE_DEVICE, Store
from .youtube import embed_url, fetch_metadata, parse_video_id, watch_url

log = logging.getLogger("classroom")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

CONFIG_DIR = Path(os.environ.get("CONFIG_DIR", "/config"))
HOST = os.environ.get("CLASSROOM_HOST", "localhost").strip()
DEVICE_NAME = os.environ.get("DEVICE_NAME", "DESKTOP-6RJFNJ4").strip()
HA_URL = os.environ.get("HA_URL", "http://192.168.11.11:8123").strip()
HA_TOKEN_FILE = os.environ.get("HA_TOKEN_FILE", "/secrets/ha_token")
HA_NOTIFY = os.environ.get("HA_NOTIFY_SERVICE", "notify.notify").strip()
ICON_DIR = CONFIG_DIR / "icons"
PORTAL = f"https://{HOST}/gate/"
MESH_DB = CONFIG_DIR / "meshcentral-data" / "meshcentral.db"
MESH_INTERNAL = os.environ.get("MESH_INTERNAL_URL", "http://classroom-mesh:4430").strip()

STATIC = Path(__file__).parent / "static"
WINDOWS_DIR = Path(os.environ.get("WINDOWS_DIR", "/windows"))
WINDOWS_FILES = (
    "Install-Classroom.ps1",
    "ClassroomLib.ps1",
    "Sync-Classroom.ps1",
    "Enable-Kiosk.ps1",
    "Disable-Kiosk.ps1",
    "Fix-KioskAccount.ps1",
    "Get-ClassroomStatus.ps1",
    "Apply-KioskNow.ps1",
    "Update-ClassroomScripts.ps1",
    "Install-ClassroomExtension.ps1",
    "Repair-Classroom.ps1",
    "Send-ClassroomScreenshot.ps1",
)
DEFAULT_ALLOW = Path(__file__).parent.parent / "allowlist.default.json"
if not DEFAULT_ALLOW.exists():
    DEFAULT_ALLOW = Path("/app/allowlist.default.json")

store = Store(CONFIG_DIR)
app = FastAPI(title="Classroom gate", docs_url=None, redoc_url=None)
app.mount("/gate/static", StaticFiles(directory=str(STATIC)), name="static")


def _device_token() -> str:
    env = os.environ.get("DEVICE_TOKEN", "").strip()
    if env:
        return env
    path = CONFIG_DIR / "device_token"
    if path.is_file():
        return path.read_text(encoding="utf-8").strip()
    token = secrets.token_urlsafe(24)
    path.write_text(token, encoding="utf-8")
    path.chmod(0o600)
    return token


def _admin_token() -> str:
    path = CONFIG_DIR / "admin_token"
    if path.is_file() and path.read_text(encoding="utf-8").strip():
        return path.read_text(encoding="utf-8").strip()
    token = secrets.token_urlsafe(24)
    path.write_text(token, encoding="utf-8")
    path.chmod(0o600)
    log.info("Wrote admin token to %s", path)
    return token


def _watch_token() -> str:
    env = os.environ.get("WATCH_TOKEN", "").strip()
    if env:
        return env
    path = CONFIG_DIR / "watch_token"
    if path.is_file() and path.read_text(encoding="utf-8").strip():
        return path.read_text(encoding="utf-8").strip()
    token = secrets.token_urlsafe(24)
    path.write_text(token, encoding="utf-8")
    path.chmod(0o600)
    log.info("Wrote watch token to %s", path)
    return token


def _phone_token() -> str:
    env = os.environ.get("PHONE_TOKEN", "").strip()
    if env:
        return env
    path = CONFIG_DIR / "phone_token"
    if path.is_file() and path.read_text(encoding="utf-8").strip():
        return path.read_text(encoding="utf-8").strip()
    token = secrets.token_urlsafe(24)
    path.write_text(token, encoding="utf-8")
    path.chmod(0o600)
    log.info("Wrote phone token to %s", path)
    return token


DEVICE_TOKEN = ""
ADMIN_TOKEN = ""
WATCH_TOKEN = ""
PHONE_TOKEN = ""
VAPID_PRIVATE = ""
VAPID_PUBLIC = ""
EXT_BUNDLE: dict = {}


@app.on_event("startup")
def _startup() -> None:
    global DEVICE_TOKEN, ADMIN_TOKEN, WATCH_TOKEN, PHONE_TOKEN, VAPID_PRIVATE, VAPID_PUBLIC, EXT_BUNDLE
    seed = DEFAULT_ALLOW if DEFAULT_ALLOW.exists() else Path("/config/allowlist.default.json")
    if not seed.exists():
        # compose copies the default into /config on first deploy
        seed = CONFIG_DIR / "allowlist.default.json"
    if seed.exists():
        store.seed_if_empty(seed, HOST, DEVICE_NAME)
    store.ensure_required_allows()
    store.ensure_classroom_devices()
    store.ensure_watch_email_blocks()
    store.relabel_generic_notes()
    store.refresh_video_embed_sessions()
    DEVICE_TOKEN = _device_token()
    ADMIN_TOKEN = _admin_token()
    WATCH_TOKEN = _watch_token()
    PHONE_TOKEN = _phone_token()
    try:
        VAPID_PRIVATE, VAPID_PUBLIC = ensure_vapid(CONFIG_DIR)
    except Exception:
        log.exception("VAPID setup failed")
    try:
        EXT_BUNDLE = build_crx(CONFIG_DIR, HOST, DEVICE_NAME, DEVICE_TOKEN)
        log.info("Edge extension id=%s", EXT_BUNDLE.get("id"))
    except Exception:
        log.exception("Edge extension pack failed")
        EXT_BUNDLE = {}
    log.info("Portal at %s  device=%s", PORTAL, DEVICE_NAME)


def _require_watch(authorization: str | None) -> None:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "watch token required")
    if authorization.split(" ", 1)[1] != WATCH_TOKEN:
        raise HTTPException(403, "bad watch token")


def _require_phone(authorization: str | None) -> None:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "phone token required")
    if authorization.split(" ", 1)[1] != PHONE_TOKEN:
        raise HTTPException(403, "bad phone token")


def _require_device(authorization: str | None) -> None:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "device token required")
    if authorization.split(" ", 1)[1] != DEVICE_TOKEN:
        raise HTTPException(403, "bad device token")


def _require_any_client(authorization: str | None) -> None:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "token required")
    token = authorization.split(" ", 1)[1]
    for expected in (PHONE_TOKEN, WATCH_TOKEN, DEVICE_TOKEN):
        if expected and _token_ok(token, expected):
            return
    raise HTTPException(403, "bad token")


def _token_ok(got: str, expected: str) -> bool:
    if not got or not expected or len(got) != len(expected):
        return False
    return secrets.compare_digest(got, expected)


def _client_ip(request: Request) -> str:
    xff = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if xff:
        return xff
    return request.client.host if request.client else ""


def _require_admin(
    authorization: str | None = None,
    cookie: str | None = None,
    client_ip: str = "",
) -> None:
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split(" ", 1)[1]
        if _token_ok(token, ADMIN_TOKEN):
            return
    if is_mesh_admin(
        cookie or "",
        session_key=os.environ.get("MESH_SESSION_KEY", "").strip(),
        db_path=MESH_DB,
        public_host=HOST,
        client_ip=client_ip,
        mesh_url=MESH_INTERNAL,
    ):
        return
    raise HTTPException(401, "admin login required")


def require_admin(
    request: Request,
    authorization: str | None = Header(default=None),
) -> None:
    _require_admin(authorization, request.headers.get("cookie"), _client_ip(request))


def _ha_token() -> str:
    return load_token(HA_TOKEN_FILE)


def _broadcast_push(audiences: list[str], title: str, body: str, url: str, tag: str, *, require_interaction: bool = False) -> None:
    if not VAPID_PRIVATE:
        return
    wanted = set(audiences)
    for sub in store.list_push_subs():
        if sub.get("audience") not in wanted:
            continue
        payload = {
            "title": title,
            "body": body,
            "url": url,
            "tag": tag,
            "requireInteraction": require_interaction,
        }
        try:
            send_web_push(sub, payload, VAPID_PRIVATE)
        except Exception:
            store.delete_push_sub(sub["endpoint"])


def _handle_freetime_events(events: list[str], ft: dict | None = None) -> None:
    remaining = int((ft or {}).get("remaining") or 0)
    admin = f"https://{HOST}/gate/admin/"
    portal = PORTAL
    for ev in events:
        if ev == "warn":
            mins = max(1, remaining // 60) if remaining else 5
            title = "Freetime ending soon"
            msg = f"About {mins} minute(s) left."
            notify_plain(HA_URL, _ha_token(), HA_NOTIFY, title, msg, admin_url=admin, tag="classroom-freetime-warn")
            _broadcast_push(["admin", "student"], title, msg, portal, "classroom-freetime-warn")
        elif ev == "over":
            title = "Freetime is over"
            msg = "Site limits are back on."
            notify_plain(HA_URL, _ha_token(), HA_NOTIFY, title, msg, admin_url=admin, tag="classroom-freetime-over")
            _broadcast_push(["admin", "student"], title, msg, portal, "classroom-freetime-over")


def _classify_rules(patterns: list[dict[str, str]]) -> None:
    if not patterns:
        return
    for item in classify_sites(patterns):
        store.set_rule_category(item["pattern"], item["category"], item.get("reason", ""))
        if "watch_ok" in item:
            store.set_rule_watch_ok(item["pattern"], item.get("watch_ok"), item.get("reason", ""))


def _classify_watch_pending() -> None:
    pending = store.rules_needing_watch()
    if not pending:
        return
    _classify_rules([{"pattern": r["pattern"], "note": r.get("note") or ""} for r in pending])


@app.on_event("startup")
def _classify_watch_on_boot() -> None:
    threading.Thread(target=_classify_watch_pending, daemon=True, name="watch-site-classify").start()


def _classify_after_decide_site(req_id: int) -> None:
    row = store.get_request(req_id)
    if not row:
        return
    from .store import _host_pattern

    pattern = _host_pattern(row["url"])
    label = row.get("host") or pattern
    _classify_rules([{"pattern": pattern, "note": label, "url": row["url"]}])


def _classify_after_decide_youtube(req_id: int) -> None:
    row = store.get_youtube_request(req_id)
    if not row:
        return
    pattern = store._youtube_rule_pattern(row["video_id"])
    _classify_rules([{"pattern": pattern, "note": row.get("title") or row["video_id"]}])


def _desired_payload() -> dict:
    out = store.desired(DEVICE_NAME, PORTAL)
    events = out.pop("freetime_events", [])
    _handle_freetime_events(events, out.get("freetime") or {})
    if EXT_BUNDLE.get("id"):
        out["edge_extension"] = {
            "id": EXT_BUNDLE["id"],
            "update_url": f"https://{HOST}/gate/ext/updates.xml",
            "zip_url": f"https://{HOST}/gate/ext/classroom-nav.zip",
            "version": str(EXT_BUNDLE.get("version") or "1.0.0"),
        }
    return out


class RequestSite(BaseModel):
    url: str = Field(min_length=3, max_length=2000)
    device: str = DEVICE_NAME


class Decide(BaseModel):
    decision: str


class YoutubeRequestBody(BaseModel):
    video_id: str = Field(min_length=3, max_length=32)
    url: str = ""
    device: str = DEVICE_NAME


class YoutubeFinishBody(BaseModel):
    video_id: str = Field(min_length=3, max_length=32)
    device: str = DEVICE_NAME


class KioskBody(BaseModel):
    kiosk: bool


class FreetimeBody(BaseModel):
    minutes: int | None = None
    end: bool = False


class RuleBody(BaseModel):
    pattern: str
    mode: str
    note: str = ""
    enabled: bool = True
    applies: str = "kiosk"


class RuleUpdate(BaseModel):
    pattern: str
    new_pattern: str | None = None
    mode: str | None = None
    note: str | None = None
    enabled: bool | None = None
    applies: str | None = None
    watch_ok: int | None = None


class RuleDelete(BaseModel):
    pattern: str


class BrowseEvent(BaseModel):
    url: str
    tab_id: int | None = None
    opened_at: float | None = None
    closed_at: float | None = None
    duration_sec: int | None = None


class BrowseEventsBody(BaseModel):
    device: str = DEVICE_NAME
    events: list[BrowseEvent] = Field(default_factory=list)


class DiagBody(BaseModel):
    text: str = Field(min_length=1, max_length=600000)


class WatchReport(BaseModel):
    model_config = ConfigDict(extra="ignore")
    device: str = ""
    manufacturer: str = ""
    android_sdk: int = 0
    reporter: str = ""
    reported_at: int | float = 0
    apps: list[dict] = Field(default_factory=list)
    events: list[dict] = Field(default_factory=list)
    usage: list[dict] = Field(default_factory=list)
    adb_wifi_enabled: bool | None = None
    secure_settings: bool | None = None


@app.get("/health")
@app.get("/gate/health")
def health() -> dict[str, str]:
    return {"ok": "true"}


@app.get("/gate")
@app.get("/gate/")
def portal() -> FileResponse:
    return FileResponse(STATIC / "portal.html")


@app.get("/gate/admin")
@app.get("/gate/admin/")
def admin_page() -> FileResponse:
    return FileResponse(STATIC / "admin.html")


@app.get("/gate/blocked")
@app.get("/gate/blocked/")
def blocked_page() -> FileResponse:
    return FileResponse(STATIC / "blocked.html")


@app.get("/gate/youtube")
@app.get("/gate/youtube/")
def youtube_page() -> FileResponse:
    return FileResponse(STATIC / "youtube.html")


@app.get("/gate/sw.js")
def service_worker() -> FileResponse:
    return FileResponse(
        STATIC / "sw.js",
        media_type="text/javascript",
        headers={"Service-Worker-Allowed": "/gate/", "Cache-Control": "no-cache"},
    )


@app.get("/gate/install")
@app.get("/gate/install/")
def install_page() -> FileResponse:
    return FileResponse(STATIC / "install.html")


def _windows_file(name: str) -> Path:
    if name not in WINDOWS_FILES:
        raise HTTPException(404, "unknown file")
    path = WINDOWS_DIR / name
    if not path.is_file():
        raise HTTPException(404, "windows scripts not mounted")
    return path


@app.get("/gate/install/classroom-windows.zip")
def install_zip() -> StreamingResponse:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in WINDOWS_FILES:
            path = _windows_file(name)
            zf.write(path, arcname=name)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="classroom-windows.zip"'},
    )


@app.get("/gate/install/{name}")
def install_file(name: str):
    path = _windows_file(name)
    return FileResponse(path, filename=name, media_type="text/plain")


@app.get("/gate/api/v1/device")
def device_state(authorization: str | None = Header(default=None)) -> dict:
    _require_device(authorization)
    return _desired_payload()


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


@app.get("/gate/api/v1/repair")
def repair_payload(_: None = Depends(require_admin)) -> dict:
    return {
        "device_token": DEVICE_TOKEN,
        "admin_token": ADMIN_TOKEN,
        "student_account": "kaleb.daniel.koenig@outlook.com",
        "classroom_host": HOST,
        "portal_url": PORTAL,
    }


@app.get("/gate/api/v1/repair.ps1")
def repair_script(_: None = Depends(require_admin)):
    body = "\n".join(
        [
            "#Requires -RunAsAdministrator",
            "Set-StrictMode -Version Latest",
            '$ErrorActionPreference = "Stop"',
            '$p = "$env:ProgramFiles\\Classroom\\config.json"',
            'if (-not (Test-Path $p)) { throw "Classroom is not installed at $p" }',
            "$j = Get-Content $p -Raw | ConvertFrom-Json",
            "$j.DeviceToken = " + _ps_quote(DEVICE_TOKEN),
            "$j.AdminToken = " + _ps_quote(ADMIN_TOKEN),
            "$j.StudentAccount = 'kaleb.daniel.koenig@outlook.com'",
            "$j.ClassroomHost = " + _ps_quote(HOST),
            "$j.PortalUrl = " + _ps_quote(PORTAL),
            '$j.GateUrl = ("https://{0}/gate" -f $j.ClassroomHost)',
            "$j | ConvertTo-Json | Set-Content $p -Encoding UTF8",
            'Remove-Item "$env:ProgramFiles\\Classroom\\state.json" -ErrorAction SilentlyContinue',
            'Write-Host "Updated classroom tokens and student account"',
            '$apply = "$env:ProgramFiles\\Classroom\\Apply-KioskNow.ps1"',
            "if (Test-Path $apply) { & $apply }",
            "",
        ]
    )
    return StreamingResponse(
        io.BytesIO(body.encode("ascii")),
        media_type="text/plain",
        headers={"Content-Disposition": 'attachment; filename="Repair-Classroom.ps1"'},
    )


@app.get("/gate/api/v1/admin/whoami")
def admin_whoami(
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict:
    _require_admin(authorization, request.headers.get("cookie"), _client_ip(request))
    auth = "mesh"
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split(" ", 1)[1]
        if _token_ok(token, ADMIN_TOKEN):
            auth = "token"
    return {"ok": True, "auth": auth}


@app.get("/gate/api/v1/admin/state")
def admin_state(_: None = Depends(require_admin)) -> dict:
    out = _desired_payload()
    site_pending = store.list_requests("pending")
    yt_pending = store.list_youtube_requests("pending")
    app_pending = store.list_app_requests("pending")
    out["pending"] = {
        "site": len(site_pending),
        "youtube": len(yt_pending),
        "app": len(app_pending),
        "site_requests": site_pending,
        "youtube_requests": yt_pending,
        "app_requests": app_pending,
    }
    out["browse_log"] = store.list_browse_log(DEVICE_NAME, limit=80)
    out["rule_activity"] = store.list_rule_activity(limit=60)
    return out


def _desk_dir() -> Path:
    d = CONFIG_DIR / "desk-snaps"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_device_name(name: str) -> str:
    cleaned = "".join(ch for ch in (name or "") if ch.isalnum() or ch in "._-")[:64]
    if not cleaned:
        raise HTTPException(400, "bad device")
    return cleaned


def _desk_snap_times() -> dict[str, float]:
    out: dict[str, float] = {}
    for path in _desk_dir().glob("*.jpg"):
        try:
            out[path.stem.lower()] = path.stat().st_mtime
        except OSError:
            continue
    return out


@app.get("/gate/api/v1/mesh/devices")
def mesh_devices(_: None = Depends(require_admin)) -> dict:
    devices = list_mesh_devices(MESH_DB, HOST)
    snaps = _desk_snap_times()
    for row in devices:
        stamp = snaps.get(str(row.get("name") or "").lower(), 0.0)
        row["desk_snap"] = bool(stamp)
        row["desk_snap_at"] = stamp
    return {
        "mesh_url": f"https://{HOST}/",
        "devices": devices,
        "online": sum(1 for d in devices if d["online"]),
        "count": len(devices),
    }


@app.get("/gate/api/v1/mesh/snapshot")
def mesh_snapshot(
    request: Request,
    node: str = "",
    id: str = "",
    refresh: int = 0,
    authorization: str | None = Header(default=None),
):
    require_admin(request, authorization)
    node_id = (node or id or "").strip()
    if not node_id.startswith("node/"):
        raise HTTPException(400, "bad device")
    known = {d["id"] for d in list_mesh_devices(MESH_DB, HOST)}
    if node_id not in known:
        log.warning("snapshot unknown device")
        raise HTTPException(404, "unknown device")
    jpeg = get_snapshot_jpeg(
        node_id=node_id,
        cookie=request.headers.get("cookie") or "",
        public_host=HOST,
        mesh_url=MESH_INTERNAL,
        client_ip=_client_ip(request),
        cache_dir=CONFIG_DIR / "snapshots",
        force=bool(refresh),
    )
    if not jpeg:
        raise HTTPException(404, "no snapshot")
    headers = {"Cache-Control": "no-store" if refresh else "private, max-age=15"}
    return Response(content=jpeg, media_type="image/jpeg", headers=headers)


@app.post("/gate/api/v1/desk/screenshot")
async def desk_screenshot(
    request: Request,
    authorization: str | None = Header(default=None),
    x_device_name: str | None = Header(default=None),
):
    _require_device(authorization)
    body = await request.body()
    if len(body) < 400 or body[:2] != b"\xff\xd8":
        raise HTTPException(400, "not jpeg")
    if len(body) > 2_500_000:
        raise HTTPException(413, "too large")
    name = _safe_device_name(x_device_name or DEVICE_NAME)
    path = _desk_dir() / f"{name}.jpg"
    path.write_bytes(body)
    log.info("desk screenshot device=%s bytes=%s", name, len(body))
    return {"ok": True, "device": name, "bytes": len(body)}


@app.get("/gate/api/v1/desk/snapshot")
def desk_snapshot(
    request: Request,
    device: str = "",
    authorization: str | None = Header(default=None),
):
    require_admin(request, authorization)
    name = _safe_device_name(device or DEVICE_NAME)
    path = _desk_dir() / f"{name}.jpg"
    if not path.is_file():
        raise HTTPException(404, "no snapshot")
    return FileResponse(
        path,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store"},
    )


@app.post("/gate/api/v1/kiosk")
def set_kiosk(body: KioskBody, _: None = Depends(require_admin)) -> dict:
    store.set_kiosk(DEVICE_NAME, body.kiosk)
    return _desired_payload()


@app.post("/gate/api/v1/freetime")
def set_freetime(body: FreetimeBody, _: None = Depends(require_admin)) -> dict:
    minutes = None if body.end else body.minutes
    result = store.set_freetime(DEVICE_NAME, minutes)
    _handle_freetime_events(result.get("events") or [], result.get("status") or {})
    return _desired_payload()


@app.get("/gate/api/v1/freetime")
def get_freetime() -> dict:
    events = store.tick_freetime(DEVICE_NAME)
    status = store.freetime_status(DEVICE_NAME)
    _handle_freetime_events(events, status)
    return {"freetime": status}


def _diag_dir() -> Path:
    d = CONFIG_DIR / "diagnostics"
    d.mkdir(parents=True, exist_ok=True)
    return d


@app.post("/gate/api/v1/diagnostics")
async def save_diagnostics(request: Request) -> dict:
    ctype = (request.headers.get("content-type") or "").lower()
    if "application/json" in ctype:
        data = await request.json()
        text = str(data.get("text") or "")
    else:
        text = (await request.body()).decode("utf-8", "replace")
    text = text.strip()
    if not text:
        raise HTTPException(400, "empty")
    if len(text) > 600000:
        raise HTTPException(413, "too large")
    folder = _diag_dir()
    stamp = __import__("datetime").datetime.now().strftime("%Y%m%d-%H%M%S")
    (folder / "latest.txt").write_text(text, encoding="utf-8")
    (folder / f"{stamp}.txt").write_text(text, encoding="utf-8")
    log.info("Saved diagnostics (%s bytes)", len(text))
    return {"ok": True, "bytes": len(text)}


@app.get("/gate/api/v1/diagnostics")
def get_diagnostics(_: None = Depends(require_admin)) -> dict:
    latest = _diag_dir() / "latest.txt"
    if not latest.is_file():
        return {"text": "", "updated": None}
    return {"text": latest.read_text(encoding="utf-8"), "updated": latest.stat().st_mtime}


@app.post("/gate/api/v1/watch/report")
def watch_report(body: WatchReport, authorization: str | None = Header(default=None)) -> dict:
    _require_watch(authorization)
    result = store.ingest_watch(body.model_dump())
    log.info("Watch report device=%s apps=%s events=%s", result.get("device"), result.get("apps"), result.get("events"))

    unknown = store.unclassified_watch_apps(body.apps or [])
    if unknown:
        items = classify_batch(unknown)
        by_pkg = {str(a["package"]): a for a in unknown}
        browsers = store.save_classifications(items, by_pkg)
        for b in browsers:
            pkg = b["package"]
            store.add_banned_package(pkg)
            msg = (
                f"AI flagged {b.get('label') or pkg} ({pkg}) as a web browser"
                f"{': ' + b['reason'] if b.get('reason') else ''}. Queued for removal."
            )
            store.add_automation_log("alert", "ai-browser", msg, pkg)
            notify_plain(
                HA_URL,
                load_token(HA_TOKEN_FILE),
                HA_NOTIFY,
                "Pixel Watch: AI blocked a browser",
                msg,
                admin_url=f"https://{HOST}/gate/admin/",
                tag=f"watch-ban-{pkg}",
            )

    for hit in result.get("banned_hits") or []:
        pkg = hit.get("package") or ""
        label = hit.get("label") or pkg
        store.add_automation_log(
            "alert",
            "banned-install",
            f"{label} ({pkg}) appeared on {hit.get('device')}. Never allowed — hide or uninstall queued.",
            pkg,
        )
        notify_plain(
            HA_URL,
            load_token(HA_TOKEN_FILE),
            HA_NOTIFY,
            "Pixel Watch: blocked browser installed",
            f"{label} ({pkg}) appeared on {hit.get('device')}. It is never allowed.",
            admin_url=f"https://{HOST}/gate/admin/",
            tag=f"watch-ban-{pkg}",
        )

    ours = "org.khome.classroom.watch"
    actions = store.watch_pending_actions(body.apps or [])
    result["uninstall"] = [p for p in actions["uninstall"] if p != ours]
    result["hide"] = [p for p in actions["hide"] if p != ours]
    result["policies"] = store.list_limits()
    result["web_hours"] = store.watch_web_hours()
    desired = store.wireless_debug_desired()
    if desired is not None:
        result["wireless_debug"] = desired
    return result


@app.get("/gate/api/v1/watch")
def watch_snapshot(_: None = Depends(require_admin)) -> dict:
    out = store.watch_snapshot()
    out["web_hours"] = store.watch_web_hours()
    return out


class WatchUninstall(BaseModel):
    package: str
    label: str = ""


class WatchLimit(BaseModel):
    package: str
    label: str = ""
    blocked: bool = False
    daily_limit_min: int | None = None
    window_start: str = ""
    window_end: str = ""
    clear: bool = False


class WatchLimitDelete(BaseModel):
    package: str = ""
    clear_all: bool = False


@app.post("/gate/api/v1/watch/uninstall")
def watch_uninstall(body: WatchUninstall, _: None = Depends(require_admin)) -> dict:
    try:
        row = store.queue_uninstall(body.package, body.label)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    store.add_automation_log(
        "info",
        "uninstall-queue",
        f"Admin queued uninstall of {row.get('label') or row['package']} ({row['package']}).",
        row["package"],
    )
    return {"ok": True, **row, "pending_uninstall": store.list_pending_uninstall()}


@app.post("/gate/api/v1/watch/limits")
def watch_limits(body: WatchLimit, _: None = Depends(require_admin)) -> dict:
    if body.clear:
        store.delete_limit(body.package)
        return {"ok": True, "limits": store.list_limits()}
    try:
        row = store.upsert_limit(
            body.package,
            label=body.label,
            blocked=body.blocked,
            daily_limit_min=body.daily_limit_min,
            window_start=body.window_start,
            window_end=body.window_end,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "limit": row, "limits": store.list_limits()}


@app.post("/gate/api/v1/watch/limits/delete")
def watch_limits_delete(body: WatchLimitDelete, _: None = Depends(require_admin)) -> dict:
    if body.clear_all:
        store.clear_limits()
    elif body.package.strip():
        store.delete_limit(body.package)
    else:
        raise HTTPException(400, "package required")
    return {"ok": True, "limits": store.list_limits()}


@app.get("/gate/api/v1/watch/commands")
def watch_commands(authorization: str | None = Header(default=None)) -> dict:
    _require_watch(authorization)
    ours = "org.khome.classroom.watch"
    actions = store.watch_pending_actions()
    payload = {
        "uninstall": [p for p in actions["uninstall"] if p != ours],
        "hide": [p for p in actions["hide"] if p != ours],
        "policies": store.list_limits(),
        "web_hours": store.watch_web_hours(),
    }
    desired = store.wireless_debug_desired()
    if desired is not None:
        payload["wireless_debug"] = desired
    return payload


class WatchWirelessDebug(BaseModel):
    enabled: bool


class WatchWebHoursBody(BaseModel):
    enabled: bool = True
    start: str = "07:00"
    end: str = "21:30"


@app.get("/gate/api/v1/watch/web-hours")
def watch_web_hours_get(_: None = Depends(require_admin)) -> dict:
    return store.watch_web_hours()


@app.post("/gate/api/v1/watch/web-hours")
def watch_web_hours_set(body: WatchWebHoursBody, _: None = Depends(require_admin)) -> dict:
    try:
        hours = store.set_watch_web_hours(enabled=body.enabled, start=body.start, end=body.end)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    store.add_automation_log(
        "info",
        "watch-web-hours",
        (
            f"Watch websites {'open' if hours['enabled'] else 'always on'} "
            f"{hours['start']}–{hours['end']} ({hours['timezone']})."
            if hours["enabled"]
            else "Watch website bedtime disabled."
        ),
    )
    return hours


@app.post("/gate/api/v1/watch/wireless-debug")
def watch_wireless_debug(body: WatchWirelessDebug, _: None = Depends(require_admin)) -> dict:
    enabled = store.set_wireless_debug(body.enabled)
    store.add_automation_log(
        "info",
        "wireless-debug",
        f"Admin set wireless debugging {'on' if enabled else 'off'}. Watch applies this on Wi‑Fi within about 15 seconds.",
    )
    return {
        "ok": True,
        "wireless_debug": enabled,
        "apks": store.list_watch_apks(),
    }


@app.post("/gate/api/v1/watch/apk")
async def watch_apk_upload(
    file: UploadFile = File(...),
    _: None = Depends(require_admin),
) -> dict:
    name = file.filename or "app.apk"
    raw = await file.read()
    try:
        row = store.save_watch_apk(raw, name, auto_off=True)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    store.add_automation_log(
        "info",
        "apk-queue",
        f"Queued {row['name']} ({row['size']} bytes) for Pixel Watch install. Wireless debugging requested on.",
        row["id"],
    )
    return {"ok": True, "apk": row, "wireless_debug": True, "apks": store.list_watch_apks()}


@app.post("/gate/api/v1/watch/apk/delete")
def watch_apk_delete(body: dict, _: None = Depends(require_admin)) -> dict:
    apk_id = str((body or {}).get("id") or "").strip()
    try:
        store.delete_watch_apk(apk_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "apks": store.list_watch_apks()}


def _emit_app_request(row: dict, created: bool) -> dict:
    if not row:
        return {"ok": True, "created": False}
    if created:
        label = row.get("label") or row["package"]
        reason = row.get("reason") or "install"
        device = row.get("device") or PHONE_DEVICE
        notify_app_request(
            HA_URL,
            load_token(HA_TOKEN_FILE),
            HA_NOTIFY,
            int(row["id"]),
            device,
            label,
            row["package"],
            reason,
            f"https://{HOST}/gate/admin/",
        )
        _broadcast_push(
            ["admin"],
            f"{device} wants an app",
            f"{label} ({reason})",
            f"https://{HOST}/gate/admin/",
            f"classroom-app-{row['id']}",
            require_interaction=True,
        )
    return row


class PhoneReport(WatchReport):
    pass


class UrlCheckBody(BaseModel):
    url: str = Field(min_length=3, max_length=2000)
    device: str = PHONE_DEVICE


class AppRequestBody(BaseModel):
    device: str = PHONE_DEVICE
    package: str = Field(min_length=1, max_length=200)
    label: str = ""
    reason: str = "install"
    system: bool = False


@app.post("/gate/api/v1/phone/report")
def phone_report(body: PhoneReport, authorization: str | None = Header(default=None)) -> dict:
    _require_phone(authorization)
    payload = body.model_dump()
    if not str(payload.get("device") or "").strip():
        payload["device"] = PHONE_DEVICE
    result = store.ingest_watch(payload, kind="phone")
    device = result.get("device") or PHONE_DEVICE
    created_rows = []
    for ev in body.events or []:
        if str(ev.get("type") or "") != "install":
            continue
        pkg = str(ev.get("package") or "").strip()
        if not pkg:
            continue
        label = pkg
        for app in body.apps or []:
            if str(app.get("package") or "") == pkg:
                label = str(app.get("label") or pkg)
                break
        row, created = store.add_app_request(device, pkg, label, "install", system=bool(next(
            (a.get("system") for a in (body.apps or []) if str(a.get("package") or "") == pkg),
            False,
        )))
        if row and created:
            created_rows.append(_emit_app_request(row, True))
    result["app_allow"] = store.list_app_allow(device)
    result["pending_app"] = store.list_app_requests("pending")
    result["created_app_requests"] = len(created_rows)
    log.info("Phone report device=%s apps=%s", device, result.get("apps"))
    return result


@app.get("/gate/api/v1/phone")
def phone_snapshot(_: None = Depends(require_admin)) -> dict:
    return store.phone_snapshot()


@app.get("/gate/api/v1/phone/commands")
def phone_commands(authorization: str | None = Header(default=None)) -> dict:
    _require_phone(authorization)
    desired = store.desired(PHONE_DEVICE, PORTAL)
    desired.pop("freetime_events", None)
    return {
        "device": PHONE_DEVICE,
        "app_allow": store.list_app_allow(PHONE_DEVICE),
        "pending_app": store.list_app_requests("pending"),
        "policy": {
            "filter_mode": desired.get("filter_mode"),
            "allow": desired.get("allow") or [],
            "block": desired.get("block") or [],
            "ask": desired.get("ask") or [],
            "kiosk": desired.get("kiosk"),
            "freetime": desired.get("freetime"),
            "etag": desired.get("etag"),
            "portal_url": desired.get("portal_url"),
        },
    }


@app.post("/gate/api/v1/url-check")
def url_check(body: UrlCheckBody, authorization: str | None = Header(default=None)) -> dict:
    if authorization:
        _require_any_client(authorization)
    url = body.url.strip()
    if not url.startswith(("http://", "https://", "about:")):
        url = "https://" + url
    device = (body.device or PHONE_DEVICE).strip() or PHONE_DEVICE
    decision = store.url_decision(device, url, PORTAL)
    return {"url": url, "device": device, "decision": decision}


@app.post("/gate/api/v1/app/requests")
def create_app_request(body: AppRequestBody, authorization: str | None = Header(default=None)) -> dict:
    if authorization:
        try:
            _require_phone(authorization)
        except HTTPException:
            _require_watch(authorization)
    row, created = store.add_app_request(
        body.device or PHONE_DEVICE,
        body.package,
        body.label,
        body.reason,
        system=body.system,
    )
    if not row:
        return {"ok": True, "created": False, "protected": True}
    return _emit_app_request(row, created)


@app.get("/gate/api/v1/app/requests")
def list_app_requests(
    status: str | None = None,
    _: None = Depends(require_admin),
) -> dict:
    return {"requests": store.list_app_requests(status)}


@app.get("/gate/api/v1/app/requests/{req_id}")
def get_app_request(req_id: int) -> dict:
    row = store.get_app_request(req_id)
    if not row:
        raise HTTPException(404, "not found")
    return {
        "id": row["id"],
        "device": row["device"],
        "package": row["package"],
        "label": row["label"],
        "reason": row["reason"],
        "status": row["status"],
        "decision": row["decision"],
    }


@app.post("/gate/api/v1/app/requests/{req_id}/decide")
def decide_app(
    req_id: int,
    body: Decide,
    _: None = Depends(require_admin),
) -> dict:
    try:
        return store.decide_app(req_id, body.decision)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/gate/api/v1/rules")
def list_rules() -> dict:
    return {"rules": store.rules()}


@app.get("/gate/api/v1/portal/sites")
def portal_sites(device: str = DEVICE_NAME) -> dict:
    return store.portal_categories(device or DEVICE_NAME)


@app.post("/gate/api/v1/rules")
def put_rule(
    body: RuleBody,
    background_tasks: BackgroundTasks,
    _: None = Depends(require_admin),
) -> dict:
    note = (body.note or "").strip()
    host = host_from_pattern(body.pattern)
    if not note:
        note = fetch_page_title(host) if host else ""
        if not note:
            note = pretty_site_name(host) if host else ""
    store.upsert_rule(body.pattern, body.mode, note, enabled=body.enabled, applies=body.applies)
    from .sites import normalize_pattern

    pattern = normalize_pattern(body.pattern)
    store.log_rule_activity(
        pattern=pattern,
        action="create",
        mode=body.mode,
        applies=body.applies,
        note=note,
    )
    background_tasks.add_task(_classify_rules, [{"pattern": pattern, "note": note}])
    if host:
        try:
            ensure_favicon(ICON_DIR, host)
        except Exception:
            log.debug("icon fetch failed for %s", host, exc_info=True)
    return {"rules": store.rules(), "etag": store.etag(DEVICE_NAME)}


@app.patch("/gate/api/v1/rules")
def patch_rule(body: RuleUpdate, _: None = Depends(require_admin)) -> dict:
    try:
        rule = store.update_rule(
            body.pattern,
            new_pattern=body.new_pattern,
            mode=body.mode,
            note=body.note,
            enabled=body.enabled,
            applies=body.applies,
            watch_ok=body.watch_ok,
        )
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    store.log_rule_activity(
        pattern=rule["pattern"],
        action="update",
        rule_id=rule.get("id"),
        mode=rule.get("mode") or "",
        applies=rule.get("applies") or "",
        note=rule.get("note") or "",
    )
    return {"rule": rule, "rules": store.rules(), "etag": store.etag(DEVICE_NAME)}


@app.post("/gate/api/v1/rules/delete")
def delete_rule(body: RuleDelete, _: None = Depends(require_admin)) -> dict:
    try:
        store.delete_rule(body.pattern)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"rules": store.rules(), "etag": store.etag(DEVICE_NAME)}


@app.post("/gate/api/v1/rules/classify")
def classify_rules_endpoint(_: None = Depends(require_admin)) -> dict:
    pending = store.rules_needing_category()
    watch_pending = store.rules_needing_watch()
    seen = {r["pattern"] for r in pending}
    sites = [{"pattern": r["pattern"], "note": r.get("note") or ""} for r in pending]
    for r in watch_pending:
        if r["pattern"] not in seen:
            sites.append({"pattern": r["pattern"], "note": r.get("note") or ""})
    if sites:
        _classify_rules(sites)
    return {
        "rules": store.rules(),
        "uncategorized": len(store.rules_needing_category()),
        "watch_unclassified": len(store.rules_needing_watch()),
    }


@app.get("/gate/api/v1/admin/browse-log")
def admin_browse_log(
    device: str = "",
    limit: int = 200,
    _: None = Depends(require_admin),
) -> dict:
    name = (device or DEVICE_NAME).strip()
    return {"events": store.list_browse_log(name or None, limit=min(limit, 500))}


@app.get("/gate/api/v1/admin/rule-activity")
def admin_rule_activity(
    pattern: str = "",
    limit: int = 100,
    _: None = Depends(require_admin),
) -> dict:
    pat = pattern.strip() or None
    return {"events": store.list_rule_activity(pat, limit=min(limit, 500))}


@app.post("/gate/api/v1/browse/events")
def browse_events(
    body: BrowseEventsBody,
    authorization: str | None = Header(default=None),
) -> dict:
    _require_device(authorization)
    n = store.ingest_browse_events(body.device or DEVICE_NAME, [e.model_dump() for e in body.events])
    return {"ok": True, "ingested": n}


@app.get("/gate/icon/{host}")
def site_icon(host: str):
    try:
        h = safe_host(host)
    except ValueError:
        raise HTTPException(404, "unknown host")
    path = ensure_favicon(ICON_DIR, h)
    if path and path.is_file():
        return FileResponse(path, media_type="image/png")
    letter = (pretty_site_name(h)[:1] or "?").upper()
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64">'
        '<rect width="64" height="64" rx="14" fill="#1b6b73"/>'
        f'<text x="32" y="42" text-anchor="middle" font-size="28" fill="#fff"'
        f' font-family="Segoe UI,sans-serif">{letter}</text></svg>'
    )
    return Response(content=svg, media_type="image/svg+xml")


@app.post("/gate/api/v1/requests")
def create_request(body: RequestSite, authorization: str | None = Header(default=None)) -> dict:
    # Students hit this from the kiosk portal (same origin). Device agent also can.
    if authorization:
        _require_any_client(authorization)
    url = body.url.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    row, created = store.add_request(body.device or DEVICE_NAME, url)
    if created:
        notify_request(
            HA_URL,
            load_token(HA_TOKEN_FILE),
            HA_NOTIFY,
            int(row["id"]),
            body.device or DEVICE_NAME,
            url,
            f"https://{HOST}/gate/admin/",
        )
        _broadcast_push(
            ["admin"],
            f"{body.device or DEVICE_NAME} wants a website",
            url,
            f"https://{HOST}/gate/admin/",
            f"classroom-req-{row['id']}",
            require_interaction=True,
        )
    return row


@app.get("/gate/api/v1/requests")
def list_requests(
    status: str | None = None,
    _: None = Depends(require_admin),
) -> dict:
    return {"requests": store.list_requests(status)}


@app.get("/gate/api/v1/requests/{req_id}")
def get_request(req_id: int) -> dict:
    row = store.get_request(req_id)
    if not row:
        raise HTTPException(404, "not found")
    # Student poller only needs status/decision, not admin token.
    return {
        "id": row["id"],
        "url": row["url"],
        "status": row["status"],
        "decision": row["decision"],
    }


@app.post("/gate/api/v1/requests/{req_id}/decide")
def decide(
    req_id: int,
    body: Decide,
    background_tasks: BackgroundTasks,
    _: None = Depends(require_admin),
) -> dict:
    try:
        out = store.decide(req_id, body.decision)
        background_tasks.add_task(_classify_after_decide_site, req_id)
        return out
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/gate/api/v1/youtube/{video_id}")
def youtube_status(video_id: str, device: str = DEVICE_NAME) -> dict:
    vid = parse_video_id(video_id)
    if not vid:
        raise HTTPException(400, "invalid video id")
    meta = fetch_metadata(vid)
    allowed = store.is_video_allowed(device, vid)
    pending = None
    for row in store.list_youtube_requests("pending"):
        if row["video_id"] == vid and row["device"] == device:
            pending = {"id": row["id"], "status": row["status"]}
            break
    return {
        "video_id": vid,
        "title": meta["title"],
        "author": meta["author"],
        "thumbnail": meta["thumbnail"] or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
        "summary": meta["summary"],
        "allowed": bool(allowed),
        "decision": allowed.get("decision") if allowed else None,
        "pending": pending,
        "embed_url": embed_url(vid, f"https://{HOST}"),
    }


@app.post("/gate/api/v1/youtube/request")
def youtube_request(body: YoutubeRequestBody) -> dict:
    vid = parse_video_id(body.video_id)
    if not vid:
        raise HTTPException(400, "invalid video id")
    url = (body.url or watch_url(vid)).strip()[:2000]
    meta = fetch_metadata(vid)
    row, created = store.add_youtube_request(body.device or DEVICE_NAME, vid, url, meta)
    if created:
        notify_youtube_request(
            HA_URL,
            load_token(HA_TOKEN_FILE),
            HA_NOTIFY,
            int(row["id"]),
            body.device or DEVICE_NAME,
            meta["title"],
            meta["summary"],
            vid,
            f"https://{HOST}/gate/admin/",
        )
        _broadcast_push(
            ["admin"],
            f"{body.device or DEVICE_NAME} wants a YouTube video",
            meta["summary"] or meta["title"],
            f"https://{HOST}/gate/admin/",
            f"classroom-yt-{row['id']}",
            require_interaction=True,
        )
    return row


@app.get("/gate/api/v1/youtube/requests")
def list_youtube_requests(
    status: str | None = None,
    _: None = Depends(require_admin),
) -> dict:
    return {"requests": store.list_youtube_requests(status)}


@app.get("/gate/api/v1/youtube/requests/{req_id}")
def get_youtube_request(req_id: int) -> dict:
    row = store.get_youtube_request(req_id)
    if not row:
        raise HTTPException(404, "not found")
    return {
        "id": row["id"],
        "video_id": row["video_id"],
        "title": row["title"],
        "summary": row["summary"],
        "status": row["status"],
        "decision": row["decision"],
    }


@app.post("/gate/api/v1/youtube/requests/{req_id}/decide")
def decide_youtube(
    req_id: int,
    body: Decide,
    background_tasks: BackgroundTasks,
    _: None = Depends(require_admin),
) -> dict:
    try:
        out = store.decide_youtube(req_id, body.decision)
        background_tasks.add_task(_classify_after_decide_youtube, req_id)
        return out
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/gate/api/v1/youtube/finish")
def youtube_finish(body: YoutubeFinishBody) -> dict:
    vid = parse_video_id(body.video_id)
    if not vid:
        raise HTTPException(400, "invalid video id")
    store.finish_youtube_video(body.device or DEVICE_NAME, vid)
    return {"ok": True}


@app.post("/gate/api/v1/ha-action")
async def ha_action(request: Request) -> JSONResponse:
    """Home Assistant automation posts {action, request_id} with admin token."""
    data = await request.json()
    _require_admin(request.headers.get("authorization"), request.headers.get("cookie"), _client_ip(request))
    action = str(data.get("action") or "")
    req_id = data.get("request_id")
    decision = None
    yt = False
    app = False
    for prefix, mapped in (
        ("CLASSROOM_APP_ALLOW_ALWAYS_", "allow_always"),
        ("CLASSROOM_APP_ALLOW_ONCE_", "allow_once"),
        ("CLASSROOM_APP_FREETIME_", "freetime_only"),
        ("CLASSROOM_APP_ASK_", "ask"),
        ("CLASSROOM_APP_BLOCK_", "block"),
    ):
        if action.startswith(prefix):
            decision = mapped
            app = True
            if req_id is None:
                req_id = action[len(prefix) :]
            break
    if not decision:
        for prefix, mapped in (
            ("CLASSROOM_YT_ALLOW_ALWAYS_", "allow_always"),
            ("CLASSROOM_YT_ALLOW_ONCE_", "allow_once"),
            ("CLASSROOM_YT_FREETIME_", "freetime_only"),
            ("CLASSROOM_YT_ASK_", "ask"),
            ("CLASSROOM_YT_BLOCK_", "block"),
        ):
            if action.startswith(prefix):
                decision = mapped
                yt = True
                if req_id is None:
                    req_id = action[len(prefix) :]
                break
    if not decision:
        for prefix, mapped in (
            ("CLASSROOM_ALLOW_ALWAYS_", "allow_always"),
            ("CLASSROOM_ALLOW_ONCE_", "allow_once"),
            ("CLASSROOM_FREETIME_", "freetime_only"),
            ("CLASSROOM_ASK_", "ask"),
            ("CLASSROOM_BLOCK_", "block"),
        ):
            if action.startswith(prefix):
                decision = mapped
                if req_id is None:
                    req_id = action[len(prefix) :]
                break
    if not decision or req_id is None:
        raise HTTPException(400, "bad action")
    try:
        if app:
            return JSONResponse(store.decide_app(int(req_id), decision))
        if yt:
            return JSONResponse(store.decide_youtube(int(req_id), decision))
        return JSONResponse(store.decide(int(req_id), decision))
    except (KeyError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/gate/api/v1/push/vapid")
def push_vapid() -> dict:
    if not VAPID_PUBLIC:
        raise HTTPException(503, "push unavailable")
    return {"key": VAPID_PUBLIC}


class PushSubBody(BaseModel):
    endpoint: str
    keys: dict = Field(default_factory=dict)
    audience: str = "student"


@app.post("/gate/api/v1/push/subscribe")
def push_subscribe(
    body: PushSubBody,
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict:
    audience = (body.audience or "student").strip()
    if audience == "admin":
        _require_admin(authorization, request.headers.get("cookie"), _client_ip(request))
    elif audience != "student":
        raise HTTPException(400, "bad audience")
    p256dh = str((body.keys or {}).get("p256dh") or "")
    auth = str((body.keys or {}).get("auth") or "")
    try:
        store.save_push_sub(body.endpoint, p256dh, auth, audience)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True}


@app.get("/gate/ext/updates.xml")
def ext_updates():
    xml = str(EXT_BUNDLE.get("xml") or "")
    if not xml:
        raise HTTPException(404, "extension unavailable")
    return Response(content=xml, media_type="application/xml")


@app.get("/gate/ext/classroom-nav.crx")
def ext_crx():
    crx = EXT_BUNDLE.get("crx")
    if not crx:
        raise HTTPException(404, "extension unavailable")
    return Response(
        content=crx,
        media_type="application/x-chrome-extension",
        headers={"Content-Disposition": 'attachment; filename="classroom-nav.crx"'},
    )


@app.get("/gate/ext/classroom-nav.zip")
def ext_zip():
    data = EXT_BUNDLE.get("zip")
    if not data:
        raise HTTPException(404, "extension unavailable")
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="classroom-nav.zip"'},
    )


@app.get("/")
def root() -> RedirectResponse:
    return RedirectResponse("/gate/")
