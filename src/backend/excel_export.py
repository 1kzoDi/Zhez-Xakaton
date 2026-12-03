"""OpenPyXL Excel report and Violation Card exporter with formula-injection protection."""

from __future__ import annotations

import io
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from PIL import Image as PILImage

from backend.analytics import compute_detailed_analytics
from backend.database import SQLiteDatabase
from backend.schemas import EvidenceReviewStatus, ViolationCardResponse
from backend.timezone_utils import format_almaty_datetime
from violation_engine.models import ViolationStatus

# Characters that trigger formula evaluation in Excel / LibreOffice / Google Sheets
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

_HEADER_FILL = PatternFill(start_color="1C2128", end_color="1C2128", fill_type="solid")
_ACCENT_FILL = PatternFill(start_color="FACC15", end_color="FACC15", fill_type="solid")
_SUBHEADER_FILL = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
_HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
_TITLE_FONT = Font(name="Calibri", size=14, bold=True, color="0B0D10")
_BOLD_FONT = Font(name="Calibri", size=11, bold=True, color="0B0D10")
_BODY_FONT = Font(name="Calibri", size=11, color="0B0D10")
_THIN_BORDER = Border(
    left=Side(style="thin", color="CBD5E1"),
    right=Side(style="thin", color="CBD5E1"),
    top=Side(style="thin", color="CBD5E1"),
    bottom=Side(style="thin", color="CBD5E1"),
)

_VSTATUS_RU: dict[str, str] = {
    "DETECTED": "Обнаружено",
    "RESOLVED": "Устранено",
    "CONFIRMED": "Зафиксировано",
}

_RSTATUS_RU: dict[str, str] = {
    "NOT_APPLICABLE": "Не требуется",
    "PENDING_REVIEW": "Ожидает проверки",
    "NEEDS_MANUAL_REVIEW": "Требуется ручная проверка",
    "VERIFIED": "Подтверждено инспектором",
    "REJECTED": "Отклонено инспектором",
}


def sanitize_excel_cell(value: Any) -> Any:
    """Neutralize Excel/CSV formula injection in any user-controlled string value."""
    if value is None or isinstance(value, (int, float, bool)):
        return value
    text = str(value)
    stripped = text.lstrip(" ")
    if stripped and stripped[0] in _FORMULA_PREFIXES:
        return f"'{text}"
    return text


def _write_safe_row(ws, row_idx: int, values: list[Any], bold: bool = False, header: bool = False) -> None:
    for col_idx, raw_val in enumerate(values, start=1):
        safe_val = sanitize_excel_cell(raw_val)
        cell = ws.cell(row=row_idx, column=col_idx, value=safe_val)
        if isinstance(safe_val, str):
            cell.data_type = "s"
        cell.border = _THIN_BORDER
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        if header:
            cell.fill = _HEADER_FILL
            cell.font = _HEADER_FONT
        else:
            cell.font = _BOLD_FONT if bold else _BODY_FONT


def _autosize_columns(ws, min_width: int = 12, max_width: int = 44) -> None:
    for col in ws.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = min_width
        for cell in col:
            val = "" if cell.value is None else str(cell.value)
            max_len = max(max_len, min(len(val) + 3, max_width))
        ws.column_dimensions[col_letter].width = max_len


