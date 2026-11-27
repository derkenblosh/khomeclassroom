"""Pack the Classroom Edge extension as CRX3 and serve an update manifest."""

from __future__ import annotations

import hashlib
import io
import logging
import struct
import zipfile
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

log = logging.getLogger("classroom.crx")

EXT_VERSION = "1.2.0"
EXT_DIR = Path(__file__).parent / "edge-ext"


def extension_version() -> str:
    manifest = EXT_DIR / "manifest.json"
    if manifest.is_file():
        import json

        try:
            return str(json.loads(manifest.read_text(encoding="utf-8")).get("version") or EXT_VERSION)
        except Exception:
            pass
    return EXT_VERSION


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        byte = n & 0x7F
        n >>= 7
        if n:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            break
    return bytes(out)


def _proto_bytes(field: int, data: bytes) -> bytes:
    return _varint((field << 3) | 2) + _varint(len(data)) + data


def extension_id_from_der(der: bytes) -> str:
    digest = hashlib.sha256(der).hexdigest()[:32]
    return "".join(chr(ord("a") + int(ch, 16)) for ch in digest)


def ensure_signing_key(config_dir: Path) -> rsa.RSAPrivateKey:
    path = config_dir / "edge-ext.pem"
    if path.is_file():
        return serialization.load_pem_private_key(path.read_bytes(), password=None)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption(),
    )
    path.write_bytes(pem)
    path.chmod(0o600)
    log.info("Generated Edge extension signing key")
    return key


def public_der(key: rsa.RSAPrivateKey) -> bytes:
    return key.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def zip_extension(host: str, device_name: str = "", device_token: str = "") -> bytes:
    buf = io.BytesIO()
    origin = f"https://{host}"
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(EXT_DIR.rglob("*")):
            if not path.is_file():
                continue
            data = path.read_bytes()
            if path.name in {"background.js", "manifest.json", "classroom-content.js"}:
                text = (
                    data.decode("utf-8")
                    .replace("__CLASSROOM_ORIGIN__", origin)
                    .replace("__DEVICE_NAME__", device_name or "classroom")
                    .replace("__DEVICE_TOKEN__", device_token or "")
                )
                data = text.encode("utf-8")
            zf.writestr(path.relative_to(EXT_DIR).as_posix(), data)
    return buf.getvalue()


def pack_crx3(zip_bytes: bytes, key: rsa.RSAPrivateKey) -> bytes:
    pub = public_der(key)
    crx_id = hashlib.sha256(pub).digest()[:16]
    signed_header = _proto_bytes(1, crx_id)
    signed = b"CRX3 SignedData\x00" + struct.pack("<I", len(signed_header)) + signed_header
    signature = key.sign(signed, padding.PKCS1v15(), hashes.SHA256())
    proof = _proto_bytes(1, pub) + _proto_bytes(2, signature)
    header = _proto_bytes(2, proof) + _proto_bytes(10000, signed_header)
    return b"Cr24" + struct.pack("<I", 3) + struct.pack("<I", len(header)) + header + zip_bytes


def build(config_dir: Path, host: str, device_name: str = "", device_token: str = "") -> dict[str, str | bytes]:
    key = ensure_signing_key(config_dir)
    der = public_der(key)
    ext_id = extension_id_from_der(der)
    zip_bytes = zip_extension(host, device_name, device_token)
    crx = pack_crx3(zip_bytes, key)
    version = extension_version()
    xml = (
        "<?xml version='1.0' encoding='UTF-8'?>"
        "<gupdate xmlns='http://www.google.com/updates2/response' protocol='2.0'>"
        f"<app appid='{ext_id}'>"
        f"<updatecheck codebase='https://{host}/gate/ext/classroom-nav.crx' version='{version}' />"
        "</app></gupdate>"
    )
    return {"id": ext_id, "crx": crx, "zip": zip_bytes, "xml": xml, "version": version}
