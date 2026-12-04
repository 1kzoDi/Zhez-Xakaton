"""API request/response schemas for Yellow Line Guard FastAPI + SQLite backend."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, Field

from violation_engine.models import (
    CameraSettings,
    CameraSettingsPatch,
    NormalizedPoint,
    SourceKind,
    ViolationStatus,
    ZoneCreateUpdate,
)

T = TypeVar("T")


class UserRole(str, Enum):
    """RBAC roles enforced server-side."""

    ADMIN = "ADMIN"
    OPERATOR = "OPERATOR"
    INSPECTOR = "INSPECTOR"


class EvidenceReviewStatus(str, Enum):
    """Inspector evidence verification status (strictly separated from ViolationStatus).

    Note: Reviewing evidence never triggers automatic fine issuance.
    """

    NOT_APPLICABLE = "NOT_APPLICABLE"
    PENDING_REVIEW = "PENDING_REVIEW"
    NEEDS_MANUAL_REVIEW = "NEEDS_MANUAL_REVIEW"
    VERIFIED = "VERIFIED"
    REJECTED = "REJECTED"


# --- Pagination ---


class PaginatedResponse(BaseModel, Generic[T]):
    """Standard paginated response envelope."""

    items: list[T]
    total: int = Field(..., ge=0)
    page: int = Field(..., ge=1)
    page_size: int = Field(..., ge=1)
    total_pages: int = Field(..., ge=0)


# --- Auth & Users ---


class LoginRequest(BaseModel):
    """Credentials for username/password login."""

    username: str = Field(..., min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_\-\.]+$")
    password: str = Field(..., min_length=8, max_length=256)


class UserResponse(BaseModel):
    """Public user profile (never exposes password hashes)."""

    id: str
    username: str
    full_name: str
    role: UserRole
    is_active: bool
    created_at: datetime
    updated_at: datetime


class AuthSessionResponse(BaseModel):
    """Login response containing bearer session token and user profile."""

    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: UserResponse


class UserCreateRequest(BaseModel):
    """Admin payload to create a system user."""

    username: str = Field(..., min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_\-\.]+$")
    full_name: str = Field(..., min_length=1, max_length=128)
    password: str = Field(..., min_length=8, max_length=256)
    role: UserRole
    is_active: bool = True


class UserUpdateRequest(BaseModel):
    """Admin payload to update a user's role, active status, full name, or password."""

    full_name: str | None = Field(default=None, min_length=1, max_length=128)
    role: UserRole | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=256)


# --- Cameras, Zones & Settings (Redacted Public Responses) ---


class ZonePublicResponse(BaseModel):
    """Normalized [0..1] polygonal prohibition zone."""

    id: str
    camera_id: str
    name: str
    polygon: list[NormalizedPoint]
    enabled: bool
    zone_type: str


class CameraCreateBody(BaseModel):
    """Admin payload to create a camera (credentials stored internally, never returned)."""

    id: str = Field(..., min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_\-\.]+$")
    name: str = Field(..., min_length=1, max_length=256)
    source: str = Field(..., min_length=1, max_length=1024)
    rtsp_username: str | None = Field(default=None, max_length=128)
    rtsp_password: str | None = Field(default=None, max_length=256)
    source_kind: SourceKind = SourceKind.RTSP
    enabled: bool = True
    start_stream: bool = Field(
        default=False,
        description="Immediately start background video capture worker if True.",
    )
    zones: list[ZoneCreateUpdate] = Field(default_factory=list)
    settings: CameraSettings = Field(default_factory=CameraSettings)


class CameraUpdateBody(BaseModel):
    """Admin payload to update camera metadata or connection source."""

    name: str | None = Field(default=None, min_length=1, max_length=256)
    source: str | None = Field(default=None, min_length=1, max_length=1024)
    rtsp_username: str | None = Field(default=None, max_length=128)
    rtsp_password: str | None = Field(default=None, max_length=256)
    source_kind: SourceKind | None = None
    enabled: bool | None = None


class CameraPublicResponse(BaseModel):
    """Redacted camera representation (never exposes passwords or host file paths)."""

    id: str
    name: str
    display_source: str = Field(
        ...,
        description="Redacted source identifier without passwords or internal storage paths.",
    )
    has_credentials: bool = Field(
        default=False,
        description="True if RTSP credentials are configured for this camera.",
    )
    source_kind: SourceKind
    enabled: bool
    stream_url: str = Field(..., description="Protected MJPEG endpoint path.")
    zones: list[ZonePublicResponse]
    settings: CameraSettings
    created_at: datetime
    updated_at: datetime


# --- Evidences, Violations, Cards & Inspector Review ---


class EvidencePublicResponse(BaseModel):
    """Evidence metadata exposing protected HTTP image URL instead of internal file paths."""

    evidence_id: str
    violation_id: str
    stage: Literal["detected", "confirmed"]
    captured_at_utc: datetime
    timeline_seconds: float
    bbox: tuple[float, float, float, float]
    anchor_norm: NormalizedPoint
    image_url: str = Field(..., description="Protected API URL to download evidence frame.")


