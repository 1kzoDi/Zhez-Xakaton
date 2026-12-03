"""Telegram Bot API notifier with retry/backoff, deduplication, and customer-photo safety guard."""

from __future__ import annotations

import html
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import cv2
import httpx
import numpy as np

from backend.config import BackendSettings
from backend.database import SQLiteDatabase
from backend.schemas import (
    EvidenceReviewStatus,
    NotificationChannel,
    NotificationRecipientResponse,
    ViolationCardResponse,
)
from backend.timezone_utils import format_almaty_date, format_almaty_time
from violation_engine.models import ViolationStatus

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class TelegramDeliveryResult:
    """Outcome of dispatching a Telegram notification to one recipient."""

    recipient_id: str
    destination: str
    status: str  # "sent" | "skipped_duplicate" | "skipped_status" | "failed" | "not_configured"
    attempts: int = 0
    photo_attached: bool = False
    error: str | None = None


def build_violation_telegram_text(
    card: ViolationCardResponse,
    public_base_url: str,
    tz_name: str = "Asia/Almaty",
    photo_attached: bool = False,
) -> str:
    """Format HTML Telegram message containing plate, location, Asia/Almaty date/time, and protected link."""
    ref_dt = card.confirmed_at_utc or card.detected_at_utc
    date_str = format_almaty_date(ref_dt, tz_name)
    time_str = format_almaty_time(ref_dt, tz_name)
    plate_display = html.escape(card.plate_number) if card.plate_number else "Номер не распознан"
    location = f"{html.escape(card.camera_name)} / {html.escape(card.zone_name)}"
    card_url = f"{public_base_url.rstrip('/')}/violations/{card.violation_id}"

    incomplete_evidence = (
        not card.is_plate_readable
        or card.review_status == EvidenceReviewStatus.NEEDS_MANUAL_REVIEW
        or card.detected_evidence is None
        or card.confirmed_evidence is None
    )

    lines = [
        "<b>Yellow Line Guard — Зафиксировано нарушение (CONFIRMED)</b>",
        f"<b>ГРНЗ:</b> <code>{plate_display}</code>",
        f"<b>Место:</b> {location}",
        f"<b>Дата:</b> {date_str}",
        f"<b>Время:</b> {time_str} ({html.escape(tz_name)})",
        f"<b>Длительность стоянки:</b> {int(round(card.dwell_duration_seconds))} сек.",
    ]

    if incomplete_evidence:
        lines.append(
            "⚠️ <b>Требуется ручная проверка:</b> неполные доказательства или нечитаемый ГРНЗ."
        )

    if not photo_attached:
        lines.append(
            "<i>Фотография не приложена к внешнему каналу (просмотр кадров доступен по защищённой ссылке).</i>"
        )

    lines.append(f"🔗 <b>Защищённая карточка:</b> {html.escape(card_url)}")
    return "\n".join(lines)


