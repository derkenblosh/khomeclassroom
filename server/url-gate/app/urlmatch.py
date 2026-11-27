"""Match classroom URLAllowlist-style patterns (https://[*.]example.com)."""

from __future__ import annotations

from urllib.parse import urlparse

from .sites import host_from_pattern


def url_host(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        return ""
    if raw.lower().startswith("about:"):
        return "about"
    parsed = urlparse(raw if "://" in raw else "https://" + raw)
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def url_matches(url: str, pattern: str) -> bool:
    pat = (pattern or "").strip()
    raw = (url or "").strip()
    if not pat or not raw:
        return False
    if pat.lower().startswith("about:"):
        return raw.lower().startswith("about:")
    if raw.lower() == pat.lower():
        return True
    pat_vid = _pattern_video_id(pat)
    if pat_vid:
        from .youtube import parse_video_id

        return parse_video_id(raw) == pat_vid
    host = url_host(raw)
    phost = host_from_pattern(pat)
    if not host or not phost:
        return False
    return host == phost or host.endswith("." + phost)


def _pattern_video_id(pattern: str) -> str | None:
    import re

    m = re.search(r"[?&]v=([a-zA-Z0-9_-]{11})", pattern or "")
    return m.group(1) if m else None


def first_match(url: str, patterns: list[str]) -> str | None:
    for pattern in patterns:
        if url_matches(url, pattern):
            return pattern
    return None
