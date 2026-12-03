"""Authentication and Role-Based Access Control (RBAC) FastAPI dependencies."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, HTTPException, Request, Security, status
from fastapi.security import OAuth2PasswordBearer

from backend.config import BackendSettings
from backend.database import SQLiteDatabase
from backend.schemas import UserResponse, UserRole
from backend.security import hash_session_token

oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl="/api/v1/auth/token",
    auto_error=False,
    description="Session bearer token obtained from `/api/v1/auth/login` or `/api/v1/auth/token`.",
)


def get_settings(request: Request) -> BackendSettings:
    return request.app.state.settings


def get_db(request: Request) -> SQLiteDatabase:
    return request.app.state.db


def extract_raw_session_token(
    request: Request,
    bearer_token: str | None = Security(oauth2_scheme),
) -> str | None:
    """Extract raw session token from Authorization Bearer header or HttpOnly session cookie."""
    if bearer_token:
        return bearer_token.strip()
    cookie_name = request.app.state.settings.session_cookie_name
    cookie_val = request.cookies.get(cookie_name)
    if cookie_val:
        return cookie_val.strip()
    return None


def get_current_user(
    raw_token: str | None = Depends(extract_raw_session_token),
    db: SQLiteDatabase = Depends(get_db),
) -> UserResponse:
    """Authenticate current session token against SQLite and verify user is active."""
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token_hash = hash_session_token(raw_token)
    user = db.get_session_user(token_hash)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid, expired, or revoked session.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def require_roles(*allowed_roles: UserRole) -> Callable[[UserResponse], UserResponse]:
    """Server-side RBAC dependency factory restricting endpoint access to allowed roles."""
    allowed_set = frozenset(allowed_roles)

    def _checker(user: UserResponse = Depends(get_current_user)) -> UserResponse:
        if user.role not in allowed_set:
            roles_str = ", ".join(r.value for r in allowed_roles)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient permissions. Required role(s): {roles_str}.",
            )
        return user

    return _checker
