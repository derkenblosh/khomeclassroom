"""Classify website rules into categories and Pixel Watch suitability."""

from __future__ import annotations

import json
import logging

import httpx

from .classify import OPENAI_MODEL, OPENAI_URL, load_openai_key

log = logging.getLogger("classroom.site_classify")

CATEGORIES = (
    "education",
    "games",
    "video",
    "social",
    "shopping",
    "news",
    "tools",
    "other",
)

WATCH_OK_HINTS = (
    "libby",
    "libbyapp",
    "overdrive",
    "hoopla",
    "thelibrarydistrict",
    "audiobook",
    "simplyaudiobooks",
)
WATCH_NO_HINTS = (
    "youtube.com",
    "youtu.be",
    "docs.google",
    "classroom.google",
    "sheets.google",
    "slides.google",
    "drive.google",
    "mail.google",
    "canvas.",
    "instructure.com",
    "office.com",
    "outlook",
    "facebook",
    "instagram",
    "tiktok",
    "amazon.",
    "ebay.",
    "twitter.com",
    "x.com",
    "reddit.com",
    "discord.com",
)

SYSTEM = """You categorize websites for a child's school allowlist AND decide if each site can work on a Pixel Watch.

Return ONLY JSON:
{"items":[{"pattern":"https://[*.]example.com","category":"education","watch_ok":false,"reason":"short"}]}

category must be one of: education, games, video, social, shopping, news, tools, other
Use pattern exactly as given. Keep reason under 120 chars.

watch_ok is true ONLY if a child could actually use the site on a round ~1.5 inch watch (no keyboard, fat-finger tap, swipe, pinch-zoom):
- true: library / audiobook listening (Libby, OverDrive, Hoopla, library apps), simple audio players, a single approved video player
- false: YouTube browsing or search, Google Docs/Classroom/Drive/Sheets/Slides, Canvas, email, shopping, social feeds, desktop games, anything that needs a mouse or lots of typing

A site can be allowed on the school PC (category education) and still be watch_ok false.
"""


def guess_watch_ok(pattern: str, note: str = "", host: str = "") -> bool | None:
    blob = " ".join([pattern, note, host]).lower()
    if any(part in blob for part in WATCH_OK_HINTS):
        return True
    if any(part in blob for part in WATCH_NO_HINTS):
        return False
    return None


def classify_sites(sites: list[dict]) -> list[dict]:
    key = load_openai_key()
    if not key or not sites:
        return []
    payload = []
    for s in sites[:40]:
        payload.append(
            {
                "pattern": s.get("pattern") or "",
                "note": s.get("note") or "",
                "host": s.get("host") or "",
                "url": s.get("url") or "",
            }
        )
    body = {
        "model": OPENAI_MODEL,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": json.dumps(payload, indent=2)},
        ],
    }
    try:
        r = httpx.post(
            OPENAI_URL,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json=body,
            timeout=45.0,
        )
        if r.status_code >= 300:
            log.warning("site classify failed: %s %s", r.status_code, r.text[:300])
            return []
        content = r.json()["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        items = parsed.get("items") or []
        out = []
        for it in items:
            pattern = str(it.get("pattern") or "").strip()
            cat = str(it.get("category") or "other").strip().lower()
            if cat not in CATEGORIES:
                cat = "other"
            if not pattern:
                continue
            watch_ok = it.get("watch_ok")
            if isinstance(watch_ok, str):
                watch_ok = watch_ok.strip().lower() in {"1", "true", "yes"}
            elif watch_ok is None:
                watch_ok = guess_watch_ok(pattern, str(it.get("reason") or ""))
            else:
                watch_ok = bool(watch_ok)
            out.append(
                {
                    "pattern": pattern,
                    "category": cat,
                    "reason": str(it.get("reason") or "")[:200],
                    "watch_ok": watch_ok,
                }
            )
        return out
    except Exception as exc:
        log.warning("site classify error: %s", exc)
        return []
