"""Storage repository for Cameras, Zones, Violations, Evidences, and NotificationTasks."""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import cv2
import numpy as np

from violation_engine.models import (
    Camera,
    CameraSettings,
    CameraSettingsPatch,
    Evidence,
    NormalizedPoint,
    NotificationTask,
    Violation,
    ViolationStatus,
    Zone,
    ZoneCreateUpdate,
)


class ViolationStore:
    """Thread-safe repository for cameras, zones, violations, evidence files, and notifications."""

    def __init__(self, evidence_dir: str | Path = "data/violations_evidence") -> None:
        self._evidence_dir = Path(evidence_dir)
        self._lock = threading.RLock()
        self._cameras: dict[str, Camera] = {}
        self._violations: dict[str, Violation] = {}
        self._notifications: dict[str, NotificationTask] = {}

    # --- Camera & Zone Management ---

    def upsert_camera(self, camera: Camera) -> Camera:
        with self._lock:
            self._cameras[camera.id] = camera
            return camera

    def get_camera(self, camera_id: str) -> Camera | None:
        with self._lock:
            cam = self._cameras.get(camera_id)
            return cam.model_copy(deep=True) if cam is not None else None

    def list_cameras(self) -> list[Camera]:
        with self._lock:
            return [c.model_copy(deep=True) for c in self._cameras.values()]

    def delete_camera(self, camera_id: str) -> bool:
        with self._lock:
            return self._cameras.pop(camera_id, None) is not None

    def update_camera_settings(
        self,
        camera_id: str,
        patch: CameraSettings | CameraSettingsPatch,
    ) -> CameraSettings | None:
        with self._lock:
            cam = self._cameras.get(camera_id)
            if cam is None:
                return None
            if isinstance(patch, CameraSettings):
                cam.settings = patch
            else:
                updates = patch.model_dump(exclude_none=True)
                cam.settings = cam.settings.model_copy(update=updates)
            cam.updated_at = datetime.now(timezone.utc)
            return cam.settings.model_copy(deep=True)

    def add_zone(self, camera_id: str, payload: ZoneCreateUpdate) -> Zone | None:
        with self._lock:
            cam = self._cameras.get(camera_id)
            if cam is None:
                return None
            zone_kwargs: dict[str, object] = {
                "camera_id": camera_id,
                "name": payload.name,
                "polygon": payload.polygon,
                "enabled": payload.enabled,
                "zone_type": payload.zone_type,
            }
            if payload.id:
                if any(z.id == payload.id for z in cam.zones):
                    raise ValueError(f"Zone {payload.id!r} already exists on camera {camera_id!r}.")
                zone_kwargs["id"] = payload.id
            zone = Zone(**zone_kwargs)  # type: ignore[arg-type]
            cam.zones.append(zone)
            cam.updated_at = datetime.now(timezone.utc)
            return zone.model_copy(deep=True)

    def update_zone(self, camera_id: str, zone_id: str, payload: ZoneCreateUpdate) -> Zone | None:
        with self._lock:
            cam = self._cameras.get(camera_id)
            if cam is None:
                return None
            for idx, existing in enumerate(cam.zones):
                if existing.id == zone_id:
                    updated = Zone(
                        id=zone_id,
                        camera_id=camera_id,
                        name=payload.name,
                        polygon=payload.polygon,
                        enabled=payload.enabled,
                        zone_type=payload.zone_type,
                    )
                    cam.zones[idx] = updated
                    cam.updated_at = datetime.now(timezone.utc)
                    return updated.model_copy(deep=True)
            return None

    def delete_zone(self, camera_id: str, zone_id: str) -> bool:
        with self._lock:
            cam = self._cameras.get(camera_id)
            if cam is None:
                return False
            before = len(cam.zones)
            cam.zones = [z for z in cam.zones if z.id != zone_id]
            if len(cam.zones) != before:
                cam.updated_at = datetime.now(timezone.utc)
                return True
            return False

    # --- Evidence, Violations & Notifications ---

    def save_evidence(
        self,
        violation_id: str,
        stage: Literal["detected", "confirmed"],
        captured_at_utc: datetime,
        timeline_seconds: float,
        bbox: tuple[float, float, float, float],
        anchor_norm: NormalizedPoint,
        frame_bgr: np.ndarray | None = None,
    ) -> Evidence:
        frame_path: str | None = None
        if frame_bgr is not None and frame_bgr.size > 0:
            self._evidence_dir.mkdir(parents=True, exist_ok=True)
            filename = f"{violation_id}_{stage}_{int(timeline_seconds * 1000)}.jpg"
            out_file = self._evidence_dir / filename
            annotated = frame_bgr.copy()
            x1, y1, x2, y2 = [int(round(v)) for v in bbox]
            color = (0, 180, 255) if stage == "detected" else (0, 40, 255)
            cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 2)
            cv2.imwrite(str(out_file), annotated)
            frame_path = str(out_file)

        return Evidence(
            violation_id=violation_id,
            stage=stage,
            captured_at_utc=captured_at_utc,
            timeline_seconds=round(timeline_seconds, 2),
            frame_path=frame_path,
            bbox=bbox,
            anchor_norm=anchor_norm,
        )

    def save_violation(self, violation: Violation) -> Violation:
        with self._lock:
            self._violations[violation.id] = violation
            return violation

    def get_violation(self, violation_id: str) -> Violation | None:
        with self._lock:
            v = self._violations.get(violation_id)
            return v.model_copy(deep=True) if v is not None else None

    def list_violations(
        self,
        camera_id: str | None = None,
        zone_id: str | None = None,
        status: ViolationStatus | None = None,
        requires_manual_review: bool | None = None,
    ) -> list[Violation]:
        with self._lock:
            items = list(self._violations.values())
        out: list[Violation] = []
        for v in items:
            if camera_id is not None and v.camera_id != camera_id:
                continue
            if zone_id is not None and v.zone_id != zone_id:
                continue
            if status is not None and v.status != status:
                continue
            if requires_manual_review is not None and v.requires_manual_review != requires_manual_review:
                continue
            out.append(v.model_copy(deep=True))
        return out

    def save_notification(self, task: NotificationTask) -> NotificationTask:
        with self._lock:
            self._notifications[task.task_id] = task
            return task

    def list_notifications(self) -> list[NotificationTask]:
        with self._lock:
            return [t.model_copy(deep=True) for t in self._notifications.values()]
