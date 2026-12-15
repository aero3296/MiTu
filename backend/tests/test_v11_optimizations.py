import json
import sys
import types
from pathlib import Path

import pytest

CURRENT_FILE = Path(__file__).resolve()
BACKEND_DIR = CURRENT_FILE.parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents.trip_planner_agent import (  # noqa: E402
    DynamicPlannerDayDraft,
    DynamicPlannerDraft,
)
from app.api.routes import trip as trip_route  # noqa: E402
from app.models.schemas import (  # noqa: E402
    BudgetBreakdown,
    DayPlan,
    HotelItem,
    Itinerary,
    SpotItem,
    TokenUsage,
    TransportItem,
    TripRequest,
)
from app.services import cache_service, map_service, place_candidate_service, trip_service  # noqa: E402
from app.services.city_registry_service import CityCoverageTier, CityKnowledgeStatus  # noqa: E402
from app.services.city_resolver_service import CityResolutionResult  # noqa: E402
from app.services.place_candidate_service import (  # noqa: E402
    CandidateCollectionUnavailableError,
    CityCandidatePool,
    PlaceCandidate,
    PlaceCandidateCategory,
)
from app.services.route_optimizer import (  # noqa: E402
    build_daily_transports,
    sort_spots_by_proximity,
)
from app.services.storage_service import get_token_stats, save_itinerary  # noqa: E402


def _build_request(**overrides) -> TripRequest:
    data = {
        "destination": "大理",
        "start_date": "2027-04-10",
        "end_date": "2027-04-11",
        "travelers": 2,
        "budget": 3600,
        "preferences": ["自然风景", "美食"],
        "pace": "紧凑",
        "dietary_preferences": ["少辣"],
        "hotel_level": "舒适型",
    }
    data.update(overrides)
    return TripRequest(**data)


def test_map_enrich_deduplicates_hotels_and_reuses_coords(monkeypatch) -> None:
    """同一家酒店多天只查一次；已查景点与酒店的交通衔接不重复地理编码；已有 poi_id+坐标跳过。"""
    search_calls: list[str] = []
    geocode_calls: list[str] = []

    def fake_search_places(keyword: str = "", city: str | None = None, page_size: int = 5, **_kwargs):
        search_calls.append(keyword)
        return [
            {
                "name": keyword,
                "address": f"大理{keyword}路1号",
                "poi_id": f"poi_{keyword}",
                "image_url": f"https://example.test/{keyword}.jpg",
                "latitude": 25.60 if "酒店" in keyword or "民宿" in keyword else 25.69,
                "longitude": 100.20 if "酒店" in keyword or "民宿" in keyword else 100.16,
            }
        ]

    def fake_geocode(address: str, city: str | None = None):
        geocode_calls.append(address)
        return {"formatted_address": address, "latitude": 25.65, "longitude": 100.18}

    monkeypatch.setattr(map_service, "search_places", fake_search_places)
    monkeypatch.setattr(map_service, "geocode_address", fake_geocode)
    monkeypatch.setattr(
        map_service,
        "estimate_route",
        lambda **_kwargs: {"distance_km": 4.2, "estimated_minutes": 15},
    )

    days = [
        DayPlan(
            day_index=i,
            spots=[
                SpotItem(
                    name="大理古城" if i == 1 else "崇圣寺三塔",
                    latitude=25.71 if i == 2 else None,
                    longitude=100.15 if i == 2 else None,
                    poi_id="grounded_poi_2" if i == 2 else None,
                )
            ],
            hotel=HotelItem(name="大理理想民宿"),
            transport=[
                TransportItem(
                    mode="打车",
                    from_place="大理理想民宿",
                    to_place="大理古城" if i == 1 else "崇圣寺三塔",
                )
            ],
        )
        for i in (1, 2, 3)
    ]
    itinerary = Itinerary(
        trip_id="trip_dedupe_test",
        destination="大理",
        summary="测试地图去重",
        days=days,
        budget_breakdown=BudgetBreakdown(),
    )

    enriched = map_service.enrich_itinerary_with_map_data(itinerary, city="大理")

    assert search_calls.count("大理理想民宿") == 1
    assert search_calls.count("大理古城") == 1
    assert "崇圣寺三塔" not in search_calls  # day 2 已有 poi_id+坐标跳过，day 3 复用缓存
    assert geocode_calls == []
    assert enriched.days[2].spots[0].poi_id == "grounded_poi_2"
    assert enriched.days[0].transport[0].distance_km == 4.2


