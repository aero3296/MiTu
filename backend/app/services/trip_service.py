from __future__ import annotations

import logging
import time
from datetime import timedelta
from typing import Callable
from uuid import uuid4

from app.agents.trip_planner_agent import (
    DynamicPlannerDayDraft,
    DynamicPlannerDraft,
    collect_trip_context,
    generate_day_edit_draft,
    generate_dynamic_planner_draft,
    generate_planner_draft,
)
from app.config import ENABLE_AMAP_ENRICHMENT
from app.models.schemas import (
    BudgetBreakdown,
    DayPlan,
    HotelItem,
    Itinerary,
    MealItem,
    SpotItem,
    TokenUsage,
    TransportItem,
    TripEditRequest,
    TripRequest,
)
from app.services.budget_service import (
    _estimate_ticket_cost,
    _prorate_amounts,
    _refresh_budget_breakdown,
    allocate_daily_budgets,
)
from app.services.fallback_candidates import extract_fallback_candidates
from app.services.map_service import enrich_itinerary_with_map_data
from app.services.offline_spots import supplement_meals, supplement_spots
from app.services.party_costs import scale_cost, scale_party_costs
from app.services.place_candidate_service import (
    CityCandidatePool,
    PlaceCandidate,
    PlaceCandidateCategory,
)
from app.services.route_optimizer import (
    assign_spot_time_slots,
    build_daily_transports,
    sort_spots_by_proximity,
)

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[str, str, int], None]

TECHNICAL_TIP_KEYWORDS = (
    "LLM",
    "RAG",
    "LangChain",
    "Chroma",
    "演示",
    "测试",
    "规则",
    "模型",
    "源码",
    "trip_service",
)


def _emit_progress(
    progress_callback: ProgressCallback | None,
    stage: str,
    message: str,
    percent: int,
) -> None:
    if progress_callback is not None:
        progress_callback(stage, message, percent)


def _target_daily_counts(pace: str | None) -> tuple[int, int]:
    """根据旅行节奏返回每天目标 (景点数, 餐饮数)。"""
    if pace == "紧凑":
        return 3, 2
    if pace == "适中":
        return 2, 2
    return 1, 1


def _clean_user_tips(tips: list[str], destination: str | None = None) -> list[str]:
    """过滤内部实现说明，只保留用户真正能用到的旅行建议。"""
    cleaned_tips: list[str] = []
    for tip in tips:
        normalized_tip = tip.strip()
        if not normalized_tip:
            continue
        if any(keyword in normalized_tip for keyword in TECHNICAL_TIP_KEYWORDS):
            continue
        if normalized_tip not in cleaned_tips:
            cleaned_tips.append(normalized_tip)

    if cleaned_tips:
        return cleaned_tips

    place_text = destination or "目的地"
    return [
        f"建议根据{place_text}当天实时天气准备雨具或薄外套，早晚和临水区域体感可能偏凉。",
        "古镇、生态廊道和石板路更适合慢慢走，鞋子尽量选择舒适防滑的款式。",
        "热门景点建议错峰出发，给拍照、用餐和交通预留更从容的缓冲时间。",
    ]


def _requests_no_fixed_spot(instruction: str) -> bool:
    """识别明确取消景点的指令，避免把“不要安排太满”误判为空行程。"""
    normalized = "".join(instruction.split())
    return any(
        phrase in normalized
        for phrase in (
            "不要安排景点",
            "不安排景点",
            "取消景点",
            "不去景点",
            "改成自由活动",
        )
    )


def _reorder_multi_spot_days(itinerary: Itinerary) -> None:
    """当高德补全提供坐标后，对单日多景点执行顺路重排并同步衔接交通。"""
    for day in itinerary.days:
        if len(day.spots) <= 1:
            continue
        origin_lat = day.hotel.latitude if day.hotel is not None else None
        origin_lon = day.hotel.longitude if day.hotel is not None else None
        reordered = sort_spots_by_proximity(day.spots, origin_lat=origin_lat, origin_lon=origin_lon)
        if [spot.name for spot in reordered] == [spot.name for spot in day.spots]:
            continue
        day.spots = reordered
        total_transport_cost = round(sum(item.estimated_cost for item in day.transport), 2)
        mode = day.transport[0].mode if day.transport else "打车"
        duration = day.transport[0].duration if day.transport and day.transport[0].duration else "30 分钟"
        day.transport = build_daily_transports(
            hotel_name=day.hotel.name if day.hotel is not None else None,
            fallback_origin=f"{itinerary.destination} 出发点",
            spots=day.spots,
            total_cost=total_transport_cost,
            mode=mode,
            duration=duration,
        )


