"""Yellow Line Guard Violation Engine package."""

from violation_engine.api import create_violation_app, create_violation_router
from violation_engine.clock import ClockProtocol, MP4VideoClock, SystemClock, VirtualClock
from violation_engine.engine import MANUAL_REVIEW_PLATE_REASON, ViolationEngine
from violation_engine.geometry import (
    compute_anchor_point,
    is_vehicle_in_zone,
    normalized_distance,
    point_in_polygon,
)
from violation_engine.models import (
    AnchorMethod,
    Camera,
    CameraCreateRequest,
    CameraSettings,
    CameraSettingsPatch,
    Evidence,
    NormalizedPoint,
    NotificationStatus,
    NotificationTask,
    SourceKind,
    VehicleObservation,
    Violation,
    ViolationCard,
    ViolationStatus,
    Zone,
    ZoneCreateUpdate,
)
from violation_engine.motion import StationaryTracker
from violation_engine.storage import ViolationStore

__version__ = "0.1.0"

__all__ = [
    "AnchorMethod",
    "Camera",
    "CameraCreateRequest",
    "CameraSettings",
    "CameraSettingsPatch",
    "ClockProtocol",
    "Evidence",
    "MANUAL_REVIEW_PLATE_REASON",
    "MP4VideoClock",
    "NormalizedPoint",
    "NotificationStatus",
    "NotificationTask",
    "SourceKind",
    "StationaryTracker",
    "SystemClock",
    "VehicleObservation",
    "Violation",
    "ViolationCard",
    "ViolationEngine",
    "ViolationStatus",
    "ViolationStore",
    "VirtualClock",
    "Zone",
    "ZoneCreateUpdate",
    "compute_anchor_point",
    "create_violation_app",
    "create_violation_router",
    "is_vehicle_in_zone",
    "normalized_distance",
    "point_in_polygon",
]
