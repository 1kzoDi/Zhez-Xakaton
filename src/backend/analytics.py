"""Analytics calculation module with Asia/Almaty timezone and documented formulas."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from backend.database import SQLiteDatabase
from backend.schemas import (
    CameraBreakdownItem,
    DayPartBreakdownItem,
    DetailedAnalyticsResponse,
    HourlyBreakdownItem,
    PeriodCounts,
    RepeatOffenderItem,
)
from backend.timezone_utils import format_almaty_datetime, get_display_tz, to_almaty

ANALYTICS_FORMULAS: dict[str, str] = {
    "period_day": "Количество нарушений, у которых detected_at_utc попадает в текущие сутки [00:00:00 .. 23:59:59] по часовому поясу Asia/Almaty.",
    "period_week": "Количество нарушений за последние 7 календарных дней по часовому поясу Asia/Almaty (включая текущие сутки).",
    "period_month": "Количество нарушений за последние 30 календарных дней по часовому поясу Asia/Almaty (включая текущие сутки).",
    "resolution_rate_percent": "RESOLVED / (RESOLVED + CONFIRMED) * 100%. Если (RESOLVED + CONFIRMED) == 0, значение равно 0.0%.",
    "repeat_offenders": "Группировка по нормализованному ГРНЗ (plate_compact) среди записей с is_plate_readable = 1 и непустым plate_number, где количество событий >= min_occurrences (по умолчанию 2). Нечитаемые/неизвестные номера исключаются.",
    "time_of_day": "Распределение по часам (00..23) и периодам суток (Ночь 00–05, Утро 06–11, День 12–17, Вечер 18–23) на основе detected_at_utc, переведённого в Asia/Almaty.",
}

_DAY_PARTS: list[tuple[str, str, range]] = [
    ("night", "Ночь (00:00–05:59)", range(0, 6)),
    ("morning", "Утро (06:00–11:59)", range(6, 12)),
    ("afternoon", "День (12:00–17:59)", range(12, 18)),
    ("evening", "Вечер (18:00–23:59)", range(18, 24)),
]


def compute_detailed_analytics(
    db: SQLiteDatabase,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    camera_id: str | None = None,
    min_repeat_occurrences: int = 2,
    tz_name: str = "Asia/Almaty",
    reference_now_utc: datetime | None = None,
) -> DetailedAnalyticsResponse:
    """Compute day/week/month counts, camera & time-of-day breakdowns, resolution rate, and repeat offenders."""
    tz = get_display_tz(tz_name)
    now_utc = reference_now_utc or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    now_local = now_utc.astimezone(tz)

    start_of_day_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    start_of_week_local = start_of_day_local - timedelta(days=6)
    start_of_month_local = start_of_day_local - timedelta(days=29)

    # 1. All-time rows (optionally filtered by camera_id) for rolling day / week / month KPIs
    all_rows = db.fetch_violations_for_analytics(camera_id=camera_id)

    def _bucket_counts(rows: list[dict]) -> PeriodCounts:
        det = sum(1 for r in rows if r["violation_status"] == "DETECTED")
        res = sum(1 for r in rows if r["violation_status"] == "RESOLVED")
        cnf = sum(1 for r in rows if r["violation_status"] == "CONFIRMED")
        return PeriodCounts(total=len(rows), detected=det, resolved=res, confirmed=cnf)

    day_rows: list[dict] = []
    week_rows: list[dict] = []
    month_rows: list[dict] = []
    for r in all_rows:
        local_dt = to_almaty(r["detected_at_utc"], tz_name)
        if local_dt is None:
            continue
        if local_dt >= start_of_day_local:
            day_rows.append(r)
        if local_dt >= start_of_week_local:
            week_rows.append(r)
        if local_dt >= start_of_month_local:
            month_rows.append(r)

    # 2. Arbitrary period rows for filtered breakdowns
    period_rows = db.fetch_violations_for_analytics(
        date_from=date_from,
        date_to=date_to,
        camera_id=camera_id,
    )

    period_counts = _bucket_counts(period_rows)
    completed = period_counts.resolved + period_counts.confirmed
    resolution_rate = round((period_counts.resolved / completed) * 100.0, 2) if completed > 0 else 0.0

    # Breakdown by camera
    cam_agg: dict[str, dict] = {}
    # Breakdown by hour (0..23) in Asia/Almaty
    hour_counts: dict[int, int] = {h: 0 for h in range(24)}
    # Repeat offenders strictly excluding unreadable/unknown plates
    plate_groups: dict[str, list[dict]] = defaultdict(list)

    unreadable_cnt = 0
    dwell_sum = 0.0

    for r in period_rows:
        dwell_sum += float(r["dwell_duration_seconds"] or 0.0)
        if not r["is_plate_readable"]:
            unreadable_cnt += 1

        cid = str(r["camera_id"])
        entry = cam_agg.setdefault(
            cid,
            {
                "camera_id": cid,
                "camera_name": str(r["camera_name"]),
                "total": 0,
                "detected": 0,
                "resolved": 0,
                "confirmed": 0,
            },
        )
        entry["total"] += 1
        st = str(r["violation_status"])
        if st == "DETECTED":
            entry["detected"] += 1
        elif st == "RESOLVED":
            entry["resolved"] += 1
        elif st == "CONFIRMED":
            entry["confirmed"] += 1

        local_dt = to_almaty(r["detected_at_utc"], tz_name)
        if local_dt is not None:
            hour_counts[local_dt.hour] = hour_counts.get(local_dt.hour, 0) + 1

        # Strictly exclude unknown / unreadable plates from repeat offenders
        if r["is_plate_readable"] and r["plate_number"] and r["plate_compact"]:
            plate_groups[str(r["plate_compact"])].append(r)

    by_camera = sorted(
        [CameraBreakdownItem(**v) for v in cam_agg.values()],
        key=lambda x: x.total,
        reverse=True,
    )

    by_hour = [HourlyBreakdownItem(hour=h, count=hour_counts[h]) for h in range(24)]
    by_day_part = [
        DayPartBreakdownItem(
            key=key,
            label=label,
            count=sum(hour_counts[h] for h in hrs),
        )
        for key, label, hrs in _DAY_PARTS
    ]

    repeat_offenders: list[RepeatOffenderItem] = []
    for compact, group in plate_groups.items():
        if len(group) < min_repeat_occurrences:
            continue
        latest_row = max(group, key=lambda x: x["detected_at_utc"])
        repeat_offenders.append(
            RepeatOffenderItem(
                plate_number=str(latest_row["plate_number"]),
                plate_compact=compact,
                total_incidents=len(group),
                confirmed_count=sum(1 for g in group if g["violation_status"] == "CONFIRMED"),
                resolved_count=sum(1 for g in group if g["violation_status"] == "RESOLVED"),
                cameras=sorted({str(g["camera_name"]) for g in group}),
                last_seen_local=format_almaty_datetime(latest_row["detected_at_utc"], tz_name),
            )
        )
    repeat_offenders.sort(key=lambda x: (x.total_incidents, x.confirmed_count), reverse=True)

    avg_dwell = round(dwell_sum / len(period_rows), 2) if period_rows else 0.0

    return DetailedAnalyticsResponse(
        timezone=tz_name,
        generated_at_local=format_almaty_datetime(now_utc, tz_name),
        day= _bucket_counts(day_rows),
        week=_bucket_counts(week_rows),
        month=_bucket_counts(month_rows),
        filtered_period=period_counts,
        resolution_rate_percent=resolution_rate,
        unreadable_plate_count=unreadable_cnt,
        average_dwell_seconds=avg_dwell,
        by_camera=by_camera,
        by_hour=by_hour,
        by_day_part=by_day_part,
        repeat_offenders=repeat_offenders,
        formulas=ANALYTICS_FORMULAS,
    )