def _maybe_enrich_itinerary_with_map_data(
    itinerary: Itinerary,
    city: str | None = None,
    request_budget: float | None = None,
) -> Itinerary:
    """按开关补充地图信息，并在最后统一刷新预算。"""
    if ENABLE_AMAP_ENRICHMENT:
        started_at = time.perf_counter()
        try:
            itinerary = enrich_itinerary_with_map_data(itinerary, city=city)
            _reorder_multi_spot_days(itinerary)
        except Exception as exc:
            logger.warning("地图数据补全失败，已跳过：%s", exc)
        logger.info("地图补全耗时: %.1fms", (time.perf_counter() - started_at) * 1000)

    return _refresh_budget_breakdown(itinerary, request_budget=request_budget)


def _validated_dynamic_draft(
    draft: DynamicPlannerDraft | None,
    candidate_pool: CityCandidatePool,
    day_count: int,
) -> DynamicPlannerDraft | None:
    """拒绝包含候选池外 ID 或重复 day_index 的动态 Planner 结果。"""
    if draft is None:
        return None

    candidate_ids = {
        category: {
            candidate.poi_id
            for candidate in candidate_pool.candidates_for(category)
        }
        for category in PlaceCandidateCategory
    }
    if draft.hotel_poi_id not in candidate_ids[PlaceCandidateCategory.HOTEL]:
        return None
    if sorted(day.day_index for day in draft.days) != list(range(1, day_count + 1)):
        return None

    for day in draft.days:
        if day.spot_poi_id not in candidate_ids[PlaceCandidateCategory.SPOT]:
            return None
        if any(pid not in candidate_ids[PlaceCandidateCategory.SPOT] for pid in day.extra_spot_poi_ids):
            return None
        if day.meal_poi_id not in candidate_ids[PlaceCandidateCategory.MEAL]:
            return None
        if any(pid not in candidate_ids[PlaceCandidateCategory.MEAL] for pid in day.extra_meal_poi_ids):
            return None

    return draft


def _candidate_map(
    candidate_pool: CityCandidatePool,
    category: PlaceCandidateCategory,
) -> dict[str, PlaceCandidate]:
    return {
        candidate.poi_id: candidate
        for candidate in candidate_pool.candidates_for(category)
    }


