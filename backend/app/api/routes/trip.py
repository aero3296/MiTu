import json
import logging
import queue
import threading
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from app.models.schemas import (
    Itinerary,
    TokenStatsResponse,
    TripDetailResponse,
    TripEditRequest,
    TripListResponse,
    TripRequest,
    TripSaveRequest,
)
from app.services.city_registry_service import CityCoverageTier
from app.services.city_resolver_service import (
    CityResolutionUnavailableError,
    resolve_city,
)
from app.services.place_candidate_service import (
    CandidateCollectionUnavailableError,
    PlaceCandidateCategory,
    collect_city_candidate_pool,
)
from app.services.storage_service import (
    delete_itinerary_by_trip_id,
    get_itinerary_by_trip_id,
    get_token_stats,
    list_saved_itineraries,
    save_itinerary,
)
from app.services.trip_service import (
    ProgressCallback,
    edit_trip_itinerary,
    generate_dynamic_trip_itinerary,
    generate_trip_itinerary,
)


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/trip", tags=["trip"])


def _format_sse(event: str, payload: dict[str, Any]) -> str:
    """将事件名与 JSON 载荷编码为标准 SSE 消息块。"""
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _emit_step(
    progress_callback: ProgressCallback | None,
    stage: str,
    message: str,
    percent: int,
) -> None:
    if progress_callback is not None:
        progress_callback(stage, message, percent)


def _execute_trip_generation(
    request: TripRequest,
    progress_callback: ProgressCallback | None = None,
) -> Itinerary:
    """执行城市解析、动态候选采集与行程生成编排。"""
    _emit_step(progress_callback, "resolving_city", "正在识别目的地与覆盖范围...", 15)
    try:
        city_resolution = resolve_city(request.destination)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_destination",
                "message": str(exc),
            },
        ) from exc
    except CityResolutionUnavailableError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "city_resolution_unavailable",
                "message": str(exc),
                "reason": exc.reason,
            },
        ) from exc

    if city_resolution.tier is CityCoverageTier.INSUFFICIENT_DATA:
        is_province_scope = (
            city_resolution.resolution_reason == "province_requires_city"
        )
        province_example = (
            "，例如输入“西宁”"
            if "青海" in city_resolution.city
            else ""
        )
        raise HTTPException(
            status_code=422,
            detail={
                "code": (
                    "unsupported_destination_scope"
                    if is_province_scope
                    else "insufficient_city_data"
                ),
                "message": (
                    (
                        f"“{city_resolution.city}”是省级目的地，当前版本支持单城市规划。"
                        f"请输入省内具体城市{province_example}后重试。"
                    )
                    if is_province_scope
                    else (
                        f"暂时无法确认“{city_resolution.city}”是可规划的旅游目的地，"
                        "请检查城市名称后重试。"
                    )
                ),
                "destination": city_resolution.city,
                "coverage_tier": city_resolution.tier.value,
                "administrative_level": city_resolution.administrative_level,
            },
        )

    if city_resolution.tier is CityCoverageTier.DYNAMIC:
        _emit_step(
            progress_callback,
            "collecting_candidates",
            "正在并发采集景点、餐饮与住宿 POI...",
            35,
        )
        try:
            candidate_pool = collect_city_candidate_pool(
                city=city_resolution.city,
                adcode=city_resolution.adcode,
                administrative_level=city_resolution.administrative_level,
            )
        except CandidateCollectionUnavailableError as exc:
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "candidate_collection_unavailable",
                    "message": str(exc),
                    "destination": city_resolution.city,
                    "reason": exc.reason,
                    "category": exc.category,
                },
            ) from exc

        candidate_counts = {
            category.value: len(candidate_pool.candidates_for(category))
            for category in PlaceCandidateCategory
        }
        minimum_counts = {
            category.value: minimum
            for category, minimum in candidate_pool.minimum_counts.items()
        }
        if not candidate_pool.meets_minimum:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "insufficient_candidate_data",
                    "message": (
                        f"“{city_resolution.city}”的可验证地点候选不足，"
                        "暂时无法生成可靠行程。"
                    ),
                    "destination": city_resolution.city,
                    "coverage_tier": city_resolution.tier.value,
                    "candidate_counts": candidate_counts,
                    "minimum_counts": minimum_counts,
                    "shortages": {
                        category.value: shortage
                        for category, shortage in candidate_pool.shortages.items()
                    },
                },
            )

        normalized_request = request.model_copy(
            update={"destination": city_resolution.city},
        )
        if progress_callback is None:
            return generate_dynamic_trip_itinerary(normalized_request, candidate_pool)
        return generate_dynamic_trip_itinerary(
            normalized_request,
            candidate_pool,
            progress_callback=progress_callback,
        )

    normalized_request = request.model_copy(
        update={"destination": city_resolution.city},
    )
    if progress_callback is None:
        return generate_trip_itinerary(normalized_request)
    return generate_trip_itinerary(
        normalized_request,
        progress_callback=progress_callback,
    )


