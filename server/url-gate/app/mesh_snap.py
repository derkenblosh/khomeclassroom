"""Grab a MeshCentral desktop still for the admin device wall."""

from __future__ import annotations

import hashlib
import io
import json
import logging
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import quote, urlparse

log = logging.getLogger("classroom")

_CACHE_TTL = 20.0
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _node_lock(node_id: str) -> threading.Lock:
    with _locks_guard:
        lock = _locks.get(node_id)
        if lock is None:
            lock = threading.Lock()
            _locks[node_id] = lock
        return lock


def _cache_path(folder: Path, node_id: str) -> Path:
    digest = hashlib.sha256(node_id.encode("utf-8")).hexdigest()[:24]
    return folder / f"{digest}.jpg"


def _ws_headers(cookie: str, public_host: str, client_ip: str) -> list[str]:
    headers = [
        f"Cookie: {cookie}",
        f"Host: {public_host}",
        "Origin: https://" + public_host,
        "X-Forwarded-Proto: https",
    ]
    if client_ip:
        headers.append(f"X-Forwarded-For: {client_ip}")
    return headers


def _ws_url(mesh_url: str, path: str) -> str:
    parsed = urlparse(mesh_url)
    host = parsed.hostname or "classroom-mesh"
    port = parsed.port or 4430
    return f"ws://{host}:{port}{path}"


def _recv_raw(ws, timeout: float):
    ws.settimeout(timeout)
    try:
        return ws.recv()
    except Exception:
        return None


def _recv_json(ws, timeout: float) -> dict | None:
    raw = _recv_raw(ws, timeout)
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", "ignore")
    if not isinstance(raw, str) or not raw.startswith("{"):
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def _wait_action(ws, action: str, timeout: float) -> dict | None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        msg = _recv_json(ws, max(0.2, deadline - time.time()))
        if msg and msg.get("action") == action:
            return msg
    return None


def _drain(ws) -> None:
    try:
        while True:
            ws.settimeout(2)
            ws.recv()
    except Exception:
        return


def _be16(n: int) -> bytes:
    return bytes([(n >> 8) & 0xFF, n & 0xFF])


def _kvm_cmd(cmd: int, payload: bytes = b"") -> bytes:
    size = 4 + len(payload)
    return _be16(cmd) + _be16(size) + payload


def _parse_kvm_packets(buf: bytearray) -> list[bytes]:
    packets: list[bytes] = []
    while len(buf) >= 4:
        cmd = (buf[0] << 8) + buf[1]
        size = (buf[2] << 8) + buf[3]
        if cmd == 27 and size == 8:
            if len(buf) < 8:
                break
            inner = (buf[4] << 24) + (buf[5] << 16) + (buf[6] << 8) + buf[7]
            if len(buf) < 8 + inner:
                break
            packets.append(bytes(buf[8 : 8 + inner]))
            del buf[: 8 + inner]
            continue
        if size < 4 or size > 8_000_000:
            del buf[:1]
            continue
        if len(buf) < size:
            break
        packets.append(bytes(buf[:size]))
        del buf[:size]
    return packets


