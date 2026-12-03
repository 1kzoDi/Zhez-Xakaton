"""Authentication helpers for protected MJPEG and camera management endpoints."""

from __future__ import annotations

import secrets

from fastapi import Depends, Header, HTTPException, Query, Request, status

from vehicle_analytics.config import Settings


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def verify_stream_auth(
    settings: Settings = Depends(get_app_settings),
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    token: str | None = Query(default=None),
) -> str:
    """Validate Bearer token or X-API-Key (and optional query token if enabled)."""
    candidate: str | None = None

    if authorization and authorization.lower().startswith("bearer "):
        candidate = authorization[7:].strip()
    elif x_api_key:
        candidate = x_api_key.strip()
    elif settings.allow_query_token and token:
        candidate = token.strip()

    if not candidate or not secrets.compare_digest(candidate, settings.api_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing authentication credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return candidate
