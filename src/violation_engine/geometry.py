"""Normalized polygon geometry and configurable vehicle anchor point evaluation."""

from __future__ import annotations

import math

from violation_engine.models import AnchorMethod, NormalizedPoint


def clamp01(val: float) -> float:
    return max(0.0, min(1.0, float(val)))


def compute_anchor_point(
    bbox: tuple[float, float, float, float],
    frame_width: int,
    frame_height: int,
    method: AnchorMethod = AnchorMethod.BOTTOM_CENTER,
) -> NormalizedPoint:
    """Compute normalized [0..1] reference anchor point for a pixel-space bbox."""
    x1, y1, x2, y2 = bbox
    w = float(frame_width)
    h = float(frame_height)

    if method == AnchorMethod.CENTER:
        nx = clamp01(((x1 + x2) * 0.5) / w)
        ny = clamp01(((y1 + y2) * 0.5) / h)
        return NormalizedPoint(x=nx, y=ny)

    # Default & primary anchor: bottom-center of bounding box
    nx = clamp01(((x1 + x2) * 0.5) / w)
    ny = clamp01(y2 / h)
    return NormalizedPoint(x=nx, y=ny)


def _point_on_segment(
    px: float,
    py: float,
    ax: float,
    ay: float,
    bx: float,
    by: float,
    eps: float = 1e-9,
) -> bool:
    cross = (px - ax) * (by - ay) - (py - ay) * (bx - ax)
    if abs(cross) > eps:
        return False
    dot = (px - ax) * (bx - ax) + (py - ay) * (by - ay)
    if dot < -eps:
        return False
    sq_len = (bx - ax) ** 2 + (by - ay) ** 2
    return dot <= sq_len + eps


def point_in_polygon(point: NormalizedPoint, polygon: list[NormalizedPoint]) -> bool:
    """Ray-casting point-in-polygon check in normalized [0..1] coordinates (inclusive of boundary)."""
    n = len(polygon)
    if n < 3:
        return False

    px, py = point.x, point.y
    inside = False
    for i in range(n):
        a = polygon[i]
        b = polygon[(i + 1) % n]
        if _point_on_segment(px, py, a.x, a.y, b.x, b.y):
            return True
        intersects = ((a.y > py) != (b.y > py)) and (
            px < (b.x - a.x) * (py - a.y) / ((b.y - a.y) + 1e-15) + a.x
        )
        if intersects:
            inside = not inside
    return inside


def is_vehicle_in_zone(
    bbox: tuple[float, float, float, float],
    frame_width: int,
    frame_height: int,
    polygon: list[NormalizedPoint],
    method: AnchorMethod = AnchorMethod.BOTTOM_CENTER,
) -> tuple[bool, NormalizedPoint]:
    """Determine if a vehicle bbox is inside a zone polygon using the configured AnchorMethod."""
    primary_anchor = compute_anchor_point(bbox, frame_width, frame_height, method=method)

    if method in (AnchorMethod.BOTTOM_CENTER, AnchorMethod.CENTER):
        return point_in_polygon(primary_anchor, polygon), primary_anchor

    if method == AnchorMethod.BOTTOM_FOOTPRINT_MAJORITY:
        x1, _, x2, y2 = bbox
        w = float(frame_width)
        h = float(frame_height)
        ny = clamp01(y2 / h)
        pts = [
            NormalizedPoint(x=clamp01(x1 / w), y=ny),
            primary_anchor,
            NormalizedPoint(x=clamp01(x2 / w), y=ny),
        ]
        inside_votes = sum(1 for pt in pts if point_in_polygon(pt, polygon))
        return inside_votes >= 2, primary_anchor

    return point_in_polygon(primary_anchor, polygon), primary_anchor


def normalized_distance(a: NormalizedPoint, b: NormalizedPoint) -> float:
    """Euclidean distance between two normalized points."""
    return math.hypot(a.x - b.x, a.y - b.y)
