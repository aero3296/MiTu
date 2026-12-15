from decimal import Decimal, ROUND_HALF_UP
from math import ceil

from app.models.schemas import Itinerary

_CENT = Decimal("0.01")


def scale_cost(cost: float, factor: int | Decimal) -> float:
    """按比例缩放费用并按人民币分四舍五入。"""
    return float((Decimal(str(cost)) * Decimal(factor)).quantize(_CENT, rounding=ROUND_HALF_UP))


def _scale(cost: float, factor: Decimal) -> float:
    return scale_cost(cost, factor)


def public_transit(mode: str | None) -> bool:
    return any(word in (mode or "") for word in ("公交", "地铁", "公共交通"))


def scale_party_costs(itinerary: Itinerary) -> None:
    """按出行人数一次性原地缩放新生成行程的预估费用（编辑行程时不调用）。"""
    travelers = itinerary.travelers
    spot_factor = Decimal(travelers)
    half_factor = Decimal(travelers) / Decimal(2)
    hotel_factor = Decimal(ceil(travelers / 2))
    transport_factor = Decimal(ceil(travelers / 4))

    for day in itinerary.days:
        for spot in day.spots:
            spot.estimated_cost = _scale(spot.estimated_cost, spot_factor)
        for meal in day.meals:
            meal.estimated_cost = _scale(meal.estimated_cost, half_factor)
        if day.hotel is not None:
            day.hotel.estimated_cost = _scale(day.hotel.estimated_cost, hotel_factor)
        for item in day.transport:
            factor = half_factor if public_transit(item.mode) else transport_factor
            item.estimated_cost = _scale(item.estimated_cost, factor)