def test_collect_city_candidate_pool_concurrent_and_error(monkeypatch) -> None:
    """并发采集三类 POI 并保持失败分类错误语义。"""
    def fake_search_places(keyword: str = "", **_kwargs):
        return [
            {
                "name": f"杭州{keyword}{i}",
                "address": f"杭州路{i}号",
                "cityname": "杭州市",
                "adname": "西湖区",
                "adcode": "330106",
                "type": keyword,
                "poi_id": f"{keyword}_{i}",
                "latitude": 30.25 + i * 0.001,
                "longitude": 120.15 + i * 0.001,
                "image_url": None,
            }
            for i in range(1, 4)
        ]

    monkeypatch.setattr(place_candidate_service, "search_places", fake_search_places)
    pool = place_candidate_service.collect_city_candidate_pool("杭州", adcode="330100")
    assert len(pool.candidates_for(PlaceCandidateCategory.SPOT)) == 3
    assert len(pool.candidates_for(PlaceCandidateCategory.MEAL)) == 3
    assert len(pool.candidates_for(PlaceCandidateCategory.HOTEL)) == 3

    def failing_search_places(keyword: str = "", **_kwargs):
        if keyword == "美食":
            raise map_service.AmapServiceError("限流", reason="10021")
        return []

    monkeypatch.setattr(place_candidate_service, "search_places", failing_search_places)
    with pytest.raises(CandidateCollectionUnavailableError) as exc_info:
        place_candidate_service.collect_city_candidate_pool("杭州", adcode="330100")
    assert exc_info.value.category == "meal"
    assert exc_info.value.reason == "10021"


def test_redis_cooldown_and_recovery(monkeypatch) -> None:
    """Redis 失败后在冷却期内跳过连接，冷却结束后自动重连恢复。"""
    cache_service.reset_redis_client_state()
    monkeypatch.setattr(cache_service, "REDIS_ENABLED", True)

    attempts = 0
    store: dict[str, str] = {}
    should_fail = True

    class FakeRedisClient:
        def ping(self):
            if should_fail:
                raise ConnectionError("redis down")
            return True

        def get(self, key: str):
            return store.get(key)

        def set(self, key: str, value: str, ex: int | None = None):
            store[key] = value

    fake_redis_mod = types.SimpleNamespace(
        Redis=types.SimpleNamespace(from_url=lambda *_args, **_kwargs: _create_client())
    )

    def _create_client():
        nonlocal attempts
        attempts += 1
        return FakeRedisClient()

    monkeypatch.setattr(cache_service, "redis", fake_redis_mod)

    assert cache_service.get_cached_json("k1") is None
    assert attempts == 1
    # 冷却期内不再尝试建连
    assert cache_service.get_cached_json("k1") is None
    assert attempts == 1

    # 模拟冷却到期且 Redis 恢复
    should_fail = False
    cache_service._redis_retry_after = 1.0
    cache_service.set_cached_json("k1", {"ok": True}, expire_seconds=60)
    assert attempts == 2
    assert cache_service.get_cached_json("k1") == {"ok": True}
    cache_service.reset_redis_client_state()