class ViolationJournalItem(BaseModel):
    """Violation journal row with separated violation_status and review_status."""

    id: str
    camera_id: str
    camera_name: str
    zone_id: str
    zone_name: str
    track_id: int
    vehicle_class: str

    violation_status: ViolationStatus
    review_status: EvidenceReviewStatus

    plate_number: str | None = None
    plate_confidence: float | None = None
    raw_ocr_text: str | None = None
    is_plate_readable: bool

    appeared_at_utc: datetime
    detected_at_utc: datetime
    confirmed_at_utc: datetime | None = None
    resolved_at_utc: datetime | None = None
    departed_at_utc: datetime | None = None
    dwell_duration_seconds: float
    stationary_duration_seconds: float
    unconfirmed_reason: str | None = None

    reviewed_by_username: str | None = None
    reviewed_at_utc: datetime | None = None
    review_comment: str | None = None
    evidence_count: int = 0


class ViolationCardResponse(BaseModel):
    """Full recorded violation card containing two evidence frames and review state."""

    violation_id: str
    camera_id: str
    camera_name: str
    zone_id: str
    zone_name: str
    track_id: int
    vehicle_class: str

    violation_status: ViolationStatus
    review_status: EvidenceReviewStatus

    plate_number: str | None = None
    plate_confidence: float | None = None
    raw_ocr_text: str | None = None
    is_plate_readable: bool

    appeared_at_utc: datetime
    detected_at_utc: datetime
    confirmed_at_utc: datetime | None = None
    departed_at_utc: datetime | None = None
    dwell_duration_seconds: float

    detected_evidence: EvidencePublicResponse | None = None
    confirmed_evidence: EvidencePublicResponse | None = None

    reviewed_by_user_id: str | None = None
    reviewed_by_username: str | None = None
    reviewed_at_utc: datetime | None = None
    review_comment: str | None = None


class ManualReviewRequest(BaseModel):
    """Inspector payload to verify or reject recorded violation materials (no auto-fine)."""

    decision: Literal["VERIFIED", "REJECTED"]
    corrected_plate_number: str | None = Field(
        default=None,
        max_length=32,
        description="Optional manually entered/corrected KZ GRNZ plate number.",
    )
    comment: str | None = Field(default=None, max_length=1000)


# --- Alerts & Analytics ---


class AlertItem(BaseModel):
    """Operator notification alert for a CONFIRMED violation or live PDD RK alert."""

    id: str
    violation_id: str
    camera_id: str
    camera_name: str
    zone_id: str
    zone_name: str
    plate_number: str | None = None
    review_status: EvidenceReviewStatus
    acknowledged: bool
    acknowledged_by: str | None = None
    acknowledged_at_utc: datetime | None = None
    created_at_utc: datetime
    pdd_rule: str | None = None
    koap_article: str | None = None
    description: str | None = None
    dwell_seconds: float | None = None
    photo_url: str | None = None
    has_violation_card: bool = True


class AnalyticsBucket(BaseModel):
    """Daily aggregated counts from SQLite for Dashboard charts."""

    date: str
    total: int
    detected: int
    resolved: int
    confirmed: int


class AnalyticsSummaryResponse(BaseModel):
    """Aggregated violation statistics for operators and administrators."""

    total_violations: int
    by_violation_status: dict[str, int]
    by_review_status: dict[str, int]
    by_camera: dict[str, int]
    unreadable_plate_count: int
    average_dwell_seconds: float
    daily_series: list[AnalyticsBucket] = Field(default_factory=list)


class NotificationChannel(str, Enum):
    TELEGRAM = "telegram"
    EMAIL = "email"
    WEBHOOK = "webhook"


class NotificationRecipientCreate(BaseModel):
    """Payload to register an alert recipient."""

    name: str = Field(..., min_length=1, max_length=128)
    department: str = Field(default="", max_length=128)
    channel: NotificationChannel = NotificationChannel.TELEGRAM
    destination: str = Field(..., min_length=2, max_length=256, description="Chat ID, email, or URL.")
    enabled: bool = True


class NotificationRecipientUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    department: str | None = Field(default=None, max_length=128)
    channel: NotificationChannel | None = None
    destination: str | None = Field(default=None, min_length=2, max_length=256)
    enabled: bool | None = None


class NotificationRecipientResponse(BaseModel):
    id: str
    name: str
    department: str
    channel: NotificationChannel
    destination: str
    enabled: bool
    created_at: datetime


class CalibrationRuleCreate(BaseModel):
    """False-positive calibration rule ('База ошибок камеры') tied to a normalized region [0..1]."""

    landmark: str = Field(..., min_length=2, max_length=240, description="Ориентир в кадре (столб, отбойник, карман).")
    legal_reason: str = Field(..., min_length=2, max_length=500, description="Причина законности по ПДД РК.")
    short_rule: str = Field(..., min_length=2, max_length=240, description="Короткое правило (до 20 слов).")
    polygon: list[NormalizedPoint] = Field(..., min_length=3, max_length=32)
    enabled: bool = True


