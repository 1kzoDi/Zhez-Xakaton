"""Configuration for the independent Plate Recognition module."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class PlateRecognitionConfig(BaseSettings):
    """Runtime settings for license plate detection, preprocessing, OCR, and voting."""

    model_config = SettingsConfigDict(
        env_prefix="PR_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Plate detector (ankandrew/open-image-models, MIT License for code and weights)
    detector_model: str = Field(
        default="yolo-v9-t-384-license-plate-end2end",
        description="Verified MIT-licensed ONNX license plate detector from open-image-models.",
    )
    detector_conf_threshold: float = Field(default=0.35, ge=0.05, le=0.99)
    detector_providers: list[str] = Field(
        default_factory=lambda: ["CPUExecutionProvider"],
        description="ONNX Runtime providers for plate detection (CPU by default for stability).",
    )
    allow_vehicle_crop_fallback: bool = Field(
        default=False,
        description="If True, fall back to running OCR on the full vehicle crop when no plate box is detected.",
    )

    # PaddleOCR (Apache-2.0, CPU mode by default to avoid GPU dependency conflicts)
    ocr_device: Literal["cpu", "gpu"] = "cpu"
    ocr_lang: str = "en"
    min_ocr_confidence: float = Field(
        default=0.60,
        ge=0.05,
        le=0.99,
        description="Minimum OCR confidence; below this threshold characters are not guessed.",
    )

    # Image preprocessing
    crop_padding_ratio: float = Field(default=0.08, ge=0.0, le=0.5)
    min_plate_height: int = Field(default=48, ge=16, le=256)
    max_plate_height: int = Field(default=160, ge=48, le=512)
    enable_contrast_enhancement: bool = True
    clahe_clip_limit: float = Field(default=2.0, ge=0.5, le=10.0)
    enable_deskew: bool = True
    max_deskew_angle_deg: float = Field(default=20.0, ge=1.0, le=45.0)

    # Multi-frame voting & OCR throttling
    ocr_frame_interval: int = Field(
        default=5,
        ge=1,
        le=300,
        description="Run OCR at most once every N frames per track_id.",
    )
    min_votes_for_consensus: int = Field(default=2, ge=1, le=20)
    max_history_per_track: int = Field(default=15, ge=1, le=100)
    early_lock_confidence: float = Field(default=0.95, ge=0.5, le=1.0)

    # Storage
    storage_dir: Path = Path("data/plate_events")
    save_frames: bool = True