def _build_dynamic_day_selections(
    day_count: int,
    target_spots: int,
    target_meals: int,
    draft: DynamicPlannerDraft | None,
    spots: list[PlaceCandidate],
    meals: list[PlaceCandidate],
    spot_by_id: dict[str, PlaceCandidate],
    meal_by_id: dict[str, PlaceCandidate],
) -> list[tuple[list[tuple[PlaceCandidate, str, str | None, str | None]], list[tuple[PlaceCandidate, str]], DynamicPlannerDayDraft | None]]:
    """为动态城市每天分配景点与餐饮候选，确保同日及优先跨天不重复。"""
    used_spot_ids: set[str] = set()
    used_meal_ids: set[str] = set()
    primary_entries: list[tuple[list[tuple[PlaceCandidate, str, str | None, str | None]], list[tuple[PlaceCandidate, str]], DynamicPlannerDayDraft | None]] = []

    for index in range(day_count):
        day_number = index + 1
        planner_day = (
            next((day for day in draft.days if day.day_index == day_number), None)
            if draft is not None
            else None
        )
        if planner_day is not None:
            main_spot = spot_by_id[planner_day.spot_poi_id]
            day_spot_list: list[tuple[PlaceCandidate, str, str | None, str | None]] = [
                (main_spot, planner_day.spot_reason, planner_day.spot_start_time, planner_day.spot_end_time)
            ]
            day_spot_seen = {main_spot.poi_id}
            used_spot_ids.add(main_spot.poi_id)
            for extra_id in planner_day.extra_spot_poi_ids:
                if extra_id not in day_spot_seen:
                    day_spot_seen.add(extra_id)
                    used_spot_ids.add(extra_id)
                    day_spot_list.append((spot_by_id[extra_id], "同日顺路安排，体验当地特色风貌。", None, None))

            main_meal = meal_by_id[planner_day.meal_poi_id]
            day_meal_list: list[tuple[PlaceCandidate, str]] = [(main_meal, planner_day.meal_notes)]
            day_meal_seen = {main_meal.poi_id}
            used_meal_ids.add(main_meal.poi_id)
            for extra_id in planner_day.extra_meal_poi_ids:
                if extra_id not in day_meal_seen:
                    day_meal_seen.add(extra_id)
                    used_meal_ids.add(extra_id)
                    day_meal_list.append((meal_by_id[extra_id], "精选顺路餐厅，可按需点餐。"))
        else:
            main_spot = spots[index % len(spots)]
            used_spot_ids.add(main_spot.poi_id)
            day_spot_list = [(main_spot, "该地点来自当前城市的高德 POI 候选池。", "10:00", "12:00")]

            main_meal = meals[index % len(meals)]
            used_meal_ids.add(main_meal.poi_id)
            day_meal_list = [(main_meal, "餐厅来自当前城市的高德 POI 候选池，请以实际营业信息为准。")]

        primary_entries.append((day_spot_list, day_meal_list, planner_day))

    # 仅在未满目标数量且候选池仍有未使用真实 POI 时，按天轮询补充额外景点与餐饮
    remaining_spots = [c for c in spots if c.poi_id not in used_spot_ids]
    remaining_meals = [c for c in meals if c.poi_id not in used_meal_ids]

    for extra_round in range(1, target_spots):
        for day_spot_list, _, _ in primary_entries:
            if len(day_spot_list) > extra_round or not remaining_spots:
                continue
            day_seen = {c.poi_id for c, *_ in day_spot_list}
            picked = next((c for c in remaining_spots if c.poi_id not in day_seen), None)
            if picked is not None:
                remaining_spots.remove(picked)
                day_spot_list.append((picked, "同日顺路增补的高德真实景点候选。", None, None))

    for extra_round in range(1, target_meals):
        for _, day_meal_list, _ in primary_entries:
            if len(day_meal_list) > extra_round or not remaining_meals:
                continue
            day_seen = {c.poi_id for c, _ in day_meal_list}
            picked = next((c for c in remaining_meals if c.poi_id not in day_seen), None)
            if picked is not None:
                remaining_meals.remove(picked)
                day_meal_list.append((picked, "精选顺路餐厅候选，建议结合行程时间就餐。"))

    return primary_entries


