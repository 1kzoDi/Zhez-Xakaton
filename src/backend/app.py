"""Full FastAPI + SQLite application for Yellow Line Guard with 3-role RBAC and OpenAPI docs."""

from __future__ import annotations

import asyncio
import base64
import os
import threading
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import cv2
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.security import OAuth2PasswordRequestForm
from fastapi.staticfiles import StaticFiles

from backend import __version__
from backend.analytics import compute_detailed_analytics
from backend.config import BackendSettings
from backend.database import SQLiteDatabase
from backend.deps import (
    extract_raw_session_token,
    get_current_user,
    get_db,
    get_settings,
    require_roles,
)
from backend.excel_export import build_period_excel_report, build_violation_card_excel
from backend.health import build_health_report
from backend.redaction import inject_rtsp_credentials, redact_camera_source
from backend.schemas import (
    AlertItem,
    AnalyticsSummaryResponse,
    AuthSessionResponse,
    CameraCreateBody,
    CameraPublicResponse,
    CameraSettings,
    CameraSettingsPatch,
    CameraTelemetryResponse,
    CameraUpdateBody,
    CalibrationRuleCreate,
    CalibrationRuleResponse,
    DetailedAnalyticsResponse,
    EvidenceReviewStatus,
    LiveVehicleTelemetry,
    LoginRequest,
    ManualReviewRequest,
    NotificationChannel,
    NotificationRecipientCreate,
    NotificationRecipientResponse,
    NotificationRecipientUpdate,
    PaginatedResponse,
    RtspProbeRequest,
    RtspProbeResponse,
    TelegramDeliveryResponse,
    TelegramStatusResponse,
    TelegramTestRequest,
    UserCreateRequest,
    UserResponse,
    UserRole,
    UserUpdateRequest,
    ViolationCardResponse,
    ViolationJournalItem,
    ZoneCreateUpdate,
    ZonePublicResponse,
)
from backend.security import (
    LoginRateLimiter,
    generate_session_token,
    hash_password,
    hash_session_token,
    verify_password,
)
from backend.services import YellowLineCoordinator
from backend.telegram_notifier import TelegramNotifier
from plate_recognition.normalizer import clean_plate_text, normalize_kz_plate
from plate_recognition.service import PlateRecognitionService
from vehicle_analytics.pipeline import DetectorProtocol
from violation_engine.clock import ClockProtocol
from violation_engine.models import ViolationStatus

OPENAPI_DESCRIPTION = """
## Yellow Line Guard — Backend REST API

Система видеофиксации остановки/стоянки на жёлтой линии с разделением статуса автоматического обнаружения (`violation_status`) и статуса ручной проверки доказательств (`review_status`). **Автоматическая выписка штрафов не производится.**

### Ролевая модель (RBAC)
- **`ADMIN`** — управление пользователями, CRUD камер, CRUD полигональных зон запрета, настройка порога обнаружения (`detection_stationary_seconds`) и времени устранения (`confirmation_grace_seconds`), а также доступ ко всем журналам и потокам.
- **`OPERATOR`** — просмотр камер и защищённых MJPEG-видеопотоков, журнала нарушений, поиск по ГРНЗ, фильтрация, аналитика и оповещения (только чтение настроек и камер; инспекторская верификация карточек запрещена).
- **`INSPECTOR`** — просмотр и ручная проверка карточек зафиксированных нарушений (`VERIFIED` / `REJECTED`) с двумя доказательными кадрами и корректировкой нечитаемых ГРНЗ (управление камерами/настройками/пользователями запрещено).

### Безопасность
- Пароли пользователей хешируются через `PBKDF2-HMAC-SHA256` со случайной криптографической солью.
- Сессионные токены хранятся в SQLite в виде `SHA-256` дайджеста и передаются через `HttpOnly`, `SameSite` cookie или `Authorization: Bearer`.
- Ограничение попыток входа (`429 Too Many Requests` с заголовком `Retry-After`).
- Пароли RTSP-камер и внутренние файловые пути сервера никогда не возвращаются в ответах API; доказательные кадры отдаются только через защищённый маршрут `/api/v1/evidence/{evidence_id}/image`.
"""

OPENAPI_TAGS = [
    {"name": "system", "description": "Проверка состояния сервиса."},
    {"name": "auth", "description": "Аутентификация по логину и паролю, управление сессией и ограничение попыток входа."},
    {"name": "users", "description": "Управление пользователями и ролями (только `ADMIN`)."},
    {"name": "cameras", "description": "CRUD камер со скрытием паролей и внутренних путей (`ADMIN` — запись, `OPERATOR` — просмотр)."},
    {"name": "zones", "description": "CRUD нормализованных `[0..1]` полигональных зон запрета (`ADMIN` — запись, `OPERATOR` — просмотр)."},
    {"name": "settings", "description": "Настройка порога обнаружения и времени на устранение (`ADMIN` — запись, `OPERATOR` — просмотр)."},
    {"name": "streams", "description": "Защищённые MJPEG-видеопотоки (`ADMIN`, `OPERATOR`)."},
    {"name": "violations", "description": "Журнал нарушений, поиск по ГРНЗ, фильтрация, пагинация, карточки с двумя кадрами и ручная проверка (`ADMIN`, `OPERATOR`, `INSPECTOR`; верификация — `INSPECTOR`, `ADMIN`)."},
    {"name": "evidence", "description": "Защищённая выдача доказательных кадров без раскрытия путей хранения (`ADMIN`, `OPERATOR`, `INSPECTOR`)."},
    {"name": "analytics", "description": "Сводная и детальная аналитика (`Asia/Almaty`), повторные нарушители и оповещения (`ADMIN`, `OPERATOR`)."},
    {"name": "export", "description": "Защищённый экспорт Excel-отчётов и карточек нарушений с кадрами (`OpenPyXL`, защита от формул)."},
    {"name": "telegram", "description": "Настройка, статус и тестовая отправка Telegram Bot API уведомлений."},
]