def build_period_excel_report(
    db: SQLiteDatabase,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    camera_id: str | None = None,
    violation_status: ViolationStatus | None = None,
    review_status: EvidenceReviewStatus | None = None,
    plate_query: str | None = None,
    tz_name: str = "Asia/Almaty",
) -> bytes:
    """Generate a multi-sheet OpenPyXL Excel report (Summary + Violations Journal)."""
    wb = Workbook()

    # =========================================================================
    # SHEET 1: Сводка (Summary Statistics)
    # =========================================================================
    ws_sum = wb.active
    ws_sum.title = "Сводка"

    analytics = compute_detailed_analytics(
        db=db,
        date_from=date_from,
        date_to=date_to,
        camera_id=camera_id,
        tz_name=tz_name,
    )

    ws_sum["A1"] = "Yellow Line Guard — Сводный отчёт по нарушениям"
    ws_sum["A1"].font = _TITLE_FONT
    ws_sum["A1"].fill = _ACCENT_FILL
    ws_sum.merge_cells("A1:E1")

    period_label = (
        f"{format_almaty_datetime(date_from, tz_name)} — {format_almaty_datetime(date_to, tz_name)}"
        if date_from or date_to
        else "Весь доступный период"
    )
    _write_safe_row(ws_sum, 3, ["Сформировано", analytics.generated_at_local], bold=True)
    _write_safe_row(ws_sum, 4, ["Часовой пояс", analytics.timezone])
    _write_safe_row(ws_sum, 5, ["Период выборки", period_label])

    # KPI table
    _write_safe_row(ws_sum, 7, ["Показатель", "Значение", "Примечание"], header=True)
    kpi_rows = [
        ["Всего за выбранный период", analytics.filtered_period.total, "Все статусы"],
        ["Обнаружено (DETECTED)", analytics.filtered_period.detected, "В процессе ожидания таймера (+60с)"],
        ["Устранено (RESOLVED)", analytics.filtered_period.resolved, "Покинули зону до фиксации"],
        ["Зафиксировано (CONFIRMED)", analytics.filtered_period.confirmed, "Сформированы материалы"],
        ["Доля устранённых (%)", analytics.resolution_rate_percent, analytics.formulas["resolution_rate_percent"]],
        ["За текущие сутки (Asia/Almaty)", analytics.day.total, f"CONFIRMED: {analytics.day.confirmed}, RESOLVED: {analytics.day.resolved}"],
        ["За последние 7 дней", analytics.week.total, f"CONFIRMED: {analytics.week.confirmed}, RESOLVED: {analytics.week.resolved}"],
        ["За последние 30 дней", analytics.month.total, f"CONFIRMED: {analytics.month.confirmed}, RESOLVED: {analytics.month.resolved}"],
        ["Событий с нечитаемым ГРНЗ", analytics.unreadable_plate_count, "Исключены из списка повторных нарушителей"],
        ["Средняя длительность стоянки (сек)", analytics.average_dwell_seconds, "По выбранному периоду"],
    ]
    r_idx = 8
    for row in kpi_rows:
        _write_safe_row(ws_sum, r_idx, row)
        r_idx += 1

    # Camera breakdown
    r_idx += 1
    _write_safe_row(ws_sum, r_idx, ["Камера", "ID камеры", "Всего", "Устранено", "Зафиксировано"], header=True)
    r_idx += 1
    for cam in analytics.by_camera:
        _write_safe_row(ws_sum, r_idx, [cam.camera_name, cam.camera_id, cam.total, cam.resolved, cam.confirmed])
        r_idx += 1

    # Repeat offenders
    r_idx += 1
    _write_safe_row(ws_sum, r_idx, ["Повторный ГРНЗ", "Всего событий", "Зафиксировано", "Устранено", "Последняя фиксация"], header=True)
    r_idx += 1
    if analytics.repeat_offenders:
        for rep in analytics.repeat_offenders:
            _write_safe_row(
                ws_sum,
                r_idx,
                [rep.plate_number, rep.total_incidents, rep.confirmed_count, rep.resolved_count, rep.last_seen_local],
            )
            r_idx += 1
    else:
        _write_safe_row(ws_sum, r_idx, ["Повторных нарушителей не выявлено", "", "", "", ""])

    _autosize_columns(ws_sum)

    # =========================================================================
    # SHEET 2: Журнал нарушений (Detailed Rows)
    # =========================================================================
    ws_log = wb.create_sheet(title="Журнал нарушений")
    headers = [
        "ID события",
        "ГРНЗ",
        "Исходный OCR",
        "Камера",
        "Зона запрета",
        "Тип ТС",
        "Статус нарушения",
        "Статус проверки",
        "Обнаружение (Asia/Almaty)",
        "Фиксация (Asia/Almaty)",
        "Длительность (сек)",
        "Инспектор",
        "Комментарий проверки",
    ]
    _write_safe_row(ws_log, 1, headers, header=True)

    page_data = db.query_violations(
        plate_query=plate_query,
        camera_id=camera_id,
        violation_status=violation_status,
        review_status=review_status,
        date_from=date_from,
        date_to=date_to,
        page=1,
        page_size=5000,
    )
    for idx, item in enumerate(page_data.items, start=2):
        _write_safe_row(
            ws_log,
            idx,
            [
                item.id,
                item.plate_number or "Номер не распознан",
                item.raw_ocr_text or "",
                item.camera_name,
                item.zone_name,
                item.vehicle_class,
                _VSTATUS_RU.get(item.violation_status.value, item.violation_status.value),
                _RSTATUS_RU.get(item.review_status.value, item.review_status.value),
                format_almaty_datetime(item.detected_at_utc, tz_name),
                format_almaty_datetime(item.confirmed_at_utc, tz_name),
                item.dwell_duration_seconds,
                item.reviewed_by_username or "",
                item.review_comment or "",
            ],
        )

    _autosize_columns(ws_log)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _prepare_embedded_image(image_path: Path, max_w: int = 440, max_h: int = 260) -> XLImage:
    """Resize JPEG into an in-memory PNG stream for crisp OpenPyXL embedding."""
    with PILImage.open(image_path) as img:
        copy = img.convert("RGB")
        copy.thumbnail((max_w, max_h))
        mem = io.BytesIO()
        copy.save(mem, format="PNG")
        mem.seek(0)
    return XLImage(mem)


