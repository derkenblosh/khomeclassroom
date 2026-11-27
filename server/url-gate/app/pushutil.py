"""VAPID keys and Web Push delivery for classroom notifications."""

from __future__ import annotations

import base64
import json
import logging
from pathlib import Path
from typing import Any

log = logging.getLogger("classroom.push")

_vapid_private = ""
_vapid_public = ""


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def ensure_vapid(config_dir: Path) -> tuple[str, str]:
    """Return (private_pem, application_server_key). Generate once on disk."""
    global _vapid_private, _vapid_public
    if _vapid_private and _vapid_public:
        return _vapid_private, _vapid_public
    pem_path = config_dir / "vapid_private.pem"
    pub_path = config_dir / "vapid_public.txt"
    if pem_path.is_file() and pub_path.is_file():
        _vapid_private = pem_path.read_text(encoding="utf-8")
        _vapid_public = pub_path.read_text(encoding="utf-8").strip()
        return _vapid_private, _vapid_public
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub = key.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    pem_path.write_bytes(pem)
    pem_path.chmod(0o600)
    pub_b64 = _b64url(pub)
    pub_path.write_text(pub_b64, encoding="utf-8")
    _vapid_private = pem.decode("ascii")
    _vapid_public = pub_b64
    log.info("Generated VAPID keys in %s", config_dir)
    return _vapid_private, _vapid_public


def send_web_push(
    sub: dict[str, Any],
    payload: dict[str, Any],
    private_pem: str,
    mailto: str = "mailto:classroom@localhost",
) -> bool:
    if not private_pem or not sub.get("endpoint"):
        return False
    try:
        from pywebpush import WebPushException, webpush
    except ImportError:
        log.warning("pywebpush is not installed")
        return False
    info = {
        "endpoint": sub["endpoint"],
        "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]},
    }
    try:
        webpush(
            subscription_info=info,
            data=json.dumps(payload),
            vapid_private_key=private_pem,
            vapid_claims={"sub": mailto},
        )
        return True
    except WebPushException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        log.warning("Web push failed: %s %s", status, exc)
        if status in {404, 410}:
            raise
        return False
    except Exception as exc:
        log.warning("Web push error: %s", exc)
        return False