def generate_authorized_test_photo_bytes(recipient_name: str, tz_name: str = "Asia/Almaty") -> bytes:
    """Create a synthetic self-authorized test banner JPEG (never uses customer camera footage)."""
    canvas = np.full((320, 640, 3), 24, dtype=np.uint8)
    cv2.rectangle(canvas, (0, 0), (640, 48), (21, 204, 250), -1)  # BGR yellow brand strip
    cv2.putText(
        canvas,
        "YELLOW LINE GUARD - TEST NOTIFICATION",
        (18, 32),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.72,
        (15, 15, 15),
        2,
        cv2.LINE_AA,
    )
    cv2.putText(
        canvas,
        "Authorized synthetic test image (no customer footage)",
        (18, 120),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.58,
        (230, 230, 230),
        1,
        cv2.LINE_AA,
    )
    cv2.putText(
        canvas,
        f"Timezone: {tz_name}",
        (18, 175),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.58,
        (21, 204, 250),
        1,
        cv2.LINE_AA,
    )
    safe_ascii = "".join(c if 32 <= ord(c) < 127 else "?" for c in recipient_name)[:40]
    cv2.putText(
        canvas,
        f"Recipient: {safe_ascii or 'Authorized Officer'}",
        (18, 225),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        (180, 195, 210),
        1,
        cv2.LINE_AA,
    )
    ok, buf = cv2.imencode(".jpg", canvas, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    return buf.tobytes() if ok else b""


def annotate_violation_photo_bytes(
    frame_bgr: np.ndarray,
    bbox: tuple[int, int, int, int] | None,
    camera_name: str,
    plate_number: str | None = None,
    utc_timestamp: datetime | None = None,
    tz_name: str = "Asia/Almaty",
) -> bytes:
    """Annotate a live violation frame with a crisp red vehicle box and top timestamp header."""
    canvas = frame_bgr.copy()
    h, w = canvas.shape[:2]

    if bbox is not None:
        x1, y1, x2, y2 = bbox
        x1, y1 = max(0, int(x1)), max(0, int(y1))
        x2, y2 = min(w - 1, int(x2)), min(h - 1, int(y2))
        cv2.rectangle(canvas, (x1, y1), (x2, y2), (36, 36, 239), 3, cv2.LINE_AA)
        label = f"VIOLATION | {plate_number}" if plate_number else "VIOLATION PDD RK"
        safe_label = "".join(c if 32 <= ord(c) < 127 else "?" for c in label)
        (tw, th), _ = cv2.getTextSize(safe_label, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)
        ly = max(th + 10, y1 - 8)
        cv2.rectangle(canvas, (x1, ly - th - 8), (x1 + tw + 14, ly + 4), (36, 36, 239), -1)
        cv2.putText(
            canvas,
            safe_label,
            (x1 + 7, ly - 3),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )

    ref_dt = utc_timestamp or datetime.now(timezone.utc)
    dt_str = f"{format_almaty_date(ref_dt, tz_name)} {format_almaty_time(ref_dt, tz_name)}"
    safe_cam = "".join(c if 32 <= ord(c) < 127 else "?" for c in camera_name)[:36]
    cv2.rectangle(canvas, (0, 0), (w, 36), (15, 23, 42), -1)
    cv2.putText(
        canvas,
        f"YELLOW LINE GUARD | {dt_str} ({tz_name}) | {safe_cam}",
        (12, 24),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        (250, 204, 21),
        1,
        cv2.LINE_AA,
    )

    if w > 1280:
        scale = 1280.0 / float(w)
        canvas = cv2.resize(canvas, (1280, max(1, int(h * scale))), interpolation=cv2.INTER_AREA)

    ok, buf = cv2.imencode(".jpg", canvas, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
    return buf.tobytes() if ok else b""


class TelegramNotifier:
    """Dispatches CONFIRMED violation alerts and test messages via Telegram Bot API."""

    def __init__(
        self,
        settings: BackendSettings,
        db: SQLiteDatabase,
        http_client: httpx.Client | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self._settings = settings
        self._db = db
        self._external_client = http_client
        self._sleep = sleep_fn or time.sleep

    def _get_token(self) -> str | None:
        if self._settings.telegram_bot_token is None:
            return None
        val = self._settings.telegram_bot_token.get_secret_value().strip()
        return val or None

    def notify_violation(
        self,
        card: ViolationCardResponse,
        evidence_path_resolver: Callable[[str], Path | None] | None = None,
    ) -> list[TelegramDeliveryResult]:
        """Send Telegram notifications for a CONFIRMED violation with deduplication & retries.

        Strictly refuses to send penalty materials for RESOLVED or DETECTED violations.
        """
        if card.violation_status != ViolationStatus.CONFIRMED:
            return [
                TelegramDeliveryResult(
                    recipient_id="*",
                    destination="",
                    status="skipped_status",
                    error=f"Notifications are sent only for CONFIRMED violations, got {card.violation_status.value}.",
                )
            ]

        recipients = [
            r
            for r in self._db.list_recipients()
            if r.channel == NotificationChannel.TELEGRAM and r.enabled
        ]
        if not recipients:
            return []

        token = self._get_token()
        if not token:
            logger.info("Telegram bot token not configured; skipping delivery for %s", card.violation_id)
            return [
                TelegramDeliveryResult(
                    recipient_id=r.id,
                    destination=r.destination,
                    status="not_configured",
                    error="YLG_TELEGRAM_BOT_TOKEN is not set in environment.",
                )
                for r in recipients
            ]

        # Only attach real camera frames if explicitly permitted by YLG_TELEGRAM_SEND_PHOTOS=true
        photo_bytes: bytes | None = None
        if self._settings.telegram_send_photos and evidence_path_resolver is not None:
            ev = card.confirmed_evidence or card.detected_evidence
            if ev is not None:
                safe_path = evidence_path_resolver(ev.evidence_id)
                if safe_path is not None and safe_path.is_file():
                    photo_bytes = safe_path.read_bytes()

        caption = build_violation_telegram_text(
            card=card,
            public_base_url=self._settings.public_base_url,
            tz_name=self._settings.display_timezone,
            photo_attached=photo_bytes is not None,
        )

        results: list[TelegramDeliveryResult] = []
        for rcp in recipients:
            if self._db.has_telegram_delivery_sent(card.violation_id, rcp.id):
                results.append(
                    TelegramDeliveryResult(
                        recipient_id=rcp.id,
                        destination=rcp.destination,
                        status="skipped_duplicate",
                    )
                )
                continue

            res = self._send_with_retry(
                token=token,
                recipient=rcp,
                text=caption,
                photo_bytes=photo_bytes,
                photo_filename=f"{card.violation_id}.jpg",
            )
            self._db.record_telegram_delivery(
                violation_id=card.violation_id,
                recipient_id=rcp.id,
                status=res.status,
                attempts=res.attempts,
                last_error=res.error,
            )
            results.append(res)

        return results

    def send_test_notification(
        self,
        recipient_id: str | None = None,
        include_sample_photo: bool = True,
    ) -> list[TelegramDeliveryResult]:
        """Send a test alert using a synthetic authorized banner (never real customer footage)."""
        all_tg = [
            r
            for r in self._db.list_recipients()
            if r.channel == NotificationChannel.TELEGRAM and r.enabled
        ]
        if recipient_id is not None:
            all_tg = [r for r in all_tg if r.id == recipient_id]

        if not all_tg:
            return []

        token = self._get_token()
        if not token:
            return [
                TelegramDeliveryResult(
                    recipient_id=r.id,
                    destination=r.destination,
                    status="not_configured",
                    error="YLG_TELEGRAM_BOT_TOKEN is not configured.",
                )
                for r in all_tg
            ]

        results: list[TelegramDeliveryResult] = []
        for rcp in all_tg:
            photo_bytes = (
                generate_authorized_test_photo_bytes(rcp.name, self._settings.display_timezone)
                if include_sample_photo
                else None
            )
            text = (
                "<b>Yellow Line Guard — Тестовое уведомление</b>\n"
                f"<b>Получатель:</b> {html.escape(rcp.name)}\n"
                f"<b>Часовой пояс:</b> {html.escape(self._settings.display_timezone)}\n"
                f"<b>Передача реальных кадров камер:</b> "
                f"{'Разрешена' if self._settings.telegram_send_photos else 'Отключена (ожидается разрешение заказчика)'}\n"
                f"🔗 {html.escape(self._settings.public_base_url.rstrip('/'))}/violations"
            )
            res = self._send_with_retry(
                token=token,
                recipient=rcp,
                text=text,
                photo_bytes=photo_bytes,
                photo_filename="ylg_test_banner.jpg",
            )
            results.append(res)
        return results

    def send_live_pdd_photo_alert(
        self,
        *,
        camera_id: str,
        camera_name: str,
        track_id: int,
        frame_bgr: np.ndarray,
        bbox: tuple[int, int, int, int] | None,
        plate_number: str | None,
        pdd_rule: str | None,
        koap_article: str | None,
        description: str | None,
        stationary_seconds: float,
        utc_timestamp: datetime | None = None,
    ) -> list[TelegramDeliveryResult]:
        """Immediately dispatch an annotated violation photo to all enabled Telegram recipients."""
        if not self._settings.telegram_send_photos:
            return []
        recipients = [
            r
            for r in self._db.list_recipients()
            if r.channel == NotificationChannel.TELEGRAM and r.enabled
        ]
        if not recipients:
            return []
        token = self._get_token()
        if not token:
            return []

        ref_dt = utc_timestamp or datetime.now(timezone.utc)
        tz_name = self._settings.display_timezone
        date_str = format_almaty_date(ref_dt, tz_name)
        time_str = format_almaty_time(ref_dt, tz_name)
        plate_display = html.escape(plate_number) if plate_number else "Не распознан (требуется проверка)"
        rule_text = html.escape(pdd_rule or "ПДД РК п. 12.4, разметка 1.4 / знак 3.27")
        koap_text = html.escape(koap_article or "КоАП РК ст. 597 ч. 1 (5 МРП)")
        desc_text = html.escape(description or "Нарушение правил остановки или стоянки ТС")
        monitor_url = f"{self._settings.public_base_url.rstrip('/')}/monitoring"

        caption = "\n".join(
            [
                "🚨 <b>Yellow Line Guard — Нарушение ПДД РК</b>",
                f"<b>Камера:</b> {html.escape(camera_name)}",
                f"<b>ГРНЗ:</b> <code>{plate_display}</code>",
                f"<b>Нарушение:</b> {desc_text}",
                f"<b>Норма:</b> {rule_text}",
                f"<b>Статья:</b> {koap_text}",
                f"<b>Стоянка:</b> {int(round(stationary_seconds))} сек.",
                f"<b>Дата и время:</b> {date_str}, {time_str} ({html.escape(tz_name)})",
                f"🔗 <b>Видеомониторинг:</b> {html.escape(monitor_url)}",
            ]
        )

        photo_bytes = annotate_violation_photo_bytes(
            frame_bgr=frame_bgr,
            bbox=bbox,
            camera_name=camera_name,
            plate_number=plate_number,
            utc_timestamp=ref_dt,
            tz_name=tz_name,
        )

        results: list[TelegramDeliveryResult] = []
        for rcp in recipients:
            res = self._send_with_retry(
                token=token,
                recipient=rcp,
                text=caption,
                photo_bytes=photo_bytes if photo_bytes else None,
                photo_filename=f"violation_{camera_id}_t{track_id}.jpg",
            )
            results.append(res)
        return results

    def _send_with_retry(
        self,
        token: str,
        recipient: NotificationRecipientResponse,
        text: str,
        photo_bytes: bytes | None,
        photo_filename: str,
    ) -> TelegramDeliveryResult:
        base_url = f"{self._settings.telegram_api_base.rstrip('/')}/bot{token}"
        max_attempts = self._settings.telegram_max_attempts
        delay = self._settings.telegram_retry_base_delay
        last_error: str | None = None

        own_client = self._external_client is None
        client = self._external_client or httpx.Client(timeout=self._settings.telegram_timeout_seconds)

        try:
            for attempt in range(1, max_attempts + 1):
                try:
                    if photo_bytes:
                        resp = client.post(
                            f"{base_url}/sendPhoto",
                            data={
                                "chat_id": recipient.destination,
                                "caption": text[:1024],
                                "parse_mode": "HTML",
                            },
                            files={"photo": (photo_filename, photo_bytes, "image/jpeg")},
                        )
                    else:
                        resp = client.post(
                            f"{base_url}/sendMessage",
                            json={
                                "chat_id": recipient.destination,
                                "text": text,
                                "parse_mode": "HTML",
                                "disable_web_page_preview": True,
                            },
                        )

                    if resp.status_code == 200:
                        body = resp.json()
                        if body.get("ok") is True:
                            return TelegramDeliveryResult(
                                recipient_id=recipient.id,
                                destination=recipient.destination,
                                status="sent",
                                attempts=attempt,
                                photo_attached=photo_bytes is not None,
                            )
                        last_error = str(body.get("description", "Telegram API returned ok=false"))
                        # Non-retryable 4xx API rejection
                        return TelegramDeliveryResult(
                            recipient_id=recipient.id,
                            destination=recipient.destination,
                            status="failed",
                            attempts=attempt,
                            error=last_error,
                        )

                    # Retryable transient HTTP statuses: 429 or 5xx
                    if resp.status_code == 429 or resp.status_code >= 500:
                        last_error = f"HTTP {resp.status_code}: {resp.text[:200]}"
                        retry_after = delay
                        if resp.status_code == 429:
                            try:
                                ra = resp.json().get("parameters", {}).get("retry_after")
                                if ra is not None:
                                    retry_after = float(ra)
                            except Exception:
                                pass
                        if attempt < max_attempts:
                            self._sleep(min(retry_after, self._settings.telegram_retry_max_delay))
                            delay = min(delay * 2.0, self._settings.telegram_retry_max_delay)
                            continue
                    else:
                        last_error = f"HTTP {resp.status_code}: {resp.text[:200]}"
                        break
                except httpx.TransportError as exc:
                    last_error = f"Network error: {exc}"
                    if attempt < max_attempts:
                        self._sleep(min(delay, self._settings.telegram_retry_max_delay))
                        delay = min(delay * 2.0, self._settings.telegram_retry_max_delay)
                        continue
                    break

            return TelegramDeliveryResult(
                recipient_id=recipient.id,
                destination=recipient.destination,
                status="failed",
                attempts=max_attempts,
                error=last_error,
            )
        finally:
            if own_client:
                client.close()