def generate_dynamic_trip_itinerary(
    request: TripRequest,
    candidate_pool: CityCandidatePool,
    progress_callback: ProgressCallback | None = None,
) -> Itinerary:
    """使用地图候选生成动态城市行程，所有展示实体都由 POI ID 回填。"""
    day_count = max((request.end_date - request.start_date).days + 1, 1)
    target_spots, target_meals = _target_daily_counts(request.pace)

    _emit_progress(progress_callback, "generating_plan", "正在编排动态城市每日行程...", 60)
    planner_start = time.perf_counter()
    raw_draft, planner_usage = generate_dynamic_planner_draft(
        request=request,
        candidate_pool=candidate_pool,
        day_count=day_count,
    )
    logger.info("动态 Planner 耗时: %.1fms", (time.perf_counter() - planner_start) * 1000)
    draft = _validated_dynamic_draft(raw_draft, candidate_pool, day_count)

    spots = candidate_pool.candidates_for(PlaceCandidateCategory.SPOT)
    meals = candidate_pool.candidates_for(PlaceCandidateCategory.MEAL)
    hotels = candidate_pool.candidates_for(PlaceCandidateCategory.HOTEL)
    if not spots or not meals or not hotels:
        raise ValueError("动态城市候选池缺少景点、餐饮或住宿，无法生成行程。")

    spot_by_id = _candidate_map(candidate_pool, PlaceCandidateCategory.SPOT)
    meal_by_id = _candidate_map(candidate_pool, PlaceCandidateCategory.MEAL)
    hotel_by_id = _candidate_map(candidate_pool, PlaceCandidateCategory.HOTEL)
    selected_hotel = hotel_by_id[draft.hotel_poi_id] if draft is not None else hotels[0]

    day_selections = _build_dynamic_day_selections(
        day_count=day_count,
        target_spots=target_spots,
        target_meals=target_meals,
        draft=draft,
        spots=spots,
        meals=meals,
        spot_by_id=spot_by_id,
        meal_by_id=meal_by_id,
    )

    daily_spot_costs: list[list[float]] = []
    for day_spot_list, _, _ in day_selections:
        daily_spot_costs.append(
            [_estimate_ticket_cost(spot.name, spot.type_name) for spot, *_ in day_spot_list]
        )
    ticket_total = round(sum(cost for costs in daily_spot_costs for cost in costs), 2)

    daily_hotel_costs, daily_meal_costs, daily_transport_costs = allocate_daily_budgets(
        budget=request.budget,
        day_count=day_count,
        start_date=request.start_date,
        preferences=request.preferences,
        pace=request.pace,
        hotel_level=request.hotel_level,
        ticket_total=ticket_total,
    )

    _emit_progress(progress_callback, "enriching_map", "正在进行顺路排序与路线预算拆分...", 85)
    days: list[DayPlan] = []
    for index, (day_spot_list, day_meal_list, planner_day) in enumerate(day_selections):
        daily_note = (
            planner_day.daily_note
            if planner_day is not None
            else "按真实地点候选安排，出发前请再次确认开放时间和交通情况。"
        )
        theme = (
            planner_day.theme
            if planner_day is not None
            else f"{request.destination}第 {index + 1} 天探索"
        )
        current_date = request.start_date + timedelta(days=index)

        day_spot_items = [
            SpotItem(
                name=spot.name,
                start_time=start_time,
                end_time=end_time,
                description=reason,
                estimated_cost=daily_spot_costs[index][spot_idx],
                location=spot.district or spot.city or request.destination,
                image_url=spot.image_url,
                address=spot.address,
                latitude=spot.latitude,
                longitude=spot.longitude,
                poi_id=spot.poi_id,
            )
            for spot_idx, (spot, reason, start_time, end_time) in enumerate(day_spot_list)
        ]
        day_spot_items = sort_spots_by_proximity(
            day_spot_items,
            origin_lat=selected_hotel.latitude,
            origin_lon=selected_hotel.longitude,
        )
        assign_spot_time_slots(day_spot_items, pace=request.pace)

        meal_cost_splits = _prorate_amounts(daily_meal_costs[index], [1.0] * len(day_meal_list))
        meal_labels = ["午餐", "晚餐", "加餐"]
        day_meal_items = [
            MealItem(
                name=meal.name,
                meal_type=meal_labels[min(meal_idx, len(meal_labels) - 1)],
                estimated_cost=meal_cost_splits[meal_idx],
                notes=meal_notes,
                address=meal.address,
                latitude=meal.latitude,
                longitude=meal.longitude,
                poi_id=meal.poi_id,
                image_url=meal.image_url,
            )
            for meal_idx, (meal, meal_notes) in enumerate(day_meal_list)
        ]

        day_transports = build_daily_transports(
            hotel_name=selected_hotel.name,
            fallback_origin=request.destination,
            spots=day_spot_items,
            total_cost=daily_transport_costs[index],
            mode="公共交通 / 打车",
            duration="请以实时地图路线为准",
        )

        days.append(
            DayPlan(
                day_index=index + 1,
                date=current_date,
                theme=theme,
                spots=day_spot_items,
                meals=day_meal_items,
                hotel=HotelItem(
                    name=selected_hotel.name,
                    level=request.hotel_level or "舒适型",
                    estimated_cost=daily_hotel_costs[index],
                    location=(
                        selected_hotel.district
                        or selected_hotel.city
                        or request.destination
                    ),
                    address=selected_hotel.address,
                    latitude=selected_hotel.latitude,
                    longitude=selected_hotel.longitude,
                    poi_id=selected_hotel.poi_id,
                    image_url=selected_hotel.image_url,
                ),
                transport=day_transports,
                notes=[
                    f"当前旅行节奏：{request.pace or '适中'}",
                    daily_note,
                    "门票、餐饮、住宿和交通金额均为预算估算，不代表实时可订价格。",
                ],
            )
        )

    preference_text = "、".join(request.preferences) if request.preferences else "常规旅行体验"
    summary = (
        draft.summary
        if draft is not None
        else f"这是一份为{request.destination}生成的 {day_count} 日动态行程，偏好重点为：{preference_text}。"
    )
    tips = _clean_user_tips(
        draft.tips if draft is not None else [],
        request.destination,
    )
    source_notes = [
        "本行程的景点、餐饮和住宿实体均由本次高德 POI 候选池回填。",
        "预算为规划估算，地点开放、营业和可订状态请以出发前实时信息为准。",
    ]
    if raw_draft is not None and draft is None:
        source_notes.append("动态 Planner 返回了候选池外数据，已自动改用真实候选规则方案。")
    elif draft is None:
        source_notes.append("动态 Planner 当前不可用，已使用真实 POI 候选生成规则方案。")

    itinerary = Itinerary(
        trip_id=f"trip_{uuid4().hex}",
        travelers=request.travelers,
        budget_limit=request.budget,
        destination=request.destination,
        summary=summary,
        days=days,
        estimated_budget=0.0,
        budget_breakdown=BudgetBreakdown(),
        tips=tips,
        source_notes=source_notes,
        token_usage=TokenUsage(
            planner_prompt_tokens=planner_usage.get("prompt_tokens", 0),
            planner_completion_tokens=planner_usage.get("completion_tokens", 0),
        ),
    )
    scale_party_costs(itinerary)
    return _refresh_budget_breakdown(itinerary, request_budget=request.budget)


