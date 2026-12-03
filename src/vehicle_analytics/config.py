"""Application configuration via environment variables."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for Video Engine and Vehicle Detection."""

    model_config = SettingsConfigDict(
        env_prefix="VA_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Security for protected MJPEG and management endpoints
    api_token: str = Field(
        default="change-me-in-production",
        description="Bearer / X-API-Key token required to access protected endpoints.",
    )
    allow_query_token: bool = Field(
        default=False,
        description="Allow ?token=... query parameter on MJPEG endpoint (disabled by default).",
    )

    # Model & inference settings
    yolox_variant: Literal["yolox_nano", "yolox_tiny", "yolox_s", "yolox_m", "yolox_l", "yolox_x"] = "yolox_s"
    models_dir: Path = Path("models")
    device: Literal["auto", "cuda", "cpu"] = "auto"
    confidence_threshold: float = Field(default=0.35, ge=0.01, le=0.99)
    nms_threshold: float = Field(default=0.45, ge=0.05, le=0.99)

    # ByteTrack settings
    track_high_thresh: float = Field(default=0.5, ge=0.05, le=0.99)
    track_low_thresh: float = Field(default=0.1, ge=0.01, le=0.99)
    track_new_thresh: float = Field(default=0.6, ge=0.05, le=0.99)
    track_buffer: int = Field(default=30, ge=1, le=300)
    track_match_thresh: float = Field(default=0.8, ge=0.1, le=0.99)

    # Video Engine / reconnect settings
    reconnect_delay_initial: float = Field(default=1.0, ge=0.1, le=60.0)
    reconnect_delay_max: float = Field(default=15.0, ge=0.5, le=300.0)
    max_reconnect_attempts: int = Field(
        default=0,
        ge=0,
        description="0 means unlimited reconnect attempts for live sources.",
    )
    mjpeg_quality: int = Field(default=72, ge=10, le=100)
    mjpeg_max_fps: float = Field(default=30.0, ge=1.0, le=60.0)
    detect_every_n_frames: int = Field(default=1, ge=1, le=10)


def get_settings() -> Settings:
    """Return a fresh Settings instance."""
    return Settings()