def create_backend_app(
    settings: BackendSettings | None = None,
    clock: ClockProtocol | None = None,
    detector: DetectorProtocol | None = None,
    telegram_notifier: TelegramNotifier | None = None,
    plate_service: PlateRecognitionService | None = None,
) -> FastAPI:
    """Create and wire the Yellow Line Guard FastAPI + SQLite backend."""
    cfg = settings or BackendSettings()
    db = SQLiteDatabase(cfg.database_path)
    rate_limiter = LoginRateLimiter(
        max_attempts=cfg.login_max_attempts,
        window_seconds=cfg.login_window_seconds,
        lockout_seconds=cfg.login_lockout_seconds,
    )
    coordinator = YellowLineCoordinator(
        settings=cfg,
        db=db,
        clock=clock,
        detector=detector,
        telegram_notifier=telegram_notifier,
        plate_service=plate_service,
    )

    if cfg.bootstrap_admin_password and db.count_users() == 0:
        db.create_user(
            username=cfg.bootstrap_admin_username,
            full_name="System Administrator",
            password_hash=hash_password(cfg.bootstrap_admin_password, cfg.pbkdf2_iterations),
            role=UserRole.ADMIN,
            is_active=True,
        )

    started_monotonic = time.monotonic()

    def _is_temp_test_db(path_val: Path) -> bool:
        low = str(path_val).lower()
        return any(k in low for k in ("pytest", "temp", "tmp", ":memory:"))

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = cfg
        app.state.db = db
        app.state.rate_limiter = rate_limiter
        app.state.coordinator = coordinator
        if cfg.auto_import_recordings and not _is_temp_test_db(cfg.database_path):
            coordinator.sync_recordings_folder(auto_start=True)
        elif not _is_temp_test_db(cfg.database_path):
            coordinator.start_all_enabled_streams()
        try:
            yield
        finally:
            coordinator.shutdown()

    app = FastAPI(
        title="Yellow Line Guard — Backend API",
        version=__version__,
        description=OPENAPI_DESCRIPTION,
        openapi_tags=OPENAPI_TAGS,
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def _security_headers_middleware(request: Request, call_next):
        path = request.url.path
        if path.startswith("/api/v1/") and path != "/api/v1/health":
            coordinator.mark_ui_active()
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return resp

    app.state.settings = cfg
    app.state.db = db
    app.state.rate_limiter = rate_limiter
    app.state.coordinator = coordinator
    rtsp_env_lock = threading.Lock()

    def get_coordinator(request: Request) -> YellowLineCoordinator:
        return request.app.state.coordinator

    def _client_ip(request: Request) -> str:
        return request.client.host if request.client else "unknown"

    def _perform_login(
        username: str,
        password: str,
        request: Request,
        response: Response,
    ) -> AuthSessionResponse:
        ip = _client_ip(request)
        allowed, retry_after = rate_limiter.check_allowed(ip, username)
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed login attempts. Try again later.",
                headers={"Retry-After": str(retry_after)},
            )

        record = db.get_user_auth_record(username)
        if record is None:
            # Dummy verification to equalize timing against username enumeration
            verify_password(password, "pbkdf2_sha256$600000$AAAAAAAAAAAAAAAAAAAAAA==$AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")
            rate_limiter.record_failure(ip, username)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid username or password.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        user, pw_hash = record
        if not user.is_active or not verify_password(password, pw_hash):
            rate_limiter.record_failure(ip, username)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid username or password.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        rate_limiter.record_success(ip, username)
        raw_token, token_hash = generate_session_token()
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=cfg.session_ttl_minutes)
        db.create_session(
            token_hash=token_hash,
            user_id=user.id,
            expires_at=expires_at,
            client_ip=ip,
            user_agent=request.headers.get("user-agent"),
        )
        db.log_audit(user.id, user.username, "auth.login", "user", user.id, {"ip": ip})

        forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
        is_https = cfg.cookie_secure or request.url.scheme == "https" or forwarded_proto == "https"

        response.set_cookie(
            key=cfg.session_cookie_name,
            value=raw_token,
            max_age=cfg.session_ttl_minutes * 60,
            httponly=True,
            secure=is_https,
            samesite=cfg.cookie_samesite,  # type: ignore[arg-type]
            path="/",
        )
        return AuthSessionResponse(
            access_token=raw_token,
            expires_at=expires_at,
            user=user,
        )

    # =========================================================================
    # SYSTEM & AUTH
    # =========================================================================

    @app.get(
        "/api/v1/health",
        tags=["system"],
        summary="Комплексная проверка состояния backend, БД, GPU, моделей и видеоисточников",
    )
    def health(
        db_dep: SQLiteDatabase = Depends(get_db),
        cfg_dep: BackendSettings = Depends(get_settings),
        coord: YellowLineCoordinator = Depends(get_coordinator),
    ) -> dict[str, object]:
        return build_health_report(
            settings=cfg_dep,
            db=db_dep,
            coord=coord,
            started_monotonic=started_monotonic,
            detailed=False,
        )

    @app.get(
        "/api/v1/health/detailed",
        tags=["system"],
        summary="Расширенная диагностика узлов, провайдеров GPU и потоков (ADMIN, OPERATOR)",
    )
    def health_detailed(
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
        cfg_dep: BackendSettings = Depends(get_settings),
        coord: YellowLineCoordinator = Depends(get_coordinator),
    ) -> dict[str, object]:
        return build_health_report(
            settings=cfg_dep,
            db=db_dep,
            coord=coord,
            started_monotonic=started_monotonic,
            detailed=True,
        )

    @app.post(
        "/api/v1/auth/login",
        response_model=AuthSessionResponse,
        tags=["auth"],
        summary="Вход по логину и паролю (JSON + HttpOnly cookie)",
        responses={401: {"description": "Неверный логин или пароль"}, 429: {"description": "Превышен лимит попыток входа"}},
    )
    def login_json(
        payload: LoginRequest,
        request: Request,
        response: Response,
    ) -> AuthSessionResponse:
        return _perform_login(payload.username, payload.password, request, response)

    @app.post(
        "/api/v1/auth/token",
        response_model=AuthSessionResponse,
        tags=["auth"],
        summary="OAuth2 вход для Swagger Authorize",
        responses={401: {"description": "Неверный логин или пароль"}, 429: {"description": "Превышен лимит попыток входа"}},
    )
    def login_oauth2_form(
        request: Request,
        response: Response,
        form_data: OAuth2PasswordRequestForm = Depends(),
    ) -> AuthSessionResponse:
        return _perform_login(form_data.username, form_data.password, request, response)

    @app.post(
        "/api/v1/auth/logout",
        status_code=status.HTTP_204_NO_CONTENT,
        tags=["auth"],
        summary="Завершение текущей сессии",
    )
    def logout(
        response: Response,
        raw_token: str | None = Depends(extract_raw_session_token),
        user: UserResponse = Depends(get_current_user),
        db_dep: SQLiteDatabase = Depends(get_db),
        cfg_dep: BackendSettings = Depends(get_settings),
    ) -> None:
        if raw_token:
            db_dep.revoke_session(hash_session_token(raw_token))
        db_dep.log_audit(user.id, user.username, "auth.logout", "user", user.id)
        response.delete_cookie(key=cfg_dep.session_cookie_name, path="/")

    @app.get(
        "/api/v1/auth/me",
        response_model=UserResponse,
        tags=["auth"],
        summary="Профиль текущего авторизованного пользователя",
    )
    def get_me(user: UserResponse = Depends(get_current_user)) -> UserResponse:
        return user

    # =========================================================================
    # USERS MANAGEMENT (ADMIN ONLY)
    # =========================================================================

    @app.get(
        "/api/v1/users",
        response_model=list[UserResponse],
        tags=["users"],
        summary="Список пользователей (только ADMIN)",
    )
    def list_users(
        _: UserResponse = Depends(require_roles(UserRole.ADMIN)),
        db_dep: SQLiteDatabase = Depends(get_db),
    ) -> list[UserResponse]:
        return db_dep.list_users()

    @app.post(
        "/api/v1/users",
        response_model=UserResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["users"],
        summary="Создание пользователя с ролью ADMIN / OPERATOR / INSPECTOR (только ADMIN)",
    )
    def create_user(
        payload: UserCreateRequest,
        admin: UserResponse = Depends(require_roles(UserRole.ADMIN)),
        db_dep: SQLiteDatabase = Depends(get_db),
        cfg_dep: BackendSettings = Depends(get_settings),
    ) -> UserResponse:
        try:
            created = db_dep.create_user(
                username=payload.username,
                full_name=payload.full_name,
                password_hash=hash_password(payload.password, cfg_dep.pbkdf2_iterations),
                role=payload.role,
                is_active=payload.is_active,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

        db_dep.log_audit(
            admin.id,
            admin.username,
            "user.create",
            "user",
            created.id,
            {"username": created.username, "role": created.role.value},
        )
        return created

    @app.get(
        "/api/v1/users/{user_id}",
        response_model=UserResponse,
        tags=["users"],
        summary="Получение профиля пользователя по ID (только ADMIN)",
    )
    def get_user(
        user_id: str,
        _: UserResponse = Depends(require_roles(UserRole.ADMIN)),
        db_dep: SQLiteDatabase = Depends(get_db),
    ) -> UserResponse:
        u = db_dep.get_user(user_id)
        if u is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
        return u

    @app.patch(
        "/api/v1/users/{user_id}",
        response_model=UserResponse,
        tags=["users"],
        summary="Изменение роли, активности или пароля пользователя (только ADMIN)",
    )
    def update_user(
        user_id: str,
        payload: UserUpdateRequest,
        admin: UserResponse = Depends(require_roles(UserRole.ADMIN)),
        db_dep: SQLiteDatabase = Depends(get_db),
        cfg_dep: BackendSettings = Depends(get_settings),
    ) -> UserResponse:
        pw_hash = (
            hash_password(payload.password, cfg_dep.pbkdf2_iterations)
            if payload.password is not None
            else None
        )
        updated = db_dep.update_user(
            user_id=user_id,
            full_name=payload.full_name,
            role=payload.role,
            is_active=payload.is_active,
            password_hash=pw_hash,
        )
        if updated is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
        db_dep.log_audit(
            admin.id,
            admin.username,
            "user.update",
            "user",
            user_id,
            {"role": updated.role.value, "is_active": updated.is_active},
        )
        return updated

    # =========================================================================
    # CAMERAS CRUD (Write: ADMIN | Read: ADMIN, OPERATOR)
    # =========================================================================

    @app.get(
        "/api/v1/cameras",
        response_model=list[CameraPublicResponse],
        tags=["cameras"],
        summary="Список камер со скрытыми учётными данными и путями (ADMIN, OPERATOR)",
    )
    def list_cameras(
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
        cfg_dep: BackendSettings = Depends(get_settings),
        coord: YellowLineCoordinator = Depends(get_coordinator),
    ) -> list[CameraPublicResponse]:
        if cfg_dep.auto_import_recordings and not _is_temp_test_db(cfg_dep.database_path):
            coord.sync_recordings_folder(auto_start=True)
        return db_dep.list_cameras_public()

    @app.post(
        "/api/v1/cameras/sync-recordings",
        response_model=list[CameraPublicResponse],
        tags=["cameras"],
        summary="Автоматически подключить все видеофайлы из папки recordings/ и запустить потоки",
    )
    def sync_recordings_endpoint(
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
        coord: YellowLineCoordinator = Depends(get_coordinator),
    ) -> list[CameraPublicResponse]:
        coord.sync_recordings_folder(auto_start=True)
        return db_dep.list_cameras_public()

    @app.post(
        "/api/v1/cameras",
        response_model=CameraPublicResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["cameras"],
        summary="Добавление камеры (только ADMIN)",
    )
    def create_camera(
        payload: CameraCreateBody,
        admin: UserResponse = Depends(require_roles(UserRole.ADMIN)),
        db_dep: SQLiteDatabase = Depends(get_db),
        coord: YellowLineCoordinator = Depends(get_coordinator),
    ) -> CameraPublicResponse:
        try:
            cam = db_dep.create_camera(
                camera_id=payload.id,
                name=payload.name,
                raw_source=payload.source,
                rtsp_username=payload.rtsp_username,
                rtsp_password=payload.rtsp_password,
                source_kind=payload.source_kind,
                enabled=payload.enabled,
                settings=payload.settings,
                zones=payload.zones,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

        coord.sync_camera(cam.id)
        if payload.start_stream and payload.enabled:
            coord.start_camera_stream(cam.id)

        db_dep.log_audit(admin.id, admin.username, "camera.create", "camera", cam.id, {"name": cam.name})
        return cam

    @app.get(
        "/api/v1/cameras/{camera_id}",
        response_model=CameraPublicResponse,
        tags=["cameras"],
        summary="Детали камеры (ADMIN, OPERATOR)",
    )
    def get_camera(
        camera_id: str,
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
    ) -> CameraPublicResponse:
        cam = db_dep.get_camera_public(camera_id)
        if cam is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")
        return cam

    @app.patch(
        "/api/v1/cameras/{camera_id}",
        response_model=CameraPublicResponse,
        tags=["cameras"],
        summary="Обновление параметров камеры (только ADMIN)",
    )
    def update_camera(
        camera_id: str,
        payload: CameraUpdateBody,
        admin: UserResponse = Depends(require_roles(UserRole.ADMIN)),
        db_dep: SQLiteDatabase = Depends(get_db),
        coord: YellowLineCoordinator = Depends(get_coordinator),
    ) -> CameraPublicResponse:
        cam = db_dep.update_camera(
            camera_id=camera_id,
            name=payload.name,
            raw_source=payload.source,
            rtsp_username=payload.rtsp_username,
            rtsp_password=payload.rtsp_password,
            source_kind=payload.source_kind,
            enabled=payload.enabled,
        )
        if cam is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")
        coord.sync_camera(camera_id)
        db_dep.log_audit(admin.id, admin.username, "camera.update", "camera", camera_id)
        return cam

    @app.delete(
        "/api/v1/cameras/{camera_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        tags=["cameras"],
        summary="Удаление камеры и остановка потока (только ADMIN)",
    )
    def delete_camera(
        camera_id: str,
        admin: UserResponse = Depends(require_roles(UserRole.ADMIN)),
        db_dep: SQLiteDatabase = Depends(get_db),
        coord: YellowLineCoordinator = Depends(get_coordinator),
    ) -> None:
        if not db_dep.delete_camera(camera_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")
        coord.sync_camera(camera_id)
        db_dep.log_audit(admin.id, admin.username, "camera.delete", "camera", camera_id)

    # =========================================================================
    # ZONES CRUD (Write: ADMIN | Read: ADMIN, OPERATOR)
    # =========================================================================

    @app.get(
        "/api/v1/cameras/{camera_id}/zones",
        response_model=list[ZonePublicResponse],
        tags=["zones"],
        summary="Список полигональных зон запрета камеры (ADMIN, OPERATOR)",
    )
    def list_zones(
        camera_id: str,
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
    ) -> list[ZonePublicResponse]:
        zones = db_dep.list_zones(camera_id)
        if zones is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")
        return zones

    @app.post(
        "/api/v1/cameras/{camera_id}/zones",
        response_model=ZonePublicResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["zones"],
        summary="Создание полигональной зоны запрета в координатах [0..1] (только ADMIN)",
    )
    def create_zone(
        camera_id: str,
        payload: ZoneCreateUpdate,
        admin: UserResponse = Depends(require_roles(UserRole.ADMIN)),
        db_dep: SQLiteDatabase = Depends(get_db),
        coord: YellowLineCoordinator = Depends(get_coordinator),
    ) -> ZonePublicResponse:
        try:
            zone = db_dep.create_zone(camera_id, payload)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        if zone is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")
        coord.sync_camera(camera_id)
        db_dep.log_audit(admin.id, admin.username, "zone.create", "zone", zone.id, {"camera_id": camera_id})
        return zone

    @app.get(
        "/api/v1/cameras/{camera_id}/zones/{zone_id}",
        response_model=ZonePublicResponse,
        tags=["zones"],
        summary="Получение зоны по ID (ADMIN, OPERATOR)",
    )
    def get_zone(
        camera_id: str,
        zone_id: str,
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
    ) -> ZonePublicResponse:
        zone = db_dep.get_zone(camera_id, zone_id)
        if zone is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Zone not found.")
        return zone

    @app.put(
        "/api/v1/cameras/{camera_id}/zones/{zone_id}",
        response_model=ZonePublicResponse,
        tags=["zones"],
        summary="Обновление геометрии или активности зоны (только ADMIN)",
    )
    def update_zone(
        camera_id: str,
        zone_id: str,
        payload: ZoneCreateUpdate,
        admin: UserResponse = Depends(require_roles(UserRole.ADMIN)),
        db_dep: SQLiteDatabase = Depends(get_db),
        coord: YellowLineCoordinator = Depends(get_coordinator),
    ) -> ZonePublicResponse:
        zone = db_dep.update_zone(camera_id, zone_id, payload)
        if zone is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera or zone not found.")
        coord.sync_camera(camera_id)
        db_dep.log_audit(admin.id, admin.username, "zone.update", "zone", zone_id, {"camera_id": camera_id})
        return zone

    @app.delete(
        "/api/v1/cameras/{camera_id}/zones/{zone_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        tags=["zones"],
        summary="Удаление зоны запрета (только ADMIN)",
    )
    def delete_zone(
        camera_id: str,
        zone_id: str,
        admin: UserResponse = Depends(require_roles(UserRole.ADMIN)),
        db_dep: SQLiteDatabase = Depends(get_db),
        coord: YellowLineCoordinator = Depends(get_coordinator),
    ) -> None:
        if not db_dep.delete_zone(camera_id, zone_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera or zone not found.")
        coord.sync_camera(camera_id)
        db_dep.log_audit(admin.id, admin.username, "zone.delete", "zone", zone_id, {"camera_id": camera_id})

    # =========================================================================
    # CAMERA CALIBRATION RULES — "БАЗА ОШИБОК КАМЕРЫ" (Suppress False Positives)
    # =========================================================================

    @app.get(
        "/api/v1/cameras/{camera_id}/calibration-rules",
        response_model=list[CalibrationRuleResponse],
        tags=["zones"],
        summary="Список правил калибровки / законных исключений камеры (ADMIN, OPERATOR, INSPECTOR)",
    )
    def list_camera_calibration_rules(
        camera_id: str,
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR, UserRole.INSPECTOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
    ) -> list[CalibrationRuleResponse]:
        rules = db_dep.list_calibration_rules(camera_id)
        if rules is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")
        return rules

    @app.post(
        "/api/v1/cameras/{camera_id}/calibration-rules",
        response_model=CalibrationRuleResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["zones"],
        summary="Обучить камеру на ложном срабатывании — добавить законное исключение по ПДД РК",
    )
    def create_camera_calibration_rule(
        camera_id: str,
        payload: CalibrationRuleCreate,
        user: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR, UserRole.INSPECTOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
        coord: YellowLineCoordinator = Depends(get_coordinator),
    ) -> CalibrationRuleResponse:
        rule = db_dep.create_calibration_rule(camera_id, payload, created_by=user.username)
        if rule is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")
        coord.sync_calibration_rules(camera_id)
        db_dep.log_audit(
            user.id,
            user.username,
            "calibration_rule.create",
            "camera",
            camera_id,
            {"rule_id": rule.id, "short_rule": rule.short_rule},
        )
        return rule

    @app.delete(
        "/api/v1/cameras/{camera_id}/calibration-rules/{rule_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        tags=["zones"],
        summary="Удалить правило исключения калибровки камеры (только ADMIN)",
    )
    def delete_camera_calibration_rule(
        camera_id: str,
        rule_id: str,
        admin: UserResponse = Depends(require_roles(UserRole.ADMIN)),
        db_dep: SQLiteDatabase = Depends(get_db),
        coord: YellowLineCoordinator = Depends(get_coordinator),
    ) -> None:
        if not db_dep.delete_calibration_rule(camera_id, rule_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Calibration rule not found.")
        coord.sync_calibration_rules(camera_id)
        db_dep.log_audit(admin.id, admin.username, "calibration_rule.delete", "camera", camera_id, {"rule_id": rule_id})

    # =========================================================================
    # CAMERA SETTINGS: DETECTION THRESHOLD & GRACE TIME (Write: ADMIN | Read: ADMIN, OPERATOR)
    # =========================================================================

    @app.get(
        "/api/v1/cameras/{camera_id}/settings",
        response_model=CameraSettings,
        tags=["settings"],
        summary="Чтение порога обнаружения и времени устранения (ADMIN, OPERATOR)",
    )
    def get_camera_settings(
        camera_id: str,
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
    ) -> CameraSettings:
        cam = db_dep.get_camera_public(camera_id)
        if cam is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")
        return cam.settings

    @app.put(
        "/api/v1/cameras/{camera_id}/settings",
        response_model=CameraSettings,
        tags=["settings"],
        summary="Полная замена настроек камеры (только ADMIN)",
    )
    def replace_camera_settings(
        camera_id: str,
        settings_body: CameraSettings,
        admin: UserResponse = Depends(require_roles(UserRole.ADMIN)),
        db_dep: SQLiteDatabase = Depends(get_db),
        coord: YellowLineCoordinator = Depends(get_coordinator),
    ) -> CameraSettings:
        updated = db_dep.update_camera_settings(camera_id, settings_body)
        if updated is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")
        coord.sync_camera(camera_id)
        db_dep.log_audit(admin.id, admin.username, "settings.replace", "camera", camera_id, updated.model_dump())
        return updated

    @app.patch(
        "/api/v1/cameras/{camera_id}/settings",
        response_model=CameraSettings,
        tags=["settings"],
        summary="Изменение порога обнаружения, времени устранения и параметров неподвижности (только ADMIN)",
    )
    def patch_camera_settings(
        camera_id: str,
        patch: CameraSettingsPatch,
        admin: UserResponse = Depends(require_roles(UserRole.ADMIN)),
        db_dep: SQLiteDatabase = Depends(get_db),
        coord: YellowLineCoordinator = Depends(get_coordinator),
    ) -> CameraSettings:
        updated = db_dep.update_camera_settings(camera_id, patch)
        if updated is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")
        coord.sync_camera(camera_id)
        db_dep.log_audit(
            admin.id,
            admin.username,
            "settings.patch",
            "camera",
            camera_id,
            patch.model_dump(exclude_none=True),
        )
        return updated

    # =========================================================================
    # PROTECTED VIDEO STREAMS (ADMIN, OPERATOR)
    # =========================================================================

    @app.post(
        "/api/v1/streams/{camera_id}/start",
        tags=["streams"],
        summary="Запуск видеопотока камеры (только ADMIN)",
    )
    def start_stream(
        camera_id: str,
        _: UserResponse = Depends(require_roles(UserRole.ADMIN)),
        coord: YellowLineCoordinator = Depends(get_coordinator),
    ) -> dict[str, str]:
        if not coord.start_camera_stream(camera_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found or disabled.")
        return {"camera_id": camera_id, "stream": "started"}

    @app.post(
        "/api/v1/streams/{camera_id}/stop",
        tags=["streams"],
        summary="Остановка видеопотока камеры (только ADMIN)",
    )
    def stop_stream(
        camera_id: str,
        _: UserResponse = Depends(require_roles(UserRole.ADMIN)),
        coord: YellowLineCoordinator = Depends(get_coordinator),
    ) -> dict[str, str]:
        coord.stop_camera_stream(camera_id)
        return {"camera_id": camera_id, "stream": "stopped"}

    @app.post(
        "/api/v1/rtsp/probe",
        response_model=RtspProbeResponse,
        tags=["streams"],
        summary="Проверка доступности RTSP-потока с получением тестового кадра и параметров (ADMIN, OPERATOR)",
    )
    def probe_rtsp_stream(
        body: RtspProbeRequest,
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
    ) -> RtspProbeResponse:
        target_uri = ""
        has_separate_pw = bool(body.rtsp_password)
        if body.camera_id:
            creds = db_dep.get_camera_internal_credentials(body.camera_id)
            if creds is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Камера не найдена.")
            if creds.source_kind != SourceKind.RTSP:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Выбранная камера не является RTSP-потоком.",
                )
            target_uri = creds.connection_uri
            has_separate_pw = True
        else:
            raw_url = (body.url or "").strip()
            if not raw_url.lower().startswith(("rtsp://", "rtsps://")):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Укажите корректный адрес, начинающийся с rtsp:// или rtsps://",
                )
            target_uri = inject_rtsp_credentials(raw_url, body.rtsp_username, body.rtsp_password)

        source_masked, _ = redact_camera_source(target_uri, has_separate_password=has_separate_pw)
        timeout_us = int(body.timeout_seconds * 1_000_000)
        opts = (
            f"rtsp_transport;{body.transport}|stimeout;{timeout_us}|"
            "fflags;nobuffer|flags;low_delay|max_delay;500000"
        )

        result_box: dict[str, object] = {}
        t0 = time.perf_counter()

        def _probe_worker() -> None:
            cap = None
            try:
                with rtsp_env_lock:
                    prev_opts = os.environ.get("OPENCV_FFMPEG_CAPTURE_OPTIONS")
                    os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = opts
                    try:
                        cap = cv2.VideoCapture(target_uri, cv2.CAP_FFMPEG)
                    finally:
                        if prev_opts is None:
                            os.environ.pop("OPENCV_FFMPEG_CAPTURE_OPTIONS", None)
                        else:
                            os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = prev_opts
                if not cap.isOpened():
                    result_box["error"] = "Не удалось подключиться к RTSP-потоку (проверьте IP, порт 554, логин/пароль или сеть)."
                    return
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                ok, frame = cap.read()
                if not ok or frame is None:
                    result_box["error"] = "Соединение открыто, но видеокадр не получен (проверьте путь потока и кодек H.264/H.265)."
                    return
                h, w = frame.shape[:2]
                fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
                if fps <= 0.0 or fps > 120.0:
                    fps = 25.0
                preview = frame
                if w > 960:
                    scale = 960.0 / float(w)
                    preview = cv2.resize(frame, (960, max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
                ok_enc, buf = cv2.imencode(".jpg", preview, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
                data_url = (
                    f"data:image/jpeg;base64,{base64.b64encode(buf.tobytes()).decode('ascii')}"
                    if ok_enc
                    else None
                )
                result_box["ok"] = True
                result_box["width"] = int(w)
                result_box["height"] = int(h)
                result_box["fps"] = round(fps, 1)
                result_box["snapshot_data_url"] = data_url
            except Exception:
                result_box["error"] = "Ошибка чтения RTSP-потока. Проверьте доступность камеры и параметры подключения."
            finally:
                if cap is not None:
                    try:
                        cap.release()
                    except Exception:
                        pass

        worker = threading.Thread(target=_probe_worker, name="rtsp-probe", daemon=True)
        worker.start()
        worker.join(timeout=body.timeout_seconds + 2.0)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)

        if worker.is_alive():
            return RtspProbeResponse(
                reachable=False,
                source_masked=source_masked,
                transport=body.transport,
                latency_ms=latency_ms,
                message=f"Превышено время ожидания ({body.timeout_seconds:.0f} сек.). Камера не отвечает по сети.",
            )

        if result_box.get("ok"):
            return RtspProbeResponse(
                reachable=True,
                source_masked=source_masked,
                transport=body.transport,
                latency_ms=latency_ms,
                width=int(result_box.get("width", 0)),  # type: ignore[arg-type]
                height=int(result_box.get("height", 0)),  # type: ignore[arg-type]
                fps=float(result_box.get("fps", 0.0)),  # type: ignore[arg-type]
                snapshot_data_url=result_box.get("snapshot_data_url"),  # type: ignore[arg-type]
                message="Поток доступен! Тестовый кадр успешно получен — можно сохранять камеру в систему.",
            )

        return RtspProbeResponse(
            reachable=False,
            source_masked=source_masked,
            transport=body.transport,
            latency_ms=latency_ms,
            message=str(result_box.get("error") or "Не удалось получить кадр с RTSP-камеры."),
        )

    @app.get(
        "/api/v1/streams/{camera_id}/telemetry",
        response_model=CameraTelemetryResponse,
        tags=["streams"],
        summary="Текущее состояние потока, FPS, активные ТС, распознанные номера и таймеры зон (ADMIN, OPERATOR)",
    )
    def get_camera_telemetry(
        camera_id: str,
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
        coord: YellowLineCoordinator = Depends(get_coordinator),
    ) -> CameraTelemetryResponse:
        if db_dep.get_camera_public(camera_id) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")

        worker = coord.stream_manager.get_worker(camera_id)
        sessions = {
            int(s["track_id"]): s  # type: ignore[arg-type]
            for s in coord.violation_engine.get_active_sessions_snapshot(camera_id)
        }
        if worker is None or not worker.is_running:
            return CameraTelemetryResponse(
                camera_id=camera_id,
                stream_online=False,
                status="offline",
            )

        diag = worker.get_diagnostics()
        dets = worker.get_latest_detections()
        pdd_map = coord.pdd_analyzer.get_snapshot(camera_id)
        vehicles: list[LiveVehicleTelemetry] = []
        for d in dets:
            sess = sessions.get(d.track_id, {})
            pdd = pdd_map.get(d.track_id)
            dwell_val = sess.get("dwell_seconds")
            if dwell_val is None and pdd is not None and pdd.stationary_seconds > 0:
                dwell_val = pdd.stationary_seconds
            vehicles.append(
                LiveVehicleTelemetry(
                    track_id=d.track_id,
                    class_name=d.class_name,
                    confidence=d.confidence,
                    bbox=d.bbox,
                    plate_number=sess.get("plate_number"),  # type: ignore[arg-type]
                    zone_id=sess.get("zone_id"),  # type: ignore[arg-type]
                    dwell_seconds=dwell_val,  # type: ignore[arg-type]
                    stage=sess.get("stage"),  # type: ignore[arg-type]
                    parking_state=pdd.parking_state if pdd else None,
                    pdd_is_violation=pdd.is_violation if pdd else False,
                    pdd_violation_type=pdd.violation_type if pdd else None,
                    pdd_rule=pdd.pdd_rule if pdd else None,
                    koap_article=pdd.koap_article if pdd else None,
                    pdd_description=pdd.description if pdd else None,
                    pdd_auto_detected=pdd.auto_detected if pdd else False,
                    legal_status_note=pdd.legal_status_note if pdd else None,
                    suppressed_by_rule_id=pdd.suppressed_by_rule_id if pdd else None,
                )
            )
        return CameraTelemetryResponse(
            camera_id=camera_id,
            stream_online=diag.status.value == "running",
            status=diag.status.value,
            capture_fps=diag.capture_fps,
            processing_fps=diag.processing_fps,
            total_latency_ms=diag.total_latency_ms,
            width=diag.width,
            height=diag.height,
            reconnect_count=diag.reconnect_count,
            device_active=diag.device_active,
            last_error=diag.last_error,
            vehicles=vehicles,
        )

    @app.get(
        "/api/v1/streams/{camera_id}/snapshot",
        tags=["streams"],
        summary="Одиночный текущий кадр камеры для предпросмотра и редактора зон (ADMIN, OPERATOR)",
    )
    def get_camera_snapshot(
        camera_id: str,
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR)),
        coord: YellowLineCoordinator = Depends(get_coordinator),
    ) -> Response:
        worker = coord.stream_manager.get_worker(camera_id)
        if worker is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active stream not found.")
        frame = worker.get_latest_frame()
        if frame is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No frame available yet.")
        ok, buf = cv2.imencode(".jpg", frame)
        if not ok:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Encode error.")
        return Response(
            content=buf.tobytes(),
            media_type="image/jpeg",
            headers={"Cache-Control": "no-store, max-age=0"},
        )

    @app.get(
        "/api/v1/streams/{camera_id}/mjpeg",
        tags=["streams"],
        summary="Защищённый MJPEG видеопоток с рамками и track_id (ADMIN, OPERATOR)",
        responses={
            200: {"content": {"multipart/x-mixed-replace": {}}, "description": "MJPEG видеопоток"},
            401: {"description": "Не авторизован"},
            403: {"description": "Роль не имеет доступа к живым потокам"},
            404: {"description": "Активный видеопоток не найден"},
        },
    )
    async def stream_mjpeg(
        camera_id: str,
        request: Request,
        max_frames: int | None = Query(default=None, ge=1, le=10000),
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR)),
        coord: YellowLineCoordinator = Depends(get_coordinator),
    ) -> StreamingResponse:
        worker = coord.stream_manager.get_worker(camera_id)
        if worker is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active camera stream not found.")

        async def frame_generator() -> AsyncIterator[bytes]:
            last_seq = 0
            sent = 0
            initial_empty_waits = 0
            while True:
                if await request.is_disconnected():
                    break
                if max_frames is not None and sent >= max_frames:
                    break
                seq, jpeg = await asyncio.to_thread(worker.wait_for_jpeg, last_seq, 1.0)
                if jpeg is None:
                    if not worker.is_running:
                        break
                    if sent == 0:
                        initial_empty_waits += 1
                        if initial_empty_waits >= 3:
                            break
                    continue
                last_seq = seq
                sent += 1
                header = (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n"
                    + f"Content-Length: {len(jpeg)}\r\n\r\n".encode("ascii")
                )
                yield header + jpeg + b"\r\n"

        return StreamingResponse(
            frame_generator(),
            media_type="multipart/x-mixed-replace; boundary=frame",
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "X-Content-Type-Options": "nosniff",
            },
        )

    # =========================================================================
    # VIOLATIONS JOURNAL, SEARCH, FILTERING, PAGINATION, CARDS & MANUAL REVIEW
    # =========================================================================

    @app.get(
        "/api/v1/violations",
        response_model=PaginatedResponse[ViolationJournalItem],
        tags=["violations"],
        summary="Журнал нарушений с поиском по ГРНЗ, фильтрацией и пагинацией (ADMIN, OPERATOR, INSPECTOR)",
    )
    def list_violations_journal(
        plate: str | None = Query(default=None, max_length=32, description="Поиск по полному или частичному ГРНЗ."),
        camera_id: str | None = Query(default=None, max_length=128),
        violation_status: ViolationStatus | None = Query(default=None, description="Статус нарушения (DETECTED / RESOLVED / CONFIRMED)."),
        review_status: EvidenceReviewStatus | None = Query(default=None, description="Статус проверки доказательств."),
        date_from: datetime | None = Query(default=None, description="Начало периода (UTC ISO-8601)."),
        date_to: datetime | None = Query(default=None, description="Конец периода (UTC ISO-8601)."),
        unreadable_only: bool | None = Query(default=None, description="Фильтр событий с нечитаемым номером."),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=20, ge=1, le=100),
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR, UserRole.INSPECTOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
    ) -> PaginatedResponse[ViolationJournalItem]:
        return db_dep.query_violations(
            plate_query=plate,
            camera_id=camera_id,
            violation_status=violation_status,
            review_status=review_status,
            date_from=date_from,
            date_to=date_to,
            unreadable_only=unreadable_only,
            page=page,
            page_size=page_size,
        )

    @app.get(
        "/api/v1/violations/cards",
        response_model=PaginatedResponse[ViolationCardResponse],
        tags=["violations"],
        summary="Список карточек зафиксированных нарушений (CONFIRMED) с двумя кадрами",
    )
    def list_violation_cards(
        review_status: EvidenceReviewStatus | None = Query(default=None),
        camera_id: str | None = Query(default=None, max_length=128),
        plate: str | None = Query(default=None, max_length=32),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=20, ge=1, le=100),
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR, UserRole.INSPECTOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
    ) -> PaginatedResponse[ViolationCardResponse]:
        return db_dep.query_confirmed_cards(
            review_status=review_status,
            camera_id=camera_id,
            plate_query=plate,
            page=page,
            page_size=page_size,
        )

    @app.get(
        "/api/v1/violations/{violation_id}",
        response_model=ViolationJournalItem,
        tags=["violations"],
        summary="Запись журнала нарушения по ID",
    )
    def get_violation_detail(
        violation_id: str,
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR, UserRole.INSPECTOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
    ) -> ViolationJournalItem:
        item = db_dep.get_violation_journal_item(violation_id)
        if item is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Violation not found.")
        return item

    @app.get(
        "/api/v1/violations/{violation_id}/card",
        response_model=ViolationCardResponse,
        tags=["violations"],
        summary="Карточка нарушения с двумя доказательными кадрами и статусом проверки",
    )
    def get_violation_card(
        violation_id: str,
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR, UserRole.INSPECTOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
    ) -> ViolationCardResponse:
        card = db_dep.get_violation_card(violation_id)
        if card is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Violation not found.")
        return card

    @app.post(
        "/api/v1/violations/{violation_id}/review",
        response_model=ViolationCardResponse,
        tags=["violations"],
        summary="Ручная проверка карточки сотрудником (INSPECTOR, ADMIN — без автовыписки штрафа)",
    )
    def review_violation_card(
        violation_id: str,
        payload: ManualReviewRequest,
        reviewer: UserResponse = Depends(require_roles(UserRole.INSPECTOR, UserRole.ADMIN)),
        db_dep: SQLiteDatabase = Depends(get_db),
    ) -> ViolationCardResponse:
        existing = db_dep.get_violation_journal_item(violation_id)
        if existing is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Violation not found.")
        if existing.violation_status != ViolationStatus.CONFIRMED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only CONFIRMED violations can undergo inspector evidence verification.",
            )

        normalized_plate: str | None = None
        if payload.corrected_plate_number is not None and payload.corrected_plate_number.strip():
            kz = normalize_kz_plate(payload.corrected_plate_number)
            if kz.is_valid_kz and kz.normalized:
                normalized_plate = kz.normalized
            else:
                # Allow foreign/non-standard plates manually entered by an inspector after cleaning
                cleaned = clean_plate_text(payload.corrected_plate_number)
                if len(cleaned) < 4:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        detail="Invalid corrected_plate_number.",
                    )
                normalized_plate = payload.corrected_plate_number.upper().strip()

        decision_enum = EvidenceReviewStatus(payload.decision)
        try:
            updated_card = db_dep.review_violation(
                violation_id=violation_id,
                reviewer=reviewer,
                decision=decision_enum,
                corrected_plate_number=normalized_plate,
                comment=payload.comment,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc

        assert updated_card is not None
        db_dep.log_audit(
            reviewer.id,
            reviewer.username,
            "violation.review",
            "violation",
            violation_id,
            {
                "decision": decision_enum.value,
                "plate_number": updated_card.plate_number,
                "comment": payload.comment,
            },
        )
        return updated_card

    # =========================================================================
    # PROTECTED EVIDENCE IMAGES (NO INTERNAL PATH DISCLOSURE)
    # =========================================================================

    @app.get(
        "/api/v1/evidence/{evidence_id}/image",
        tags=["evidence"],
        summary="Защищённое получение доказательного кадра (ADMIN, OPERATOR, INSPECTOR)",
        responses={
            200: {"content": {"image/jpeg": {}}, "description": "JPEG кадр доказательства"},
            401: {"description": "Не авторизован"},
            404: {"description": "Кадр не найден"},
        },
    )
    def download_evidence_image(
        evidence_id: str,
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR, UserRole.INSPECTOR)),
        coord: YellowLineCoordinator = Depends(get_coordinator),
    ) -> FileResponse:
        safe_path = coord.resolve_safe_evidence_path(evidence_id)
        if safe_path is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evidence image not found.")
        return FileResponse(
            path=safe_path,
            media_type="image/jpeg",
            filename=f"{evidence_id}.jpg",
            headers={
                "Cache-Control": "private, no-store, max-age=0",
                "X-Content-Type-Options": "nosniff",
            },
        )

    # =========================================================================
    # ANALYTICS & ALERTS (ADMIN, OPERATOR)
    # =========================================================================

    @app.get(
        "/api/v1/analytics/summary",
        response_model=AnalyticsSummaryResponse,
        tags=["analytics"],
        summary="Сводная статистика по нарушениям, камерам и статусам (ADMIN, OPERATOR)",
    )
    def analytics_summary(
        date_from: datetime | None = Query(default=None),
        date_to: datetime | None = Query(default=None),
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
    ) -> AnalyticsSummaryResponse:
        return db_dep.get_analytics_summary(date_from=date_from, date_to=date_to)

    @app.get(
        "/api/v1/alerts",
        response_model=PaginatedResponse[AlertItem],
        tags=["analytics"],
        summary="Лента оповещений о зафиксированных нарушениях (ADMIN, OPERATOR)",
    )
    def list_alerts(
        acknowledged: bool | None = Query(default=None),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=20, ge=1, le=100),
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
    ) -> PaginatedResponse[AlertItem]:
        return db_dep.list_alerts(acknowledged=acknowledged, page=page, page_size=page_size)

    @app.post(
        "/api/v1/alerts/{alert_id}/acknowledge",
        response_model=AlertItem,
        tags=["analytics"],
        summary="Подтверждение прочтения оповещения оператором (ADMIN, OPERATOR)",
    )
    def acknowledge_alert(
        alert_id: str,
        user: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
    ) -> AlertItem:
        item = db_dep.acknowledge_alert(alert_id, user.username)
        if item is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found.")
        return item

    @app.post(
        "/api/v1/alerts/acknowledge-all",
        tags=["analytics"],
        summary="Отметить все оповещения как прочитанные (ADMIN, OPERATOR)",
    )
    def acknowledge_all_alerts(
        user: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
    ) -> dict[str, int]:
        count = db_dep.acknowledge_all_alerts(user.username)
        return {"acknowledged_count": count}

    @app.get(
        "/api/v1/alerts/{alert_id}/photo",
        tags=["analytics"],
        summary="Защищённое фото нарушения для оповещения (ADMIN, OPERATOR)",
    )
    def get_alert_photo(
        alert_id: str,
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
        cfg_dep: BackendSettings = Depends(get_settings),
    ) -> FileResponse:
        raw_path = db_dep.get_alert_photo_path(alert_id)
        if not raw_path:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert photo not found.")
        from pathlib import Path

        root = cfg_dep.evidence_dir.resolve()
        candidate = Path(raw_path).resolve()
        if not candidate.is_relative_to(root) or not candidate.is_file():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert photo unavailable.")
        return FileResponse(
            path=str(candidate),
            media_type="image/jpeg",
            headers={"Cache-Control": "private, max-age=300"},
        )

    # =========================================================================
    # NOTIFICATION RECIPIENTS (Write: ADMIN | Read: ADMIN, OPERATOR)
    # =========================================================================

    @app.get(
        "/api/v1/notification-recipients",
        response_model=list[NotificationRecipientResponse],
        tags=["settings"],
        summary="Список получателей уведомлений (ADMIN, OPERATOR)",
    )
    def list_notification_recipients(
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
    ) -> list[NotificationRecipientResponse]:
        return db_dep.list_recipients()

    @app.post(
        "/api/v1/notification-recipients",
        response_model=NotificationRecipientResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["settings"],
        summary="Добавление получателя уведомлений (только ADMIN)",
    )
    def create_notification_recipient(
        payload: NotificationRecipientCreate,
        admin: UserResponse = Depends(require_roles(UserRole.ADMIN)),
        db_dep: SQLiteDatabase = Depends(get_db),
    ) -> NotificationRecipientResponse:
        rcp = db_dep.create_recipient(payload)
        db_dep.log_audit(admin.id, admin.username, "recipient.create", "recipient", rcp.id)
        return rcp

    @app.patch(
        "/api/v1/notification-recipients/{recipient_id}",
        response_model=NotificationRecipientResponse,
        tags=["settings"],
        summary="Обновление получателя уведомлений (только ADMIN)",
    )
    def update_notification_recipient(
        recipient_id: str,
        payload: NotificationRecipientUpdate,
        admin: UserResponse = Depends(require_roles(UserRole.ADMIN)),
        db_dep: SQLiteDatabase = Depends(get_db),
    ) -> NotificationRecipientResponse:
        rcp = db_dep.update_recipient(recipient_id, payload)
        if rcp is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recipient not found.")
        db_dep.log_audit(admin.id, admin.username, "recipient.update", "recipient", recipient_id)
        return rcp

    @app.delete(
        "/api/v1/notification-recipients/{recipient_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        tags=["settings"],
        summary="Удаление получателя уведомлений (только ADMIN)",
    )
    def delete_notification_recipient(
        recipient_id: str,
        admin: UserResponse = Depends(require_roles(UserRole.ADMIN)),
        db_dep: SQLiteDatabase = Depends(get_db),
    ) -> None:
        if not db_dep.delete_recipient(recipient_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recipient not found.")
        db_dep.log_audit(admin.id, admin.username, "recipient.delete", "recipient", recipient_id)

    # =========================================================================
    # DETAILED ANALYTICS (Asia/Almaty), EXCEL EXPORT & TELEGRAM BOT API
    # =========================================================================

    @app.get(
        "/api/v1/analytics/detailed",
        response_model=DetailedAnalyticsResponse,
        tags=["analytics"],
        summary="Детальная аналитика за день/неделю/месяц, по камерам, времени суток и повторным ГРНЗ (Asia/Almaty)",
    )
    def detailed_analytics(
        date_from: datetime | None = Query(default=None),
        date_to: datetime | None = Query(default=None),
        camera_id: str | None = Query(default=None, max_length=128),
        min_repeat: int = Query(default=2, ge=2, le=50),
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
        cfg_dep: BackendSettings = Depends(get_settings),
    ) -> DetailedAnalyticsResponse:
        return compute_detailed_analytics(
            db=db_dep,
            date_from=date_from,
            date_to=date_to,
            camera_id=camera_id,
            min_repeat_occurrences=min_repeat,
            tz_name=cfg_dep.display_timezone,
        )

    @app.get(
        "/api/v1/export/report.xlsx",
        tags=["export"],
        summary="Экспорт Excel-отчёта (Сводка + Журнал нарушений) за выбранный период",
        responses={
            200: {
                "content": {
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {}
                },
                "description": "Excel-файл (.xlsx)",
            }
        },
    )
    def export_period_report_xlsx(
        date_from: datetime | None = Query(default=None),
        date_to: datetime | None = Query(default=None),
        camera_id: str | None = Query(default=None, max_length=128),
        violation_status: ViolationStatus | None = Query(default=None),
        review_status: EvidenceReviewStatus | None = Query(default=None),
        plate: str | None = Query(default=None, max_length=32),
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR, UserRole.INSPECTOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
        cfg_dep: BackendSettings = Depends(get_settings),
    ) -> Response:
        xlsx_bytes = build_period_excel_report(
            db=db_dep,
            date_from=date_from,
            date_to=date_to,
            camera_id=camera_id,
            violation_status=violation_status,
            review_status=review_status,
            plate_query=plate,
            tz_name=cfg_dep.display_timezone,
        )
        return Response(
            content=xlsx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": 'attachment; filename="ylg_violations_report.xlsx"',
                "Cache-Control": "private, no-store",
            },
        )

    @app.get(
        "/api/v1/export/violations/{violation_id}.xlsx",
        tags=["export"],
        summary="Экспорт отдельной карточки нарушения в Excel с доказательными кадрами",
    )
    def export_violation_card_xlsx(
        violation_id: str,
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR, UserRole.INSPECTOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
        cfg_dep: BackendSettings = Depends(get_settings),
        coord: YellowLineCoordinator = Depends(get_coordinator),
    ) -> Response:
        card = db_dep.get_violation_card(violation_id)
        if card is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Violation not found.")
        xlsx_bytes = build_violation_card_excel(
            card=card,
            evidence_path_resolver=coord.resolve_safe_evidence_path,
            tz_name=cfg_dep.display_timezone,
        )
        return Response(
            content=xlsx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f'attachment; filename="violation_{violation_id}.xlsx"',
                "Cache-Control": "private, no-store",
            },
        )

    @app.get(
        "/api/v1/telegram/status",
        response_model=TelegramStatusResponse,
        tags=["telegram"],
        summary="Статус конфигурации Telegram-бота (без раскрытия токена)",
    )
    def telegram_status(
        _: UserResponse = Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR)),
        db_dep: SQLiteDatabase = Depends(get_db),
        cfg_dep: BackendSettings = Depends(get_settings),
    ) -> TelegramStatusResponse:
        tg_rcps = [
            r
            for r in db_dep.list_recipients()
            if r.channel == NotificationChannel.TELEGRAM and r.enabled
        ]
        token_ok = bool(cfg_dep.telegram_bot_token and cfg_dep.telegram_bot_token.get_secret_value().strip())
        return TelegramStatusResponse(
            bot_token_configured=token_ok,
            send_customer_photos_enabled=cfg_dep.telegram_send_photos,
            active_telegram_recipients=len(tg_rcps),
            display_timezone=cfg_dep.display_timezone,
        )

    @app.post(
        "/api/v1/telegram/test",
        response_model=list[TelegramDeliveryResponse],
        tags=["telegram"],
        summary="Отправка тестового Telegram-уведомления на синтетическом тестовом изображении (только ADMIN)",
    )
    def send_telegram_test(
        payload: TelegramTestRequest,
        admin: UserResponse = Depends(require_roles(UserRole.ADMIN)),
        db_dep: SQLiteDatabase = Depends(get_db),
        coord: YellowLineCoordinator = Depends(get_coordinator),
    ) -> list[TelegramDeliveryResponse]:
        results = coord.telegram_notifier.send_test_notification(
            recipient_id=payload.recipient_id,
            include_sample_photo=payload.include_sample_photo,
        )
        db_dep.log_audit(
            admin.id,
            admin.username,
            "telegram.test",
            "telegram",
            payload.recipient_id or "all",
            {"sent_count": sum(1 for r in results if r.status == "sent")},
        )
        return [
            TelegramDeliveryResponse(
                recipient_id=r.recipient_id,
                destination=r.destination,
                status=r.status,
                attempts=r.attempts,
                photo_attached=r.photo_attached,
                error=r.error,
            )
            for r in results
        ]

    # =========================================================================
    # PRODUCTION FRONTEND SPA SERVING ON PORT 8000 (ISOLATED FROM EVIDENCE/DB)
    # =========================================================================

    dist_dir = cfg.frontend_dist_dir.resolve()
    assets_dir = dist_dir / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_frontend_spa(full_path: str) -> Response:
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API endpoint not found.")

        index_file = dist_dir / "index.html"
        if not index_file.is_file():
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={
                    "service": "Yellow Line Guard Backend API",
                    "version": __version__,
                    "docs": "/docs",
                    "note": "Production frontend bundle not found in frontend/dist.",
                },
            )

        if full_path:
            candidate = (dist_dir / full_path).resolve()
            if candidate.is_relative_to(dist_dir) and candidate.is_file():
                return FileResponse(path=candidate)

        return FileResponse(
            path=index_file,
            media_type="text/html",
            headers={"Cache-Control": "no-cache"},
        )

    return app


_default_app: FastAPI | None = None


def __getattr__(name: str) -> object:
    global _default_app
    if name == "app":
        if _default_app is None:
            _default_app = create_backend_app()
        return _default_app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