def _assign_offline_entities_by_day(
    candidates: list[str],
    day_count: int,
    per_day_target: int,
) -> list[list[str]]:
    """优先保证每天有 1 个主实体，剩余真实候选再轮流补充为第 2/3 个。"""
    grouped: list[list[str]] = [[] for _ in range(day_count)]
    if not candidates or day_count <= 0:
        return grouped

    for day_idx in range(min(day_count, len(candidates))):
        grouped[day_idx].append(candidates[day_idx])

    cursor = day_count
    for extra_round in range(1, per_day_target):
        for day_idx in range(day_count):
            if cursor >= len(candidates):
                return grouped
            candidate = candidates[cursor]
            cursor += 1
            if candidate not in grouped[day_idx]:
                grouped[day_idx].append(candidate)
    return grouped


def generate_trip_itinerary(
    request: TripRequest,
    progress_callback: ProgressCallback | None = None,
) -> Itinerary:
    """生成完整 itinerary，支持本地 RAG 与按节奏每日多景点/多餐饮规划。"""
    day_count = max((request.end_date - request.start_date).days + 1, 1)
    target_spots, target_meals = _target_daily_counts(request.pace)

    _emit_progress(progress_callback, "retrieving_context", "正在检索本地攻略上下文...", 35)
    rag_start = time.perf_counter()
    rag_contexts, rewrite_usage, rerank_usage, embedding_usage = collect_trip_context(
        destination=request.destination,
        preferences=request.preferences,
        pace=request.pace,
        special_notes=request.special_notes,
    )
    logger.info("RAG 上下文检索耗时: %.1fms", (time.perf_counter() - rag_start) * 1000)

    _emit_progress(progress_callback, "generating_plan", "正在编排每日行程与预算...", 68)
    planner_start = time.perf_counter()
    llm_draft, planner_usage = generate_planner_draft(request, rag_contexts, day_count)
    logger.info("本地攻略 Planner 耗时: %.1fms", (time.perf_counter() - planner_start) * 1000)

    token_usage = TokenUsage(
        rewrite_prompt_tokens=rewrite_usage.get("prompt_tokens", 0),
        rewrite_completion_tokens=rewrite_usage.get("completion_tokens", 0),
        embedding_prompt_tokens=embedding_usage.get("prompt_tokens", 0),
        embedding_completion_tokens=embedding_usage.get("completion_tokens", 0),
        planner_prompt_tokens=planner_usage.get("prompt_tokens", 0),
        planner_completion_tokens=planner_usage.get("completion_tokens", 0),
        rerank_prompt_tokens=rerank_usage.get("prompt_tokens", 0),
        rerank_completion_tokens=rerank_usage.get("completion_tokens", 0),
    )
    logger.info(
        "[token_usage] rewrite=%s/%s rerank=%s/%s embedding=%s/%s planner=%s/%s total=%s",
        token_usage.rewrite_prompt_tokens,
        token_usage.rewrite_completion_tokens,
        token_usage.rerank_prompt_tokens,
        token_usage.rerank_completion_tokens,
        token_usage.embedding_prompt_tokens,
        token_usage.embedding_completion_tokens,
        token_usage.planner_prompt_tokens,
        token_usage.planner_completion_tokens,
        token_usage.total_tokens,
    )

    fallback_candidates = extract_fallback_candidates(rag_contexts)
    fallback_spot_names = fallback_candidates["spots"]
    fallback_meal_names = fallback_candidates["meals"]
    if llm_draft is None:
        fallback_spot_names = supplement_spots(
            request.destination,
            fallback_spot_names,
            day_count * target_spots,
        )
        fallback_meal_names = supplement_meals(
            request.destination,
            fallback_meal_names,
            day_count * target_meals,
        )
    fallback_hotel_names = fallback_candidates["hotels"]
    fallback_hotel_name = fallback_hotel_names[0] if fallback_hotel_names else None

    offline_spots_by_day = (
        _assign_offline_entities_by_day(fallback_spot_names, day_count, target_spots)
        if llm_draft is None
        else []
    )
    offline_meals_by_day = (
        _assign_offline_entities_by_day(fallback_meal_names, day_count, target_meals)
        if llm_draft is None
        else []
    )

    raw_days: list[dict[str, object]] = []
    ticket_costs: list[float] = []
    for index in range(day_count):
        day_number = index + 1
        current_date = request.start_date + timedelta(days=index)
        llm_day = (
            next((item for item in llm_draft.days if item.day_index == day_number), None)
            if llm_draft is not None
            else None
        )

        day_spots_spec: list[dict[str, object]] = []
        if llm_day is not None:
            seen_spot_names: set[str] = set()
            candidates_spec = [
                (llm_day.spot_name, llm_day.spot_description, None, None),
                *[
                    (s.name, s.description or "顺路游览景点。", s.start_time, s.end_time)
                    for s in llm_day.extra_spots
                ],
            ]
            for name, desc, start_t, end_t in candidates_spec:
                clean_name = name.strip()
                if clean_name and clean_name not in seen_spot_names:
                    seen_spot_names.add(clean_name)
                    day_spots_spec.append(
                        {
                            "name": clean_name,
                            "description": desc,
                            "start_time": start_t,
                            "end_time": end_t,
                            "cost": _estimate_ticket_cost(clean_name, desc),
                        }
                    )
        else:
            for spot_name in offline_spots_by_day[index]:
                desc = "根据本地攻略检索到的景点信息安排。"
                day_spots_spec.append(
                    {
                        "name": spot_name,
                        "description": desc,
                        "start_time": None,
                        "end_time": None,
                        "cost": _estimate_ticket_cost(spot_name, desc),
                    }
                )

        day_meals_spec: list[dict[str, str]] = []
        if llm_day is not None:
            seen_meal_names: set[str] = set()
            meal_specs = [
                (llm_day.meal_name, "午餐", llm_day.meal_notes),
                *[
                    (m.name, m.meal_type or "晚餐", m.notes or "顺路特色餐饮。")
                    for m in llm_day.extra_meals
                ],
            ]
            for m_name, m_type, m_notes in meal_specs:
                clean_m_name = m_name.strip()
                if clean_m_name and clean_m_name not in seen_meal_names:
                    seen_meal_names.add(clean_m_name)
                    day_meals_spec.append(
                        {"name": clean_m_name, "meal_type": m_type, "notes": m_notes}
                    )
        else:
            meal_types = ["午餐", "晚餐", "加餐"]
            for m_idx, meal_name in enumerate(offline_meals_by_day[index]):
                day_meals_spec.append(
                    {
                        "name": meal_name,
                        "meal_type": meal_types[min(m_idx, len(meal_types) - 1)],
                        "notes": "来自本地攻略的餐饮条目。",
                    }
                )

        theme = llm_day.theme if llm_day is not None else f"{request.destination} 第 {day_number} 天轻松游"
        daily_note = (
            llm_day.daily_note
            if llm_day is not None
            else "今天以轻松游览为主，建议根据体力和天气灵活调整停留时间。"
        )
        unavailable_notes: list[str] = []
        if llm_day is None and not day_spots_spec:
            unavailable_notes.append("未从当前攻略检索到景点信息，今天未安排景点。")
        if llm_day is None and not day_meals_spec:
            unavailable_notes.append("未从当前攻略检索到餐饮信息，今天未安排餐饮。")
        if fallback_hotel_name is None:
            unavailable_notes.append("未从当前攻略检索到住宿信息，未安排住宿。")

        day_ticket_cost = round(sum(float(item["cost"]) for item in day_spots_spec), 2)
        raw_days.append(
            {
                "day_index": day_number,
                "date": current_date,
                "theme": theme,
                "spots": day_spots_spec,
                "meals": day_meals_spec,
                "daily_note": daily_note,
                "unavailable_notes": unavailable_notes,
            }
        )
        ticket_costs.append(day_ticket_cost)

    ticket_total = round(sum(ticket_costs), 2)
    daily_hotel_costs, daily_meal_costs, daily_transport_costs = allocate_daily_budgets(
        budget=request.budget,
        day_count=day_count,
        start_date=request.start_date,
        preferences=request.preferences,
        pace=request.pace,
        hotel_level=request.hotel_level,
        ticket_total=ticket_total,
    )

    hotel_level = request.hotel_level or "舒适型"
    days: list[DayPlan] = []
    for index, raw_day in enumerate(raw_days):
        spots_spec = raw_day["spots"]  # type: ignore[assignment]
        meals_spec = raw_day["meals"]  # type: ignore[assignment]

        spot_items = [
            SpotItem(
                name=str(item["name"]),
                start_time=item["start_time"] if isinstance(item["start_time"], str) else None,
                end_time=item["end_time"] if isinstance(item["end_time"], str) else None,
                description=str(item["description"]),
                estimated_cost=float(item["cost"]),
                location=request.destination,
            )
            for item in spots_spec
        ]
        assign_spot_time_slots(spot_items, pace=request.pace)

        meal_cost_splits = _prorate_amounts(daily_meal_costs[index], [1.0] * len(meals_spec))
        meal_items = [
            MealItem(
                name=str(item["name"]),
                meal_type=str(item["meal_type"]),
                estimated_cost=meal_cost_splits[m_idx],
                notes=str(item["notes"]),
            )
            for m_idx, item in enumerate(meals_spec)
        ]

        day_transports = build_daily_transports(
            hotel_name=None,
            fallback_origin=f"{request.destination} 出发点",
            spots=spot_items,
            total_cost=daily_transport_costs[index],
            mode="打车",
            duration="30 分钟",
        )

        daily_notes = [
            f"当前旅行节奏：{request.pace or '适中'}",
            str(raw_day["daily_note"]),
            *[str(note) for note in raw_day["unavailable_notes"]],
        ]
        day_plan = DayPlan(
            day_index=int(raw_day["day_index"]),
            date=raw_day["date"],
            theme=str(raw_day["theme"]),
            spots=spot_items,
            meals=meal_items,
            hotel=(
                HotelItem(
                    name=fallback_hotel_name,
                    level=hotel_level,
                    estimated_cost=daily_hotel_costs[index],
                    location=request.destination,
                )
                if fallback_hotel_name
                else None
            ),
            transport=day_transports,
            notes=daily_notes,
        )
        days.append(day_plan)

    preference_text = "、".join(request.preferences) if request.preferences else "常规旅行体验"
    source_notes = [
        "Itinerary is assembled by trip_service.py and can optionally use LangChain structured output.",
    ]
    source_notes.extend(rag_contexts[:2])

    tips = (
        llm_draft.tips
        if llm_draft is not None and llm_draft.tips
        else [
            f"建议根据{request.destination}当天实时天气准备雨具或薄外套。",
            "古镇、生态廊道和石板路更适合慢慢走，鞋子尽量选择舒适防滑的款式。",
        ]
    )
    if any("骑行" in context for context in rag_contexts):
        tips.append("如计划骑行，请以当地实时路况和可通行区域为准。")
    tips = _clean_user_tips(tips, request.destination)

    summary = (
        llm_draft.summary
        if llm_draft is not None
        else (
            f"这是一份为 {request.destination} 生成的 {day_count} 日行程，偏好重点为：{preference_text}。"
            "未检索到的信息不会以虚构地点补充。"
        )
    )

    if llm_draft is None:
        tips.insert(0, "当前使用本地攻略规划，未联网核实营业时间与价格。")
        if len(fallback_spot_names) < day_count:
            tips.insert(0, "本地景点资料不足，部分日期暂未安排景点。")

    itinerary = Itinerary(
        trip_id=f"trip_{uuid4().hex}",
        travelers=request.travelers,
        budget_limit=request.budget,
        destination=request.destination,
        summary=summary,
        days=days,
        estimated_budget=0.0,
        budget_breakdown=BudgetBreakdown(),
        tips=tips,
        source_notes=source_notes,
        token_usage=token_usage,
    )
    scale_party_costs(itinerary)

    _emit_progress(progress_callback, "enriching_map", "正在补全地图坐标与顺路路线...", 88)
    return _maybe_enrich_itinerary_with_map_data(
        itinerary,
        city=request.destination,
        request_budget=request.budget,
    )