def build_violation_card_excel(
    card: ViolationCardResponse,
    evidence_path_resolver: Callable[[str], Path | None] | None = None,
    tz_name: str = "Asia/Almaty",
) -> bytes:
    """Export a single Violation Card to Excel with embedded evidence frames and formula safety."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Карточка нарушения"

    ws["A1"] = f"Карточка материала нарушения — {sanitize_excel_cell(card.violation_id)}"
    ws["A1"].font = _TITLE_FONT
    ws["A1"].fill = _ACCENT_FILL
    ws.merge_cells("A1:D1")

    meta_rows = [
        ["ID нарушения", card.violation_id],
        ["ГРНЗ", card.plate_number or "Номер не распознан"],
        ["Исходный OCR текст", card.raw_ocr_text or "—"],
        ["Камера", card.camera_name],
        ["Зона запрета", card.zone_name],
        ["Тип ТС / Track ID", f"{card.vehicle_class} / #{card.track_id}"],
        ["Статус нарушения", _VSTATUS_RU.get(card.violation_status.value, card.violation_status.value)],
        ["Статус проверки доказательств", _RSTATUS_RU.get(card.review_status.value, card.review_status.value)],
        ["Появление (Asia/Almaty)", format_almaty_datetime(card.appeared_at_utc, tz_name)],
        ["Обнаружение (Asia/Almaty)", format_almaty_datetime(card.detected_at_utc, tz_name)],
        ["Фиксация (Asia/Almaty)", format_almaty_datetime(card.confirmed_at_utc, tz_name)],
        ["Выезд (Asia/Almaty)", format_almaty_datetime(card.departed_at_utc, tz_name)],
        ["Длительность стоянки (сек)", card.dwell_duration_seconds],
        ["Проверил сотрудник", card.reviewed_by_username or "Не проверено"],
        ["Время проверки (Asia/Almaty)", format_almaty_datetime(card.reviewed_at_utc, tz_name)],
        ["Комментарий инспектора", card.review_comment or "—"],
    ]

    _write_safe_row(ws, 3, ["Параметр", "Значение"], header=True)
    for idx, pair in enumerate(meta_rows, start=4):
        _write_safe_row(ws, idx, pair)

    # Evidence frames section
    img_row = 22
    ws.cell(row=img_row, column=1, value="Доказательный кадр №1 — Обнаружение (DETECTED)").font = _BOLD_FONT
    ws.cell(row=img_row, column=4, value="Доказательный кадр №2 — Фиксация (CONFIRMED)").font = _BOLD_FONT

    if evidence_path_resolver is not None:
        if card.detected_evidence is not None:
            p1 = evidence_path_resolver(card.detected_evidence.evidence_id)
            if p1 is not None and p1.is_file():
                ws.add_image(_prepare_embedded_image(p1), f"A{img_row + 1}")
        if card.confirmed_evidence is not None:
            p2 = evidence_path_resolver(card.confirmed_evidence.evidence_id)
            if p2 is not None and p2.is_file():
                ws.add_image(_prepare_embedded_image(p2), f"D{img_row + 1}")

    _autosize_columns(ws, min_width=18, max_width=48)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
