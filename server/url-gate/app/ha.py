"""Optional Home Assistant companion notification for site requests."""

from __future__ import annotations

import logging
from pathlib import Path

import httpx

log = logging.getLogger("classroom.ha")


def load_token(path: str) -> str:
    p = Path(path)
    if not p.is_file():
        return ""
    return p.read_text(encoding="utf-8").strip()


def notify_plain(
    ha_url: str,
    token: str,
    service: str,
    title: str,
    message: str,
    admin_url: str = "",
    tag: str = "classroom-watch-ban",
) -> bool:
    if not ha_url or not token:
        return False
    parts = service.split(".", 1)
    domain = parts[0] if parts else "notify"
    name = parts[1] if len(parts) == 2 else "notify"
    endpoint = f"{ha_url.rstrip('/')}/api/services/{domain}/{name}"
    data: dict = {"tag": tag, "importance": "high"}
    if admin_url:
        data["url"] = admin_url
    payload = {"title": title, "message": message, "data": data}
    try:
        r = httpx.post(
            endpoint,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json=payload,
            timeout=8.0,
        )
        if r.status_code >= 300:
            log.warning("HA notify failed: %s %s", r.status_code, r.text[:200])
            return False
        log.info("HA notify sent: %s", title)
        return True
    except Exception as exc:
        log.warning("HA notify error: %s", exc)
        return False


def notify_request(
    ha_url: str,
    token: str,
    service: str,
    req_id: int,
    device: str,
    url: str,
    admin_url: str,
) -> None:
    if not ha_url or not token:
        return
    # notify.notify → /api/services/notify/notify
    parts = service.split(".", 1)
    domain = parts[0] if parts else "notify"
    name = parts[1] if len(parts) == 2 else "notify"
    endpoint = f"{ha_url.rstrip('/')}/api/services/{domain}/{name}"
    payload = {
        "title": f"{device} wants a website",
        "message": url,
        "data": {
            "tag": f"classroom-{req_id}",
            "url": admin_url,
            "actions": [
                {"action": f"CLASSROOM_ALLOW_ALWAYS_{req_id}", "title": "Allow always"},
                {"action": f"CLASSROOM_ALLOW_ONCE_{req_id}", "title": "Allow once"},
                {"action": f"CLASSROOM_ASK_{req_id}", "title": "Ask each time"},
                {"action": f"CLASSROOM_BLOCK_{req_id}", "title": "Block"},
            ],
        },
    }
    try:
        r = httpx.post(
            endpoint,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json=payload,
            timeout=8.0,
        )
        if r.status_code >= 300:
            log.warning("HA notify failed: %s %s", r.status_code, r.text[:200])
        else:
            log.info("HA notify sent for request %s", req_id)
    except Exception as exc:
        log.warning("HA notify error: %s", exc)


def notify_youtube_request(
    ha_url: str,
    token: str,
    service: str,
    req_id: int,
    device: str,
    title: str,
    summary: str,
    video_id: str,
    admin_url: str,
) -> None:
    if not ha_url or not token:
        return
    parts = service.split(".", 1)
    domain = parts[0] if parts else "notify"
    name = parts[1] if len(parts) == 2 else "notify"
    endpoint = f"{ha_url.rstrip('/')}/api/services/{domain}/{name}"
    message = summary or title or video_id
    payload = {
        "title": f"{device} wants a YouTube video",
        "message": message,
        "data": {
            "tag": f"classroom-yt-{req_id}",
            "url": admin_url,
            "image": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
            "actions": [
                {"action": f"CLASSROOM_YT_ALLOW_ALWAYS_{req_id}", "title": "Allow always"},
                {"action": f"CLASSROOM_YT_ALLOW_ONCE_{req_id}", "title": "Allow once"},
                {"action": f"CLASSROOM_YT_ASK_{req_id}", "title": "Ask each time"},
                {"action": f"CLASSROOM_YT_BLOCK_{req_id}", "title": "Block"},
            ],
        },
    }
    try:
        r = httpx.post(
            endpoint,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json=payload,
            timeout=8.0,
        )
        if r.status_code >= 300:
            log.warning("HA youtube notify failed: %s %s", r.status_code, r.text[:200])
        else:
            log.info("HA youtube notify sent for request %s", req_id)
    except Exception as exc:
        log.warning("HA youtube notify error: %s", exc)


def notify_app_request(
    ha_url: str,
    token: str,
    service: str,
    req_id: int,
    device: str,
    label: str,
    package: str,
    reason: str,
    admin_url: str,
) -> None:
    if not ha_url or not token:
        return
    parts = service.split(".", 1)
    domain = parts[0] if parts else "notify"
    name = parts[1] if len(parts) == 2 else "notify"
    endpoint = f"{ha_url.rstrip('/')}/api/services/{domain}/{name}"
    payload = {
        "title": f"{device} wants an app",
        "message": f"{label} ({reason})\n{package}",
        "data": {
            "tag": f"classroom-app-{req_id}",
            "url": admin_url,
            "actions": [
                {"action": f"CLASSROOM_APP_ALLOW_ALWAYS_{req_id}", "title": "Allow always"},
                {"action": f"CLASSROOM_APP_ALLOW_ONCE_{req_id}", "title": "Allow once"},
                {"action": f"CLASSROOM_APP_ASK_{req_id}", "title": "Ask each time"},
                {"action": f"CLASSROOM_APP_BLOCK_{req_id}", "title": "Block open"},
            ],
        },
    }
    try:
        r = httpx.post(
            endpoint,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json=payload,
            timeout=8.0,
        )
        if r.status_code >= 300:
            log.warning("HA app notify failed: %s %s", r.status_code, r.text[:200])
        else:
            log.info("HA notify sent for app request %s", req_id)
    except Exception as exc:
        log.warning("HA app notify error: %s", exc)