def test_get_token_stats_lightweight_parses_records() -> None:
    """轻量 Token 统计应正确累加多条已保存记录。"""
    for idx, tokens in enumerate(((10, 5), (20, 15)), start=1):
        itinerary = Itinerary(
            trip_id=f"trip_stats_{idx}",
            destination="大理",
            summary="统计测试",
            days=[],
            budget_breakdown=BudgetBreakdown(),
            token_usage=TokenUsage(
                planner_prompt_tokens=tokens[0],
                planner_completion_tokens=tokens[1],
            ),
        )
        save_itinerary(itinerary)

    stats = get_token_stats()
    assert stats.trip_count == 2
    assert stats.total_prompt_tokens == 30
    assert stats.total_completion_tokens == 20
    assert stats.total_tokens == 50


def test_sort_spots_by_proximity_and_transports() -> None:
    """地理顺路排序应消除折返，并生成费用守恒的分段交通。"""
    far = SpotItem(name="远点", latitude=31.30, longitude=121.50)
    near = SpotItem(name="近点", latitude=31.201, longitude=121.401)
    mid = SpotItem(name="中点", latitude=31.23, longitude=121.43)

    ordered = sort_spots_by_proximity([far, near, mid], origin_lat=31.20, origin_lon=121.40)
    assert [s.name for s in ordered] == ["近点", "中点", "远点"]

    transports = build_daily_transports(
        hotel_name="起点酒店",
        fallback_origin="上海",
        spots=ordered,
        total_cost=100.0,
        mode="打车",
        duration="20 分钟",
    )
    assert [(t.from_place, t.to_place) for t in transports] == [
        ("起点酒店", "近点"),
        ("近点", "中点"),
        ("中点", "远点"),
    ]
    assert round(sum(t.estimated_cost for t in transports), 2) == 100.0


def test_compact_pace_generates_multi_spots_and_meals() -> None:
    """紧凑节奏应在离线攻略下生成单日多景点与多餐饮，且不重复、预算自洽。"""
    itinerary = trip_service.generate_trip_itinerary(_build_request(pace="紧凑"))
    assert len(itinerary.days) == 2
    assert all(len(day.spots) >= 2 for day in itinerary.days)
    assert all(len(day.meals) >= 2 for day in itinerary.days)
    all_spot_names = [spot.name for day in itinerary.days for spot in day.spots]
    assert len(all_spot_names) == len(set(all_spot_names))
    bb = itinerary.budget_breakdown
    assert round(bb.tickets + bb.hotel + bb.meals + bb.transport + bb.other, 2) == pytest.approx(bb.total)


