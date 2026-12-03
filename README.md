# Yellow Line Guard — Интеллектуальная система контроля жёлтой разметки

Полнофункциональный программный комплекс для автоматического выявления остановок и стоянок транспорта в запрещённых зонах («жёлтая линия»), подготовки доказательной базы с двумя кадрами и ручной верификации инспектором (**без автоматического вынесения штрафов**).

> **Политика конфиденциальности видеоматериалов:** реальные кадры и потоки УЦТ / камер заказчика **не публикуются** и не передаются во внешние каналы (Telegram, публичные туннели, Git-репозиторий) без предварительного письменного согласования. Для первичной проверки и демонстраций используйте встроенный демонстрационный режим или собственные разрешённые материалы.

---

## Состав системы

1. **Ситуационный центр (`frontend/`, обслуживается FastAPI на порту `8000`)** — React 19, TypeScript, Vite 6, Tailwind CSS:
   - 8 разделов: Авторизация, Dashboard, Видеомониторинг, Журнал нарушений, Карточка нарушения, Интерактивный редактор полигональных зон, Настройки, Центр оповещений.
2. **Backend REST API & SQLite (`src/backend/`)** — FastAPI, SQLite (`WAL` + `secure_delete`), RBAC (`ADMIN`, `OPERATOR`, `INSPECTOR`), `PBKDF2-HMAC-SHA256`, `HttpOnly` + `SameSite=lax` (+ `Secure` при HTTPS) сессии, защита от брутфорса (`429`), полное скрытие RTSP-адресов (`rtsp://[скрыто]`), паролей камер и внутренних файловых путей.
3. **Violation Engine (`src/violation_engine/`)** — нормализованные `[0..1]` полигональные зоны запрета, сглаживание координат, двухэтапная фиксация (`120с DETECTED` -> `+60с CONFIRMED` / `RESOLVED`), сохранение двух доказательных кадров, защита от ложного подтверждения при потере трека или обрыве потока.
4. **Plate Recognition (`src/plate_recognition/`)** — детектор номеров `open-image-models` (MIT) + `PaddleOCR` (CPU, Apache-2.0), предобработка (обрезка, масштабирование, CLAHE, deskew), форматы ГРНЗ РК по СТ РК 986 (регионы `01`–`20`), межкадровое голосование по `track_id`.
5. **Video Engine & Vehicle Detection (`src/vehicle_analytics/`)** — `VideoSource` (`RTSP`, `MP4`, `Webcam`), OpenCV + FFmpeg pipe, предобученный **YOLOX-s** (`Apache-2.0`), **ByteTrack**, NVIDIA CUDA + CPU fallback.
6. **Telegram, Аналитика (`Asia/Almaty`) и Excel-экспорт (`OpenPyXL`)** — уведомления при `CONFIRMED` с дедупликацией и повтором при сбоях, аналитика день/неделя/месяц/время суток/повторные ГРНЗ, двухлистовой Excel-отчёт и экспорт карточки с кадрами с защитой от формул.

---

## 1. Локальная установка и запуск на едином порту `8000` (Windows)

### Требования к окружению
- Windows 10/11 или Windows Server 2022+
- Python `3.11`–`3.13`
- Node.js `18+` (`npm`)

### Установка одной командой
```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```
Скрипт `install.ps1`:
- создаёт `.venv` и устанавливает все зависимости из `requirements.txt`;
- скачивает официальные веса `models\yolox_s.onnx` (Apache-2.0), если они отсутствуют;
- создаёт изолированное хранилище `data\` и `data\evidence_store\` (вне публичной папки `frontend\dist\`) и ограничивает права доступа NTFS (`icacls`) только текущим пользователем, `SYSTEM` и `Administrators`;
- создаёт защищённый `.env` со сгенерированным криптостойким паролем первичного администратора (`YLG_BOOTSTRAP_ADMIN_PASSWORD`);
- собирает production-версию React-интерфейса в `frontend\dist\`.

### Запуск на едином порту `8000`
```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```
После запуска на **одном порту `http://127.0.0.1:8000`** одновременно доступны:
- Веб-интерфейс ситуационного центра: `http://127.0.0.1:8000/`
- Интерактивная документация Swagger UI: `http://127.0.0.1:8000/docs`
- Комплексный Health-Check (backend, БД, GPU, модели, видеоисточники): `http://127.0.0.1:8000/api/v1/health`

