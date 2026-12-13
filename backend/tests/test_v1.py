import pytest
from fastapi.testclient import TestClient

from app.api.main import app

BASE_REQ = {
    "destination": "大理",
    "start_date": "2027-03-11",
    "end_date": "2027-03-13",
    "travelers": 2,
    "budget": 3200,
    "preferences": ["自然风景", "美食"],
}


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def _generate(client, **overrides):
    res = client.post("/trip/generate", json={**BASE_REQ, **overrides})
    assert res.status_code == 200
    return res.json()


def test_same_date_plans_coexist_after_save_and_export(client):
    p1, p2 = _generate(client), _generate(client)
    assert p1["trip_id"] != p2["trip_id"]
    for plan in (p1, p2):
        assert client.post("/trip/save", json={"trip_id": plan["trip_id"], "itinerary": plan}).status_code == 200
    for plan in (p1, p2):
        tid = plan["trip_id"]
        got = client.get(f"/trip/{tid}")
        assert got.status_code == 200 and got.json()["itinerary"]["trip_id"] == tid
        exp = client.get(f"/export/{tid}/markdown")
        assert exp.status_code == 200
        assert "大理" in exp.text


def test_budget_breakdown_and_low_budget_tip(client):
    plan = _generate(client)
    bb = plan["budget_breakdown"]
    total = bb["tickets"] + bb["hotel"] + bb["meals"] + bb["transport"] + bb["other"]
    assert total == pytest.approx(bb["total"])
    assert bb["total"] == pytest.approx(plan["estimated_budget"])
    assert len(plan["days"]) == 3

    tips = _generate(client, budget=1)["tips"]
    assert "超出" in (tips if isinstance(tips, str) else "\n".join(tips))


@pytest.mark.parametrize("overrides", [
    {"start_date": "2027-03-13", "end_date": "2027-03-11"},
    {"start_date": "2027-02-30", "end_date": "2027-03-02"},
    {"start_date": "2027-03-01", "end_date": "2027-04-05"},
])
def test_invalid_dates_and_over_30_days_return_422(client, overrides):
    assert client.post("/trip/generate", json={**BASE_REQ, **overrides}).status_code == 422


def test_edit_day_99_and_mismatched_save_id_return_422(client):
    plan = _generate(client)
    edit_body = {"trip_id": plan["trip_id"], "current_itinerary": plan, "user_instruction": "增加美食", "edit_scope": "day_99"}
    assert client.post("/trip/edit", json=edit_body).status_code == 422
    assert client.post("/trip/save", json={"trip_id": "mismatched-id", "itinerary": plan}).status_code == 422


def test_unsupported_instruction_keeps_original_days_intact(client):
    plan = _generate(client)
    body = {"trip_id": plan["trip_id"], "current_itinerary": plan, "user_instruction": "请安排火星旅行", "edit_scope": "day_2"}
    res = client.post("/trip/edit", json=body)
    assert res.status_code == 200
    data = res.json()
    assert data["edit_status"] == "unchanged"
    assert data["days"] == plan["days"]


@pytest.mark.parametrize("city", ["北京", "大理", "成都", "西安", "厦门", "三亚"])
def test_three_days_of_distinct_local_spots(client, city):
    from app.rag.vector_db import load_guide_chunks

    plan = _generate(client, destination=city)
    spots = [day["spots"][0]["name"] for day in plan["days"]]
    titles = [chunk["title"] for chunk in load_guide_chunks() if chunk["destination"] == city]
    assert len(set(spots)) == 3
    assert all(any(spot in title for title in titles) for spot in spots)
    assert all(not spot.endswith("售票厅") for spot in spots)


@pytest.mark.parametrize("size", [1, 3, 5])
def test_party_costs_on_repeat_edit(client, size):
    from math import ceil

    plan = _generate(client, travelers=size)
    base = _generate(client, travelers=2)["budget_breakdown"]
    costs = plan["budget_breakdown"]
    assert costs["hotel"] == pytest.approx(base["hotel"] * ceil(size / 2))
    assert costs["tickets"] == pytest.approx(base["tickets"] * size / 2)
    assert costs["transport"] == pytest.approx(base["transport"] * ceil(size / 4))
    for status in ("applied", "unchanged"):
        res = client.post("/trip/edit", json={
            "trip_id": plan["trip_id"], "current_itinerary": plan,
            "edit_scope": "day_2", "user_instruction": "轻松一点",
        })
        assert res.status_code == 200
        plan = res.json()
        assert plan["edit_status"] == status
        assert plan["budget_breakdown"] == costs


def test_legacy_trip_can_be_updated(client):
    plan = _generate(client)
    for key in ("travelers", "budget_limit", "edit_status"):
        plan.pop(key)
    plan["trip_id"] = tid = "trip_大理_2027-03-11"
    for text in ("old", "updated"):
        plan["summary"] = text
        assert client.post("/trip/save", json={"trip_id": tid, "itinerary": plan}).is_success
        assert client.get(f"/trip/{tid}").json()["itinerary"]["summary"] == text
    assert client.get("/trip").json()["total"] == 1
