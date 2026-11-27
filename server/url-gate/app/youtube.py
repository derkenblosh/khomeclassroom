"""YouTube video ID parsing and oEmbed metadata."""

from __future__ import annotations

import logging
import re
from urllib.parse import parse_qs, urlparse

import httpx

log = logging.getLogger("classroom.youtube")

VIDEO_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{11}$")


def parse_video_id(url_or_id: str) -> str | None:
    raw = (url_or_id or "").strip()
    if not raw:
        return None
    if VIDEO_ID_RE.fullmatch(raw):
        return raw
    if "://" not in raw:
        raw = "https://" + raw
    try:
        parsed = urlparse(raw)
    except ValueError:
        return None
    host = (parsed.hostname or "").lower().removeprefix("www.")
    path = parsed.path or ""
    vid: str | None = None
    if host in {"youtu.be", "youtube.com", "m.youtube.com", "music.youtube.com"}:
        if host == "youtu.be" and path.strip("/"):
            vid = path.strip("/").split("/")[0]
        elif path.startswith("/watch"):
            qs = parse_qs(parsed.query)
            v = qs.get("v")
            vid = v[0] if v else None
        elif path.startswith(("/embed/", "/v/", "/shorts/", "/live/")):
            parts = [p for p in path.split("/") if p]
            if len(parts) >= 2:
                vid = parts[1]
    if vid and VIDEO_ID_RE.fullmatch(vid):
        return vid
    return None


def watch_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def embed_url(video_id: str, origin: str) -> str:
    from urllib.parse import quote

    o = quote(origin, safe="")
    return (
        f"https://www.youtube-nocookie.com/embed/{video_id}"
        f"?rel=0&modestbranding=1&controls=1&fs=0&playsinline=1"
        f"&enablejsapi=1&origin={o}&autoplay=1&vq=small&hd=0"
    )


def fetch_metadata(video_id: str) -> dict[str, str]:
    url = watch_url(video_id)
    try:
        r = httpx.get(
            "https://www.youtube.com/oembed",
            params={"url": url, "format": "json"},
            timeout=8.0,
            follow_redirects=True,
        )
        if r.status_code >= 300:
            log.warning("oEmbed failed for %s: %s", video_id, r.status_code)
            return {"title": "YouTube video", "author": "", "thumbnail": "", "summary": ""}
        data = r.json()
        title = str(data.get("title") or "YouTube video").strip()[:300]
        author = str(data.get("author_name") or "").strip()[:120]
        thumb = str(data.get("thumbnail_url") or "").strip()[:500]
        summary = title
        if author:
            summary = f"{title} — {author}"
        return {
            "title": title,
            "author": author,
            "thumbnail": thumb,
            "summary": summary[:400],
        }
    except Exception as exc:
        log.warning("oEmbed error for %s: %s", video_id, exc)
        return {"title": "YouTube video", "author": "", "thumbnail": "", "summary": ""}