### Автозапуск после перезагрузки компьютера
Для автоматического запуска сервера после перезагрузки / входа в Windows зарегистрируйте задачу Планировщика:
```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 -RegisterAutostart
```
Проверить холодный старт из любой рабочей директории можно командой:
```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1 -VerifyOnly
```

---

## 2. Онлайн-демонстрация через HTTPS (Cloudflare Tunnel)

Подробное руководство и перечень ограничений вынесены в [docs/CLOUDFLARE_TUNNEL.md](docs/CLOUDFLARE_TUNNEL.md).

Краткий порядок запуска демонстрации (только на демонстрационных или разрешённых материалах!):
```powershell
# Окно 1 — локальный сервер (только loopback 127.0.0.1:8000)
.\start.ps1 -HostAddress 127.0.0.1 -Port 8000

# Окно 2 — HTTPS-туннель
cloudflared tunnel --url http://127.0.0.1:8000
```
- При обращении через `https://<name>.trycloudflare.com` (заголовок `X-Forwarded-Proto: https`) сессионная cookie автоматически получает флаги `Secure`, `HttpOnly`, `SameSite=lax`.
- RTSP-адреса и пароли камер полностью скрыты от внешних пользователей (`rtsp://[скрыто]`).
- **Ограничения временного Quick Tunnel (`trycloudflare.com`)**: URL меняется при каждом перезапуске, отсутствует SLA, лимит ~200 параллельных запросов, длительные MJPEG-соединения могут переподключаться каждые ~100 секунд.

---

## 3. Развёртывание в Docker на сервере заказчика

В корне проекта подготовлены `Dockerfile`, `.dockerignore` и `docker-compose.yml`:

```bash
cp .env.example .env
# Отредактируйте .env и задайте YLG_BOOTSTRAP_ADMIN_PASSWORD
docker compose up -d --build
```
- Контейнер собирает React SPA на этапе сборки образа, работает от непривилегированного пользователя `ylg` (`UID 10001`), хранит SQLite и доказательные кадры в изолированном томе `ylg_data` (`chmod 0700`) и проверяет работоспособность через встроенный `HEALTHCHECK` (`/api/v1/health`).

---

## 4. Требования к NVIDIA GPU и работа CPU Fallback

- **YOLOX (`onnxruntime-gpu==1.32.0`)**:
  - Для аппаратного ускорения на NVIDIA GPU на хост-машине требуются: актуальный драйвер NVIDIA, **CUDA Toolkit 13.x** и **cuDNN 9.x** (в `PATH` / `LD_LIBRARY_PATH`, включая `cublasLt64_13.dll` на Windows или `libcublasLt.so.13` на Linux).
  - Если библиотеки CUDA/cuDNN или совместимый GPU отсутствуют, детектор автоматически и прозрачно переключается на **`CPUExecutionProvider`** (CPU fallback), фиксируя статус в `/api/v1/health`.
- **PaddleOCR (`paddlepaddle==3.3.1`)**:
  - По умолчанию работает на **CPU** (`PR_OCR_DEVICE=cpu`) с межкадровым интервалом опроса `ocr_frame_interval`, исключая конфликты CUDA-библиотек между ONNX Runtime и Paddle.
- **Честное примечание по Docker GPU**:
  - **Проброс GPU внутрь Docker-контейнера на текущей машине не тестировался.** По умолчанию `docker-compose.yml` запускает систему в проверенном режиме CPU fallback. Для тестирования GPU на Linux-сервере заказчика потребуется установленный `NVIDIA Container Toolkit` и раскомментирование секции `deploy.resources.reservations.devices` в `docker-compose.yml`.

---

## 5. Формулы аналитики (`Asia/Almaty`)

- **Сутки / 7 дней / 30 дней**: расчёт по `detected_at_utc`, переведённому в часовой пояс `Asia/Almaty` (`UTC+5`).
- **Доля устранённых нарушений (%)**: `RESOLVED / (RESOLVED + CONFIRMED) * 100%`.
- **Повторные нарушители**: группировка по нормализованному ГРНЗ (`plate_compact`) при `COUNT >= 2` только среди распознанных номеров (`is_plate_readable = 1`); нечитаемые номера исключены.

---

## 6. Проверка и запуск тестов

```powershell
# Полный набор backend и интеграционных тестов (71 тест)
.venv\Scripts\python.exe -m pytest -v

# Сборка и проверка типов frontend
cd frontend
npm.cmd run build
```
