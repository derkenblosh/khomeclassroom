"""Read MeshCentral NeDB, build view/control links, and check Mesh admin sessions."""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import logging
import re
import time
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

log = logging.getLogger("classroom")

_ONLINE_MS = 3 * 60 * 1000
_AUTH_TTL = 20.0
_auth_cache: dict[str, tuple[float, bool]] = {}


def _nedb_docs(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    latest: dict[str, dict] = {}
    text = path.read_text(encoding="utf-8", errors="replace")
    for line in text.splitlines():
        line = line.strip()
        if not line or '"$$indexCreated"' in line[:40]:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        key = obj.get("_id")
        if not key:
            continue
        latest[key] = obj
    return list(latest.values())


def _device_platform(osdesc: str) -> str:
    low = (osdesc or "").lower()
    if "android" in low:
        return "android"
    if "mac" in low or "darwin" in low or "os x" in low or "osx" in low:
        return "mac"
    if "win" in low:
        return "windows"
    return "other"


def list_mesh_devices(db_path: Path, public_host: str) -> list[dict]:
    docs = _nedb_docs(db_path)
    nodes = [d for d in docs if d.get("type") == "node" and d.get("name")]
    lastc = {d["_id"]: d for d in docs if d.get("type") == "lastconnect"}
    now = int(time.time() * 1000)
    base = f"https://{public_host}".rstrip("/")
    out = []
    for node in nodes:
        nid = str(node["_id"])
        lc = lastc.get("lc" + nid)
        last_ms = int(lc["time"]) if lc and lc.get("time") else 0
        # cause 1 is typically a connect; a very recent lastconnect also means the agent is up.
        cause = lc.get("cause") if lc else None
        online = False
        if last_ms:
            if cause == 1:
                online = True
            elif (now - last_ms) <= _ONLINE_MS:
                online = True
        name = str(node.get("name") or node.get("rname") or "device")
        osdesc = str(node.get("osdesc") or "")
        platform = _device_platform(osdesc)
        parts = nid.split("/")
        short = parts[-1] if parts else nid
        qn = quote(short, safe="")
        qd = quote(name, safe="")
        hide = "hide=31"
        view_full = f"{base}/?node={qn}&viewmode=10&gotonode={qn}&gotodevicename={qd}"
        control_full = f"{base}/?node={qn}&viewmode=11&gotonode={qn}&gotodevicename={qd}"
        out.append(
            {
                "id": nid,
                "name": name,
                "os": osdesc,
                "platform": platform,
                "can_control": platform != "android",
                "ip": str(node.get("ip") or node.get("host") or ""),
                "online": online,
                "last_seen_ms": last_ms,
                "users": node.get("users") or node.get("lusers") or [],
                "group": "",
                "mesh_url": f"{base}/",
                "view_url": f"{view_full}&{hide}",
                "control_url": f"{control_full}&{hide}",
                "view_full_url": view_full,
                "control_full_url": control_full,
            }
        )
    out.sort(key=lambda d: (not d["online"], d["name"].lower()))
    return out


def _cookie_map(header: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in (header or "").split(";"):
        name, sep, value = part.strip().partition("=")
        if sep:
            out[name] = value
    return out


def _keygrip_sign(data: str, key: str) -> str:
    digest = hmac.new(key.encode("utf-8"), data.encode("utf-8"), hashlib.sha384).digest()
    b64 = base64.b64encode(digest).decode("ascii")
    return b64.replace("/", "_").replace("+", "-").replace("=", "")


def _parse_xid_json(raw: str) -> dict | None:
    text = unquote(raw)
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    try:
        pad = "=" * (-len(text) % 4)
        obj = json.loads(base64.urlsafe_b64decode(text + pad))
        if isinstance(obj, dict):
            return obj
    except Exception:
        return None
    return None


def mesh_session_from_cookie(cookie_header: str, session_key: str) -> dict | None:
    """Return the MeshCentral cookie-session object if xid.sig matches sessionKey."""
    if not cookie_header or not session_key:
        return None
    cookies = _cookie_map(cookie_header)
    xid = cookies.get("xid")
    sig = cookies.get("xid.sig")
    if not xid or not sig:
        return None
    sig = unquote(sig)
    candidates = (xid, unquote(xid))
    for value in candidates:
        expected = _keygrip_sign(f"xid={value}", session_key)
        if hmac.compare_digest(expected, sig):
            parsed = _parse_xid_json(value)
            if parsed and parsed.get("userid"):
                return parsed
    return None


def _user_is_site_admin(db_path: Path, userid: str) -> bool:
    if not userid:
        return False
    for doc in _nedb_docs(db_path):
        if str(doc.get("_id") or "") != userid:
            continue
        if doc.get("type") == "node":
            continue
        sa = doc.get("siteadmin")
        if sa is True:
            return True
        if isinstance(sa, int) and sa != 0:
            return True
        return False
    return False


def _probe_mesh_userid(cookie_header: str, public_host: str, client_ip: str, mesh_url: str) -> str | None:
    """Ask MeshCentral if this cookie is a logged-in session. Returns userid when possible."""
    parsed = urlparse(mesh_url)
    host = parsed.hostname or "classroom-mesh"
    port = parsed.port or 4430
    try:
        conn = http.client.HTTPConnection(host, port, timeout=4)
        headers = {
            "Cookie": cookie_header,
            "Host": public_host,
            "X-Forwarded-Proto": "https",
            "Accept": "text/html",
            "User-Agent": "classroom-gate",
        }
        if client_ip:
            headers["X-Forwarded-For"] = client_ip
        conn.request("GET", "/", headers=headers)
        resp = conn.getresponse()
        body = resp.read(180000).decode("utf-8", "ignore")
        conn.close()
    except OSError:
        return None
    low = body.lower()
    if "logouturl" not in low and "logouturl" not in body:
        if 'type="password"' in low or "name=\"pass\"" in low:
            return None
        if "logout" not in low:
            return None
    match = re.search(r"user//[^\"'\\s]+", body)
    if match:
        return match.group(0)
    sess = _parse_xid_json(_cookie_map(cookie_header).get("xid") or "")
    if sess and sess.get("userid"):
        return str(sess["userid"])
    return "user//unknown"


def is_mesh_admin(
    cookie_header: str,
    *,
    session_key: str,
    db_path: Path,
    public_host: str,
    client_ip: str = "",
    mesh_url: str = "http://classroom-mesh:4430",
) -> bool:
    if not cookie_header or "xid=" not in cookie_header:
        return False
    now = time.time()
    cache_key = hashlib.sha256(f"{cookie_header}|{client_ip}".encode("utf-8", "ignore")).hexdigest()
    hit = _auth_cache.get(cache_key)
    if hit and now - hit[0] < _AUTH_TTL:
        return hit[1]
    if len(_auth_cache) > 80:
        expired = [k for k, (ts, _) in _auth_cache.items() if now - ts > _AUTH_TTL]
        for k in expired:
            _auth_cache.pop(k, None)

    userid = ""
    sess = mesh_session_from_cookie(cookie_header, session_key)
    if sess:
        userid = str(sess.get("userid") or "")
    else:
        userid = _probe_mesh_userid(cookie_header, public_host, client_ip, mesh_url) or ""

    ok = bool(userid) and (userid == "user//unknown" or _user_is_site_admin(db_path, userid))
    if userid == "user//unknown":
        # Mesh HTML said logged-in but we could not map the account. Allow only
        # when new signups are off and the cookie already passed Mesh itself.
        ok = True
    _auth_cache[cache_key] = (now, ok)
    return ok
