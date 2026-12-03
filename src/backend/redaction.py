"""Redaction utilities ensuring RTSP addresses, camera passwords, and internal paths never leak via API."""

from __future__ import annotations

from pathlib import PurePath
from urllib.parse import urlsplit, urlunsplit


def redact_camera_source(source: str, has_separate_password: bool = False) -> tuple[str, bool]:
    """Return (public_display_source, has_credentials) without RTSP addresses, passwords, or host paths.

    - RTSP / RTSPS / HTTP camera streams are masked to `<scheme>://[скрыто]` so neither internal
      camera IP/port/path nor embedded credentials are exposed to external users.
    - Webcam indices (`0`, `1`) become `webcam:0`.
    - Local video files (`C:\\secret\\videos\\clip.mp4`) become `media://clip.mp4`.
    """
    raw = str(source).strip()
    if raw.isdigit():
        return f"webcam:{raw}", has_separate_password

    lower = raw.lower()
    if lower.startswith(("rtsp://", "rtsps://", "http://", "https://")):
        parts = urlsplit(raw)
        has_creds = bool(parts.username or parts.password) or has_separate_password
        return f"{parts.scheme.lower()}://[скрыто]", has_creds

    basename = PurePath(raw.replace("\\", "/")).name or "video_source"
    return f"media://{basename}", has_separate_password


def inject_rtsp_credentials(
    source: str,
    username: str | None,
    password: str | None,
) -> str:
    """Build internal connection URI with RTSP credentials for VideoEngine use only."""
    if not username and not password:
        return source
    if not source.lower().startswith(("rtsp://", "rtsps://")):
        return source
    parts = urlsplit(source)
    if parts.username or parts.password:
        return source
    host_port = parts.hostname or ""
    if parts.port:
        host_port = f"{host_port}:{parts.port}"
    user_part = username or ""
    pass_part = f":{password}" if password else ""
    netloc = f"{user_part}{pass_part}@{host_port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
