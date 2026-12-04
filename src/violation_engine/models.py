"""Data models for Yellow Line Guard Violation Engine (Section 4 specification)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


class SourceKind(str, Enum):
    """Video source kind governing timeline selection (MP4 timeline vs monotonic + UTC)."""

    RTSP = "rtsp"
    MP4 = "mp4"
    WEBCAM = "webcam"


class AnchorMethod(str, Enum):
    """Method for determining whether a vehicle bounding box is inside a prohibition zone."""

    BOTTOM_CENTER = "bottom_center"
    CENTER = "center"
    BOTTOM_FOOTPRINT_MAJORITY = "bottom_footprint_majority"


class ViolationStatus(str, Enum):
    """Lifecycle status of a stopping/parking violation."""

    DETECTED = "DETECTED"
    RESOLVED = "RESOLVED"
    CONFIRMED = "CONFIRMED"


class NotificationStatus(str, Enum):
    """Queue state of a violation notification task."""

    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"


class NormalizedPoint(BaseModel):
    """2D point in resolution-independent normalized coordinates [0.0, 1.0]."""

    x: float = Field(..., ge=0.0, le=1.0, description="Normalized X coordinate in [0, 1].")
    y: float = Field(..., ge=0.0, le=1.0, description="Normalized Y coordinate in [0, 1].")


def _polygon_signed_area(points: list[NormalizedPoint]) -> float:
    area = 0.0
    n = len(points)
    for i in range(n):
        p1 = points[i]
        p2 = points[(i + 1) % n]
        area += p1.x * p2.y - p2.x * p1.y
    return 0.5 * area


class Zone(BaseModel):
    """Polygonal prohibition zone stored in normalized [0..1] coordinates."""

    id: str = Field(default_factory=lambda: _new_id("zone"))
    camera_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1, max_length=128)
    polygon: list[NormalizedPoint] = Field(
        ...,
        min_length=3,
        description="Vertices of prohibition polygon in normalized [0, 1] coordinates.",
    )
    enabled: bool = True
    zone_type: str = "yellow_line"

    @field_validator("polygon")
    @classmethod
    def _validate_non_degenerate_polygon(cls, pts: list[NormalizedPoint]) -> list[NormalizedPoint]:
        if len(pts) < 3:
            raise ValueError("Polygon must contain at least 3 vertices.")
        if abs(_polygon_signed_area(pts)) < 1e-7:
            raise ValueError("Polygon area must be non-zero (vertices cannot be collinear).")
        return pts


class ZoneCreateUpdate(BaseModel):
    """Payload for creating or updating a prohibition zone."""

    id: str | None = None
    name: str = Field(..., min_length=1, max_length=128)
    polygon: list[NormalizedPoint] = Field(..., min_length=3)
    enabled: bool = True
    zone_type: str = "yellow_line"

    @field_validator("polygon")
    @classmethod
    def _validate_polygon(cls, pts: list[NormalizedPoint]) -> list[NormalizedPoint]:
        if len(pts) < 3:
            raise ValueError("Polygon must contain at least 3 vertices.")
        if abs(_polygon_signed_area(pts)) < 1e-7:
            raise ValueError("Polygon area must be non-zero.")
        return pts


class CameraSettings(BaseModel):
    """Per-camera configurable thresholds and timers for the Violation Engine."""

    detection_stationary_seconds: float = Field(
        default=120.0,
        gt=0.0,
        le=3600.0,
        description="Continuous stationary duration N (seconds) in zone to trigger DETECTED.",
    )
    confirmation_grace_seconds: float = Field(
        default=60.0,
        gt=0.0,
        le=3600.0,
        description="Additional timer (seconds) after DETECTED before setting CONFIRMED.",
    )
    zone_anchor_method: AnchorMethod = Field(
        default=AnchorMethod.BOTTOM_CENTER,
        description="Point/footprint method used to test vehicle zone membership.",
    )
    smoothing_window_size: int = Field(
        default=5,
        ge=1,
        le=60,
        description="Number of recent coordinates averaged to suppress bbox jitter.",
    )
    stationary_max_displacement_norm: float = Field(
        default=0.015,
        gt=0.0,
        le=0.5,
        description="Maximum normalized [0..1] displacement allowed while considered stationary.",
    )
    stationary_min_samples: int = Field(
        default=2,
        ge=1,
        le=100,
        description="Minimum observations required before confirming stationarity.",
    )
    exit_confirmation_frames: int = Field(
        default=1,
        ge=1,
        le=30,
        description="Consecutive out-of-zone observations required to confirm zone exit.",
    )
    max_missing_track_seconds: float = Field(
        default=5.0,
        gt=0.0,
        le=120.0,
        description="Maximum gap (seconds) without seeing track_id before treating object as lost.",
    )
    yellow_line_violation_seconds: float = Field(
        default=5.0,
        ge=1.0,
        le=600.0,
        description="Minimum stationary duration (seconds) in yellow-line zone to trigger live PDD RK violation.",
    )


class CameraSettingsPatch(BaseModel):
    """Partial update payload for CameraSettings."""

    detection_stationary_seconds: float | None = Field(default=None, gt=0.0, le=3600.0)
    confirmation_grace_seconds: float | None = Field(default=None, gt=0.0, le=3600.0)
    zone_anchor_method: AnchorMethod | None = None
    smoothing_window_size: int | None = Field(default=None, ge=1, le=60)
    stationary_max_displacement_norm: float | None = Field(default=None, gt=0.0, le=0.5)
    stationary_min_samples: int | None = Field(default=None, ge=1, le=100)
    exit_confirmation_frames: int | None = Field(default=None, ge=1, le=30)
    max_missing_track_seconds: float | None = Field(default=None, gt=0.0, le=120.0)
    yellow_line_violation_seconds: float | None = Field(default=None, ge=1.0, le=600.0)


class Camera(BaseModel):
    """Camera configuration owning multiple prohibition zones and violation settings."""

    id: str = Field(..., min_length=1, max_length=128)
    name: str = Field(..., min_length=1, max_length=256)
    source: str | int = Field(..., description="RTSP URL, MP4 path, or webcam device index.")
    source_kind: SourceKind = SourceKind.RTSP
    enabled: bool = True
    zones: list[Zone] = Field(default_factory=list)
    settings: CameraSettings = Field(default_factory=CameraSettings)
    created_at: datetime = Field(default_factory=_utc_now)
    updated_at: datetime = Field(default_factory=_utc_now)


class CameraCreateRequest(BaseModel):
    """Payload to create a Camera in the Violation Engine."""

    id: str = Field(..., min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_\-\.]+$")
    name: str = Field(..., min_length=1, max_length=256)
    source: str | int
    source_kind: SourceKind = SourceKind.RTSP
    enabled: bool = True
    zones: list[ZoneCreateUpdate] = Field(default_factory=list)
    settings: CameraSettings = Field(default_factory=CameraSettings)


class VehicleObservation(BaseModel):
    """Single tracked vehicle observation supplied to the Violation Engine."""

    camera_id: str = Field(..., min_length=1)
    track_id: int = Field(..., ge=0)
    class_name: str = Field(default="car")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    bbox: tuple[float, float, float, float] = Field(
        ...,
        description="Bounding box (x1, y1, x2, y2) in pixel coordinates.",
    )
    frame_width: int = Field(..., gt=0)
    frame_height: int = Field(..., gt=0)
    elapsed_seconds: float | None = Field(
        default=None,
        ge=0.0,
        description="Timeline seconds (MP4 video timestamp or live monotonic clock).",
    )
    utc_timestamp: datetime | None = Field(
        default=None,
        description="UTC wall-clock timestamp of the observation.",
    )
    frame_index: int | None = None
    plate_number: str | None = None
    plate_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    raw_ocr_text: str | None = None

    @model_validator(mode="after")
    def _validate_bbox(self) -> VehicleObservation:
        x1, y1, x2, y2 = self.bbox
        if x2 < x1 or y2 < y1:
            raise ValueError(f"Invalid bbox coordinates: {self.bbox}")
        return self


class Evidence(BaseModel):
    """Photographic evidence captured at DETECTED (1st frame) or CONFIRMED (2nd frame)."""

    id: str = Field(default_factory=lambda: _new_id("ev"))
    violation_id: str
    stage: Literal["detected", "confirmed"]
    captured_at_utc: datetime
    timeline_seconds: float
    frame_path: str | None = None
    bbox: tuple[float, float, float, float]
    anchor_norm: NormalizedPoint


class ViolationCard(BaseModel):
    """Compiled penalty material card generated strictly for CONFIRMED violations."""

    card_id: str = Field(default_factory=lambda: _new_id("card"))
    violation_id: str
    camera_id: str
    camera_name: str
    zone_id: str
    zone_name: str
    track_id: int
    vehicle_class: str
    plate_number: str | None = None
    plate_confidence: float | None = None
    raw_ocr_text: str | None = None
    requires_manual_review: bool = False
    manual_review_reason: str | None = None
    appeared_at_utc: datetime
    detected_at_utc: datetime
    confirmed_at_utc: datetime
    dwell_duration_seconds: float
    detected_evidence_id: str
    confirmed_evidence_id: str
    detected_frame_path: str | None = None
    confirmed_frame_path: str | None = None
    created_at_utc: datetime = Field(default_factory=_utc_now)


class NotificationTask(BaseModel):
    """Outbound notification task created when a violation transitions to CONFIRMED."""

    task_id: str = Field(default_factory=lambda: _new_id("ntf"))
    violation_id: str
    card_id: str
    camera_id: str
    zone_id: str
    plate_number: str | None = None
    requires_manual_review: bool = False
    status: NotificationStatus = NotificationStatus.PENDING
    created_at_utc: datetime = Field(default_factory=_utc_now)


class Violation(BaseModel):
    """Stopping/parking violation lifecycle record."""

    id: str = Field(default_factory=lambda: _new_id("viol"))
    camera_id: str
    zone_id: str
    track_id: int
    vehicle_class: str
    status: ViolationStatus = ViolationStatus.DETECTED

    # Required timestamps & durations
    appeared_at_utc: datetime
    detected_at_utc: datetime
    confirmed_at_utc: datetime | None = None
    resolved_at_utc: datetime | None = None
    departed_at_utc: datetime | None = None
    dwell_duration_seconds: float = 0.0
    stationary_duration_seconds: float = 0.0

    # License plate & manual review metadata
    plate_number: str | None = None
    plate_confidence: float | None = None
    raw_ocr_text: str | None = None
    requires_manual_review: bool = False
    manual_review_reason: str | None = None

    # Loss / stream interruption notes
    unconfirmed_reason: str | None = None

    # Evidences & penalty outputs (card + notification populated ONLY for CONFIRMED)
    evidences: list[Evidence] = Field(default_factory=list)
    violation_card: ViolationCard | None = None
    notification_task_id: str | None = None
