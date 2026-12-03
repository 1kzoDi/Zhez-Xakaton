# TASKS.md — Yellow Line Guard

## Модуль 1: Video Engine & Vehicle Detection (`src/vehicle_analytics/`)
- [x] Единый интерфейс `VideoSource` (`RTSP`, `MP4`, `Webcam`), OpenCV + FFmpeg pipe
- [x] Предобученная модель YOLOX (`models/yolox_s.onnx`, Apache-2.0), 4 класса транспорта (`car`, `truck`, `bus`, `motorcycle`)
- [x] Интеграция ByteTrack, NVIDIA GPU (`CUDAExecutionProvider`) + CPU fallback
- [x] Отрисовка кадров (bbox, `track_id`, HUD), автопереподключение, диагностика FPS/задержки и защищённый MJPEG

## Модуль 2: Plate Recognition (`src/plate_recognition/`)
- [x] Локальный детектор номеров `open-image-models==0.6.0` (`yolo-v9-t-384-license-plate-end2end`, MIT) + `PaddleOCR` (`3.7.0`, Apache-2.0) на CPU
- [x] Предобработка изображения (обрезка, масштабирование, CLAHE-контраст, выравнивание наклона deskew)
- [x] Поддержка форматов ГРНЗ РК по СТ РК 986 (регионы `01`–`20`), межкадровое голосование по `track_id`, интервал запуска OCR
- [x] Сохранение событий с `plate_number=null` / `«Номер не распознан»`, CLI-скрипт и инструмент оценки точности (`LICENSES.md` актуализирован)

## Модуль 3: Violation Engine (`src/violation_engine/`)
- [x] Модели `Camera`, `Zone` (`[0..1]`), `CameraSettings`, `VehicleObservation`, `Violation`, `Evidence`, `ViolationCard`, `NotificationTask`
- [x] Двухэтапная фиксация (`120с DETECTED` -> `+60с CONFIRMED` / `RESOLVED`), сглаживание неподвижности, 2 доказательных кадра, исключение дублей
- [x] Защита от подтверждения по таймеру при потере объекта или видеопотока, видеотаймлайн MP4 vs монотонное время + UTC
- [x] Независимые unit-тесты с виртуальными часами без реальных ожиданий

## Модуль 4: Backend REST API с FastAPI и SQLite (`src/backend/`)
- [x] SQLite хранилище в режиме `WAL` + `secure_delete`, 3 роли RBAC (`ADMIN`, `OPERATOR`, `INSPECTOR`), `PBKDF2-HMAC-SHA256`, `HttpOnly` + `SameSite` (+ `Secure` для HTTPS) сессии, rate-limit `429`
- [x] Полное скрытие RTSP-адресов (`rtsp://[скрыто]`), паролей камер и внутренних файловых путей, защищённая раздача кадров (`/api/v1/evidence/{id}/image`)
- [x] Разделение `violation_status` и `review_status`, отсутствие автовыписки штрафов, ручная верификация карточек инспектором

## Модуль 5: Frontend Ситуационного Центра (`frontend/`)
- [x] Графитовый интерфейс на React 19, TypeScript, Vite 6 и Tailwind CSS (Авторизация, Dashboard, Видеомониторинг, Журнал, Карточка нарушения, Редактор зон, Настройки, Центр оповещений)

## Модуль 6: Telegram Bot API, Аналитика (`Asia/Almaty`) и Excel-экспорт (`OpenPyXL`)
- [x] Telegram-оповещения при `CONFIRMED` с повтором при ошибках, дедупликацией, защитой кадров заказчика (`YLG_TELEGRAM_SEND_PHOTOS=false`) и тестовым уведомлением
- [x] Детальная аналитика за день/неделю/месяц, по камерам, времени суток и повторным ГРНЗ (без неизвестных номеров) в `Asia/Almaty`
- [x] Экспорт сводного отчёта и карточки с доказательными кадрами в `.xlsx` с защитой от внедрения формул

## Модуль 7: Подготовка к локальному запуску, онлайн-демонстрации и развёртыванию
- [x] Production-сборка React SPA (`frontend/dist`) и раздача SPA + REST API через единый порт `8000` в FastAPI (`src/backend/app.py`)
- [x] Скрипты `install.ps1` (включая `-RegisterAutostart` и настройку NTFS ACL) и `start.ps1` (включая проверку холодного старта `-VerifyOnly` из внешней директории)
- [x] Комплексный Health-Check для backend, БД, GPU, моделей и видеоисточников (`GET /api/v1/health`, `GET /api/v1/health/detailed`, `src/backend/health.py`)
- [x] Программный запрет размещения БД и доказательных кадров внутри публичной статической папки (`BackendSettings._forbid_evidence_or_db_in_static_dir`)
- [x] Инструкция и ограничения HTTPS Cloudflare Tunnel (`docs/CLOUDFLARE_TUNNEL.md`), проверка авторизации по внешнему HTTPS (`Secure` cookie при `X-Forwarded-Proto: https`)
- [x] Подготовлены `Dockerfile`, `.dockerignore` и `docker-compose.yml` с честным документированием требований GPU и режима CPU fallback
- [x] Проверено исключение `.env`, БД, кадров, записей камер и секретов из Git (`.gitignore` проверен через `git check-ignore`)
- [x] Обновлён `README.md` и проверены все ключевые маршруты на живом сервере порта `8000`

## Модуль 8: Полный QA-аудит по оригинальному ТЗ (`docs/Кейс 1. Yellow Line Guard.pdf`)
- [x] Построчный аудит разделов 4, 6, 7 и 8 оригинального ТЗ — создан `REQUIREMENTS_AUDIT.md`
- [x] Исправлен критический сквозной конвейер живого потока: `VideoStreamWorker` -> `YOLOX` -> `ByteTrack` -> `PlateRecognitionService` -> `ViolationEngine` -> `SQLite` -> `TelegramNotifier` (`src/vehicle_analytics/pipeline.py`, `src/backend/services.py`)
- [x] Добавлен сквозной интеграционный E2E-тест обоих сценариев защиты на видеофайле (`tests/test_e2e_stream_pipeline.py`)
- [x] Подготовлен сценарий очной защиты перед жюри `DEMO_SCRIPT.md`

## Результаты финального тестирования
- Backend и сквозные интеграционные тесты (`pytest -v`): **72 passed, 0 warnings**
- Frontend production build (`npm.cmd run build`): **TypeScript `0 errors`, собран `frontend/dist/`**
- Живая проверка единого порта `127.0.0.1:8000`: `/`, `/monitoring`, `/docs`, `/api/v1/health`, `/api/v1/auth/login` (HTTPS `Secure` cookie), `/api/v1/auth/me`, `/api/v1/health/detailed`, `/api/v1/cameras`, `/api/v1/violations`, `/api/v1/analytics/detailed`, `/api/v1/alerts` — **все `200 OK`**
