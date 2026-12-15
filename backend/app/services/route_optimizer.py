"""同日景点地理顺路排序、时段分配与分段交通构建模块。"""

from __future__ import annotations

from math import atan2, cos, radians, sin, sqrt

from app.models.schemas import SpotItem, TransportItem
from app.services.budget_service import _prorate_amounts

_RELAXED_SLOTS = [("10:00", "12:00"), ("14:30", "16:30"), ("17:00", "19:00")]
_STANDARD_SLOTS = [("09:30", "11:30"), ("13:30", "15:30"), ("16:00", "18:00")]


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """计算两个经纬度坐标之间的大圆距离（公里）。"""
    earth_radius_km = 6371.0
    d_lat = radians(lat2 - lat1)
    d_lon = radians(lon2 - lon1)
    a = (
        sin(d_lat / 2) ** 2
        + cos(radians(lat1)) * cos(radians(lat2)) * (sin(d_lon / 2) ** 2)
    )
    return 2 * earth_radius_km * atan2(sqrt(a), sqrt(1 - a))


def sort_spots_by_proximity(
    spots: list[SpotItem],
    origin_lat: float | None = None,
    origin_lon: float | None = None,
) -> list[SpotItem]:
    """当景点均具备经纬度时，使用最近邻策略做顺路重排以减少折返。"""
    if len(spots) <= 1:
        return list(spots)
    if any(spot.latitude is None or spot.longitude is None for spot in spots):
        return list(spots)

    remaining = list(spots)
    ordered: list[SpotItem] = []

    if origin_lat is not None and origin_lon is not None:
        curr_lat = origin_lat
        curr_lon = origin_lon
    else:
        first = remaining.pop(0)
        ordered.append(first)
        curr_lat = float(first.latitude)
        curr_lon = float(first.longitude)

    while remaining:
        nearest_index = min(
            range(len(remaining)),
            key=lambda idx: haversine_km(
                curr_lat,
                curr_lon,
                float(remaining[idx].latitude),
                float(remaining[idx].longitude),
            ),
        )
        next_spot = remaining.pop(nearest_index)
        ordered.append(next_spot)
        curr_lat = float(next_spot.latitude)
        curr_lon = float(next_spot.longitude)

    return ordered


def assign_spot_time_slots(spots: list[SpotItem], pace: str | None = None) -> None:
    """为单日景点分配顺延时间段；单景点仅在缺失时填充默认值。"""
    if not spots:
        return

    slots = _RELAXED_SLOTS if pace == "轻松" else _STANDARD_SLOTS
    if len(spots) == 1:
        if not spots[0].start_time or not spots[0].end_time:
            spots[0].start_time = "10:00"
            spots[0].end_time = "12:00"
        return

    used_default_everywhere = all(
        (spot.start_time in (None, "10:00")) and (spot.end_time in (None, "12:00"))
        for spot in spots
    )
    for index, spot in enumerate(spots):
        default_start, default_end = slots[min(index, len(slots) - 1)]
        if used_default_everywhere or not spot.start_time or not spot.end_time:
            spot.start_time = default_start
            spot.end_time = default_end


def build_daily_transports(
    hotel_name: str | None,
    fallback_origin: str,
    spots: list[SpotItem],
    total_cost: float,
    mode: str,
    duration: str,
) -> list[TransportItem]:
    """根据当日景点顺序生成分段交通安排，并保持费用总和精确一致。"""
    if not spots:
        return []

    origin = hotel_name or fallback_origin
    segments: list[tuple[str, str]] = [(origin, spots[0].name)]
    for index in range(len(spots) - 1):
        segments.append((spots[index].name, spots[index + 1].name))

    segment_costs = _prorate_amounts(total_cost, [1.0] * len(segments))
    return [
        TransportItem(
            mode=mode,
            from_place=from_place,
            to_place=to_place,
            estimated_cost=cost,
            duration=duration,
        )
        for (from_place, to_place), cost in zip(segments, segment_costs)
    ]