@router.get("", response_model=TripListResponse)
def list_trips() -> TripListResponse:
    """返回已保存行程的摘要列表。"""
    return list_saved_itineraries()


@router.post("/generate", response_model=Itinerary)
def generate_trip(request: TripRequest) -> Itinerary:
    """生成结构化 itinerary。"""
    return _execute_trip_generation(request)


def iter_trip_generation_events(request: TripRequest):
    """生成行程流式事件块（SSE 格式），同步迭代以便测试与 StreamingResponse 复用。"""
    event_queue: queue.Queue[tuple[str, dict[str, Any]] | None] = queue.Queue()

    def push_progress(stage: str, message: str, percent: int) -> None:
        event_queue.put(
            (
                "progress",
                {
                    "stage": stage,
                    "message": message,
                    "percent": percent,
                },
            )
        )

    def worker() -> None:
        try:
            itinerary = _execute_trip_generation(request, progress_callback=push_progress)
            event_queue.put(
                (
                    "result",
                    {
                        "stage": "done",
                        "message": "行程生成完成",
                        "percent": 100,
                        "itinerary": itinerary.model_dump(mode="json"),
                    },
                )
            )
        except HTTPException as exc:
            event_queue.put(
                (
                    "error",
                    {
                        "status_code": exc.status_code,
                        "detail": exc.detail,
                    },
                )
            )
        except Exception:
            logger.exception("SSE 行程生成失败")
            event_queue.put(
                (
                    "error",
                    {
                        "status_code": 500,
                        "detail": {"message": "行程生成失败，请稍后重试。"},
                    },
                )
            )
        finally:
            event_queue.put(None)

    threading.Thread(target=worker, daemon=True).start()

    while True:
        item = event_queue.get()
        if item is None:
            break
        event_name, payload = item
        yield _format_sse(event_name, payload)


@router.post("/generate/stream")
def generate_trip_stream(request: TripRequest) -> StreamingResponse:
    """以 SSE 流式返回行程生成各阶段进度与最终结果。"""
    return StreamingResponse(
        iter_trip_generation_events(request),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/stats", response_model=TokenStatsResponse)
def get_trip_token_stats() -> TokenStatsResponse:
    """返回所有已保存行程的 token 消耗统计。"""
    return get_token_stats()


@router.post("/edit", response_model=Itinerary)
def edit_trip(request: TripEditRequest) -> Itinerary:
    """根据用户编辑指令返回更新后的 itinerary。"""
    if not any(request.edit_scope == f"day_{day.day_index}" for day in request.current_itinerary.days):
        raise HTTPException(status_code=422, detail="请选择行程内的日期")
    return edit_trip_itinerary(request)


@router.post("/save")
def save_trip(request: TripSaveRequest) -> dict[str, str]:
    """保存 itinerary，并返回 trip_id。"""
    saved_trip_id = save_itinerary(request.itinerary)
    return {
        "message": "Trip itinerary saved successfully.",
        "trip_id": saved_trip_id,
    }


@router.get("/{trip_id}", response_model=TripDetailResponse)
def get_trip_detail(trip_id: str) -> TripDetailResponse:
    """根据 trip_id 查询已保存 itinerary。"""
    trip_detail = get_itinerary_by_trip_id(trip_id)
    if trip_detail is None:
        raise HTTPException(status_code=404, detail="Trip not found.")
    return trip_detail


@router.delete("/{trip_id}")
def delete_trip(trip_id: str) -> dict[str, str]:
    """根据 trip_id 删除已保存 itinerary。"""
    deleted = delete_itinerary_by_trip_id(trip_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Trip not found.")
    return {
        "message": "Trip itinerary deleted successfully.",
        "trip_id": trip_id,
    }