class CalibrationRuleResponse(BaseModel):
    id: str
    camera_id: str
    landmark: str
    legal_reason: str
    short_rule: str
    polygon: list[NormalizedPoint]
    enabled: bool
    created_by: str | None = None
    created_at: datetime


class LiveVehicleTelemetry(BaseModel):
    track_id: int
    class_name: str
    confidence: float
    bbox: tuple[float, float, float, float]
    plate_number: str | None = None
    zone_id: str | None = None
    dwell_seconds: float | None = None
    stage: str | None = None
    parking_state: str | None = None
    pdd_is_violation: bool = False
    pdd_violation_type: str | None = None
    pdd_rule: str | None = None
    koap_article: str | None = None
    pdd_description: str | None = None
    pdd_auto_detected: bool = False
    legal_status_note: str | None = None
    suppressed_by_rule_id: str | None = None


class CameraTelemetryResponse(BaseModel):
    camera_id: str
    stream_online: bool
    status: str
    capture_fps: float = 0.0
    processing_fps: float = 0.0
    total_latency_ms: float = 0.0
    width: int = 0
    height: int = 0
    reconnect_count: int = 0
    device_active: str = "cpu"
    last_error: str | None = None
    vehicles: list[LiveVehicleTelemetry] = Field(default_factory=list)


# --- Detailed Analytics (Asia/Almaty) & Telegram ---


class PeriodCounts(BaseModel):
    total: int = 0
    detected: int = 0
    resolved: int = 0
    confirmed: int = 0


class CameraBreakdownItem(BaseModel):
    camera_id: str
    camera_name: str
    total: int
    detected: int
    resolved: int
    confirmed: int


class HourlyBreakdownItem(BaseModel):
    hour: int = Field(..., ge=0, le=23)
    count: int = Field(..., ge=0)


class DayPartBreakdownItem(BaseModel):
    key: str
    label: str
    count: int = Field(..., ge=0)


class RepeatOffenderItem(BaseModel):
    plate_number: str
    plate_compact: str
    total_incidents: int
    confirmed_count: int
    resolved_count: int
    cameras: list[str]
    last_seen_local: str


class DetailedAnalyticsResponse(BaseModel):
    timezone: str
    generated_at_local: str
    day: PeriodCounts
    week: PeriodCounts
    month: PeriodCounts
    filtered_period: PeriodCounts
    resolution_rate_percent: float
    unreadable_plate_count: int
    average_dwell_seconds: float
    by_camera: list[CameraBreakdownItem]
    by_hour: list[HourlyBreakdownItem]
    by_day_part: list[DayPartBreakdownItem]
    repeat_offenders: list[RepeatOffenderItem]
    formulas: dict[str, str]


class TelegramTestRequest(BaseModel):
    recipient_id: str | None = None
    include_sample_photo: bool = True


class TelegramDeliveryResponse(BaseModel):
    recipient_id: str
    destination: str
    status: str
    attempts: int = 0
    photo_attached: bool = False
    error: str | None = None


class TelegramStatusResponse(BaseModel):
    bot_token_configured: bool
    send_customer_photos_enabled: bool
    active_telegram_recipients: int
    display_timezone: str


class RtspProbeRequest(BaseModel):
    """Parameters for testing an RTSP/RTSPS camera stream without exposing credentials."""

    url: str | None = Field(default=None, max_length=1024)
    rtsp_username: str | None = Field(default=None, max_length=128)
    rtsp_password: str | None = Field(default=None, max_length=256)
    camera_id: str | None = Field(default=None, max_length=64)
    transport: Literal["tcp", "udp"] = "tcp"
    timeout_seconds: float = Field(default=6.0, ge=2.0, le=20.0)


class RtspProbeResponse(BaseModel):
    """Diagnostic result of probing an RTSP camera stream."""

    reachable: bool
    source_masked: str
    transport: str
    latency_ms: float
    width: int = 0
    height: int = 0
    fps: float = 0.0
    backend: str = "opencv-ffmpeg"
    snapshot_data_url: str | None = None
    message: str


__all__ = [
    "AlertItem",
    "AnalyticsBucket",
    "AnalyticsSummaryResponse",
    "AuthSessionResponse",
    "CameraCreateBody",
    "CameraPublicResponse",
    "CameraSettings",
    "CameraSettingsPatch",
    "CameraTelemetryResponse",
    "CameraUpdateBody",
    "EvidencePublicResponse",
    "EvidenceReviewStatus",
    "LiveVehicleTelemetry",
    "LoginRequest",
    "ManualReviewRequest",
    "NotificationChannel",
    "NotificationRecipientCreate",
    "NotificationRecipientResponse",
    "NotificationRecipientUpdate",
    "PaginatedResponse",
    "UserCreateRequest",
    "UserResponse",
    "UserRole",
    "UserUpdateRequest",
    "ViolationCardResponse",
    "ViolationJournalItem",
    "ZoneCreateUpdate",
    "ZonePublicResponse",
]