def edit_trip_itinerary(request: TripEditRequest) -> Itinerary:
    """优先使用 LLM 编辑单日行程，失败时回退到规则编辑。"""
    updated_itinerary = request.current_itinerary.model_copy(deep=True)

    target_day = next(
        (day for day in updated_itinerary.days if request.edit_scope == f"day_{day.day_index}"),
        None,
    )
    if target_day is None:
        raise ValueError("无效的行程日期")

    edit_token_usage = {"prompt_tokens": 0, "completion_tokens": 0}
    day_uses_candidate_pool = bool(
        target_day.hotel is not None
        and target_day.hotel.poi_id
        and target_day.spots
        and target_day.spots[0].poi_id
        and target_day.meals
        and target_day.meals[0].poi_id
    )
    day_edit_draft, edit_token_usage = generate_day_edit_draft(request, target_day)
    if day_edit_draft is not None:
        target_day.theme = day_edit_draft.theme
        if target_day.spots:
            spot_is_grounded = (
                day_uses_candidate_pool
                and target_day.spots[0].poi_id is not None
            )
            if not spot_is_grounded:
                target_day.spots[0].name = day_edit_draft.spot_name
            target_day.spots[0].description = day_edit_draft.spot_description
            target_day.spots[0].estimated_cost = scale_cost(
                _estimate_ticket_cost(
                    target_day.spots[0].name,
                    day_edit_draft.spot_description,
                ),
                updated_itinerary.travelers,
            )
            if not spot_is_grounded:
                target_day.spots[0].address = None
                target_day.spots[0].latitude = None
                target_day.spots[0].longitude = None
                target_day.spots[0].poi_id = None
        if target_day.meals:
            if not day_uses_candidate_pool:
                target_day.meals[0].name = day_edit_draft.meal_name
            target_day.meals[0].notes = day_edit_draft.meal_notes

        if target_day.notes:
            target_day.notes[-1] = day_edit_draft.daily_note
        else:
            target_day.notes.append(day_edit_draft.daily_note)
    else:
        if "轻松" in request.user_instruction and "已调整为更轻松" not in (target_day.theme or ""):
            target_day.theme = f"{target_day.theme}（已调整为更轻松）"
            target_day.notes.append("已根据用户要求把节奏调整得更轻松。")

    if target_day.spots and _requests_no_fixed_spot(request.user_instruction):
        removed_spot_names = {spot.name for spot in target_day.spots}
        target_day.spots = []
        target_day.transport = [
            transport
            for transport in target_day.transport
            if transport.from_place not in removed_spot_names
            and transport.to_place not in removed_spot_names
        ]
        target_day.notes.append(
            "已根据你的要求取消固定景点，保留自由活动时间。"
        )

    if updated_itinerary.days == request.current_itinerary.days:
        updated_itinerary.edit_status = "unchanged"
        return updated_itinerary

    updated_itinerary.edit_status = "applied"
    updated_itinerary.source_notes.append(
        f"已根据用户编辑指令更新行程：{request.user_instruction}"
    )
    updated_itinerary.tips = _clean_user_tips(
        updated_itinerary.tips,
        updated_itinerary.destination,
    )
    updated_itinerary.tips.append("已根据你的修改要求更新目标日期，出发前建议再确认当天交通、天气和景点开放情况。")

    updated_itinerary.token_usage = TokenUsage(
        rewrite_prompt_tokens=0,
        rewrite_completion_tokens=0,
        planner_prompt_tokens=edit_token_usage.get("prompt_tokens", 0),
        planner_completion_tokens=edit_token_usage.get("completion_tokens", 0),
    )

    reference_budget = updated_itinerary.budget_limit
    if reference_budget is None:
        reference_budget = (
            updated_itinerary.estimated_budget or updated_itinerary.budget_breakdown.total or None
        )
    return _maybe_enrich_itinerary_with_map_data(
        updated_itinerary,
        city=updated_itinerary.destination,
        request_budget=reference_budget,
    )
