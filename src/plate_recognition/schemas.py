"""Pydantic schemas for Plate Recognition detections, OCR, and persisted events."""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class RecognitionStatus(str, Enum):
    """Status of a plate recognition event."""

    RECOGNIZED = "Распознан"
    UNRECOGNIZED = "Номер не распознан"


class PlateBox(BaseModel):
    """Detected license plate bounding box in pixel coordinates (x1, y1, x2, y2)."""

    bbox: tuple[float, float, float, float]
    confidence: float = Field(..., ge=0.0, le=1.0)
    source: str = "plate_detector"


class OCRCandidate(BaseModel):
    """Single-frame OCR output before multi-frame aggregation."""

    raw_text: str
    normalized_text: str | None = None
    plate_format: str | None = None
    confidence: float = Field(..., ge=0.0, le=1.0)
    is_valid_kz: bool = False


class PlateRecognitionEvent(BaseModel):
    """Persisted plate recognition result linked to a tracked vehicle."""

    camera_id: str = Field(..., min_length=1)
    track_id: int | None = Field(default=None, ge=0)
    raw_ocr_text: str = Field(default="", description="Unmodified OCR string.")
    plate_number: str | None = Field(
        default=None,
        description="Normalized license plate number, or null if unrecognized.",
    )
    plate_format: str | None = Field(
        default=None,
        description="Matched Kazakhstan GRNZ format identifier (e.g. kz_individual_2012).",
    )
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    status: RecognitionStatus = Field(default=RecognitionStatus.UNRECOGNIZED)
    date: str = Field(..., description="UTC date YYYY-MM-DD.")
    time: str = Field(..., description="UTC time HH:MM:SS.")
    timestamp: datetime = Field(..., description="Full UTC timestamp.")
    frame_path: str | None = Field(default=None, description="Path to saved frame/crop image.")
    plate_bbox: tuple[float, float, float, float] | None = None
    votes_used: int = Field(default=1, ge=0)
    detector_backend: str = "open-image-models"
