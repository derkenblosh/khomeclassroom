"""Classify watch apps as general web browsers using OpenAI."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

import httpx

log = logging.getLogger("classroom.classify")

OPENAI_URL = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/") + "/chat/completions"
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4.1-mini")
OPENAI_KEY_FILE = os.environ.get("OPENAI_API_KEY_FILE", "/secrets/openai_api_key")

SYSTEM = """You classify Wear OS / Android packages for a child's Pixel Watch.
Return ONLY JSON: {"items":[{"package":"com.example","browser":false,"reason":"short"}]}

browser=true ONLY if the app is a general-purpose web browser or can freely open arbitrary websites
(Chrome, Samsung Internet, Firefox, Brave, Opera, Edge, generic "Internet"/"Browser" apps).

browser=false for games, watch faces, fitness, email, maps, Play Store, Assistant, camera, compass,
YouTube Music, Gmail, Home, Wallet, our classroom reporter (org.khome.classroom.watch),
and apps that only use the network for their own API or ads. A login WebView is not a browser.
"""

SKIP_PREFIXES = (
    "android.",
    "com.android.providers.",
    "com.android.phone",
    "com.google.android.gms",
    "com.google.android.gsf",
    "com.google.android.permissioncontroller",
    "com.google.android.wearable.",
    "com.google.android.apps.wearable.",
    "com.google.wear.",
    "org.khome.classroom.",
)


def load_openai_key() -> str:
    env = os.environ.get("OPENAI_API_KEY", "").strip()
    if env:
        return env
    p = Path(OPENAI_KEY_FILE)
    if p.is_file():
        return p.read_text(encoding="utf-8").strip()
    return ""


def should_skip(package: str, system: bool) -> bool:
    pkg = package.strip()
    if not pkg:
        return True
    if pkg.startswith(SKIP_PREFIXES):
        return True
    if system and "browser" not in pkg.lower() and "chrome" not in pkg.lower() and "sbrowser" not in pkg.lower():
        return True
    return False


def classify_batch(apps: list[dict]) -> list[dict]:
    """apps: {package, label, internet, system}"""
    key = load_openai_key()
    if not key:
        log.warning("No OpenAI key; skip browser classification")
        return []
    payload_apps = []
    for a in apps[:40]:
        payload_apps.append(
            {
                "package": a.get("package"),
                "label": a.get("label") or a.get("package"),
                "internet": bool(a.get("internet")),
                "system": bool(a.get("system")),
            }
        )
    if not payload_apps:
        return []
    body = {
        "model": OPENAI_MODEL,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM},
            {
                "role": "user",
                "content": "Classify these packages:\n" + json.dumps(payload_apps, indent=2),
            },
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
            log.warning("OpenAI classify failed: %s %s", r.status_code, r.text[:300])
            return []
        data = r.json()
        content = data["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        items = parsed.get("items") or parsed.get("results") or []
        out = []
        for it in items:
            pkg = str(it.get("package") or "").strip()
            if not pkg:
                continue
            out.append(
                {
                    "package": pkg,
                    "browser": bool(it.get("browser")),
                    "reason": str(it.get("reason") or "")[:400],
                }
            )
        return out
    except Exception as exc:
        log.warning("OpenAI classify error: %s", exc)
        return []
