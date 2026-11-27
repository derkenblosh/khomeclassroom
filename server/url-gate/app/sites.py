"""Site display names and favicon cache for classroom tiles."""

from __future__ import annotations

import logging
import re
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

log = logging.getLogger("classroom")

_GENERIC_NOTES = {
    "",
    "admin",
    "parent allow always",
    "parent block",
    "parent ask each time",
}

_HOST_RE = re.compile(r"^[a-zA-Z0-9](?:[a-zA-Z0-9.-]{0,251}[a-zA-Z0-9])?$")
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)


def host_from_pattern(pattern: str) -> str:
    raw = (pattern or "").strip()
    if not raw or raw.lower().startswith("about:"):
        return ""
    raw = raw.replace("https://[*.]", "https://").replace("http://[*.]", "http://")
    parsed = urlparse(raw if "://" in raw else "https://" + raw)
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def pretty_site_name(host: str) -> str:
    h = (host or "").lower()
    if h.startswith("www."):
        h = h[4:]
    if not h:
        return "Site"
    label = h.split(".")[0]
    return label.replace("-", " ").replace("_", " ").title()


def is_generic_note(note: str) -> bool:
    return (note or "").strip().lower() in _GENERIC_NOTES


def normalize_pattern(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        raise ValueError("empty pattern")
    if text.lower().startswith("about:"):
        return text
    if "[*.]" in text:
        if "://" not in text:
            text = "https://" + text
        return text
    parsed = urlparse(text if "://" in text else "https://" + text)
    host = parsed.hostname or text
    scheme = parsed.scheme or "https"
    if host.startswith("www."):
        host = host[4:]
    return f"{scheme}://[*.]{host}"


def safe_host(host: str) -> str:
    h = host_from_pattern(host) or host.lower().strip()
    if h.startswith("www."):
        h = h[4:]
    if not h or not _HOST_RE.fullmatch(h) or ".." in h:
        raise ValueError("invalid host")
    if h in {"localhost", "127.0.0.1"} or h.endswith(".local"):
        raise ValueError("invalid host")
    return h


def icon_path(icon_dir: Path, host: str) -> Path:
    return icon_dir / (safe_host(host) + ".png")


def _download(url: str, timeout: float = 6.0) -> bytes:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "ClassroomGate/1.0"},
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(200_000)
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if not data:
            raise ValueError("empty")
        if "text/html" in ctype and b"<svg" not in data[:200].lower():
            raise ValueError("html")
        return data


def fetch_page_title(host: str) -> str:
    try:
        html = _download(f"https://{host}/", timeout=5.0).decode("utf-8", "ignore")
    except Exception:
        return ""
    m = _TITLE_RE.search(html)
    if not m:
        return ""
    title = re.sub(r"\s+", " ", m.group(1)).strip()
    title = title.split("|")[0].split(" - ")[0].strip()
    if 2 <= len(title) <= 48:
        return title
    return ""


def href_from_pattern(pattern: str) -> str:
    raw = (pattern or "").strip()
    if "[*.]" in raw:
        host = host_from_pattern(raw)
        scheme = "http" if raw.startswith("http://") else "https"
        return f"{scheme}://{host}"
    return raw


def site_label(pattern: str, note: str = "") -> str:
    if note and not is_generic_note(note):
        return note
    host = host_from_pattern(pattern)
    return pretty_site_name(host) if host else (pattern or "Site")


def ensure_favicon(icon_dir: Path, host: str) -> Path | None:
    icon_dir.mkdir(parents=True, exist_ok=True)
    try:
        h = safe_host(host)
    except ValueError:
        return None
    dest = icon_dir / f"{h}.png"
    if dest.is_file() and dest.stat().st_size > 32:
        return dest
    urls = [
        f"https://www.google.com/s2/favicons?domain={h}&sz=128",
        f"https://icons.duckduckgo.com/ip3/{h}.ico",
        f"https://{h}/favicon.ico",
        f"https://www.{h}/favicon.ico",
    ]
    for url in urls:
        try:
            data = _download(url)
            dest.write_bytes(data)
            return dest
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError, OSError) as exc:
            log.debug("favicon %s via %s: %s", h, url, exc)
    return dest if dest.is_file() else None