def test_dynamic_multi_spot_draft_grounding_and_fallback(monkeypatch) -> None:
    """动态城市支持 extra_spot_poi_ids 回填与顺路排序，越界 ID 则回退。"""
    candidates = {
        PlaceCandidateCategory.SPOT: [
            PlaceCandidate(
                poi_id="s1",
                name="远景区",
                category=PlaceCandidateCategory.SPOT,
                address="路1",
                city="上海市",
                district="浦东新区",
                type_name="景点",
                latitude=31.30,
                longitude=121.55,
                image_url=None,
            ),
            PlaceCandidate(
                poi_id="s2",
                name="近景区",
                category=PlaceCandidateCategory.SPOT,
                address="路2",
                city="上海市",
                district="黄浦区",
                type_name="景点",
                latitude=31.202,
                longitude=121.402,
                image_url=None,
            ),
        ],
        PlaceCandidateCategory.MEAL: [
            PlaceCandidate(
                poi_id=f"m{i}",
                name=f"餐厅{i}",
                category=PlaceCandidateCategory.MEAL,
                address=f"美食路{i}",
                city="上海市",
                district="黄浦区",
                type_name="餐饮",
                latitude=31.21,
                longitude=121.41,
                image_url=None,
            )
            for i in (1, 2)
        ],
        PlaceCandidateCategory.HOTEL: [
            PlaceCandidate(
                poi_id="h1",
                name="中心酒店",
                category=PlaceCandidateCategory.HOTEL,
                address="酒店路1",
                city="上海市",
                district="黄浦区",
                type_name="酒店",
                latitude=31.20,
                longitude=121.40,
                image_url=None,
            )
        ],
    }
    pool = CityCandidatePool(
        city="上海",
        adcode="310000",
        candidates=candidates,
        minimum_counts={c: 1 for c in PlaceCandidateCategory},
    )

    valid_draft = DynamicPlannerDraft(
        summary="上海多景点顺路方案",
        hotel_poi_id="h1",
        days=[
            DynamicPlannerDayDraft(
                day_index=1,
                theme="市区精华",
                spot_poi_id="s1",
                spot_reason="先选远景",
                extra_spot_poi_ids=["s2"],
                meal_poi_id="m1",
                meal_notes="午餐",
                extra_meal_poi_ids=["m2"],
                daily_note="合理衔接",
            )
        ],
    )
    monkeypatch.setattr(
        trip_service,
        "generate_dynamic_planner_draft",
        lambda **_kwargs: (valid_draft, {"prompt_tokens": 10, "completion_tokens": 5}),
    )
    req = _build_request(destination="上海", start_date="2027-04-10", end_date="2027-04-10", pace="适中")
    itinerary = trip_service.generate_dynamic_trip_itinerary(req, pool)

    # 顺路排序应把更靠近中心酒店的“近景区”排在“远景区”前面
    assert [s.poi_id for s in itinerary.days[0].spots] == ["s2", "s1"]
    assert [m.poi_id for m in itinerary.days[0].meals] == ["m1", "m2"]
    assert len(itinerary.days[0].transport) == 2

    invalid_draft = valid_draft.model_copy(
        update={
            "days": [
                valid_draft.days[0].model_copy(update={"extra_spot_poi_ids": ["bad_poi"]})
            ]
        }
    )
    monkeypatch.setattr(
        trip_service,
        "generate_dynamic_planner_draft",
        lambda **_kwargs: (invalid_draft, {"prompt_tokens": 10, "completion_tokens": 5}),
    )
    fallback_itinerary = trip_service.generate_dynamic_trip_itinerary(req, pool)
    assert any("候选池外数据" in note for note in fallback_itinerary.source_notes)


def _parse_sse_chunks(chunks: list[str]) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for raw in "".join(chunks).split("\n\n"):
        if not raw.strip():
            continue
        event_name = ""
        data_line = ""
        for line in raw.splitlines():
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_line = line[5:].strip()
        if event_name and data_line:
            events.append((event_name, json.loads(data_line)))
    return events


def test_sse_generate_stream_emits_progress_and_result() -> None:
    """SSE 流式接口应先推送阶段进度，最终推送完整行程。"""
    response = trip_route.generate_trip_stream(_build_request(pace="轻松"))
    assert response.media_type == "text/event-stream"
    assert response.headers["x-accel-buffering"] == "no"

    chunks = list(trip_route.iter_trip_generation_events(_build_request(pace="轻松")))
    events = _parse_sse_chunks(chunks)

    event_names = [name for name, _ in events]
    assert "progress" in event_names
    assert event_names[-1] == "result"
    stages = [payload["stage"] for name, payload in events if name == "progress"]
    assert "resolving_city" in stages
    assert "retrieving_context" in stages
    assert "generating_plan" in stages
    assert events[-1][1]["itinerary"]["destination"] == "大理"


def test_sse_generate_stream_emits_error_for_province(monkeypatch) -> None:
    """省级目的地在 SSE 模式下应返回 error 事件并带 422 状态码。"""
    monkeypatch.setattr(
        trip_route,
        "resolve_city",
        lambda _dest: CityResolutionResult(
            requested_city="青海",
            city="青海省",
            tier=CityCoverageTier.INSUFFICIENT_DATA,
            knowledge_status=CityKnowledgeStatus.UNREGISTERED,
            source_type="amap_district",
            administrative_level="province",
            resolution_reason="province_requires_city",
        ),
    )
    chunks = list(trip_route.iter_trip_generation_events(_build_request(destination="青海")))
    events = _parse_sse_chunks(chunks)

    assert events[-1][0] == "error"
    assert events[-1][1]["status_code"] == 422
    assert events[-1][1]["detail"]["code"] == "unsupported_destination_scope"