def _grab_desktop_jpeg(node_id: str, cookie: str, public_host: str, mesh_url: str, client_ip: str) -> bytes | None:
    try:
        from PIL import Image
        from websocket import ABNF, create_connection
    except ImportError:
        log.warning("snapshot extras missing (pillow / websocket-client)")
        return None

    headers = _ws_headers(cookie, public_host, client_ip)
    control = None
    relay = None
    try:
        control = create_connection(_ws_url(mesh_url, "/control.ashx"), header=headers, timeout=8)
        control.send(json.dumps({"action": "authcookie"}))
        auth = _wait_action(control, "authcookie", 6)
        if not auth or not auth.get("cookie"):
            log.warning("mesh snapshot: no authcookie for %s", node_id[-20:])
            return None
        tunnel_id = secrets.token_hex(6)
        qn = quote(node_id, safe="")
        relay_path = (
            f"/meshrelay.ashx?browser=1&p=2&nodeid={qn}&id={tunnel_id}&auth={auth['cookie']}"
        )
        relay = create_connection(_ws_url(mesh_url, relay_path), header=headers, timeout=12)
        relay.settimeout(2)
        try:
            relay.send(json.dumps({"ctrlChannel": "102938", "type": "rtt", "time": int(time.time() * 1000)}))
        except Exception:
            pass
        rurl = f"*/meshrelay.ashx?p=2&nodeid={node_id}&id={tunnel_id}&rauth={auth['rcookie']}"
        control.send(
            json.dumps(
                {
                    "action": "msg",
                    "type": "tunnel",
                    "nodeid": node_id,
                    "value": rurl,
                    "usage": 2,
                }
            )
        )
        threading.Thread(target=_drain, args=(control,), daemon=True).start()
        connected = False
        kicked = False
        deadline = time.time() + 18
        canvas = None
        first_tile = 0.0
        tiles = 0
        buf = bytearray()
        first_msg = ""
        while time.time() < deadline:
            raw = _recv_raw(relay, max(0.2, min(2.0, deadline - time.time())))
            if raw is None:
                continue
            if not connected:
                text = raw.decode("utf-8", "ignore") if isinstance(raw, (bytes, bytearray)) else str(raw)
                if not first_msg:
                    first_msg = text[:40].replace("\n", " ")
                if text in ("c", "cr"):
                    relay.send("2")
                    connected = True
                continue
            if isinstance(raw, str):
                packed = raw.replace(" ", "")
                if packed.startswith("{") and '"type":"ping"' in packed:
                    relay.send('{"ctrlChannel":"102938","type":"pong"}')
                continue
            buf.extend(raw if isinstance(raw, (bytes, bytearray)) else raw.encode("latin1"))
            for pkt in _parse_kvm_packets(buf):
                if len(pkt) < 8:
                    continue
                cmd = (pkt[0] << 8) + pkt[1]
                x = (pkt[4] << 8) + pkt[5]
                y = (pkt[6] << 8) + pkt[7]
                if cmd == 7:
                    width, height = x, y
                    if width > 16 and height > 16 and width < 8000 and height < 8000:
                        canvas = Image.new("RGB", (width, height), (20, 28, 32))
                    if not kicked:
                        relay.send(
                            _kvm_cmd(5, bytes([1, 50]) + _be16(1024) + _be16(100)),
                            opcode=ABNF.OPCODE_BINARY,
                        )
                        relay.send(_kvm_cmd(8, bytes([0])), opcode=ABNF.OPCODE_BINARY)
                        relay.send(_kvm_cmd(6), opcode=ABNF.OPCODE_BINARY)
                        kicked = True
                    continue
                if cmd != 3:
                    continue
                jpeg = pkt[8:]
                if jpeg[:2] != b"\xff\xd8":
                    continue
                try:
                    tile = Image.open(io.BytesIO(jpeg))
                    tile.load()
                    tile = tile.convert("RGB")
                except Exception:
                    continue
                if canvas is None:
                    canvas = Image.new("RGB", (max(tile.width + x, 16), max(tile.height + y, 16)), (20, 28, 32))
                if x + tile.width > canvas.width or y + tile.height > canvas.height:
                    grown = Image.new(
                        "RGB",
                        (max(canvas.width, x + tile.width), max(canvas.height, y + tile.height)),
                        (20, 28, 32),
                    )
                    grown.paste(canvas, (0, 0))
                    canvas = grown
                canvas.paste(tile, (x, y))
                tiles += 1
                if not first_tile:
                    first_tile = time.time()
                area = tile.width * tile.height
                screen = canvas.width * canvas.height
                if screen and area / screen >= 0.45:
                    deadline = min(deadline, time.time() + 0.4)
                elif tiles >= 8 and first_tile and time.time() - first_tile > 1.6:
                    deadline = min(deadline, time.time() + 0.2)
            if connected and not kicked and time.time() > deadline - 12:
                relay.send(
                    _kvm_cmd(5, bytes([1, 50]) + _be16(1024) + _be16(100)),
                    opcode=ABNF.OPCODE_BINARY,
                )
                relay.send(_kvm_cmd(8, bytes([0])), opcode=ABNF.OPCODE_BINARY)
                relay.send(_kvm_cmd(6), opcode=ABNF.OPCODE_BINARY)
                kicked = True
        if canvas is None:
            log.warning(
                "mesh snapshot: no desktop tiles for %s connected=%s first=%s",
                node_id[-20:],
                connected,
                first_msg or "-",
            )
            return None
        canvas.thumbnail((640, 400))
        out = io.BytesIO()
        canvas.save(out, format="JPEG", quality=62, optimize=True)
        return out.getvalue()
    except Exception as exc:
        log.warning("mesh snapshot failed for %s: %s", node_id[-20:], exc)
        return None
    finally:
        for sock in (relay, control):
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass


def get_snapshot_jpeg(
    *,
    node_id: str,
    cookie: str,
    public_host: str,
    mesh_url: str,
    client_ip: str,
    cache_dir: Path,
    force: bool = False,
) -> bytes | None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = _cache_path(cache_dir, node_id)
    if not force and path.is_file() and time.time() - path.stat().st_mtime < _CACHE_TTL:
        return path.read_bytes()
    with _node_lock(node_id):
        if not force and path.is_file() and time.time() - path.stat().st_mtime < _CACHE_TTL:
            return path.read_bytes()
        jpeg = _grab_desktop_jpeg(node_id, cookie, public_host, mesh_url, client_ip)
        if jpeg:
            path.write_bytes(jpeg)
        elif path.is_file():
            return path.read_bytes()
        return jpeg
