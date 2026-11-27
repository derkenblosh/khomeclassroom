"""SQLite store for classroom site rules, kiosk desired state, and requests."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import zipfile
from typing import Any
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from .sites import host_from_pattern, href_from_pattern, is_generic_note, normalize_pattern, pretty_site_name, site_label
from .site_classify import CATEGORIES

WATCH_TZ = ZoneInfo(os.environ.get("CLASSROOM_TZ", "America/Los_Angeles"))

_lock = threading.RLock()

ALLOWED_MODES = {"allow", "block", "ask", "once"}
ALLOWED_APPLIES = {"kiosk", "freetime", "always"}
DECISIONS = {"allow_always", "allow_once", "ask", "block", "freetime_only"}
ONCE_TTL_SEC = 2 * 60 * 60
PORTAL_SKIP_HOST_PARTS = (
    "gstatic",
    "googleapis",
    "googleusercontent",
    "msn.com",
    "microsoft.",
    "live.com",
    "msftauth",
    "msauth",
    "windows.net",
    "azureedge",
    "bing.com",
    "about:blank",
    "duckdns.org",
)
PORTAL_CATEGORY_LABELS = {
    "education": "Education",
    "games": "Games",
    "video": "Video",
    "social": "Social",
    "shopping": "Shopping",
    "news": "News",
    "tools": "Tools",
    "other": "Other",
}
WATCH_PROTECTED = {
    "org.khome.classroom.watch",
    "android",
    "com.android.systemui",
    "com.google.android.gms",
    "com.google.android.gsf",
    "com.android.vending",
    "com.google.android.permissioncontroller",
    "com.google.android.packageinstaller",
    "com.google.android.wearable.app",
    "com.google.android.apps.wearable.settings",
    "com.google.android.apps.wearable.systemui",
    "com.google.android.wearable.sysui",
    "com.watchtastic",
}
DEFAULT_WATCH_BANNED = (
    "com.sec.android.app.sbrowser",
    "com.sec.android.app.sbrowser.beta",
    "eu.weblibre.gecko",
    "com.android.chrome",
    "com.chrome.beta",
    "com.chrome.dev",
    "com.chrome.canary",
    "org.mozilla.firefox",
    "com.brave.browser",
    "com.opera.browser",
    "com.microsoft.emmx",
    "com.google.android.gm",
    "com.google.android.gm.lite",
    "com.google.android.apps.gmail",
    "com.google.android.apps.gmail.go",
    "com.google.android.apps.inbox",
    "com.microsoft.office.outlook",
    "com.samsung.android.email.provider",
    "com.samsung.android.email.ui",
    "com.yahoo.mobile.client.android.mail",
    "com.fsck.k9",
    "ch.protonmail.android",
)
WATCH_EMAIL_PACKAGES = (
    "com.google.android.gm",
    "com.google.android.gm.lite",
    "com.google.android.apps.gmail",
    "com.google.android.apps.gmail.go",
    "com.google.android.apps.inbox",
    "com.microsoft.office.outlook",
    "com.samsung.android.email.provider",
    "com.samsung.android.email.ui",
    "com.yahoo.mobile.client.android.mail",
    "com.fsck.k9",
    "ch.protonmail.android",
)
CLASSROOM_WATCH_PKG = "org.khome.classroom.watch"
WATCHTASTIC_PKG = "com.watchtastic"
PHONE_DEVICE = "Classroom-Phone"
WATCH_DEVICE = "Classroom-Watch"
PHONE_PKG = "org.khome.classroom.phone"
APP_DECISIONS = {"allow_always", "allow_once", "ask", "block", "freetime_only"}
PHONE_PROTECTED = {
    PHONE_PKG,
    "android",
    "com.android.vending",
    "com.android.settings",
    "com.android.phone",
    "com.android.dialer",
    "com.android.systemui",
    "com.android.launcher",
    "com.android.launcher3",
    "com.google.android.gms",
    "com.google.android.gsf",
    "com.google.android.dialer",
    "com.google.android.contacts",
    "com.google.android.apps.messaging",
    "com.google.android.permissioncontroller",
    "com.android.permissioncontroller",
    "com.google.android.packageinstaller",
    "com.google.android.apps.nexuslauncher",
    "com.google.android.apps.wearables.maestro.companion",
    "com.google.android.apps.wear.companion",
    "com.fitbit.FitbitMobile",
    "com.google.android.setupwizard",
    "com.google.android.apps.restore",
    "com.google.android.pixel.setupwizard",
}
PHONE_PROTECTED_PREFIXES = (
    "com.android.systemui",
    "com.google.android.permissioncontroller",
    "com.android.permissioncontroller",
    "com.google.android.apps.wear",
    "com.google.android.wearable",
    "com.google.android.apps.nexuslauncher",
    "com.android.launcher",
    "com.google.android.setupwizard",
    "com.google.android.apps.setupwizard",
)
PHONE_BROWSERS = {
    "com.android.chrome",
    "com.chrome.beta",
    "com.chrome.dev",
    "com.chrome.canary",
    "com.google.android.apps.chrome",
    "org.mozilla.firefox",
    "org.mozilla.fenix",
    "com.brave.browser",
    "com.opera.browser",
    "com.opera.mini.native",
    "com.microsoft.emmx",
    "com.sec.android.app.sbrowser",
    "com.duckduckgo.mobile.android",
    "com.kiwibrowser.browser",
    "com.vivaldi.browser",
}
# Allowed-open windows are stored as HH:mm and interpreted in America/Los_Angeles
# on the server; the watch compares against the device clock (should be LA).
_HHMM = re.compile(r"^([01]?\d|2[0-3]):[0-5]\d$")


def _connect(db: Path) -> sqlite3.Connection:
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


class Store:
    def __init__(self, config_dir: Path):
        self.config_dir = config_dir
        self.db_path = config_dir / "classroom.db"
        self.conn = _connect(self.db_path)
        self._init()

    def _init(self) -> None:
        with _lock:
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS device (
                  name TEXT PRIMARY KEY,
                  kiosk INTEGER NOT NULL DEFAULT 0,
                  updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS rules (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  pattern TEXT NOT NULL UNIQUE,
                  mode TEXT NOT NULL,
                  note TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS session_allow (
                  pattern TEXT PRIMARY KEY,
                  until_ts REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS requests (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  device TEXT NOT NULL,
                  url TEXT NOT NULL,
                  host TEXT NOT NULL,
                  status TEXT NOT NULL,
                  decision TEXT,
                  created_at REAL NOT NULL,
                  decided_at REAL
                );
                CREATE TABLE IF NOT EXISTS watch_app (
                  device TEXT NOT NULL,
                  package TEXT NOT NULL,
                  label TEXT NOT NULL DEFAULT '',
                  installed_at REAL,
                  updated_at REAL,
                  last_used REAL,
                  total_ms INTEGER NOT NULL DEFAULT 0,
                  version_name TEXT NOT NULL DEFAULT '',
                  version_code INTEGER NOT NULL DEFAULT 0,
                  system INTEGER NOT NULL DEFAULT 0,
                  last_seen REAL NOT NULL,
                  PRIMARY KEY (device, package)
                );
                CREATE TABLE IF NOT EXISTS watch_event (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  device TEXT NOT NULL,
                  type TEXT NOT NULL,
                  package TEXT NOT NULL,
                  class_name TEXT NOT NULL DEFAULT '',
                  at_ts REAL NOT NULL,
                  received_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS watch_device (
                  device TEXT PRIMARY KEY,
                  manufacturer TEXT NOT NULL DEFAULT '',
                  android_sdk INTEGER NOT NULL DEFAULT 0,
                  last_report REAL NOT NULL,
                  app_count INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS watch_ban_alert (
                  package TEXT PRIMARY KEY,
                  label TEXT NOT NULL DEFAULT '',
                  present INTEGER NOT NULL DEFAULT 0,
                  last_seen REAL,
                  last_alert REAL
                );
                CREATE TABLE IF NOT EXISTS watch_app_class (
                  package TEXT PRIMARY KEY,
                  label TEXT NOT NULL DEFAULT '',
                  internet INTEGER NOT NULL DEFAULT 0,
                  system INTEGER NOT NULL DEFAULT 0,
                  browser INTEGER NOT NULL DEFAULT 0,
                  reason TEXT NOT NULL DEFAULT '',
                  classified_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS automation_log (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  created_at REAL NOT NULL,
                  level TEXT NOT NULL,
                  kind TEXT NOT NULL,
                  package TEXT NOT NULL DEFAULT '',
                  message TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS watch_pending_uninstall (
                  package TEXT PRIMARY KEY,
                  label TEXT NOT NULL DEFAULT '',
                  queued_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS watch_app_limit (
                  package TEXT PRIMARY KEY,
                  label TEXT NOT NULL DEFAULT '',
                  blocked INTEGER NOT NULL DEFAULT 0,
                  daily_limit_min INTEGER,
                  window_start TEXT NOT NULL DEFAULT '',
                  window_end TEXT NOT NULL DEFAULT '',
                  updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS watch_event_dev_ts ON watch_event(device, at_ts DESC);
                CREATE INDEX IF NOT EXISTS automation_log_ts ON automation_log(created_at DESC);
                CREATE TABLE IF NOT EXISTS push_sub (
                  endpoint TEXT PRIMARY KEY,
                  p256dh TEXT NOT NULL,
                  auth TEXT NOT NULL,
                  audience TEXT NOT NULL,
                  created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS youtube_request (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  device TEXT NOT NULL,
                  video_id TEXT NOT NULL,
                  url TEXT NOT NULL DEFAULT '',
                  title TEXT NOT NULL DEFAULT '',
                  author TEXT NOT NULL DEFAULT '',
                  thumbnail TEXT NOT NULL DEFAULT '',
                  summary TEXT NOT NULL DEFAULT '',
                  status TEXT NOT NULL,
                  decision TEXT,
                  created_at REAL NOT NULL,
                  decided_at REAL
                );
                CREATE TABLE IF NOT EXISTS video_allow (
                  video_id TEXT NOT NULL,
                  device TEXT NOT NULL,
                  until_ts REAL,
                  decision TEXT NOT NULL,
                  title TEXT NOT NULL DEFAULT '',
                  PRIMARY KEY (video_id, device)
                );
                CREATE INDEX IF NOT EXISTS youtube_request_pending
                  ON youtube_request(device, video_id, status);
                CREATE TABLE IF NOT EXISTS browse_log (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  device TEXT NOT NULL,
                  url TEXT NOT NULL,
                  host TEXT NOT NULL,
                  tab_id INTEGER,
                  opened_at REAL NOT NULL,
                  closed_at REAL,
                  duration_sec INTEGER,
                  received_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS browse_log_device_opened
                  ON browse_log(device, opened_at DESC);
                CREATE TABLE IF NOT EXISTS rule_activity_log (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  rule_id INTEGER,
                  pattern TEXT NOT NULL,
                  action TEXT NOT NULL,
                  request_id INTEGER,
                  decision TEXT,
                  mode TEXT,
                  applies TEXT,
                  note TEXT,
                  actor TEXT NOT NULL DEFAULT 'admin',
                  detail TEXT NOT NULL DEFAULT '',
                  created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS rule_activity_pattern
                  ON rule_activity_log(pattern, created_at DESC);
                CREATE TABLE IF NOT EXISTS app_request (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  device TEXT NOT NULL,
                  package TEXT NOT NULL,
                  label TEXT NOT NULL DEFAULT '',
                  reason TEXT NOT NULL,
                  status TEXT NOT NULL,
                  decision TEXT,
                  created_at REAL NOT NULL,
                  decided_at REAL
                );
                CREATE INDEX IF NOT EXISTS app_request_pending
                  ON app_request(device, package, status);
                CREATE TABLE IF NOT EXISTS app_allow (
                  device TEXT NOT NULL,
                  package TEXT NOT NULL,
                  label TEXT NOT NULL DEFAULT '',
                  mode TEXT NOT NULL,
                  until_ts REAL,
                  updated_at REAL NOT NULL,
                  PRIMARY KEY (device, package)
                );
                """
            )
            self._migrate_schema_locked()
            self.conn.commit()

    def _migrate_schema_locked(self) -> None:
        def cols(table: str) -> set[str]:
            return {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})").fetchall()}

        device_cols = cols("device")
        if "freetime_until" not in device_cols:
            self.conn.execute("ALTER TABLE device ADD COLUMN freetime_until REAL NOT NULL DEFAULT 0")
        if "freetime_started" not in device_cols:
            self.conn.execute("ALTER TABLE device ADD COLUMN freetime_started REAL NOT NULL DEFAULT 0")
        if "freetime_warn_sent" not in device_cols:
            self.conn.execute("ALTER TABLE device ADD COLUMN freetime_warn_sent INTEGER NOT NULL DEFAULT 0")
        rule_cols = cols("rules")
        if "enabled" not in rule_cols:
            self.conn.execute("ALTER TABLE rules ADD COLUMN enabled INTEGER NOT NULL DEFAULT 1")
        if "applies" not in rule_cols:
            self.conn.execute("ALTER TABLE rules ADD COLUMN applies TEXT NOT NULL DEFAULT 'kiosk'")
        if "category" not in rule_cols:
            self.conn.execute("ALTER TABLE rules ADD COLUMN category TEXT NOT NULL DEFAULT ''")
        if "category_reason" not in rule_cols:
            self.conn.execute("ALTER TABLE rules ADD COLUMN category_reason TEXT NOT NULL DEFAULT ''")
        if "watch_ok" not in rule_cols:
            self.conn.execute("ALTER TABLE rules ADD COLUMN watch_ok INTEGER")
        self._seed_watch_ok_guesses_locked()
        watch_dev_cols = cols("watch_device")
        if "adb_wifi" not in watch_dev_cols:
            self.conn.execute("ALTER TABLE watch_device ADD COLUMN adb_wifi INTEGER")
        if "secure_settings" not in watch_dev_cols:
            self.conn.execute("ALTER TABLE watch_device ADD COLUMN secure_settings INTEGER")
        if "kind" not in watch_dev_cols:
            self.conn.execute("ALTER TABLE watch_device ADD COLUMN kind TEXT NOT NULL DEFAULT 'watch'")
        watch_app_cols = cols("watch_app")
        if "enabled" not in watch_app_cols:
            self.conn.execute("ALTER TABLE watch_app ADD COLUMN enabled INTEGER NOT NULL DEFAULT 1")

    def seed_if_empty(self, default_path: Path, host: str, device: str) -> None:
        with _lock:
            n = self.conn.execute("SELECT COUNT(*) AS c FROM rules").fetchone()["c"]
            self.conn.execute(
                "INSERT OR IGNORE INTO device(name, kiosk, updated_at) VALUES(?,?,?)",
                (device, 0, time.time()),
            )
            self.conn.execute(
                "INSERT OR IGNORE INTO device(name, kiosk, updated_at) VALUES(?,?,?)",
                (PHONE_DEVICE, 1, time.time()),
            )
            self.conn.execute(
                "INSERT OR IGNORE INTO device(name, kiosk, updated_at) VALUES(?,?,?)",
                (WATCH_DEVICE, 1, time.time()),
            )
            if n:
                self.conn.commit()
                return
            raw = json.loads(default_path.read_text(encoding="utf-8"))
            for rule in raw.get("rules", []):
                pattern = str(rule["pattern"]).replace("__CLASSROOM_HOST__", host)
                self.conn.execute(
                    "INSERT OR IGNORE INTO rules(pattern, mode, note) VALUES(?,?,?)",
                    (pattern, rule.get("mode", "allow"), rule.get("note", "")),
                )
            self.conn.commit()

    REQUIRED_ALLOWS = (
        ("about:blank", "Edge required - blank tab"),
        ("https://[*.]msn.com", "Edge required - new tab"),
        ("https://[*.]microsoft.com", "Edge required - browser"),
        ("https://[*.]microsoftonline.com", "Edge required - sign-in"),
        ("https://[*.]live.com", "Edge required - Microsoft account"),
        ("https://[*.]msftauth.net", "Edge required - sign-in"),
        ("https://[*.]msauth.net", "Edge required - sign-in"),
        ("https://[*.]windows.net", "Edge required - Windows"),
        ("https://[*.]bing.com", "Edge required - search"),
        ("https://[*.]azureedge.net", "Edge required - assets"),
        ("https://[*.]google.com", "Google Classroom / sign-in"),
    )

    def required_patterns(self) -> set[str]:
        return {p for p, _ in self.REQUIRED_ALLOWS}

    def is_required(self, pattern: str) -> bool:
        try:
            return normalize_pattern(pattern) in self.required_patterns()
        except ValueError:
            return pattern in self.required_patterns()

    def ensure_required_allows(self) -> None:
        with _lock:
            for pattern, note in self.REQUIRED_ALLOWS:
                self.conn.execute(
                    "INSERT OR IGNORE INTO rules(pattern, mode, note, enabled, applies) VALUES(?,?,?,?,?)",
                    (pattern, "allow", note, 1, "always"),
                )
                self.conn.execute(
                    "UPDATE rules SET mode='allow', enabled=1, applies='always', note=? WHERE pattern=?",
                    (note, pattern),
                )
            self.conn.commit()

    def set_kiosk(self, device: str, enabled: bool) -> None:
        with _lock:
            self.conn.execute(
                "INSERT INTO device(name, kiosk, updated_at) VALUES(?,?,?) "
                "ON CONFLICT(name) DO UPDATE SET kiosk=excluded.kiosk, updated_at=excluded.updated_at",
                (device, 1 if enabled else 0, time.time()),
            )
            self.conn.commit()

    def kiosk(self, device: str) -> bool:
        with _lock:
            row = self.conn.execute(
                "SELECT kiosk FROM device WHERE name=?", (device,)
            ).fetchone()
            return bool(row and row["kiosk"])

    def _rule_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["enabled"] = 1 if d.get("enabled", 1) else 0
        applies = str(d.get("applies") or "kiosk")
        d["applies"] = applies if applies in ALLOWED_APPLIES else "kiosk"
        d["required"] = d["pattern"] in self.required_patterns()
        d["category"] = str(d.get("category") or "")
        d["category_reason"] = str(d.get("category_reason") or "")
        watch = d.get("watch_ok")
        d["watch_ok"] = None if watch is None else (1 if int(watch) else 0)
        return d

    def rules(self) -> list[dict[str, Any]]:
        with _lock:
            rows = self.conn.execute(
                "SELECT id, pattern, mode, note, enabled, applies, category, category_reason, watch_ok "
                "FROM rules ORDER BY pattern"
            ).fetchall()
        return [self._rule_dict(r) for r in rows]

    def upsert_rule(
        self,
        pattern: str,
        mode: str,
        note: str = "",
        *,
        enabled: bool | None = None,
        applies: str | None = None,
    ) -> None:
        if mode not in ALLOWED_MODES:
            raise ValueError("invalid mode")
        pattern = normalize_pattern(pattern)
        required = pattern in self.required_patterns()
        if required:
            mode = "allow"
            enabled = True
            applies = "always"
        if applies is not None and applies not in ALLOWED_APPLIES:
            raise ValueError("invalid applies")
        note = (note or "").strip()
        if is_generic_note(note):
            host = host_from_pattern(pattern)
            note = pretty_site_name(host) if host else pattern
        with _lock:
            existing = self.conn.execute(
                "SELECT enabled, applies FROM rules WHERE pattern=?", (pattern,)
            ).fetchone()
            if applies is None:
                applies = (existing["applies"] if existing else None) or ("always" if required else "kiosk")
            if applies not in ALLOWED_APPLIES:
                applies = "kiosk"
            if enabled is None:
                on = int(existing["enabled"]) if existing else 1
            else:
                on = 1 if enabled else 0
            self.conn.execute(
                "INSERT INTO rules(pattern, mode, note, enabled, applies) VALUES(?,?,?,?,?) "
                "ON CONFLICT(pattern) DO UPDATE SET mode=excluded.mode, note=excluded.note, "
                "enabled=excluded.enabled, applies=excluded.applies",
                (pattern, mode, note, on, applies),
            )
            self.conn.commit()

    def update_rule(
        self,
        pattern: str,
        *,
        new_pattern: str | None = None,
        mode: str | None = None,
        note: str | None = None,
        enabled: bool | None = None,
        applies: str | None = None,
        watch_ok: int | None = None,
    ) -> dict[str, Any]:
        pattern = normalize_pattern(pattern)
        with _lock:
            row = self.conn.execute(
                "SELECT id, pattern, mode, note, enabled, applies FROM rules WHERE pattern=?",
                (pattern,),
            ).fetchone()
            if not row:
                raise KeyError(pattern)
            dest = normalize_pattern(new_pattern) if new_pattern else row["pattern"]
            required = dest in self.required_patterns() or pattern in self.required_patterns()
            new_mode = mode if mode is not None else row["mode"]
            if new_mode not in ALLOWED_MODES:
                raise ValueError("invalid mode")
            new_note = row["note"] if note is None else str(note).strip()
            new_enabled = int(row["enabled"] if enabled is None else (1 if enabled else 0))
            new_applies = str(row["applies"] or "kiosk") if applies is None else applies
            if new_applies not in ALLOWED_APPLIES:
                raise ValueError("invalid applies")
            if required:
                dest = pattern
                new_mode = "allow"
                new_enabled = 1
                new_applies = "always"
            if dest != pattern:
                clash = self.conn.execute(
                    "SELECT 1 FROM rules WHERE pattern=? AND pattern<>?",
                    (dest, pattern),
                ).fetchone()
                if clash:
                    raise ValueError("pattern exists")
                self.conn.execute(
                    "UPDATE rules SET pattern=?, mode=?, note=?, enabled=?, applies=? WHERE pattern=?",
                    (dest, new_mode, new_note, new_enabled, new_applies, pattern),
                )
            else:
                self.conn.execute(
                    "UPDATE rules SET mode=?, note=?, enabled=?, applies=? WHERE pattern=?",
                    (new_mode, new_note, new_enabled, new_applies, pattern),
                )
            if watch_ok is not None:
                self.conn.execute(
                    "UPDATE rules SET watch_ok=? WHERE pattern=?",
                    (1 if int(watch_ok) else 0, dest),
                )
            self.conn.commit()
            updated = self.conn.execute(
                "SELECT id, pattern, mode, note, enabled, applies, category, category_reason, watch_ok "
                "FROM rules WHERE pattern=?",
                (dest,),
            ).fetchone()
        return self._rule_dict(updated)

    def log_rule_activity(
        self,
        *,
        pattern: str,
        action: str,
        rule_id: int | None = None,
        request_id: int | None = None,
        decision: str = "",
        mode: str = "",
        applies: str = "",
        note: str = "",
        actor: str = "admin",
        detail: str = "",
    ) -> None:
        with _lock:
            self.conn.execute(
                "INSERT INTO rule_activity_log(rule_id, pattern, action, request_id, decision, "
                "mode, applies, note, actor, detail, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    rule_id,
                    pattern[:500],
                    action[:40],
                    request_id,
                    decision[:40],
                    mode[:20],
                    applies[:20],
                    note[:300],
                    actor[:40],
                    detail[:500],
                    time.time(),
                ),
            )
            self.conn.commit()

    def list_rule_activity(self, pattern: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with _lock:
            if pattern:
                rows = self.conn.execute(
                    "SELECT * FROM rule_activity_log WHERE pattern=? ORDER BY id DESC LIMIT ?",
                    (pattern, limit),
                ).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT * FROM rule_activity_log ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    def set_rule_category(self, pattern: str, category: str, reason: str = "") -> None:
        pattern = normalize_pattern(pattern)
        with _lock:
            self.conn.execute(
                "UPDATE rules SET category=?, category_reason=? WHERE pattern=?",
                (category[:40], reason[:200], pattern),
            )
            self.conn.commit()

    def set_rule_watch_ok(self, pattern: str, watch_ok: bool | None, reason: str = "") -> None:
        pattern = normalize_pattern(pattern)
        value = None if watch_ok is None else (1 if watch_ok else 0)
        with _lock:
            self.conn.execute(
                "UPDATE rules SET watch_ok=? WHERE pattern=?",
                (value, pattern),
            )
            if reason:
                self.conn.execute(
                    "UPDATE rules SET category_reason=? WHERE pattern=? AND (category_reason='' OR category_reason IS NULL)",
                    (reason[:200], pattern),
                )
            self.conn.commit()

    def _seed_watch_ok_guesses_locked(self) -> None:
        from .site_classify import guess_watch_ok
        from .sites import host_from_pattern as _host

        rows = self.conn.execute(
            "SELECT pattern, note, watch_ok FROM rules WHERE watch_ok IS NULL"
        ).fetchall()
        changed = False
        for row in rows:
            guess = guess_watch_ok(row["pattern"], row["note"] or "", _host(row["pattern"]))
            if guess is None:
                continue
            self.conn.execute(
                "UPDATE rules SET watch_ok=? WHERE pattern=?",
                (1 if guess else 0, row["pattern"]),
            )
            changed = True
        if changed:
            self.conn.commit()

    def rules_needing_watch(self, limit: int = 40) -> list[dict[str, Any]]:
        with _lock:
            rows = self.conn.execute(
                "SELECT id, pattern, note FROM rules WHERE watch_ok IS NULL "
                "ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def list_allowed_videos(self, device: str) -> list[dict[str, Any]]:
        now = time.time()
        with _lock:
            if device == WATCH_DEVICE:
                rows = self.conn.execute(
                    "SELECT video_id, title, decision, until_ts, device FROM video_allow "
                    "WHERE decision IN ('allow_always','allow_once','freetime_only') "
                    "AND (until_ts IS NULL OR until_ts > ?) "
                    "AND (device=? OR decision='allow_always') "
                    "ORDER BY title COLLATE NOCASE",
                    (now, device),
                ).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT video_id, title, decision, until_ts, device FROM video_allow "
                    "WHERE device=? AND decision IN ('allow_always','allow_once','freetime_only') "
                    "AND (until_ts IS NULL OR until_ts > ?) "
                    "ORDER BY title COLLATE NOCASE",
                    (device, now),
                ).fetchall()
        out = []
        seen: set[str] = set()
        for row in rows:
            vid = row["video_id"]
            if vid in seen:
                continue
            seen.add(vid)
            out.append(
                {
                    "video_id": vid,
                    "title": row["title"] or vid,
                    "decision": row["decision"],
                }
            )
        return out

    def ingest_browse_events(self, device: str, events: list[dict[str, Any]]) -> int:
        now = time.time()
        n = 0
        with _lock:
            for ev in events[:200]:
                url = str(ev.get("url") or "").strip()[:2000]
                if not url.startswith(("http://", "https://")):
                    continue
                host = urlparse(url).hostname or ""
                opened = float(ev.get("opened_at") or now)
                closed = ev.get("closed_at")
                closed_ts = float(closed) if closed not in (None, "", 0) else None
                duration = ev.get("duration_sec")
                if duration is None and closed_ts:
                    duration = max(0, int(closed_ts - opened))
                elif duration is not None:
                    duration = max(0, int(duration))
                tab_id = ev.get("tab_id")
                self.conn.execute(
                    "INSERT INTO browse_log(device, url, host, tab_id, opened_at, closed_at, "
                    "duration_sec, received_at) VALUES(?,?,?,?,?,?,?,?)",
                    (
                        device[:80],
                        url,
                        host[:200],
                        int(tab_id) if tab_id is not None else None,
                        opened,
                        closed_ts,
                        duration,
                        now,
                    ),
                )
                n += 1
            self.conn.commit()
        return n

    def browse_usage_counts(self, device: str) -> dict[str, int]:
        with _lock:
            rows = self.conn.execute(
                "SELECT host, COUNT(*) AS c FROM browse_log WHERE device=? GROUP BY host",
                (device,),
            ).fetchall()
        out: dict[str, int] = {}
        for row in rows:
            host = str(row["host"] or "").lower()
            if not host:
                continue
            if host.startswith("www."):
                host = host[4:]
            out[host] = int(row["c"])
        return out

    def _portal_skip_rule(self, rule: dict[str, Any], host: str) -> bool:
        if not host or len(host) > 48:
            return True
        if (rule.get("note") or "").lower().find("edge required") >= 0:
            return True
        blob = host.lower()
        return any(part in blob for part in PORTAL_SKIP_HOST_PARTS)

    def _portal_usage(self, host: str, usage: dict[str, int]) -> int:
        if not host:
            return 0
        h = host.lower()
        if h.startswith("www."):
            h = h[4:]
        return usage.get(h, 0) + usage.get(f"www.{h}", 0)

    def portal_categories(self, device: str) -> dict[str, Any]:
        usage = self.browse_usage_counts(device)
        tiles: list[dict[str, Any]] = []
        seen_hosts: set[str] = set()
        watch = device == WATCH_DEVICE
        for rule in self.rules():
            if rule.get("mode") != "allow" or not rule.get("enabled"):
                continue
            if watch and rule.get("watch_ok") != 1:
                continue
            host = host_from_pattern(rule["pattern"])
            if not host or host in seen_hosts or self._portal_skip_rule(rule, host):
                continue
            if watch and ("youtube." in host or host.endswith("youtu.be") or host == "youtu.be"):
                continue
            seen_hosts.add(host)
            category = str(rule.get("category") or "other").strip().lower()
            if category not in CATEGORIES:
                category = "other"
            tiles.append(
                {
                    "pattern": rule["pattern"],
                    "name": site_label(rule["pattern"], rule.get("note") or ""),
                    "host": host,
                    "href": href_from_pattern(rule["pattern"]),
                    "icon": f"/gate/icon/{host}",
                    "category": category,
                    "usage_count": self._portal_usage(host, usage),
                }
            )
        if watch:
            gate_host = os.environ.get("CLASSROOM_HOST", "khomeclassroom.duckdns.org").strip()
            for vid in self.list_allowed_videos(device):
                vid_id = vid["video_id"]
                tiles.append(
                    {
                        "pattern": f"https://[*.]youtube.com/watch?v={vid_id}",
                        "name": vid["title"][:40],
                        "host": "youtube.com",
                        "href": f"https://{gate_host}/gate/youtube/?v={vid_id}&device={device}&embed=1",
                        "icon": f"https://i.ytimg.com/vi/{vid_id}/mqdefault.jpg",
                        "category": "video",
                        "usage_count": 0,
                    }
                )
        by_cat: dict[str, list[dict[str, Any]]] = {cat: [] for cat in CATEGORIES}
        for tile in tiles:
            by_cat[tile["category"]].append(tile)
        for cat, items in by_cat.items():
            if cat == "education":
                items.sort(key=lambda x: (-int(x["usage_count"]), str(x["name"]).lower()))
            else:
                items.sort(key=lambda x: str(x["name"]).lower())
        categories: list[dict[str, Any]] = []
        for cat_id in CATEGORIES:
            sites = by_cat[cat_id]
            if not sites:
                continue
            categories.append(
                {
                    "id": cat_id,
                    "label": PORTAL_CATEGORY_LABELS.get(cat_id, cat_id.title()),
                    "sites": sites,
                }
            )
        hours = self.watch_web_hours() if watch else None
        if watch and hours and hours.get("enabled") and not hours.get("open"):
            return {
                "categories": [],
                "device": device,
                "web_hours": hours,
                "closed": True,
                "message": hours.get("message") or "Websites are closed for bedtime.",
            }
        out = {"categories": categories, "device": device}
        if hours:
            out["web_hours"] = hours
            out["closed"] = False
        return out

    def list_browse_log(self, device: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        with _lock:
            if device:
                rows = self.conn.execute(
                    "SELECT * FROM browse_log WHERE device=? ORDER BY opened_at DESC LIMIT ?",
                    (device, limit),
                ).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT * FROM browse_log ORDER BY opened_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    def rules_needing_category(self, limit: int = 40) -> list[dict[str, Any]]:
        with _lock:
            rows = self.conn.execute(
                "SELECT id, pattern, note FROM rules WHERE category='' OR category IS NULL "
                "ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def _apply_site_decision(
        self,
        pattern: str,
        label: str,
        decision: str,
        *,
        request_id: int | None = None,
    ) -> None:
        if decision == "allow_always":
            self.upsert_rule(pattern, "allow", label, applies="kiosk")
            self.log_rule_activity(
                pattern=pattern, action="decide", request_id=request_id, decision=decision,
                mode="allow", applies="kiosk", note=label,
            )
        elif decision == "allow_once":
            self.upsert_rule(pattern, "once", label, applies="kiosk")
            self.add_session_allow(pattern)
            self.log_rule_activity(
                pattern=pattern, action="decide", request_id=request_id, decision=decision,
                mode="once", applies="kiosk", note=label, detail="2h session",
            )
        elif decision == "ask":
            self.upsert_rule(pattern, "ask", label, applies="kiosk")
            self.add_session_allow(pattern)
            self.log_rule_activity(
                pattern=pattern, action="decide", request_id=request_id, decision=decision,
                mode="ask", applies="kiosk", note=label,
            )
        elif decision == "block":
            self.upsert_rule(pattern, "block", label, applies="kiosk")
            self.log_rule_activity(
                pattern=pattern, action="decide", request_id=request_id, decision=decision,
                mode="block", applies="kiosk", note=label,
            )
        elif decision == "freetime_only":
            self.upsert_rule(pattern, "allow", label, applies="freetime")
            self.log_rule_activity(
                pattern=pattern, action="decide", request_id=request_id, decision=decision,
                mode="allow", applies="freetime", note=label,
            )
        else:
            raise ValueError("invalid decision")

    def relabel_generic_notes(self) -> None:
        for row in self.rules():
            if is_generic_note(row.get("note") or ""):
                self.upsert_rule(row["pattern"], row["mode"], site_label(row["pattern"]))

    def delete_rule(self, pattern: str) -> None:
        pattern = normalize_pattern(pattern)
        if pattern in self.required_patterns():
            raise ValueError("required rule")
        with _lock:
            row = self.conn.execute("SELECT id FROM rules WHERE pattern=?", (pattern,)).fetchone()
            self.conn.execute("DELETE FROM rules WHERE pattern=?", (pattern,))
            self.conn.commit()
        if row:
            self.log_rule_activity(
                pattern=pattern, action="delete", rule_id=int(row["id"]), actor="admin"
            )

    def add_session_allow(self, pattern: str, ttl: int = ONCE_TTL_SEC) -> None:
        with _lock:
            self.conn.execute(
                "INSERT INTO session_allow(pattern, until_ts) VALUES(?,?) "
                "ON CONFLICT(pattern) DO UPDATE SET until_ts=excluded.until_ts",
                (pattern, time.time() + ttl),
            )
            self.conn.commit()

    def active_session_allows(self) -> list[str]:
        now = time.time()
        with _lock:
            self.conn.execute("DELETE FROM session_allow WHERE until_ts < ?", (now,))
            rows = self.conn.execute("SELECT pattern FROM session_allow").fetchall()
            self.conn.commit()
        return [r["pattern"] for r in rows]

    def _device_row_locked(self, device: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM device WHERE name=?", (device,)).fetchone()

    def tick_freetime(self, device: str) -> list[str]:
        """Expire the timer and return notify events: warn, over."""
        events: list[str] = []
        now = time.time()
        with _lock:
            row = self._device_row_locked(device)
            if not row:
                self.conn.execute(
                    "INSERT OR IGNORE INTO device(name, kiosk, updated_at) VALUES(?,?,?)",
                    (device, 0, now),
                )
                self.conn.commit()
                return events
            until = float(row["freetime_until"] or 0)
            warn_sent = int(row["freetime_warn_sent"] or 0)
            if until > now:
                remaining = until - now
                if remaining <= 300 and not warn_sent:
                    self.conn.execute(
                        "UPDATE device SET freetime_warn_sent=1, updated_at=? WHERE name=?",
                        (now, device),
                    )
                    self.conn.commit()
                    events.append("warn")
            elif until > 0:
                self.conn.execute(
                    "UPDATE device SET freetime_until=0, freetime_started=0, freetime_warn_sent=0, "
                    "updated_at=? WHERE name=?",
                    (now, device),
                )
                self.conn.commit()
                events.append("over")
        return events

    def freetime_status(self, device: str) -> dict[str, Any]:
        now = time.time()
        with _lock:
            row = self._device_row_locked(device)
        until = float(row["freetime_until"] or 0) if row else 0.0
        started = float(row["freetime_started"] or 0) if row else 0.0
        active = until > now
        remaining = max(0, int(until - now)) if active else 0
        duration = max(0, int(until - started)) if active and started else remaining
        return {
            "active": active,
            "until": until if active else 0,
            "started": started if active else 0,
            "remaining": remaining,
            "duration": duration,
        }

    def set_freetime(self, device: str, minutes: int | None) -> dict[str, Any]:
        now = time.time()
        events: list[str] = []
        with _lock:
            self.conn.execute(
                "INSERT OR IGNORE INTO device(name, kiosk, updated_at) VALUES(?,?,?)",
                (device, 0, now),
            )
            row = self._device_row_locked(device)
            was_active = bool(row and float(row["freetime_until"] or 0) > now)
            if not minutes:
                self.conn.execute(
                    "UPDATE device SET freetime_until=0, freetime_started=0, freetime_warn_sent=0, "
                    "updated_at=? WHERE name=?",
                    (now, device),
                )
                if was_active:
                    events.append("over")
            else:
                mins = max(1, min(int(minutes), 24 * 60))
                until = now + mins * 60
                warn = 1 if mins <= 5 else 0
                self.conn.execute(
                    "UPDATE device SET freetime_until=?, freetime_started=?, freetime_warn_sent=?, "
                    "updated_at=? WHERE name=?",
                    (until, now, warn, now, device),
                )
                if warn:
                    events.append("warn")
            self.conn.commit()
        return {"status": self.freetime_status(device), "events": events}

    def _rule_in_effect(self, rule: dict[str, Any], *, kiosk: bool, freetime: bool) -> bool:
        if not rule.get("enabled"):
            return False
        applies = rule.get("applies") or "kiosk"
        if freetime:
            if applies == "always" and rule["mode"] == "block":
                return True
            return applies == "freetime" and rule["mode"] == "block"
        if kiosk:
            return applies in ("kiosk", "always")
        return applies == "always"

    def etag(self, device: str) -> str:
        ft = self.freetime_status(device)
        payload = json.dumps(
            {
                "kiosk": self.kiosk(device),
                "freetime": ft,
                "rules": self.rules(),
                "session": self.active_session_allows(),
            },
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode()).hexdigest()[:16]

    def desired(self, device: str, portal_url: str) -> dict[str, Any]:
        events = self.tick_freetime(device)
        kiosk_on = self.kiosk(device)
        ft = self.freetime_status(device)
        freetime_on = bool(ft["active"])
        rules = self.rules()
        session = self.active_session_allows()
        active = [r for r in rules if self._rule_in_effect(r, kiosk=kiosk_on, freetime=freetime_on)]
        if freetime_on:
            filter_mode = "blocklist"
            allow: list[str] = []
            block = [r["pattern"] for r in active if r["mode"] == "block"]
            ask: list[str] = []
        elif kiosk_on:
            filter_mode = "allowlist"
            allow = [r["pattern"] for r in active if r["mode"] == "allow"] + session
            block = [r["pattern"] for r in active if r["mode"] == "block"]
            ask = [r["pattern"] for r in active if r["mode"] == "ask"]
        else:
            filter_mode = "blocklist"
            allow = []
            block = [r["pattern"] for r in active if r["mode"] == "block"]
            ask = [r["pattern"] for r in active if r["mode"] == "ask"]
        return {
            "device": device,
            "kiosk": kiosk_on,
            "freetime": ft,
            "freetime_events": events,
            "filter_mode": filter_mode,
            "portal_url": portal_url,
            "allow": allow,
            "block": block,
            "ask": ask,
            "etag": self.etag(device),
        }

    def save_push_sub(self, endpoint: str, p256dh: str, auth: str, audience: str) -> None:
        if audience not in {"admin", "student"}:
            raise ValueError("invalid audience")
        endpoint = endpoint.strip()[:2000]
        if not endpoint.startswith("https://"):
            raise ValueError("bad endpoint")
        with _lock:
            self.conn.execute(
                "INSERT INTO push_sub(endpoint, p256dh, auth, audience, created_at) VALUES(?,?,?,?,?) "
                "ON CONFLICT(endpoint) DO UPDATE SET p256dh=excluded.p256dh, auth=excluded.auth, "
                "audience=excluded.audience",
                (endpoint, p256dh[:256], auth[:256], audience, time.time()),
            )
            self.conn.commit()

    def delete_push_sub(self, endpoint: str) -> None:
        with _lock:
            self.conn.execute("DELETE FROM push_sub WHERE endpoint=?", (endpoint.strip(),))
            self.conn.commit()

    def list_push_subs(self, audience: str | None = None) -> list[dict[str, Any]]:
        with _lock:
            if audience:
                rows = self.conn.execute(
                    "SELECT endpoint, p256dh, auth, audience FROM push_sub WHERE audience=?",
                    (audience,),
                ).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT endpoint, p256dh, auth, audience FROM push_sub"
                ).fetchall()
        return [dict(r) for r in rows]

    def add_request(self, device: str, url: str) -> tuple[dict[str, Any], bool]:
        host = urlparse(url).hostname or url
        with _lock:
            existing = self.conn.execute(
                "SELECT * FROM requests WHERE device=? AND host=? AND status='pending' "
                "ORDER BY id DESC LIMIT 1",
                (device, host),
            ).fetchone()
            if existing:
                return dict(existing), False
            cur = self.conn.execute(
                "INSERT INTO requests(device, url, host, status, created_at) VALUES(?,?,?,?,?)",
                (device, url, host, "pending", time.time()),
            )
            self.conn.commit()
            row = self.conn.execute(
                "SELECT * FROM requests WHERE id=?", (cur.lastrowid,)
            ).fetchone()
        return dict(row), True

    def get_request(self, req_id: int) -> dict[str, Any] | None:
        with _lock:
            row = self.conn.execute(
                "SELECT * FROM requests WHERE id=?", (req_id,)
            ).fetchone()
        return dict(row) if row else None

    def list_requests(self, status: str | None = None) -> list[dict[str, Any]]:
        with _lock:
            if status:
                rows = self.conn.execute(
                    "SELECT * FROM requests WHERE status=? ORDER BY id DESC LIMIT 100",
                    (status,),
                ).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT * FROM requests ORDER BY id DESC LIMIT 100"
                ).fetchall()
        return [dict(r) for r in rows]

    def decide(self, req_id: int, decision: str) -> dict[str, Any]:
        if decision not in DECISIONS:
            raise ValueError("invalid decision")
        row = self.get_request(req_id)
        if not row:
            raise KeyError("request not found")
        pattern = _host_pattern(row["url"])
        label = pretty_site_name(host_from_pattern(pattern) or row["host"])
        self._apply_site_decision(pattern, label, decision, request_id=req_id)
        with _lock:
            self.conn.execute(
                "UPDATE requests SET status='decided', decision=?, decided_at=? WHERE id=?",
                (decision, time.time(), req_id),
            )
            self.conn.commit()
        out = self.get_request(req_id)
        assert out is not None
        return out

    def url_decision(self, device: str, url: str, portal_url: str) -> str:
        from .urlmatch import first_match, url_host
        from .youtube import parse_video_id

        raw = (url or "").strip()
        if not raw:
            return "block"
        if not raw.startswith(("http://", "https://", "about:")):
            raw = "https://" + raw
        host = url_host(raw)
        portal_host = url_host(portal_url)
        if host in {"about", "localhost"}:
            return "allow"
        if portal_host and (host == portal_host or host.endswith("." + portal_host)):
            return "allow"
        if device == WATCH_DEVICE:
            hours = self.watch_web_hours()
            if hours.get("enabled") and not hours.get("open"):
                return "block"
        yt = host in {"youtube.com", "youtu.be", "m.youtube.com", "music.youtube.com"}
        if yt:
            vid = parse_video_id(raw)
            if not vid:
                return "block"
            if device == WATCH_DEVICE:
                allowed = self.is_video_allowed(device, vid)
                return "allow" if allowed else "ask"
        desired = self.desired(device, portal_url)
        if first_match(raw, desired.get("block") or []):
            return "block"
        if first_match(raw, desired.get("ask") or []):
            return "ask"
        allow_pat = first_match(raw, desired.get("allow") or [])
        if allow_pat:
            if device == WATCH_DEVICE and host not in {
                "accounts.google.com",
                "login.microsoftonline.com",
                "login.live.com",
                "auth.libbyapp.com",
            }:
                rule = next((r for r in self.rules() if r.get("pattern") == allow_pat), None)
                if rule is not None and rule.get("watch_ok") == 0:
                    return "ask"
            return "allow"
        if desired.get("filter_mode") == "blocklist":
            return "allow"
        return "ask"

    @staticmethod
    def is_phone_protected(package: str) -> bool:
        pkg = (package or "").strip()
        if not pkg:
            return True
        if pkg in PHONE_PROTECTED or pkg in WATCH_PROTECTED:
            return True
        return any(pkg.startswith(prefix) for prefix in PHONE_PROTECTED_PREFIXES)

    @staticmethod
    def phone_app_needs_gate(package: str, system: bool = False) -> bool:
        pkg = (package or "").strip()
        if not pkg or Store.is_phone_protected(pkg):
            return False
        if pkg in PHONE_BROWSERS or "browser" in pkg.lower():
            return True
        return not system

    def add_app_request(
        self,
        device: str,
        package: str,
        label: str = "",
        reason: str = "install",
        system: bool = False,
    ) -> tuple[dict[str, Any] | None, bool]:
        pkg = (package or "").strip()[:200]
        if not pkg or not self.phone_app_needs_gate(pkg, system):
            return None, False
        reason = reason if reason in {"install", "open"} else "install"
        device = (device or PHONE_DEVICE).strip()[:80] or PHONE_DEVICE
        label = (label or pkg)[:200]
        now = time.time()
        current = self.app_open_policy(device, pkg)
        if current["allowed"] and current["mode"] in {"allow", "once", "ask", "protected"}:
            return None, False
        if current["mode"] == "block" and reason == "open":
            return None, False
        with _lock:
            existing = self.conn.execute(
                "SELECT * FROM app_request WHERE device=? AND package=? AND status='pending' "
                "ORDER BY id DESC LIMIT 1",
                (device, pkg),
            ).fetchone()
            if existing:
                return dict(existing), False
            cur = self.conn.execute(
                "INSERT INTO app_request(device, package, label, reason, status, created_at) "
                "VALUES(?,?,?,?,?,?)",
                (device, pkg, label, reason, "pending", now),
            )
            self.conn.commit()
            row = self.conn.execute(
                "SELECT * FROM app_request WHERE id=?", (cur.lastrowid,)
            ).fetchone()
        return dict(row), True

    def get_app_request(self, req_id: int) -> dict[str, Any] | None:
        with _lock:
            row = self.conn.execute(
                "SELECT * FROM app_request WHERE id=?", (req_id,)
            ).fetchone()
        return dict(row) if row else None

    def list_app_requests(self, status: str | None = None) -> list[dict[str, Any]]:
        with _lock:
            if status:
                rows = self.conn.execute(
                    "SELECT * FROM app_request WHERE status=? ORDER BY id DESC LIMIT 100",
                    (status,),
                ).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT * FROM app_request ORDER BY id DESC LIMIT 100"
                ).fetchall()
        return [dict(r) for r in rows]

    def upsert_app_allow(
        self,
        device: str,
        package: str,
        mode: str,
        label: str = "",
        until_ts: float | None = None,
    ) -> dict[str, Any]:
        pkg = (package or "").strip()[:200]
        if not pkg:
            raise ValueError("package required")
        if mode not in {"allow", "block", "ask", "once", "freetime"}:
            raise ValueError("invalid mode")
        device = (device or PHONE_DEVICE).strip()[:80] or PHONE_DEVICE
        now = time.time()
        with _lock:
            self.conn.execute(
                "INSERT INTO app_allow(device, package, label, mode, until_ts, updated_at) "
                "VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(device, package) DO UPDATE SET label=excluded.label, mode=excluded.mode, "
                "until_ts=excluded.until_ts, updated_at=excluded.updated_at",
                (device, pkg, (label or pkg)[:200], mode, until_ts, now),
            )
            self.conn.commit()
            row = self.conn.execute(
                "SELECT * FROM app_allow WHERE device=? AND package=?",
                (device, pkg),
            ).fetchone()
        return dict(row)

    def decide_app(self, req_id: int, decision: str) -> dict[str, Any]:
        if decision not in APP_DECISIONS:
            raise ValueError("invalid decision")
        row = self.get_app_request(req_id)
        if not row:
            raise KeyError("request not found")
        until = None
        if decision == "allow_always":
            mode = "allow"
        elif decision == "allow_once":
            mode = "once"
            until = time.time() + ONCE_TTL_SEC
        elif decision == "ask":
            mode = "ask"
            until = time.time() + ONCE_TTL_SEC
        elif decision == "block":
            mode = "block"
        else:
            mode = "freetime"
        self.upsert_app_allow(
            row["device"],
            row["package"],
            mode,
            label=row.get("label") or row["package"],
            until_ts=until,
        )
        with _lock:
            self.conn.execute(
                "UPDATE app_request SET status='decided', decision=?, decided_at=? WHERE id=?",
                (decision, time.time(), req_id),
            )
            self.conn.commit()
        out = self.get_app_request(req_id)
        assert out is not None
        return out

    def list_app_allow(self, device: str | None = None) -> list[dict[str, Any]]:
        now = time.time()
        with _lock:
            if device:
                rows = self.conn.execute(
                    "SELECT * FROM app_allow WHERE device=? ORDER BY label COLLATE NOCASE",
                    (device,),
                ).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT * FROM app_allow ORDER BY device, label COLLATE NOCASE"
                ).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            until = item.get("until_ts")
            if item.get("mode") in {"once", "ask"} and until and until < now:
                item["expired"] = True
            out.append(item)
        return out

    def app_open_policy(self, device: str, package: str) -> dict[str, Any]:
        pkg = (package or "").strip()
        if self.is_phone_protected(pkg):
            return {"allowed": True, "mode": "protected", "until_ts": None}
        now = time.time()
        ft = self.freetime_status(device)
        with _lock:
            row = self.conn.execute(
                "SELECT * FROM app_allow WHERE device=? AND package=?",
                (device, pkg),
            ).fetchone()
        if not row:
            return {"allowed": False, "mode": "none", "until_ts": None}
        mode = row["mode"]
        until = row["until_ts"]
        if mode == "block":
            return {"allowed": False, "mode": "block", "until_ts": until}
        if mode == "freetime":
            return {"allowed": bool(ft.get("active")), "mode": "freetime", "until_ts": until}
        if mode in {"once", "ask"}:
            ok = bool(until and until > now)
            return {"allowed": ok, "mode": mode, "until_ts": until}
        return {"allowed": True, "mode": mode, "until_ts": until}

    def add_youtube_request(
        self,
        device: str,
        video_id: str,
        url: str,
        meta: dict[str, str],
    ) -> tuple[dict[str, Any], bool]:
        with _lock:
            existing = self.conn.execute(
                "SELECT * FROM youtube_request WHERE device=? AND video_id=? AND status='pending' "
                "ORDER BY id DESC LIMIT 1",
                (device, video_id),
            ).fetchone()
            if existing:
                return dict(existing), False
            cur = self.conn.execute(
                "INSERT INTO youtube_request(device, video_id, url, title, author, thumbnail, summary, "
                "status, created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    device,
                    video_id,
                    url[:2000],
                    meta.get("title", "")[:300],
                    meta.get("author", "")[:120],
                    meta.get("thumbnail", "")[:500],
                    meta.get("summary", "")[:400],
                    "pending",
                    time.time(),
                ),
            )
            self.conn.commit()
            row = self.conn.execute(
                "SELECT * FROM youtube_request WHERE id=?", (cur.lastrowid,)
            ).fetchone()
        return dict(row), True

    def get_youtube_request(self, req_id: int) -> dict[str, Any] | None:
        with _lock:
            row = self.conn.execute(
                "SELECT * FROM youtube_request WHERE id=?", (req_id,)
            ).fetchone()
        return dict(row) if row else None

    def list_youtube_requests(self, status: str | None = None) -> list[dict[str, Any]]:
        with _lock:
            if status:
                rows = self.conn.execute(
                    "SELECT * FROM youtube_request WHERE status=? ORDER BY id DESC LIMIT 100",
                    (status,),
                ).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT * FROM youtube_request ORDER BY id DESC LIMIT 100"
                ).fetchall()
        return [dict(r) for r in rows]

    def is_video_allowed(self, device: str, video_id: str) -> dict[str, Any] | None:
        now = time.time()
        with _lock:
            row = self.conn.execute(
                "SELECT * FROM video_allow WHERE video_id=? AND device=?",
                (video_id, device),
            ).fetchone()
            if not row and device == WATCH_DEVICE:
                row = self.conn.execute(
                    "SELECT * FROM video_allow WHERE video_id=? AND decision='allow_always' "
                    "AND (until_ts IS NULL OR until_ts > ?) "
                    "ORDER BY device LIMIT 1",
                    (video_id, now),
                ).fetchone()
            if not row:
                return None
            until = row["until_ts"]
            if until is not None and until < now:
                self.conn.execute(
                    "DELETE FROM video_allow WHERE video_id=? AND device=?",
                    (video_id, device),
                )
                self._clear_youtube_embed_sessions_locked(video_id)
                self.conn.commit()
                return None
            out = dict(row)
        if out.get("decision") == "freetime_only":
            ft = self.freetime_status(device)
            if not ft.get("active"):
                return None
        return out

    @staticmethod
    def _youtube_rule_pattern(video_id: str) -> str:
        return f"https://[*.]youtube.com/watch?v={video_id}"

    def _sync_youtube_rule(
        self,
        video_id: str,
        title: str,
        decision: str,
        *,
        request_id: int | None = None,
    ) -> str:
        pattern = self._youtube_rule_pattern(video_id)
        if decision == "allow_always":
            self.upsert_rule(pattern, "allow", title, applies="kiosk")
            self.log_rule_activity(
                pattern=pattern, action="decide", request_id=request_id, decision=decision,
                mode="allow", applies="kiosk", note=title,
            )
        elif decision == "allow_once":
            self.upsert_rule(pattern, "once", title, applies="kiosk")
            self.log_rule_activity(
                pattern=pattern, action="decide", request_id=request_id, decision=decision,
                mode="once", applies="kiosk", note=title, detail="2h session",
            )
        elif decision == "ask":
            self.upsert_rule(pattern, "ask", title, applies="kiosk")
            self.log_rule_activity(
                pattern=pattern, action="decide", request_id=request_id, decision=decision,
                mode="ask", applies="kiosk", note=title,
            )
        elif decision == "block":
            self.upsert_rule(pattern, "block", title, applies="kiosk")
            self.log_rule_activity(
                pattern=pattern, action="decide", request_id=request_id, decision=decision,
                mode="block", applies="kiosk", note=title,
            )
        elif decision == "freetime_only":
            self.upsert_rule(pattern, "allow", title, applies="freetime")
            self.log_rule_activity(
                pattern=pattern, action="decide", request_id=request_id, decision=decision,
                mode="allow", applies="freetime", note=title,
            )
        return pattern

    def decide_youtube(self, req_id: int, decision: str) -> dict[str, Any]:
        if decision not in DECISIONS:
            raise ValueError("invalid decision")
        row = self.get_youtube_request(req_id)
        if not row:
            raise KeyError("request not found")
        video_id = row["video_id"]
        device = row["device"]
        title = row["title"] or video_id
        now = time.time()
        if decision == "allow_always":
            self._set_video_allow(video_id, device, until_ts=None, decision=decision, title=title)
            self._grant_youtube_embed_sessions(video_id, ttl=None)
        elif decision == "allow_once":
            self._set_video_allow(video_id, device, until_ts=now + ONCE_TTL_SEC, decision=decision, title=title)
            self._grant_youtube_embed_sessions(video_id, ttl=ONCE_TTL_SEC)
        elif decision == "ask":
            self._set_video_allow(video_id, device, until_ts=now + ONCE_TTL_SEC, decision="allow_once", title=title)
            self._grant_youtube_embed_sessions(video_id, ttl=ONCE_TTL_SEC)
        elif decision == "block":
            self._clear_video_allow(video_id, device)
            self._clear_youtube_embed_sessions(video_id)
        elif decision == "freetime_only":
            self._set_video_allow(video_id, device, until_ts=None, decision=decision, title=title)
            ft = self.freetime_status(device)
            if ft.get("active"):
                rem = max(60, int(ft.get("remaining") or ONCE_TTL_SEC))
                self._grant_youtube_embed_sessions(video_id, ttl=rem)
        self._sync_youtube_rule(video_id, title, decision, request_id=req_id)
        with _lock:
            self.conn.execute(
                "UPDATE youtube_request SET status='decided', decision=?, decided_at=? WHERE id=?",
                (decision, time.time(), req_id),
            )
            self.conn.commit()
        out = self.get_youtube_request(req_id)
        assert out is not None
        return out

    def finish_youtube_video(self, device: str, video_id: str) -> None:
        row = self.is_video_allowed(device, video_id)
        if not row or row.get("decision") != "allow_once":
            return
        self._clear_video_allow(video_id, device)
        self._clear_youtube_embed_sessions(video_id)

    def _set_video_allow(
        self,
        video_id: str,
        device: str,
        *,
        until_ts: float | None,
        decision: str,
        title: str,
    ) -> None:
        with _lock:
            self.conn.execute(
                "INSERT INTO video_allow(video_id, device, until_ts, decision, title) VALUES(?,?,?,?,?) "
                "ON CONFLICT(video_id, device) DO UPDATE SET until_ts=excluded.until_ts, "
                "decision=excluded.decision, title=excluded.title",
                (video_id, device, until_ts, decision, title[:300]),
            )
            self.conn.commit()

    def _clear_video_allow(self, video_id: str, device: str) -> None:
        with _lock:
            self.conn.execute(
                "DELETE FROM video_allow WHERE video_id=? AND device=?",
                (video_id, device),
            )
            self.conn.commit()

    def _youtube_embed_session_patterns(self, video_id: str) -> list[str]:
        return [
            f"https://www.youtube-nocookie.com/embed/{video_id}",
            f"https://youtube-nocookie.com/embed/{video_id}",
            "https://[*.]youtube-nocookie.com",
            "https://[*.]googlevideo.com",
            "https://[*.]ytimg.com",
        ]

    def _grant_youtube_embed_sessions(self, video_id: str, *, ttl: int | None) -> None:
        until = None if ttl is None else time.time() + ttl
        with _lock:
            for pattern in self._youtube_embed_session_patterns(video_id):
                if until is None:
                    self.conn.execute(
                        "INSERT INTO session_allow(pattern, until_ts) VALUES(?,?) "
                        "ON CONFLICT(pattern) DO UPDATE SET until_ts=excluded.until_ts",
                        (pattern, time.time() + 365 * 24 * 3600),
                    )
                else:
                    self.conn.execute(
                        "INSERT INTO session_allow(pattern, until_ts) VALUES(?,?) "
                        "ON CONFLICT(pattern) DO UPDATE SET until_ts=MAX(session_allow.until_ts, excluded.until_ts)",
                        (pattern, until),
                    )
            self.conn.commit()

    def _clear_youtube_embed_sessions(self, video_id: str) -> None:
        with _lock:
            self._clear_youtube_embed_sessions_locked(video_id)
            self.conn.commit()

    def _clear_youtube_embed_sessions_locked(self, video_id: str) -> None:
        for pattern in self._youtube_embed_session_patterns(video_id):
            self.conn.execute("DELETE FROM session_allow WHERE pattern=?", (pattern,))

    def refresh_video_embed_sessions(self) -> None:
        """Re-apply CDN/embed session allows for all approved videos."""
        now = time.time()
        with _lock:
            rows = self.conn.execute("SELECT video_id, decision, until_ts FROM video_allow").fetchall()
        for row in rows:
            vid = row["video_id"]
            if row["until_ts"] is not None and row["until_ts"] < now:
                continue
            ttl = None if row["decision"] == "allow_always" else ONCE_TTL_SEC
            self._grant_youtube_embed_sessions(vid, ttl=ttl)

    def ingest_watch(self, body: dict[str, Any], *, kind: str = "watch") -> dict[str, Any]:
        device = str(body.get("device") or ("Classroom-Phone" if kind == "phone" else "pixel-watch")).strip()[:80]
        kind = "phone" if kind == "phone" else "watch"
        now = time.time()
        apps = body.get("apps") or []
        events = body.get("events") or []
        usage = {str(u.get("package")): u for u in (body.get("usage") or []) if u.get("package")}
        with _lock:
            adb_wifi = body.get("adb_wifi_enabled")
            secure = body.get("secure_settings")
            self.conn.execute(
                "INSERT INTO watch_device(device, manufacturer, android_sdk, last_report, app_count, adb_wifi, secure_settings, kind) "
                "VALUES(?,?,?,?,?,?,?,?) "
                "ON CONFLICT(device) DO UPDATE SET manufacturer=excluded.manufacturer, android_sdk=excluded.android_sdk, "
                "last_report=excluded.last_report, app_count=excluded.app_count, "
                "adb_wifi=excluded.adb_wifi, secure_settings=excluded.secure_settings, kind=excluded.kind",
                (
                    device,
                    str(body.get("manufacturer") or "")[:80],
                    int(body.get("android_sdk") or 0),
                    now,
                    len(apps),
                    None if adb_wifi is None else (1 if adb_wifi else 0),
                    None if secure is None else (1 if secure else 0),
                    kind,
                ),
            )
            for app in apps[:2500]:
                pkg = str(app.get("package") or "").strip()
                if not pkg:
                    continue
                u = usage.get(pkg) or {}
                self.conn.execute(
                    "INSERT INTO watch_app(device, package, label, installed_at, updated_at, last_used, total_ms, "
                    "version_name, version_code, system, enabled, last_seen) VALUES(?,?,?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(device, package) DO UPDATE SET "
                    "label=excluded.label, installed_at=excluded.installed_at, updated_at=excluded.updated_at, "
                    "last_used=excluded.last_used, total_ms=excluded.total_ms, version_name=excluded.version_name, "
                    "version_code=excluded.version_code, system=excluded.system, enabled=excluded.enabled, last_seen=excluded.last_seen",
                    (
                        device,
                        pkg[:200],
                        str(app.get("label") or pkg)[:200],
                        _ms_to_s(app.get("installed_at")),
                        _ms_to_s(app.get("updated_at")),
                        _ms_to_s(u.get("last_used")),
                        int(u.get("total_ms") or 0),
                        str(app.get("version_name") or "")[:80],
                        int(app.get("version_code") or 0),
                        1 if app.get("system") else 0,
                        0 if self._app_hidden(app) else 1,
                        now,
                    ),
                )
            for ev in events[:2000]:
                pkg = str(ev.get("package") or "").strip()
                ev_type = str(ev.get("type") or "").strip()[:32]
                at_ts = _ms_to_s(ev.get("at"))
                if not pkg or not ev_type or not at_ts:
                    continue
                self.conn.execute(
                    "INSERT INTO watch_event(device, type, package, class_name, at_ts, received_at) VALUES(?,?,?,?,?,?)",
                    (device, ev_type, pkg[:200], str(ev.get("class") or "")[:200], at_ts, now),
                )
            cutoff = now - (30 * 24 * 60 * 60)
            self.conn.execute("DELETE FROM watch_event WHERE received_at < ?", (cutoff,))
            self.conn.execute("DELETE FROM watch_app WHERE device=? AND last_seen < ?", (device, now))
            cleared_pending = []
            banned_hits: list[dict[str, Any]] = []
            if kind == "watch":
                cleared_pending = self._ack_gone_pending_locked(apps) if apps else []
                banned_hits = self._watch_ban_hits_locked(device, apps, events, now)
            self.conn.commit()
        for item in cleared_pending:
            self.add_automation_log(
                "info",
                "uninstall-done",
                f"{item['label']} ({item['package']}) is gone from the launcher (uninstalled or hidden). Pending remove cleared.",
                item["package"],
            )
        return {"ok": True, "device": device, "kind": kind, "apps": len(apps), "events": len(events), "banned_hits": banned_hits}

    def _device_names_of_kind_locked(self, kind: str) -> list[str]:
        if kind == "phone":
            rows = self.conn.execute(
                "SELECT device FROM watch_device WHERE kind='phone'"
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT device FROM watch_device WHERE kind IS NULL OR kind='' OR kind='watch'"
            ).fetchall()
        return [r["device"] for r in rows]

    def watch_snapshot(self) -> dict[str, Any]:
        return self.device_snapshot("watch")

    def phone_snapshot(self) -> dict[str, Any]:
        snap = self.device_snapshot("phone")
        snap["app_allow"] = self.list_app_allow()
        snap["pending_app_requests"] = self.list_app_requests("pending")
        return snap

    def device_snapshot(self, kind: str) -> dict[str, Any]:
        with _lock:
            names = self._device_names_of_kind_locked(kind)
            if kind == "phone":
                devices = [dict(r) for r in self.conn.execute(
                    "SELECT * FROM watch_device WHERE kind='phone' ORDER BY last_report DESC"
                ).fetchall()]
            else:
                devices = [dict(r) for r in self.conn.execute(
                    "SELECT * FROM watch_device WHERE kind IS NULL OR kind='' OR kind='watch' "
                    "ORDER BY last_report DESC"
                ).fetchall()]
            if names:
                placeholders = ",".join("?" * len(names))
                apps = [dict(r) for r in self.conn.execute(
                    f"SELECT * FROM watch_app WHERE device IN ({placeholders}) "
                    "ORDER BY last_used DESC, label COLLATE NOCASE LIMIT 400",
                    names,
                ).fetchall()]
                events = [dict(r) for r in self.conn.execute(
                    f"SELECT * FROM watch_event WHERE device IN ({placeholders}) "
                    "ORDER BY at_ts DESC LIMIT 150",
                    names,
                ).fetchall()]
            else:
                apps = []
                events = []
            alerts = [dict(r) for r in self.conn.execute(
                "SELECT * FROM watch_ban_alert ORDER BY last_alert DESC"
            ).fetchall()]
            classes = [dict(r) for r in self.conn.execute(
                "SELECT * FROM watch_app_class ORDER BY classified_at DESC LIMIT 200"
            ).fetchall()]
            logs = [dict(r) for r in self.conn.execute(
                "SELECT * FROM automation_log ORDER BY created_at DESC LIMIT 80"
            ).fetchall()]
            pending = [dict(r) for r in self.conn.execute(
                "SELECT package, label, queued_at FROM watch_pending_uninstall ORDER BY queued_at DESC"
            ).fetchall()]
            limits = [dict(r) for r in self.conn.execute(
                "SELECT package, label, blocked, daily_limit_min, window_start, window_end, updated_at "
                "FROM watch_app_limit ORDER BY label COLLATE NOCASE"
            ).fetchall()]
        return {
            "devices": devices,
            "apps": apps,
            "events": events,
            "banned_packages": sorted(self.banned_packages()),
            "ban_alerts": alerts,
            "app_classes": classes,
            "automation_logs": logs,
            "pending_uninstall": pending,
            "limits": limits,
            "wireless_debug": self.wireless_debug_desired(),
            "apks": self.list_watch_apks(),
        }

    def add_automation_log(self, level: str, kind: str, message: str, package: str = "") -> None:
        with _lock:
            self.conn.execute(
                "INSERT INTO automation_log(created_at, level, kind, package, message) VALUES(?,?,?,?,?)",
                (time.time(), level[:16], kind[:32], (package or "")[:200], message[:800]),
            )
            self.conn.execute("DELETE FROM automation_log WHERE created_at < ?", (time.time() - 90 * 24 * 60 * 60,))
            self.conn.commit()

    def sideload_dir(self) -> Path:
        path = self.config_dir / "watch_sideload"
        (path / "queue").mkdir(parents=True, exist_ok=True)
        return path

    def wireless_debug_file(self) -> Path:
        return self.sideload_dir() / "desired"

    def wireless_debug_desired(self) -> bool | None:
        """None means no admin request yet — watch must not change ADB."""
        path = self.wireless_debug_file()
        if not path.is_file():
            return None
        return path.read_text(encoding="utf-8").strip() == "1"

    def set_wireless_debug(self, enabled: bool) -> bool:
        path = self.wireless_debug_file()
        path.write_text("1\n" if enabled else "0\n", encoding="utf-8")
        path.chmod(0o600)
        return enabled

    def watch_web_hours_file(self) -> Path:
        return self.config_dir / "watch_web_hours.json"

    def watch_web_hours(self) -> dict[str, Any]:
        """Bedtime window for Classroom Watch website access (local school TZ)."""
        path = self.watch_web_hours_file()
        enabled = False
        start = "07:00"
        end = "21:30"
        if path.is_file():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                enabled = bool(raw.get("enabled"))
                start = _norm_hhmm(raw.get("start") or start) or start
                end = _norm_hhmm(raw.get("end") or end) or end
            except Exception:
                pass
        now = datetime.now(WATCH_TZ).time()
        open_now = (not enabled) or _time_in_window(now, start, end)
        return {
            "enabled": enabled,
            "start": start,
            "end": end,
            "timezone": str(WATCH_TZ),
            "open": open_now,
            "message": (
                ""
                if open_now
                else f"Websites are closed until {start}. Bedtime is {end}."
            ),
        }

    def set_watch_web_hours(
        self,
        *,
        enabled: bool,
        start: str = "07:00",
        end: str = "21:30",
    ) -> dict[str, Any]:
        start_n = _norm_hhmm(start) or "07:00"
        end_n = _norm_hhmm(end) or "21:30"
        path = self.watch_web_hours_file()
        path.write_text(
            json.dumps({"enabled": bool(enabled), "start": start_n, "end": end_n}, indent=2) + "\n",
            encoding="utf-8",
        )
        path.chmod(0o600)
        return self.watch_web_hours()

    def _read_apk_meta(self, path: Path) -> dict[str, Any]:
        data: dict[str, Any] = {}
        if not path.is_file():
            return data
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            data[key] = value
        return data

    def list_watch_apks(self) -> list[dict[str, Any]]:
        queue = self.sideload_dir() / "queue"
        out: list[dict[str, Any]] = []
        for meta in sorted(queue.glob("*.meta"), key=lambda p: p.stat().st_mtime, reverse=True):
            row = self._read_apk_meta(meta)
            apk = queue / f"{meta.stem}.apk"
            out.append(
                {
                    "id": meta.stem,
                    "name": row.get("name") or f"{meta.stem}.apk",
                    "size": int(row.get("size") or (apk.stat().st_size if apk.is_file() else 0)),
                    "sha256": row.get("sha256") or "",
                    "status": row.get("status") or "queued",
                    "error": row.get("error") or "",
                    "created": float(row.get("created") or meta.stat().st_mtime),
                    "auto_off": row.get("auto_off") == "1",
                }
            )
        return out[:40]

    def save_watch_apk(
        self,
        raw: bytes,
        filename: str,
        *,
        auto_off: bool = True,
    ) -> dict[str, Any]:
        if len(raw) < 64:
            raise ValueError("file too small")
        if len(raw) > 160 * 1024 * 1024:
            raise ValueError("APK larger than 160 MB")
        if raw[:2] != b"PK":
            raise ValueError("not an APK (zip)")
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                names = zf.namelist()
        except zipfile.BadZipFile as exc:
            raise ValueError("not a valid APK") from exc
        if "AndroidManifest.xml" not in names:
            raise ValueError("zip is missing AndroidManifest.xml")
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(filename).name)[:80] or "app.apk"
        if not safe.lower().endswith(".apk"):
            safe += ".apk"
        apk_id = secrets.token_hex(8)
        queue = self.sideload_dir() / "queue"
        apk_path = queue / f"{apk_id}.apk"
        meta_path = queue / f"{apk_id}.meta"
        digest = hashlib.sha256(raw).hexdigest()
        apk_path.write_bytes(raw)
        apk_path.chmod(0o600)
        now = time.time()
        meta_path.write_text(
            (
                f"name={safe}\n"
                f"size={len(raw)}\n"
                f"sha256={digest}\n"
                f"status=queued\n"
                f"error=\n"
                f"created={now}\n"
                f"auto_off={'1' if auto_off else '0'}\n"
            ),
            encoding="utf-8",
        )
        meta_path.chmod(0o600)
        self.set_wireless_debug(True)
        return {
            "id": apk_id,
            "name": safe,
            "size": len(raw),
            "sha256": digest,
            "status": "queued",
            "error": "",
            "created": now,
            "auto_off": auto_off,
        }

    def delete_watch_apk(self, apk_id: str) -> None:
        if not re.fullmatch(r"[0-9a-f]{16}", apk_id):
            raise ValueError("invalid id")
        queue = self.sideload_dir() / "queue"
        for suffix in (".apk", ".meta", ".tmp"):
            path = queue / f"{apk_id}{suffix}"
            if path.exists():
                path.unlink()

    def unclassified_watch_apps(self, apps: list) -> list[dict[str, Any]]:
        from .classify import should_skip

        known: set[str] = set()
        with _lock:
            known = {r["package"] for r in self.conn.execute("SELECT package FROM watch_app_class").fetchall()}
        out = []
        for app in apps:
            pkg = str(app.get("package") or "").strip()
            if not pkg or pkg in known:
                continue
            system = bool(app.get("system"))
            if should_skip(pkg, system):
                continue
            out.append(
                {
                    "package": pkg,
                    "label": str(app.get("label") or pkg)[:200],
                    "internet": bool(app.get("internet")),
                    "system": system,
                }
            )
        return out

    def save_classifications(self, items: list[dict[str, Any]], apps_by_pkg: dict[str, dict]) -> list[dict[str, Any]]:
        """Persist AI results. Returns newly flagged browsers that should be uninstalled."""
        now = time.time()
        browsers: list[dict[str, Any]] = []
        with _lock:
            for it in items:
                pkg = str(it.get("package") or "").strip()
                if not pkg:
                    continue
                meta = apps_by_pkg.get(pkg) or {}
                browser = 1 if it.get("browser") else 0
                self.conn.execute(
                    "INSERT INTO watch_app_class(package, label, internet, system, browser, reason, classified_at) "
                    "VALUES(?,?,?,?,?,?,?) ON CONFLICT(package) DO UPDATE SET "
                    "label=excluded.label, internet=excluded.internet, system=excluded.system, "
                    "browser=excluded.browser, reason=excluded.reason, classified_at=excluded.classified_at",
                    (
                        pkg[:200],
                        str(meta.get("label") or pkg)[:200],
                        1 if meta.get("internet") else 0,
                        1 if meta.get("system") else 0,
                        browser,
                        str(it.get("reason") or "")[:400],
                        now,
                    ),
                )
                if (
                    browser
                    and not meta.get("system")
                    and not pkg.startswith("org.khome.classroom.")
                    and pkg != WATCHTASTIC_PKG
                ):
                    browsers.append({"package": pkg, "label": str(meta.get("label") or pkg), "reason": it.get("reason") or ""})
            self.conn.commit()
        return browsers

    def ensure_classroom_devices(self) -> None:
        now = time.time()
        with _lock:
            self.conn.execute(
                "INSERT OR IGNORE INTO device(name, kiosk, updated_at) VALUES(?,?,?)",
                (PHONE_DEVICE, 1, now),
            )
            self.conn.execute(
                "INSERT OR IGNORE INTO device(name, kiosk, updated_at) VALUES(?,?,?)",
                (WATCH_DEVICE, 1, now),
            )
            self.conn.execute(
                "UPDATE device SET kiosk=1, updated_at=? WHERE name=?",
                (now, WATCH_DEVICE),
            )
            self.conn.commit()

    @staticmethod
    def _app_hidden(app: dict[str, Any]) -> bool:
        if app.get("hidden"):
            return True
        if "enabled" in app:
            return not bool(app.get("enabled"))
        return False

    def watch_pending_actions(self, apps: list[dict[str, Any]] | None = None) -> dict[str, list[str]]:
        by: dict[str, dict[str, Any]] = {}
        if apps:
            for app in apps:
                pkg = str(app.get("package") or "").strip()
                if pkg:
                    by[pkg] = app
        else:
            with _lock:
                rows = self.conn.execute(
                    "SELECT package, MAX(system) AS system, MAX(enabled) AS enabled "
                    "FROM watch_app GROUP BY package"
                ).fetchall()
            for row in rows:
                by[row["package"]] = {
                    "package": row["package"],
                    "system": row["system"],
                    "enabled": row["enabled"],
                }
        uninstall: list[str] = []
        hide: list[str] = []
        for pkg in self.pending_uninstall_packages():
            if pkg in WATCH_PROTECTED or pkg == WATCHTASTIC_PKG:
                continue
            app = by.get(pkg)
            if not app or self._app_hidden(app):
                continue
            if bool(app.get("system")) or pkg in WATCH_EMAIL_PACKAGES or "gmail" in pkg.lower():
                hide.append(pkg)
            else:
                uninstall.append(pkg)
        return {"uninstall": uninstall, "hide": hide}

    def ensure_watch_email_blocks(self) -> None:
        """Gmail and other mail apps cannot be opened; hide system copies, uninstall user copies."""
        now = time.time()
        labels = {
            "com.google.android.gm": "Gmail",
            "com.google.android.gm.lite": "Gmail Go",
            "com.google.android.apps.gmail": "Gmail",
            "com.microsoft.office.outlook": "Outlook",
        }
        with _lock:
            for pkg in WATCH_EMAIL_PACKAGES:
                row = self.conn.execute(
                    "SELECT package, blocked FROM watch_app_limit WHERE package=?",
                    (pkg,),
                ).fetchone()
                if row:
                    if not int(row["blocked"] or 0):
                        self.conn.execute(
                            "UPDATE watch_app_limit SET blocked=1, updated_at=? WHERE package=?",
                            (now, pkg),
                        )
                else:
                    self.conn.execute(
                        "INSERT INTO watch_app_limit(package, label, blocked, daily_limit_min, "
                        "window_start, window_end, updated_at) VALUES(?,?,1,NULL,'','',?)",
                        (pkg, labels.get(pkg, pkg), now),
                    )
            self.conn.commit()

    def add_banned_package(self, package: str) -> None:
        pkg = package.strip()
        if not pkg or pkg in self.banned_packages():
            return
        path = self.config_dir / "watch_banned_packages"
        with _lock:
            existing = ""
            if path.is_file():
                existing = path.read_text(encoding="utf-8")
            if pkg in {ln.split("#", 1)[0].strip() for ln in existing.splitlines()}:
                return
            with path.open("a", encoding="utf-8") as fh:
                if existing and not existing.endswith("\n"):
                    fh.write("\n")
                fh.write(f"{pkg}\n")

    def pending_uninstall_packages(self) -> list[str]:
        names = set(self.banned_packages())
        with _lock:
            for row in self.conn.execute("SELECT package FROM watch_pending_uninstall").fetchall():
                names.add(row["package"])
        names.discard(CLASSROOM_WATCH_PKG)
        names.discard(WATCHTASTIC_PKG)
        return sorted(p for p in names if p)

    def list_pending_uninstall(self) -> list[dict[str, Any]]:
        with _lock:
            rows = self.conn.execute(
                "SELECT package, label, queued_at FROM watch_pending_uninstall ORDER BY queued_at DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def queue_uninstall(self, package: str, label: str = "") -> dict[str, Any]:
        pkg = (package or "").strip()
        if not pkg:
            raise ValueError("package required")
        with _lock:
            if pkg == CLASSROOM_WATCH_PKG or self._is_obvious_system_locked(pkg):
                raise ValueError("protected")
            if not label:
                row = self.conn.execute(
                    "SELECT label FROM watch_app WHERE package=? ORDER BY last_seen DESC LIMIT 1",
                    (pkg,),
                ).fetchone()
                label = row["label"] if row else pkg
            self.conn.execute(
                "INSERT INTO watch_pending_uninstall(package, label, queued_at) VALUES(?,?,?) "
                "ON CONFLICT(package) DO UPDATE SET label=excluded.label, queued_at=excluded.queued_at",
                (pkg[:200], str(label or pkg)[:200], time.time()),
            )
            self._sync_pending_file_locked()
            self.conn.commit()
        return {"ok": True, "package": pkg, "label": str(label or pkg)}

    def ack_pending(self, package: str) -> None:
        pkg = (package or "").strip()
        if not pkg:
            return
        with _lock:
            self.conn.execute("DELETE FROM watch_pending_uninstall WHERE package=?", (pkg,))
            self._sync_pending_file_locked()
            self.conn.commit()

    def _ack_gone_pending_locked(self, apps: list[dict[str, Any]]) -> list[dict[str, str]]:
        by = {str(a.get("package") or "").strip(): a for a in apps}
        rows = [
            dict(r)
            for r in self.conn.execute(
                "SELECT package, label FROM watch_pending_uninstall"
            ).fetchall()
        ]
        cleared: list[dict[str, str]] = []
        for row in rows:
            app = by.get(row["package"])
            if app is not None and not self._app_hidden(app):
                continue
            self.conn.execute(
                "DELETE FROM watch_pending_uninstall WHERE package=?",
                (row["package"],),
            )
            cleared.append({"package": row["package"], "label": row["label"] or row["package"]})
        if cleared:
            self._sync_pending_file_locked()
        return cleared

    def _sync_pending_file_locked(self) -> None:
        path = self.config_dir / "watch_pending_uninstall"
        rows = [
            r["package"]
            for r in self.conn.execute(
                "SELECT package FROM watch_pending_uninstall ORDER BY package"
            ).fetchall()
        ]
        text = "\n".join(rows)
        if text:
            text += "\n"
        path.write_text(text, encoding="utf-8")
        try:
            path.chmod(0o600)
        except OSError:
            pass

    def _is_obvious_system_locked(self, pkg: str) -> bool:
        if pkg in WATCH_PROTECTED or pkg == WATCHTASTIC_PKG:
            return True
        if pkg == "android" or pkg.startswith("android."):
            return True
        return False

    def list_limits(self) -> list[dict[str, Any]]:
        with _lock:
            rows = self.conn.execute(
                "SELECT package, label, blocked, daily_limit_min, window_start, window_end, updated_at "
                "FROM watch_app_limit ORDER BY label COLLATE NOCASE"
            ).fetchall()
        return [dict(r) for r in rows]

    def upsert_limit(
        self,
        package: str,
        label: str = "",
        blocked: bool = False,
        daily_limit_min: int | None = None,
        window_start: str = "",
        window_end: str = "",
    ) -> dict[str, Any]:
        pkg = (package or "").strip()
        if not pkg:
            raise ValueError("package required")
        start = _norm_hhmm(window_start)
        end = _norm_hhmm(window_end)
        mins: int | None
        if daily_limit_min is None or daily_limit_min == "":
            mins = None
        else:
            mins = int(daily_limit_min)
            if mins < 0:
                raise ValueError("daily_limit_min")
        now = time.time()
        with _lock:
            if not label:
                row = self.conn.execute(
                    "SELECT label FROM watch_app WHERE package=? ORDER BY last_seen DESC LIMIT 1",
                    (pkg,),
                ).fetchone()
                label = row["label"] if row else pkg
            self.conn.execute(
                "INSERT INTO watch_app_limit(package, label, blocked, daily_limit_min, window_start, "
                "window_end, updated_at) VALUES(?,?,?,?,?,?,?) ON CONFLICT(package) DO UPDATE SET "
                "label=excluded.label, blocked=excluded.blocked, daily_limit_min=excluded.daily_limit_min, "
                "window_start=excluded.window_start, window_end=excluded.window_end, "
                "updated_at=excluded.updated_at",
                (pkg[:200], str(label or pkg)[:200], 1 if blocked else 0, mins, start, end, now),
            )
            self.conn.commit()
            row = self.conn.execute(
                "SELECT package, label, blocked, daily_limit_min, window_start, window_end, updated_at "
                "FROM watch_app_limit WHERE package=?",
                (pkg,),
            ).fetchone()
        return dict(row)

    def delete_limit(self, package: str) -> None:
        pkg = (package or "").strip()
        if not pkg:
            return
        with _lock:
            self.conn.execute("DELETE FROM watch_app_limit WHERE package=?", (pkg,))
            self.conn.commit()

    def clear_limits(self) -> None:
        with _lock:
            self.conn.execute("DELETE FROM watch_app_limit")
            self.conn.commit()

    def banned_packages(self) -> set[str]:
        path = self.config_dir / "watch_banned_packages"
        names: set[str] = set(DEFAULT_WATCH_BANNED)
        if path.is_file():
            for line in path.read_text(encoding="utf-8").splitlines():
                s = line.split("#", 1)[0].strip()
                if s:
                    names.add(s)
        return {n.strip() for n in names if n.strip()}

    def _watch_ban_hits_locked(self, device: str, apps: list, events: list, now: float) -> list[dict[str, Any]]:
        banned = self.banned_packages()
        labels = {str(a.get("package") or "").strip(): str(a.get("label") or "")[:80] for a in apps}
        present: set[str] = set()
        event_hits: set[str] = set()
        for app in apps:
            pkg = str(app.get("package") or "").strip()
            if pkg in banned:
                present.add(pkg)
        for ev in events:
            pkg = str(ev.get("package") or "").strip()
            kind = str(ev.get("type") or "").strip()
            if pkg in banned and kind in {"install", "update"}:
                event_hits.add(pkg)
                present.add(pkg)
        hits: list[dict[str, Any]] = []
        for pkg in sorted(present):
            row = self.conn.execute("SELECT * FROM watch_ban_alert WHERE package=?", (pkg,)).fetchone()
            was_present = bool(row["present"]) if row else False
            if not was_present:
                hits.append({"package": pkg, "label": labels.get(pkg) or pkg, "device": device})
                self.conn.execute(
                    "INSERT INTO watch_ban_alert(package, label, present, last_seen, last_alert) VALUES(?,?,1,?,?) "
                    "ON CONFLICT(package) DO UPDATE SET label=excluded.label, present=1, last_seen=excluded.last_seen, "
                    "last_alert=excluded.last_alert",
                    (pkg, labels.get(pkg) or pkg, now, now),
                )
            else:
                self.conn.execute(
                    "UPDATE watch_ban_alert SET present=1, last_seen=?, label=? WHERE package=?",
                    (now, labels.get(pkg) or (row["label"] if row else pkg), pkg),
                )
        gone = []
        if banned:
            qmarks = ",".join("?" * len(banned))
            gone = [
                r["package"]
                for r in self.conn.execute(
                    f"SELECT package FROM watch_ban_alert WHERE present=1 AND package IN ({qmarks})",
                    tuple(banned),
                ).fetchall()
                if r["package"] not in present
            ]
        for pkg in gone:
            self.conn.execute("UPDATE watch_ban_alert SET present=0 WHERE package=?", (pkg,))
        return hits


def _norm_hhmm(value: Any) -> str:
    s = str(value or "").strip()
    if not s:
        return ""
    if len(s) >= 5 and s[2] == ":":
        s = s[:5]
    if not _HHMM.match(s):
        raise ValueError("window must be HH:mm")
    hh, mm = s.split(":", 1)
    return f"{int(hh):02d}:{mm}"


def _time_in_window(now, start: str, end: str) -> bool:
    """Inclusive window. Overnight windows (e.g. 21:30–07:00) are supported."""
    from datetime import time as dtime

    try:
        sh, sm = [int(x) for x in start.split(":", 1)]
        eh, em = [int(x) for x in end.split(":", 1)]
        s = dtime(sh, sm)
        e = dtime(eh, em)
    except Exception:
        return True
    if s <= e:
        return s <= now <= e
    return now >= s or now <= e


def _ms_to_s(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    if x <= 0:
        return None
    if x > 1_000_000_000_000:
        x = x / 1000.0
    return x


def _host_pattern(url: str) -> str:
    parsed = urlparse(url if "://" in url else "https://" + url)
    host = parsed.hostname or url.strip()
    scheme = parsed.scheme or "https"
    if host.startswith("www."):
        host = host[4:]
    return f"{scheme}://[*.]{host}"
