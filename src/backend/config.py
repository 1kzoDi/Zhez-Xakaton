"""Configuration settings for the Yellow Line Guard FastAPI + SQLite backend."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class BackendSettings(BaseSettings):
    """Runtime settings for SQLite database, sessions, rate limiting, SPA static build, and Telegram."""

    model_config = SettingsConfigDict(
        env_prefix="YLG_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Database, internal evidence store, recordings folder, models & compiled frontend SPA directory
    database_path: Path = Field(default=Path("data/ylg.sqlite3"))
    evidence_dir: Path = Field(default=Path("data/evidence_store"))
    recordings_dir: Path = Field(default=Path("recordings"))
    auto_import_recordings: bool = Field(
        default=False,
        description="Automatically register video files placed into `recordings_dir` and start streams.",
    )
    models_dir: Path = Field(default=Path("models"))
    yolox_variant: str = Field(default="yolox_s")
    frontend_dist_dir: Path = Field(default=Path("frontend/dist"))

    # Session & cookie security
    session_cookie_name: str = "ylg_session"
    session_ttl_minutes: int = Field(default=10080, ge=5, le=43200)
    cookie_secure: bool = Field(
        default=False,
        description="Set True behind HTTPS; also auto-enabled per request when X-Forwarded-Proto=https.",
    )
    cookie_samesite: str = Field(default="lax", pattern=r"^(lax|strict|none)$")

    # Password hashing (PBKDF2-HMAC-SHA256 per OWASP recommendations)
    pbkdf2_iterations: int = Field(default=600_000, ge=100_000, le=2_000_000)

    # Login brute-force protection
    login_max_attempts: int = Field(default=5, ge=2, le=50)
    login_window_seconds: int = Field(default=300, ge=10, le=3600)
    login_lockout_seconds: int = Field(default=300, ge=10, le=3600)

    # Bootstrap admin (optional; created on startup only if users table is empty and password is set)
    bootstrap_admin_username: str = "admin"
    bootstrap_admin_password: str | None = None

    # MJPEG streaming, inference stride & live OCR pipeline hook
    mjpeg_max_fps: float = Field(default=30.0, ge=1.0, le=60.0)
    mjpeg_quality: int = Field(default=72, ge=10, le=100)
    detect_every_n_frames: int = Field(
        default=1,
        ge=1,
        le=10,
        description="Run YOLOX detector every Nth frame and Kalman-predict intermediate frames.",
    )
    enable_live_plate_ocr: bool = Field(
        default=True,
        description="Run PlateRecognitionService automatically on tracked vehicles in live video streams.",
    )
    async_plate_ocr: bool = Field(
        default=True,
        description="Execute live PaddleOCR in a dedicated background thread with drop-oldest queue.",
    )
    ocr_min_interval_seconds: float = Field(
        default=0.75,
        ge=0.0,
        le=30.0,
        description="Minimum interval between background OCR passes for the same track_id.",
    )

    # CORS origins for development SPA (single-port 8000 production is same-origin)
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"],
    )

    # Display / reporting timezone
    display_timezone: str = Field(default="Asia/Almaty")

    # Public base URL of the app used to build protected card links in notifications
    public_base_url: str = Field(default="http://localhost:8000")

    # Telegram Bot API (token is read ONLY from environment variable YLG_TELEGRAM_BOT_TOKEN)
    telegram_bot_token: SecretStr | None = Field(default=None)
    telegram_api_base: str = Field(default="https://api.telegram.org")
    telegram_send_photos: bool = Field(
        default=False,
        description=(
            "Attach real customer camera frames to Telegram messages. Keep False until written "
            "permission to transfer camera footage via an external channel has been obtained."
        ),
    )
    telegram_instant_pdd_photo_alerts: bool = Field(
        default=False,
        description="Immediately dispatch annotated violation photo alerts to Telegram on live PDD RK AI detections.",
    )
    telegram_instant_alert_cooldown_seconds: float = Field(default=30.0, ge=5.0, le=3600.0)
    telegram_max_attempts: int = Field(default=3, ge=1, le=10)
    telegram_retry_base_delay: float = Field(default=1.0, ge=0.0, le=60.0)
    telegram_retry_max_delay: float = Field(default=30.0, ge=0.0, le=300.0)
    telegram_timeout_seconds: float = Field(default=10.0, ge=1.0, le=120.0)

    @model_validator(mode="after")
    def _forbid_evidence_or_db_in_static_dir(self) -> BackendSettings:
        dist_resolved = self.frontend_dist_dir.resolve()
        ev_resolved = self.evidence_dir.resolve()
        if ev_resolved == dist_resolved or ev_resolved.is_relative_to(dist_resolved):
            raise ValueError(
                "Security violation: evidence_dir must NEVER be placed inside public frontend_dist_dir."
            )
        if str(self.database_path) != ":memory:":
            db_resolved = self.database_path.resolve()
            if db_resolved == dist_resolved or db_resolved.is_relative_to(dist_resolved):
                raise ValueError(
                    "Security violation: database_path must NEVER be placed inside public frontend_dist_dir."
                )
        return self
