"""SQLite persistence layer with parameterized queries, WAL concurrency, and strict separation of internal data."""

from __future__ import annotations

import json
import math
import os
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.redaction import inject_rtsp_credentials, redact_camera_source
from backend.schemas import (
    AlertItem,
    AnalyticsBucket,
    AnalyticsSummaryResponse,
    CameraPublicResponse,
    EvidencePublicResponse,
    EvidenceReviewStatus,
    NotificationChannel,
    NotificationRecipientCreate,
    NotificationRecipientResponse,
    NotificationRecipientUpdate,
    PaginatedResponse,
    UserResponse,
    UserRole,
    ViolationCardResponse,
    ViolationJournalItem,
    ZonePublicResponse,
)
from plate_recognition.normalizer import clean_plate_text
from violation_engine.models import (
    Camera,
    CameraSettings,
    CameraSettingsPatch,
    NormalizedPoint,
    SourceKind,
    Violation,
    ViolationStatus,
    Zone,
    ZoneCreateUpdate,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def _parse_dt(val: str | None) -> datetime | None:
    if not val:
        return None
    dt = datetime.fromisoformat(val)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


@dataclass(slots=True)
class InternalCameraCredentials:
    """Internal-only camera connection details (never serialized to HTTP responses)."""

    camera_id: str
    connection_uri: str
    source_kind: SourceKind
    enabled: bool


class SQLiteDatabase:
    """Thread-safe SQLite database repository for Yellow Line Guard."""

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = Path(db_path)
        if str(self._db_path) != ":memory:":
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(self._db_path.parent, 0o700)
            except OSError:
                pass
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA foreign_keys = ON;")
            self._conn.execute("PRAGMA journal_mode = WAL;")
            self._conn.execute("PRAGMA synchronous = NORMAL;")
            self._conn.execute("PRAGMA secure_delete = ON;")
            self._init_schema()
            if str(self._db_path) != ":memory:" and self._db_path.exists():
                try:
                    os.chmod(self._db_path, 0o600)
                except OSError:
                    pass

    def check_health(self) -> dict[str, Any]:
        """Verify SQLite connectivity, WAL mode, and query latency without exposing file paths."""
        t0 = time.monotonic()
        try:
            with self._lock:
                ok_row = self._conn.execute("SELECT 1 AS ok").fetchone()
                jm_row = self._conn.execute("PRAGMA journal_mode;").fetchone()
            latency_ms = round((time.monotonic() - t0) * 1000.0, 2)
            return {
                "status": "ok" if ok_row and int(ok_row["ok"]) == 1 else "error",
                "journal_mode": str(jm_row[0]).lower() if jm_row else "unknown",
                "latency_ms": latency_ms,
            }
        except Exception as exc:
            return {
                "status": "error",
                "error": str(exc),
                "latency_ms": round((time.monotonic() - t0) * 1000.0, 2),
            }

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                full_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                token_hash TEXT NOT NULL UNIQUE,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                revoked INTEGER NOT NULL DEFAULT 0,
                client_ip TEXT,
                user_agent TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_sessions_token_hash ON sessions(token_hash);

            CREATE TABLE IF NOT EXISTS cameras (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                raw_source TEXT NOT NULL,
                rtsp_username TEXT,
                rtsp_password TEXT,
                source_kind TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                settings_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS zones (
                id TEXT PRIMARY KEY,
                camera_id TEXT NOT NULL REFERENCES cameras(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                polygon_json TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                zone_type TEXT NOT NULL DEFAULT 'yellow_line',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_zones_camera ON zones(camera_id);

            CREATE TABLE IF NOT EXISTS camera_calibration_rules (
                id TEXT PRIMARY KEY,
                camera_id TEXT NOT NULL REFERENCES cameras(id) ON DELETE CASCADE,
                landmark TEXT NOT NULL,
                legal_reason TEXT NOT NULL,
                short_rule TEXT NOT NULL,
                polygon_json TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                created_by TEXT,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_cal_rules_camera ON camera_calibration_rules(camera_id);

            CREATE TABLE IF NOT EXISTS violations (
                id TEXT PRIMARY KEY,
                camera_id TEXT NOT NULL,
                camera_name TEXT NOT NULL,
                zone_id TEXT NOT NULL,
                zone_name TEXT NOT NULL,
                track_id INTEGER NOT NULL,
                vehicle_class TEXT NOT NULL,
                violation_status TEXT NOT NULL,
                review_status TEXT NOT NULL,
                plate_number TEXT,
                plate_compact TEXT NOT NULL DEFAULT '',
                plate_confidence REAL,
                raw_ocr_text TEXT,
                is_plate_readable INTEGER NOT NULL DEFAULT 0,
                appeared_at_utc TEXT NOT NULL,
                detected_at_utc TEXT NOT NULL,
                confirmed_at_utc TEXT,
                resolved_at_utc TEXT,
                departed_at_utc TEXT,
                dwell_duration_seconds REAL NOT NULL DEFAULT 0.0,
                stationary_duration_seconds REAL NOT NULL DEFAULT 0.0,
                unconfirmed_reason TEXT,
                reviewed_by_user_id TEXT,
                reviewed_by_username TEXT,
                reviewed_at_utc TEXT,
                review_comment TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_violations_detected_at ON violations(detected_at_utc DESC);
            CREATE INDEX IF NOT EXISTS idx_violations_camera ON violations(camera_id);
            CREATE INDEX IF NOT EXISTS idx_violations_vstatus ON violations(violation_status);
            CREATE INDEX IF NOT EXISTS idx_violations_rstatus ON violations(review_status);
            CREATE INDEX IF NOT EXISTS idx_violations_plate ON violations(plate_compact);

            CREATE TABLE IF NOT EXISTS evidences (
                id TEXT PRIMARY KEY,
                violation_id TEXT NOT NULL REFERENCES violations(id) ON DELETE CASCADE,
                stage TEXT NOT NULL,
                captured_at_utc TEXT NOT NULL,
                timeline_seconds REAL NOT NULL,
                internal_file_path TEXT,
                bbox_json TEXT NOT NULL,
                anchor_json TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_evidences_violation ON evidences(violation_id);

            CREATE TABLE IF NOT EXISTS alerts (
                id TEXT PRIMARY KEY,
                violation_id TEXT NOT NULL UNIQUE REFERENCES violations(id) ON DELETE CASCADE,
                camera_id TEXT NOT NULL,
                camera_name TEXT NOT NULL,
                zone_id TEXT NOT NULL,
                zone_name TEXT NOT NULL,
                plate_number TEXT,
                review_status TEXT NOT NULL,
                acknowledged INTEGER NOT NULL DEFAULT 0,
                acknowledged_by TEXT,
                acknowledged_at_utc TEXT,
                created_at_utc TEXT NOT NULL,
                pdd_rule TEXT,
                koap_article TEXT,
                description TEXT,
                dwell_seconds REAL,
                photo_path TEXT,
                has_violation_card INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id TEXT PRIMARY KEY,
                actor_user_id TEXT,
                actor_username TEXT,
                action TEXT NOT NULL,
                target_type TEXT NOT NULL,
                target_id TEXT NOT NULL,
                details_json TEXT NOT NULL,
                created_at_utc TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS notification_recipients (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                department TEXT NOT NULL DEFAULT '',
                channel TEXT NOT NULL,
                destination TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS telegram_deliveries (
                id TEXT PRIMARY KEY,
                violation_id TEXT NOT NULL,
                recipient_id TEXT NOT NULL,
                status TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                last_error TEXT,
                sent_at_utc TEXT NOT NULL,
                UNIQUE(violation_id, recipient_id)
            );

            CREATE TABLE IF NOT EXISTS live_alerts (
                id TEXT PRIMARY KEY,
                violation_id TEXT NOT NULL,
                camera_id TEXT NOT NULL,
                camera_name TEXT NOT NULL,
                zone_id TEXT NOT NULL,
                zone_name TEXT NOT NULL,
                plate_number TEXT,
                review_status TEXT NOT NULL,
                acknowledged INTEGER NOT NULL DEFAULT 0,
                acknowledged_by TEXT,
                acknowledged_at_utc TEXT,
                created_at_utc TEXT NOT NULL,
                pdd_rule TEXT,
                koap_article TEXT,
                description TEXT,
                dwell_seconds REAL,
                photo_path TEXT,
                has_violation_card INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_live_alerts_created ON live_alerts(created_at_utc DESC);
            """
        )
        for col_def in (
            "pdd_rule TEXT",
            "koap_article TEXT",
            "description TEXT",
            "dwell_seconds REAL",
            "photo_path TEXT",
            "has_violation_card INTEGER NOT NULL DEFAULT 1",
        ):
            try:
                self._conn.execute(f"ALTER TABLE alerts ADD COLUMN {col_def}")
            except sqlite3.OperationalError:
                pass
        self._conn.commit()

    # --- Audit Logging ---

    def log_audit(
        self,
        actor_user_id: str | None,
        actor_username: str | None,
        action: str,
        target_type: str,
        target_id: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO audit_logs (id, actor_user_id, actor_username, action, target_type, target_id, details_json, created_at_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"aud-{uuid.uuid4().hex[:12]}",
                    actor_user_id,
                    actor_username,
                    action,
                    target_type,
                    target_id,
                    json.dumps(details or {}, ensure_ascii=False),
                    _iso(_utc_now()),
                ),
            )
            self._conn.commit()

    # --- Users & Sessions ---

    def count_users(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()
            return int(row["cnt"]) if row else 0

    def create_user(
        self,
        username: str,
        full_name: str,
        password_hash: str,
        role: UserRole,
        is_active: bool = True,
    ) -> UserResponse:
        now_s = _iso(_utc_now())
        uid = f"usr-{uuid.uuid4().hex[:12]}"
        with self._lock:
            try:
                self._conn.execute(
                    """
                    INSERT INTO users (id, username, full_name, password_hash, role, is_active, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (uid, username.strip(), full_name.strip(), password_hash, role.value, int(is_active), now_s, now_s),
                )
                self._conn.commit()
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"Username {username!r} already exists.") from exc
            row = self._conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
            return self._row_to_user(row)

    def get_user_auth_record(self, username: str) -> tuple[UserResponse, str] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM users WHERE username = ?",
                (username.strip(),),
            ).fetchone()
            if row is None:
                return None
            return self._row_to_user(row), str(row["password_hash"])

    def get_user(self, user_id: str) -> UserResponse | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return self._row_to_user(row) if row is not None else None

    def list_users(self) -> list[UserResponse]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM users ORDER BY created_at ASC").fetchall()
            return [self._row_to_user(r) for r in rows]

    def update_user(
        self,
        user_id: str,
        full_name: str | None = None,
        role: UserRole | None = None,
        is_active: bool | None = None,
        password_hash: str | None = None,
    ) -> UserResponse | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if row is None:
                return None
            new_name = full_name if full_name is not None else str(row["full_name"])
            new_role = role.value if role is not None else str(row["role"])
            new_active = int(is_active) if is_active is not None else int(row["is_active"])
            new_hash = password_hash if password_hash is not None else str(row["password_hash"])
            now_s = _iso(_utc_now())

            self._conn.execute(
                """
                UPDATE users
                SET full_name = ?, role = ?, is_active = ?, password_hash = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_name, new_role, new_active, new_hash, now_s, user_id),
            )
            if is_active is False:
                # Immediately revoke all sessions when deactivating a user
                self._conn.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ?", (user_id,))
            self._conn.commit()
            updated = self._conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return self._row_to_user(updated)

    def create_session(
        self,
        token_hash: str,
        user_id: str,
        expires_at: datetime,
        client_ip: str | None = None,
        user_agent: str | None = None,
    ) -> None:
        sid = f"ses-{uuid.uuid4().hex[:12]}"
        now_s = _iso(_utc_now())
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO sessions (id, token_hash, user_id, created_at, expires_at, revoked, client_ip, user_agent)
                VALUES (?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (sid, token_hash, user_id, now_s, _iso(expires_at), client_ip, user_agent),
            )
            self._conn.commit()

    def get_session_user(self, token_hash: str, now_utc: datetime | None = None) -> UserResponse | None:
        now = now_utc or _utc_now()
        with self._lock:
            row = self._conn.execute(
                """
                SELECT s.expires_at, s.revoked, u.*
                FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token_hash = ?
                """,
                (token_hash,),
            ).fetchone()
            if row is None or int(row["revoked"]) == 1 or int(row["is_active"]) == 0:
                return None
            exp = _parse_dt(str(row["expires_at"]))
            if exp is None or exp <= now:
                return None
            return self._row_to_user(row)

    def revoke_session(self, token_hash: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE sessions SET revoked = 1 WHERE token_hash = ?", (token_hash,))
            self._conn.commit()

    @staticmethod
    def _row_to_user(row: sqlite3.Row) -> UserResponse:
        return UserResponse(
            id=str(row["id"]),
            username=str(row["username"]),
            full_name=str(row["full_name"]),
            role=UserRole(str(row["role"])),
            is_active=bool(int(row["is_active"])),
            created_at=_parse_dt(str(row["created_at"])) or _utc_now(),
            updated_at=_parse_dt(str(row["updated_at"])) or _utc_now(),
        )

    # --- Cameras, Zones & Settings ---

    def create_camera(
        self,
        camera_id: str,
        name: str,
        raw_source: str,
        rtsp_username: str | None,
        rtsp_password: str | None,
        source_kind: SourceKind,
        enabled: bool,
        settings: CameraSettings,
        zones: list[ZoneCreateUpdate],
    ) -> CameraPublicResponse:
        now = _utc_now()
        now_s = _iso(now)
        with self._lock:
            if self._conn.execute("SELECT 1 FROM cameras WHERE id = ?", (camera_id,)).fetchone():
                raise ValueError(f"Camera {camera_id!r} already exists.")

            self._conn.execute(
                """
                INSERT INTO cameras (id, name, raw_source, rtsp_username, rtsp_password, source_kind, enabled, settings_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    camera_id,
                    name,
                    raw_source,
                    rtsp_username,
                    rtsp_password,
                    source_kind.value,
                    int(enabled),
                    settings.model_dump_json(),
                    now_s,
                    now_s,
                ),
            )
            for zp in zones:
                zid = zp.id or f"zone-{uuid.uuid4().hex[:12]}"
                poly_json = json.dumps([p.model_dump() for p in zp.polygon])
                self._conn.execute(
                    """
                    INSERT INTO zones (id, camera_id, name, polygon_json, enabled, zone_type, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (zid, camera_id, zp.name, poly_json, int(zp.enabled), zp.zone_type, now_s, now_s),
                )
            self._conn.commit()
            out = self.get_camera_public(camera_id)
            assert out is not None
            return out

    def get_camera_public(self, camera_id: str) -> CameraPublicResponse | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM cameras WHERE id = ?", (camera_id,)).fetchone()
            if row is None:
                return None
            zone_rows = self._conn.execute(
                "SELECT * FROM zones WHERE camera_id = ? ORDER BY created_at ASC",
                (camera_id,),
            ).fetchall()
            return self._build_camera_public(row, zone_rows)

    def list_cameras_public(self) -> list[CameraPublicResponse]:
        with self._lock:
            cam_rows = self._conn.execute("SELECT * FROM cameras ORDER BY created_at ASC").fetchall()
            result: list[CameraPublicResponse] = []
            for row in cam_rows:
                z_rows = self._conn.execute(
                    "SELECT * FROM zones WHERE camera_id = ? ORDER BY created_at ASC",
                    (str(row["id"]),),
                ).fetchall()
                result.append(self._build_camera_public(row, z_rows))
            return result

    def get_camera_internal_credentials(self, camera_id: str) -> InternalCameraCredentials | None:
        """Internal-only lookup returning unredacted URI for VideoStreamWorker."""
        with self._lock:
            row = self._conn.execute("SELECT * FROM cameras WHERE id = ?", (camera_id,)).fetchone()
            if row is None:
                return None
            uri = inject_rtsp_credentials(
                str(row["raw_source"]),
                row["rtsp_username"],
                row["rtsp_password"],
            )
            return InternalCameraCredentials(
                camera_id=str(row["id"]),
                connection_uri=uri,
                source_kind=SourceKind(str(row["source_kind"])),
                enabled=bool(int(row["enabled"])),
            )

    def get_violation_engine_camera(self, camera_id: str) -> Camera | None:
        """Build domain Camera model for ViolationEngine synchronization."""
        with self._lock:
            row = self._conn.execute("SELECT * FROM cameras WHERE id = ?", (camera_id,)).fetchone()
            if row is None:
                return None
            z_rows = self._conn.execute(
                "SELECT * FROM zones WHERE camera_id = ? ORDER BY created_at ASC",
                (camera_id,),
            ).fetchall()
            zones = [self._row_to_domain_zone(zr) for zr in z_rows]
            settings = CameraSettings.model_validate_json(str(row["settings_json"]))
            display_src, _ = redact_camera_source(str(row["raw_source"]), bool(row["rtsp_password"]))
            return Camera(
                id=str(row["id"]),
                name=str(row["name"]),
                source=display_src,
                source_kind=SourceKind(str(row["source_kind"])),
                enabled=bool(int(row["enabled"])),
                zones=zones,
                settings=settings,
                created_at=_parse_dt(str(row["created_at"])) or _utc_now(),
                updated_at=_parse_dt(str(row["updated_at"])) or _utc_now(),
            )

    def list_violation_engine_cameras(self) -> list[Camera]:
        with self._lock:
            ids = [str(r["id"]) for r in self._conn.execute("SELECT id FROM cameras").fetchall()]
            return [c for cid in ids if (c := self.get_violation_engine_camera(cid)) is not None]

    def update_camera(
        self,
        camera_id: str,
        name: str | None = None,
        raw_source: str | None = None,
        rtsp_username: str | None = None,
        rtsp_password: str | None = None,
        source_kind: SourceKind | None = None,
        enabled: bool | None = None,
    ) -> CameraPublicResponse | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM cameras WHERE id = ?", (camera_id,)).fetchone()
            if row is None:
                return None
            new_name = name if name is not None else str(row["name"])
            new_src = raw_source if raw_source is not None else str(row["raw_source"])
            new_user = rtsp_username if rtsp_username is not None else row["rtsp_username"]
            new_pass = rtsp_password if rtsp_password is not None else row["rtsp_password"]
            new_kind = source_kind.value if source_kind is not None else str(row["source_kind"])
            new_en = int(enabled) if enabled is not None else int(row["enabled"])
            now_s = _iso(_utc_now())

            self._conn.execute(
                """
                UPDATE cameras
                SET name = ?, raw_source = ?, rtsp_username = ?, rtsp_password = ?, source_kind = ?, enabled = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_name, new_src, new_user, new_pass, new_kind, new_en, now_s, camera_id),
            )
            self._conn.commit()
            return self.get_camera_public(camera_id)

    def delete_camera(self, camera_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM cameras WHERE id = ?", (camera_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def update_camera_settings(
        self,
        camera_id: str,
        patch: CameraSettings | CameraSettingsPatch,
    ) -> CameraSettings | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT settings_json FROM cameras WHERE id = ?",
                (camera_id,),
            ).fetchone()
            if row is None:
                return None
            current = CameraSettings.model_validate_json(str(row["settings_json"]))
            if isinstance(patch, CameraSettings):
                updated = patch
            else:
                updated = current.model_copy(update=patch.model_dump(exclude_none=True))
            self._conn.execute(
                "UPDATE cameras SET settings_json = ?, updated_at = ? WHERE id = ?",
                (updated.model_dump_json(), _iso(_utc_now()), camera_id),
            )
            self._conn.commit()
            return updated

    def list_zones(self, camera_id: str) -> list[ZonePublicResponse] | None:
        with self._lock:
            if not self._conn.execute("SELECT 1 FROM cameras WHERE id = ?", (camera_id,)).fetchone():
                return None
            rows = self._conn.execute(
                "SELECT * FROM zones WHERE camera_id = ? ORDER BY created_at ASC",
                (camera_id,),
            ).fetchall()
            return [self._row_to_zone_public(r) for r in rows]

    def get_zone(self, camera_id: str, zone_id: str) -> ZonePublicResponse | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM zones WHERE camera_id = ? AND id = ?",
                (camera_id, zone_id),
            ).fetchone()
            return self._row_to_zone_public(row) if row is not None else None

    def create_zone(self, camera_id: str, payload: ZoneCreateUpdate) -> ZonePublicResponse | None:
        now_s = _iso(_utc_now())
        zid = payload.id or f"zone-{uuid.uuid4().hex[:12]}"
        poly_json = json.dumps([p.model_dump() for p in payload.polygon])
        with self._lock:
            if not self._conn.execute("SELECT 1 FROM cameras WHERE id = ?", (camera_id,)).fetchone():
                return None
            try:
                self._conn.execute(
                    """
                    INSERT INTO zones (id, camera_id, name, polygon_json, enabled, zone_type, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (zid, camera_id, payload.name, poly_json, int(payload.enabled), payload.zone_type, now_s, now_s),
                )
                for col_def in (
                    "pdd_rule TEXT",
                    "koap_article TEXT",
                    "description TEXT",
                    "dwell_seconds REAL",
                    "photo_path TEXT",
                    "has_violation_card INTEGER NOT NULL DEFAULT 1",
                ):
                    try:
                        self._conn.execute(f"ALTER TABLE alerts ADD COLUMN {col_def}")
                    except sqlite3.OperationalError:
                        pass
                self._conn.commit()
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"Zone {zid!r} already exists.") from exc
            return self.get_zone(camera_id, zid)

    def update_zone(
        self,
        camera_id: str,
        zone_id: str,
        payload: ZoneCreateUpdate,
    ) -> ZonePublicResponse | None:
        now_s = _iso(_utc_now())
        poly_json = json.dumps([p.model_dump() for p in payload.polygon])
        with self._lock:
            cur = self._conn.execute(
                """
                UPDATE zones
                SET name = ?, polygon_json = ?, enabled = ?, zone_type = ?, updated_at = ?
                WHERE camera_id = ? AND id = ?
                """,
                (payload.name, poly_json, int(payload.enabled), payload.zone_type, now_s, camera_id, zone_id),
            )
            self._conn.commit()
            if cur.rowcount == 0:
                return None
            return self.get_zone(camera_id, zone_id)

    def delete_zone(self, camera_id: str, zone_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM zones WHERE camera_id = ? AND id = ?",
                (camera_id, zone_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    @classmethod
    def _build_camera_public(
        cls,
        cam_row: sqlite3.Row,
        zone_rows: list[sqlite3.Row],
    ) -> CameraPublicResponse:
        cid = str(cam_row["id"])
        display_source, has_creds = redact_camera_source(
            str(cam_row["raw_source"]),
            has_separate_password=bool(cam_row["rtsp_username"] or cam_row["rtsp_password"]),
        )
        return CameraPublicResponse(
            id=cid,
            name=str(cam_row["name"]),
            display_source=display_source,
            has_credentials=has_creds,
            source_kind=SourceKind(str(cam_row["source_kind"])),
            enabled=bool(int(cam_row["enabled"])),
            stream_url=f"/api/v1/streams/{cid}/mjpeg",
            zones=[cls._row_to_zone_public(zr) for zr in zone_rows],
            settings=CameraSettings.model_validate_json(str(cam_row["settings_json"])),
            created_at=_parse_dt(str(cam_row["created_at"])) or _utc_now(),
            updated_at=_parse_dt(str(cam_row["updated_at"])) or _utc_now(),
        )

    @staticmethod
    def _row_to_zone_public(row: sqlite3.Row) -> ZonePublicResponse:
        pts = [NormalizedPoint.model_validate(p) for p in json.loads(str(row["polygon_json"]))]
        return ZonePublicResponse(
            id=str(row["id"]),
            camera_id=str(row["camera_id"]),
            name=str(row["name"]),
            polygon=pts,
            enabled=bool(int(row["enabled"])),
            zone_type=str(row["zone_type"]),
        )

    @staticmethod
    def _row_to_domain_zone(row: sqlite3.Row) -> Zone:
        pts = [NormalizedPoint.model_validate(p) for p in json.loads(str(row["polygon_json"]))]
        return Zone(
            id=str(row["id"]),
            camera_id=str(row["camera_id"]),
            name=str(row["name"]),
            polygon=pts,
            enabled=bool(int(row["enabled"])),
            zone_type=str(row["zone_type"]),
        )

    # --- Violations, Evidences, Alerts & Manual Review ---

    def sync_violation_from_engine(
        self,
        violation: Violation,
        camera_name: str,
        zone_name: str,
    ) -> None:
        """Upsert a Violation and its Evidences/Alerts into SQLite while preserving human review_status."""
        with self._lock:
            existing = self._conn.execute(
                "SELECT review_status, plate_number, reviewed_by_user_id FROM violations WHERE id = ?",
                (violation.id,),
            ).fetchone()

            is_readable = bool(violation.plate_number)
            # Determine initial review_status without overwriting a completed human review
            if existing is not None and str(existing["review_status"]) in (
                EvidenceReviewStatus.VERIFIED.value,
                EvidenceReviewStatus.REJECTED.value,
            ):
                review_status = str(existing["review_status"])
                plate_to_save = existing["plate_number"] or violation.plate_number
                is_readable = bool(plate_to_save)
            else:
                plate_to_save = violation.plate_number
                if violation.status == ViolationStatus.RESOLVED:
                    review_status = EvidenceReviewStatus.NOT_APPLICABLE.value
                elif not is_readable:
                    review_status = EvidenceReviewStatus.NEEDS_MANUAL_REVIEW.value
                elif violation.status == ViolationStatus.CONFIRMED:
                    review_status = EvidenceReviewStatus.PENDING_REVIEW.value
                else:
                    review_status = EvidenceReviewStatus.NOT_APPLICABLE.value

            plate_compact = clean_plate_text(plate_to_save or "")

            if existing is None:
                self._conn.execute(
                    """
                    INSERT INTO violations (
                        id, camera_id, camera_name, zone_id, zone_name, track_id, vehicle_class,
                        violation_status, review_status, plate_number, plate_compact, plate_confidence,
                        raw_ocr_text, is_plate_readable, appeared_at_utc, detected_at_utc,
                        confirmed_at_utc, resolved_at_utc, departed_at_utc,
                        dwell_duration_seconds, stationary_duration_seconds, unconfirmed_reason
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        violation.id,
                        violation.camera_id,
                        camera_name,
                        violation.zone_id,
                        zone_name,
                        violation.track_id,
                        violation.vehicle_class,
                        violation.status.value,
                        review_status,
                        plate_to_save,
                        plate_compact,
                        violation.plate_confidence,
                        violation.raw_ocr_text,
                        int(is_readable),
                        _iso(violation.appeared_at_utc),
                        _iso(violation.detected_at_utc),
                        _iso(violation.confirmed_at_utc),
                        _iso(violation.resolved_at_utc),
                        _iso(violation.departed_at_utc),
                        violation.dwell_duration_seconds,
                        violation.stationary_duration_seconds,
                        violation.unconfirmed_reason,
                    ),
                )
            else:
                self._conn.execute(
                    """
                    UPDATE violations SET
                        violation_status = ?,
                        review_status = ?,
                        plate_number = ?,
                        plate_compact = ?,
                        plate_confidence = COALESCE(plate_confidence, ?),
                        raw_ocr_text = COALESCE(raw_ocr_text, ?),
                        is_plate_readable = ?,
                        confirmed_at_utc = ?,
                        resolved_at_utc = ?,
                        departed_at_utc = ?,
                        dwell_duration_seconds = ?,
                        stationary_duration_seconds = ?,
                        unconfirmed_reason = ?
                    WHERE id = ?
                    """,
                    (
                        violation.status.value,
                        review_status,
                        plate_to_save,
                        plate_compact,
                        violation.plate_confidence,
                        violation.raw_ocr_text,
                        int(is_readable),
                        _iso(violation.confirmed_at_utc),
                        _iso(violation.resolved_at_utc),
                        _iso(violation.departed_at_utc),
                        violation.dwell_duration_seconds,
                        violation.stationary_duration_seconds,
                        violation.unconfirmed_reason,
                        violation.id,
                    ),
                )

            # Sync evidences
            for ev in violation.evidences:
                self._conn.execute(
                    """
                    INSERT OR IGNORE INTO evidences (
                        id, violation_id, stage, captured_at_utc, timeline_seconds,
                        internal_file_path, bbox_json, anchor_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ev.id,
                        violation.id,
                        ev.stage,
                        _iso(ev.captured_at_utc),
                        ev.timeline_seconds,
                        ev.frame_path,
                        json.dumps(list(ev.bbox)),
                        ev.anchor_norm.model_dump_json(),
                    ),
                )

            # Create alert for CONFIRMED violations (idempotent via UNIQUE violation_id)
            if violation.status == ViolationStatus.CONFIRMED:
                alert_id = violation.notification_task_id or f"alt-{uuid.uuid4().hex[:12]}"
                self._conn.execute(
                    """
                    INSERT OR IGNORE INTO alerts (
                        id, violation_id, camera_id, camera_name, zone_id, zone_name,
                        plate_number, review_status, acknowledged, created_at_utc
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                    """,
                    (
                        alert_id,
                        violation.id,
                        violation.camera_id,
                        camera_name,
                        violation.zone_id,
                        zone_name,
                        plate_to_save,
                        review_status,
                        _iso(violation.confirmed_at_utc or _utc_now()),
                    ),
                )

            self._conn.commit()

    def query_violations(
        self,
        plate_query: str | None = None,
        camera_id: str | None = None,
        violation_status: ViolationStatus | None = None,
        review_status: EvidenceReviewStatus | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        unreadable_only: bool | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> PaginatedResponse[ViolationJournalItem]:
        clauses: list[str] = []
        params: list[Any] = []

        if plate_query:
            compact_q = clean_plate_text(plate_query)
            if compact_q:
                clauses.append("v.plate_compact LIKE ?")
                params.append(f"%{compact_q}%")
            else:
                clauses.append("1 = 0")

        if camera_id:
            clauses.append("v.camera_id = ?")
            params.append(camera_id)

        if violation_status is not None:
            clauses.append("v.violation_status = ?")
            params.append(violation_status.value)

        if review_status is not None:
            clauses.append("v.review_status = ?")
            params.append(review_status.value)

        if date_from is not None:
            clauses.append("v.detected_at_utc >= ?")
            params.append(_iso(date_from))

        if date_to is not None:
            clauses.append("v.detected_at_utc <= ?")
            params.append(_iso(date_to))

        if unreadable_only is True:
            clauses.append("v.is_plate_readable = 0")
        elif unreadable_only is False:
            clauses.append("v.is_plate_readable = 1")

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        offset = (page - 1) * page_size

        with self._lock:
            total_row = self._conn.execute(
                f"SELECT COUNT(*) AS cnt FROM violations v {where_sql}",
                params,
            ).fetchone()
            total = int(total_row["cnt"]) if total_row else 0

            rows = self._conn.execute(
                f"""
                SELECT v.*,
                       (SELECT COUNT(*) FROM evidences e WHERE e.violation_id = v.id) AS ev_cnt
                FROM violations v
                {where_sql}
                ORDER BY v.detected_at_utc DESC, v.id DESC
                LIMIT ? OFFSET ?
                """,
                [*params, page_size, offset],
            ).fetchall()

        items = [self._row_to_journal_item(r) for r in rows]
        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return PaginatedResponse[ViolationJournalItem](
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    def get_violation_journal_item(self, violation_id: str) -> ViolationJournalItem | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT v.*,
                       (SELECT COUNT(*) FROM evidences e WHERE e.violation_id = v.id) AS ev_cnt
                FROM violations v
                WHERE v.id = ?
                """,
                (violation_id,),
            ).fetchone()
            return self._row_to_journal_item(row) if row is not None else None

    def get_violation_card(self, violation_id: str) -> ViolationCardResponse | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM violations WHERE id = ?",
                (violation_id,),
            ).fetchone()
            if row is None:
                return None
            ev_rows = self._conn.execute(
                "SELECT * FROM evidences WHERE violation_id = ? ORDER BY timeline_seconds ASC",
                (violation_id,),
            ).fetchall()
            return self._build_card_response(row, ev_rows)

    def query_confirmed_cards(
        self,
        review_status: EvidenceReviewStatus | None = None,
        camera_id: str | None = None,
        plate_query: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> PaginatedResponse[ViolationCardResponse]:
        clauses = ["violation_status = ?"]
        params: list[Any] = [ViolationStatus.CONFIRMED.value]

        if review_status is not None:
            clauses.append("review_status = ?")
            params.append(review_status.value)
        if camera_id:
            clauses.append("camera_id = ?")
            params.append(camera_id)
        if plate_query:
            cq = clean_plate_text(plate_query)
            clauses.append("plate_compact LIKE ?")
            params.append(f"%{cq}%")

        where_sql = f"WHERE {' AND '.join(clauses)}"
        offset = (page - 1) * page_size

        with self._lock:
            total = int(
                self._conn.execute(
                    f"SELECT COUNT(*) AS cnt FROM violations {where_sql}",
                    params,
                ).fetchone()["cnt"]
            )
            rows = self._conn.execute(
                f"""
                SELECT * FROM violations
                {where_sql}
                ORDER BY confirmed_at_utc DESC, id DESC
                LIMIT ? OFFSET ?
                """,
                [*params, page_size, offset],
            ).fetchall()
            cards: list[ViolationCardResponse] = []
            for r in rows:
                ev_rows = self._conn.execute(
                    "SELECT * FROM evidences WHERE violation_id = ? ORDER BY timeline_seconds ASC",
                    (str(r["id"]),),
                ).fetchall()
                cards.append(self._build_card_response(r, ev_rows))

        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return PaginatedResponse[ViolationCardResponse](
            items=cards,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    def review_violation(
        self,
        violation_id: str,
        reviewer: UserResponse,
        decision: EvidenceReviewStatus,
        corrected_plate_number: str | None = None,
        comment: str | None = None,
    ) -> ViolationCardResponse | None:
        """Apply human inspector review without mutating violation_status or issuing auto-fines."""
        now_s = _iso(_utc_now())
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM violations WHERE id = ?",
                (violation_id,),
            ).fetchone()
            if row is None:
                return None

            final_plate = (
                corrected_plate_number.strip()
                if corrected_plate_number is not None and corrected_plate_number.strip()
                else row["plate_number"]
            )
            if decision == EvidenceReviewStatus.VERIFIED and not final_plate:
                raise ValueError(
                    "Cannot mark evidence as VERIFIED without a license plate number; "
                    "enter corrected_plate_number from the photo or select REJECTED."
                )

            plate_compact = clean_plate_text(final_plate or "")
            is_readable = bool(final_plate)

            self._conn.execute(
                """
                UPDATE violations SET
                    review_status = ?,
                    plate_number = ?,
                    plate_compact = ?,
                    is_plate_readable = ?,
                    reviewed_by_user_id = ?,
                    reviewed_by_username = ?,
                    reviewed_at_utc = ?,
                    review_comment = ?
                WHERE id = ?
                """,
                (
                    decision.value,
                    final_plate,
                    plate_compact,
                    int(is_readable),
                    reviewer.id,
                    reviewer.username,
                    now_s,
                    comment,
                    violation_id,
                ),
            )
            self._conn.execute(
                "UPDATE alerts SET review_status = ?, plate_number = ? WHERE violation_id = ?",
                (decision.value, final_plate, violation_id),
            )
            self._conn.commit()
            return self.get_violation_card(violation_id)

    def get_evidence_internal_path(self, evidence_id: str) -> str | None:
        """Internal-only lookup returning filesystem path for protected streaming."""
        with self._lock:
            row = self._conn.execute(
                "SELECT internal_file_path FROM evidences WHERE id = ?",
                (evidence_id,),
            ).fetchone()
            if row is None or not row["internal_file_path"]:
                return None
            return str(row["internal_file_path"])

    # --- Alerts & Analytics ---

    def _row_to_alert(self, r: sqlite3.Row) -> AlertItem:
        keys = r.keys()
        aid = str(r["id"])
        has_photo = bool(r["photo_path"]) if "photo_path" in keys else False
        has_card = bool(int(r["has_violation_card"])) if "has_violation_card" in keys and r["has_violation_card"] is not None else True
        if not has_photo and has_card:
            ev_row = self._conn.execute(
                "SELECT id FROM evidences WHERE violation_id = ? LIMIT 1",
                (str(r["violation_id"]),),
            ).fetchone()
            if ev_row is not None:
                has_photo = True
        return AlertItem(
            id=aid,
            violation_id=str(r["violation_id"]),
            camera_id=str(r["camera_id"]),
            camera_name=str(r["camera_name"]),
            zone_id=str(r["zone_id"]),
            zone_name=str(r["zone_name"]),
            plate_number=r["plate_number"],
            review_status=EvidenceReviewStatus(str(r["review_status"])),
            acknowledged=bool(int(r["acknowledged"])),
            acknowledged_by=r["acknowledged_by"],
            acknowledged_at_utc=_parse_dt(r["acknowledged_at_utc"]),
            created_at_utc=_parse_dt(str(r["created_at_utc"])) or _utc_now(),
            pdd_rule=r["pdd_rule"] if "pdd_rule" in keys else None,
            koap_article=r["koap_article"] if "koap_article" in keys else None,
            description=r["description"] if "description" in keys else None,
            dwell_seconds=float(r["dwell_seconds"]) if "dwell_seconds" in keys and r["dwell_seconds"] is not None else None,
            photo_url=f"/api/v1/alerts/{aid}/photo" if has_photo else None,
            has_violation_card=has_card,
        )

    def create_live_pdd_alert(
        self,
        *,
        alert_id: str,
        camera_id: str,
        camera_name: str,
        zone_name: str,
        plate_number: str | None,
        pdd_rule: str | None,
        koap_article: str | None,
        description: str | None,
        dwell_seconds: float,
        photo_path: str | None,
        created_at_utc: datetime | None = None,
    ) -> AlertItem:
        now_s = _iso(created_at_utc or _utc_now())
        review_status = (
            EvidenceReviewStatus.PENDING_REVIEW.value
            if plate_number
            else EvidenceReviewStatus.NEEDS_MANUAL_REVIEW.value
        )
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO live_alerts (
                    id, violation_id, camera_id, camera_name, zone_id, zone_name,
                    plate_number, review_status, acknowledged, created_at_utc,
                    pdd_rule, koap_article, description, dwell_seconds, photo_path, has_violation_card
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, 0)
                """,
                (
                    alert_id,
                    alert_id,
                    camera_id,
                    camera_name,
                    "pdd-ai",
                    zone_name,
                    plate_number,
                    review_status,
                    now_s,
                    pdd_rule,
                    koap_article,
                    description,
                    float(dwell_seconds),
                    photo_path,
                ),
            )
            self._conn.commit()
            r = self._conn.execute("SELECT * FROM live_alerts WHERE id = ?", (alert_id,)).fetchone()
            assert r is not None
            return self._row_to_alert(r)

    def get_alert_photo_path(self, alert_id: str) -> str | None:
        with self._lock:
            lr = self._conn.execute(
                "SELECT photo_path FROM live_alerts WHERE id = ?",
                (alert_id,),
            ).fetchone()
            if lr is not None and lr["photo_path"]:
                return str(lr["photo_path"])
            r = self._conn.execute(
                "SELECT photo_path, violation_id FROM alerts WHERE id = ?",
                (alert_id,),
            ).fetchone()
            if r is None:
                return None
            if r["photo_path"]:
                return str(r["photo_path"])
            ev = self._conn.execute(
                """
                SELECT internal_file_path FROM evidences
                WHERE violation_id = ?
                ORDER BY CASE stage WHEN 'CONFIRMED' THEN 0 ELSE 1 END
                LIMIT 1
                """,
                (str(r["violation_id"]),),
            ).fetchone()
            return str(ev["internal_file_path"]) if ev and ev["internal_file_path"] else None

    def list_alerts(
        self,
        acknowledged: bool | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> PaginatedResponse[AlertItem]:
        where_sql = ""
        params: list[Any] = []
        if acknowledged is not None:
            where_sql = "WHERE acknowledged = ?"
            params.append(int(acknowledged))

        union_sql = """
            SELECT id, violation_id, camera_id, camera_name, zone_id, zone_name,
                   plate_number, review_status, acknowledged, acknowledged_by,
                   acknowledged_at_utc, created_at_utc, pdd_rule, koap_article,
                   description, dwell_seconds, photo_path, has_violation_card
            FROM alerts
            UNION ALL
            SELECT id, violation_id, camera_id, camera_name, zone_id, zone_name,
                   plate_number, review_status, acknowledged, acknowledged_by,
                   acknowledged_at_utc, created_at_utc, pdd_rule, koap_article,
                   description, dwell_seconds, photo_path, has_violation_card
            FROM live_alerts
        """

        offset = (page - 1) * page_size
        with self._lock:
            total = int(
                self._conn.execute(
                    f"SELECT COUNT(*) AS cnt FROM ({union_sql}) AS combined {where_sql}",
                    params,
                ).fetchone()["cnt"]
            )
            rows = self._conn.execute(
                f"SELECT * FROM ({union_sql}) AS combined {where_sql} ORDER BY created_at_utc DESC LIMIT ? OFFSET ?",
                [*params, page_size, offset],
            ).fetchall()
            items = [self._row_to_alert(r) for r in rows]

        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return PaginatedResponse[AlertItem](
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    def acknowledge_alert(self, alert_id: str, username: str) -> AlertItem | None:
        now_s = _iso(_utc_now())
        with self._lock:
            cur = self._conn.execute(
                "UPDATE alerts SET acknowledged = 1, acknowledged_by = ?, acknowledged_at_utc = ? WHERE id = ?",
                (username, now_s, alert_id),
            )
            if cur.rowcount > 0:
                self._conn.commit()
                r = self._conn.execute("SELECT * FROM alerts WHERE id = ?", (alert_id,)).fetchone()
                assert r is not None
                return self._row_to_alert(r)

            cur2 = self._conn.execute(
                "UPDATE live_alerts SET acknowledged = 1, acknowledged_by = ?, acknowledged_at_utc = ? WHERE id = ?",
                (username, now_s, alert_id),
            )
            self._conn.commit()
            if cur2.rowcount == 0:
                return None
            r2 = self._conn.execute("SELECT * FROM live_alerts WHERE id = ?", (alert_id,)).fetchone()
            assert r2 is not None
            return self._row_to_alert(r2)

    def acknowledge_all_alerts(self, username: str) -> int:
        now_s = _iso(_utc_now())
        with self._lock:
            cur = self._conn.execute(
                "UPDATE alerts SET acknowledged = 1, acknowledged_by = ?, acknowledged_at_utc = ? WHERE acknowledged = 0",
                (username, now_s),
            )
            cur2 = self._conn.execute(
                "UPDATE live_alerts SET acknowledged = 1, acknowledged_by = ?, acknowledged_at_utc = ? WHERE acknowledged = 0",
                (username, now_s),
            )
            self._conn.commit()
            return int(cur.rowcount) + int(cur2.rowcount)

    # --- Notification Recipients ---

    def list_recipients(self) -> list[NotificationRecipientResponse]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM notification_recipients ORDER BY created_at ASC"
            ).fetchall()
            return [self._row_to_recipient(r) for r in rows]

    def create_recipient(self, payload: NotificationRecipientCreate) -> NotificationRecipientResponse:
        rid = f"rcp-{uuid.uuid4().hex[:12]}"
        now_s = _iso(_utc_now())
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO notification_recipients (id, name, department, channel, destination, enabled, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (rid, payload.name.strip(), payload.department.strip(), payload.channel.value, payload.destination.strip(), int(payload.enabled), now_s),
            )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM notification_recipients WHERE id = ?", (rid,)).fetchone()
            assert row is not None
            return self._row_to_recipient(row)

    def update_recipient(
        self,
        recipient_id: str,
        payload: NotificationRecipientUpdate,
    ) -> NotificationRecipientResponse | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM notification_recipients WHERE id = ?",
                (recipient_id,),
            ).fetchone()
            if row is None:
                return None
            name = payload.name.strip() if payload.name is not None else str(row["name"])
            dept = payload.department.strip() if payload.department is not None else str(row["department"])
            chan = payload.channel.value if payload.channel is not None else str(row["channel"])
            dest = payload.destination.strip() if payload.destination is not None else str(row["destination"])
            en = int(payload.enabled) if payload.enabled is not None else int(row["enabled"])
            self._conn.execute(
                """
                UPDATE notification_recipients
                SET name = ?, department = ?, channel = ?, destination = ?, enabled = ?
                WHERE id = ?
                """,
                (name, dept, chan, dest, en, recipient_id),
            )
            self._conn.commit()
            updated = self._conn.execute("SELECT * FROM notification_recipients WHERE id = ?", (recipient_id,)).fetchone()
            assert updated is not None
            return self._row_to_recipient(updated)

    def delete_recipient(self, recipient_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM notification_recipients WHERE id = ?", (recipient_id,))
            self._conn.commit()
            return cur.rowcount > 0

    # --- Telegram Delivery Deduplication ---

    def has_telegram_delivery_sent(self, violation_id: str, recipient_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT status FROM telegram_deliveries
                WHERE violation_id = ? AND recipient_id = ?
                """,
                (violation_id, recipient_id),
            ).fetchone()
            return row is not None and str(row["status"]) == "sent"

    def record_telegram_delivery(
        self,
        violation_id: str,
        recipient_id: str,
        status: str,
        attempts: int,
        last_error: str | None = None,
    ) -> None:
        now_s = _iso(_utc_now())
        did = f"tgd-{uuid.uuid4().hex[:12]}"
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO telegram_deliveries (id, violation_id, recipient_id, status, attempts, last_error, sent_at_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(violation_id, recipient_id) DO UPDATE SET
                    status = excluded.status,
                    attempts = excluded.attempts,
                    last_error = excluded.last_error,
                    sent_at_utc = excluded.sent_at_utc
                """,
                (did, violation_id, recipient_id, status, attempts, last_error, now_s),
            )
            self._conn.commit()

    def fetch_violations_for_analytics(
        self,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        camera_id: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if date_from is not None:
            clauses.append("detected_at_utc >= ?")
            params.append(_iso(date_from))
        if date_to is not None:
            clauses.append("detected_at_utc <= ?")
            params.append(_iso(date_to))
        if camera_id:
            clauses.append("camera_id = ?")
            params.append(camera_id)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self._lock:
            rows = self._conn.execute(
                f"""
                SELECT id, camera_id, camera_name, zone_id, zone_name,
                       violation_status, review_status, plate_number, plate_compact,
                       is_plate_readable, detected_at_utc, confirmed_at_utc, dwell_duration_seconds
                FROM violations {where_sql}
                ORDER BY detected_at_utc ASC
                """,
                params,
            ).fetchall()

        return [
            {
                "id": str(r["id"]),
                "camera_id": str(r["camera_id"]),
                "camera_name": str(r["camera_name"]),
                "zone_id": str(r["zone_id"]),
                "zone_name": str(r["zone_name"]),
                "violation_status": str(r["violation_status"]),
                "review_status": str(r["review_status"]),
                "plate_number": r["plate_number"],
                "plate_compact": str(r["plate_compact"] or ""),
                "is_plate_readable": bool(int(r["is_plate_readable"])),
                "detected_at_utc": _parse_dt(str(r["detected_at_utc"])) or _utc_now(),
                "confirmed_at_utc": _parse_dt(r["confirmed_at_utc"]),
                "dwell_duration_seconds": float(r["dwell_duration_seconds"] or 0.0),
            }
            for r in rows
        ]

    @staticmethod
    def _row_to_recipient(row: sqlite3.Row) -> NotificationRecipientResponse:
        return NotificationRecipientResponse(
            id=str(row["id"]),
            name=str(row["name"]),
            department=str(row["department"]),
            channel=NotificationChannel(str(row["channel"])),
            destination=str(row["destination"]),
            enabled=bool(int(row["enabled"])),
            created_at=_parse_dt(str(row["created_at"])) or _utc_now(),
        )

    def get_analytics_summary(
        self,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> AnalyticsSummaryResponse:
        clauses: list[str] = []
        params: list[Any] = []
        if date_from is not None:
            clauses.append("detected_at_utc >= ?")
            params.append(_iso(date_from))
        if date_to is not None:
            clauses.append("detected_at_utc <= ?")
            params.append(_iso(date_to))
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self._lock:
            base = self._conn.execute(
                f"""
                SELECT COUNT(*) AS total,
                       SUM(CASE WHEN is_plate_readable = 0 THEN 1 ELSE 0 END) AS unread_cnt,
                       AVG(dwell_duration_seconds) AS avg_dwell
                FROM violations {where_sql}
                """,
                params,
            ).fetchone()

            by_v = {
                str(r["violation_status"]): int(r["cnt"])
                for r in self._conn.execute(
                    f"SELECT violation_status, COUNT(*) AS cnt FROM violations {where_sql} GROUP BY violation_status",
                    params,
                ).fetchall()
            }
            by_r = {
                str(r["review_status"]): int(r["cnt"])
                for r in self._conn.execute(
                    f"SELECT review_status, COUNT(*) AS cnt FROM violations {where_sql} GROUP BY review_status",
                    params,
                ).fetchall()
            }
            by_cam = {
                str(r["camera_id"]): int(r["cnt"])
                for r in self._conn.execute(
                    f"SELECT camera_id, COUNT(*) AS cnt FROM violations {where_sql} GROUP BY camera_id",
                    params,
                ).fetchall()
            }
            series_rows = self._conn.execute(
                f"""
                SELECT substr(detected_at_utc, 1, 10) AS day,
                       COUNT(*) AS total,
                       SUM(CASE WHEN violation_status = 'DETECTED' THEN 1 ELSE 0 END) AS det_cnt,
                       SUM(CASE WHEN violation_status = 'RESOLVED' THEN 1 ELSE 0 END) AS res_cnt,
                       SUM(CASE WHEN violation_status = 'CONFIRMED' THEN 1 ELSE 0 END) AS cnf_cnt
                FROM violations {where_sql}
                GROUP BY day
                ORDER BY day ASC
                LIMIT 30
                """,
                params,
            ).fetchall()

        daily_series = [
            AnalyticsBucket(
                date=str(r["day"]),
                total=int(r["total"] or 0),
                detected=int(r["det_cnt"] or 0),
                resolved=int(r["res_cnt"] or 0),
                confirmed=int(r["cnf_cnt"] or 0),
            )
            for r in series_rows
            if r["day"]
        ]

        return AnalyticsSummaryResponse(
            total_violations=int(base["total"] or 0),
            by_violation_status=by_v,
            by_review_status=by_r,
            by_camera=by_cam,
            unreadable_plate_count=int(base["unread_cnt"] or 0),
            average_dwell_seconds=round(float(base["avg_dwell"] or 0.0), 2),
            daily_series=daily_series,
        )

    @staticmethod
    def _row_to_journal_item(row: sqlite3.Row) -> ViolationJournalItem:
        return ViolationJournalItem(
            id=str(row["id"]),
            camera_id=str(row["camera_id"]),
            camera_name=str(row["camera_name"]),
            zone_id=str(row["zone_id"]),
            zone_name=str(row["zone_name"]),
            track_id=int(row["track_id"]),
            vehicle_class=str(row["vehicle_class"]),
            violation_status=ViolationStatus(str(row["violation_status"])),
            review_status=EvidenceReviewStatus(str(row["review_status"])),
            plate_number=row["plate_number"],
            plate_confidence=float(row["plate_confidence"]) if row["plate_confidence"] is not None else None,
            raw_ocr_text=row["raw_ocr_text"],
            is_plate_readable=bool(int(row["is_plate_readable"])),
            appeared_at_utc=_parse_dt(str(row["appeared_at_utc"])) or _utc_now(),
            detected_at_utc=_parse_dt(str(row["detected_at_utc"])) or _utc_now(),
            confirmed_at_utc=_parse_dt(row["confirmed_at_utc"]),
            resolved_at_utc=_parse_dt(row["resolved_at_utc"]),
            departed_at_utc=_parse_dt(row["departed_at_utc"]),
            dwell_duration_seconds=float(row["dwell_duration_seconds"]),
            stationary_duration_seconds=float(row["stationary_duration_seconds"]),
            unconfirmed_reason=row["unconfirmed_reason"],
            reviewed_by_username=row["reviewed_by_username"],
            reviewed_at_utc=_parse_dt(row["reviewed_at_utc"]),
            review_comment=row["review_comment"],
            evidence_count=int(row["ev_cnt"]),
        )

    @classmethod
    def _build_card_response(
        cls,
        row: sqlite3.Row,
        ev_rows: list[sqlite3.Row],
    ) -> ViolationCardResponse:
        detected_ev: EvidencePublicResponse | None = None
        confirmed_ev: EvidencePublicResponse | None = None
        for er in ev_rows:
            ev_id = str(er["id"])
            stage = str(er["stage"])
            bbox_list = json.loads(str(er["bbox_json"]))
            pub_ev = EvidencePublicResponse(
                evidence_id=ev_id,
                violation_id=str(er["violation_id"]),
                stage=stage,  # type: ignore[arg-type]
                captured_at_utc=_parse_dt(str(er["captured_at_utc"])) or _utc_now(),
                timeline_seconds=float(er["timeline_seconds"]),
                bbox=(float(bbox_list[0]), float(bbox_list[1]), float(bbox_list[2]), float(bbox_list[3])),
                anchor_norm=NormalizedPoint.model_validate_json(str(er["anchor_json"])),
                image_url=f"/api/v1/evidence/{ev_id}/image",
            )
            if stage == "detected" and detected_ev is None:
                detected_ev = pub_ev
            elif stage == "confirmed":
                confirmed_ev = pub_ev

        return ViolationCardResponse(
            violation_id=str(row["id"]),
            camera_id=str(row["camera_id"]),
            camera_name=str(row["camera_name"]),
            zone_id=str(row["zone_id"]),
            zone_name=str(row["zone_name"]),
            track_id=int(row["track_id"]),
            vehicle_class=str(row["vehicle_class"]),
            violation_status=ViolationStatus(str(row["violation_status"])),
            review_status=EvidenceReviewStatus(str(row["review_status"])),
            plate_number=row["plate_number"],
            plate_confidence=float(row["plate_confidence"]) if row["plate_confidence"] is not None else None,
            raw_ocr_text=row["raw_ocr_text"],
            is_plate_readable=bool(int(row["is_plate_readable"])),
            appeared_at_utc=_parse_dt(str(row["appeared_at_utc"])) or _utc_now(),
            detected_at_utc=_parse_dt(str(row["detected_at_utc"])) or _utc_now(),
            confirmed_at_utc=_parse_dt(row["confirmed_at_utc"]),
            departed_at_utc=_parse_dt(row["departed_at_utc"]),
            dwell_duration_seconds=float(row["dwell_duration_seconds"]),
            detected_evidence=detected_ev,
            confirmed_evidence=confirmed_ev,
            reviewed_by_user_id=row["reviewed_by_user_id"],
            reviewed_by_username=row["reviewed_by_username"],
            reviewed_at_utc=_parse_dt(row["reviewed_at_utc"]),
            review_comment=row["review_comment"],
        )

    # =========================================================================
    # CAMERA CALIBRATION EXCEPTION RULES ("БАЗА ОШИБОК КАМЕРЫ")
    # =========================================================================

    def list_calibration_rules(self, camera_id: str) -> list[Any] | None:
        from backend.schemas import CalibrationRuleResponse

        with self._lock:
            cam = self._conn.execute("SELECT 1 FROM cameras WHERE id = ?", (camera_id,)).fetchone()
            if cam is None:
                return None
            rows = self._conn.execute(
                "SELECT * FROM camera_calibration_rules WHERE camera_id = ? ORDER BY created_at DESC",
                (camera_id,),
            ).fetchall()

        out: list[CalibrationRuleResponse] = []
        for r in rows:
            pts = [NormalizedPoint.model_validate(p) for p in json.loads(str(r["polygon_json"]))]
            out.append(
                CalibrationRuleResponse(
                    id=str(r["id"]),
                    camera_id=str(r["camera_id"]),
                    landmark=str(r["landmark"]),
                    legal_reason=str(r["legal_reason"]),
                    short_rule=str(r["short_rule"]),
                    polygon=pts,
                    enabled=bool(int(r["enabled"])),
                    created_by=r["created_by"],
                    created_at=_parse_dt(str(r["created_at"])) or _utc_now(),
                )
            )
        return out

    def create_calibration_rule(
        self,
        camera_id: str,
        payload: Any,
        created_by: str | None = None,
    ) -> Any | None:
        from backend.schemas import CalibrationRuleResponse

        rule_id = f"cal-{uuid.uuid4().hex[:10]}"
        now_iso = _utc_now().isoformat()
        poly_json = json.dumps([p.model_dump() for p in payload.polygon])

        with self._lock:
            cam = self._conn.execute("SELECT 1 FROM cameras WHERE id = ?", (camera_id,)).fetchone()
            if cam is None:
                return None
            self._conn.execute(
                """
                INSERT INTO camera_calibration_rules (
                    id, camera_id, landmark, legal_reason, short_rule,
                    polygon_json, enabled, created_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rule_id,
                    camera_id,
                    payload.landmark.strip(),
                    payload.legal_reason.strip(),
                    payload.short_rule.strip(),
                    poly_json,
                    1 if payload.enabled else 0,
                    created_by,
                    now_iso,
                ),
            )
            self._conn.commit()

        return CalibrationRuleResponse(
            id=rule_id,
            camera_id=camera_id,
            landmark=payload.landmark.strip(),
            legal_reason=payload.legal_reason.strip(),
            short_rule=payload.short_rule.strip(),
            polygon=list(payload.polygon),
            enabled=payload.enabled,
            created_by=created_by,
            created_at=_parse_dt(now_iso) or _utc_now(),
        )

    def delete_calibration_rule(self, camera_id: str, rule_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM camera_calibration_rules WHERE camera_id = ? AND id = ?",
                (camera_id, rule_id),
            )
            self._conn.commit()
            return cur.rowcount > 0
