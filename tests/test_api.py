from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from staypricer.api import create_app
from staypricer.approval import DecisionStore
from staypricer.engine import PricingEngine

HOLIDAY = {"room_type": "standard", "stay_date": "2026-04-30", "as_of": "2026-04-20"}


@pytest.fixture
def client(engine: PricingEngine) -> Iterator[TestClient]:
    with DecisionStore() as store:
        yield TestClient(create_app(engine=engine, store=store))


def test_health(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["property"] == "Seaside Homestay"
    assert body["rules_version"].startswith("2026.12.0+")


def test_room_types_and_rules(client: TestClient) -> None:
    assert [room["id"] for room in client.get("/room-types").json()] == ["standard", "family"]
    assert len(client.get("/rules").json()["sha256"]) == 64


def test_quote_explains_the_price(client: TestClient) -> None:
    response = client.post("/quote", json=HOLIDAY)
    assert response.status_code == 200
    body = response.json()
    assert body["price"] == 770_000
    assert body["base_rate"] + sum(step["amount"] for step in body["steps"]) == body["price"]
    assert client.get("/recommendations").json() == []  # quotes are not recorded


def test_approval_flow(client: TestClient) -> None:
    created = client.post("/recommendations", json={**HOLIDAY, "current_price": 650_000})
    assert created.status_code == 201
    item = created.json()
    assert item["status"] == "pending"

    pending = client.get("/recommendations", params={"status": "pending"}).json()
    assert [entry["id"] for entry in pending] == [item["id"]]

    approved = client.post(f"/recommendations/{item['id']}/approve", json={"note": "ok"})
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert approved.json()["final_price"] == 770_000

    again = client.post(f"/recommendations/{item['id']}/approve")
    assert again.status_code == 409


def test_auto_apply_and_override(client: TestClient) -> None:
    item = client.post("/recommendations", json={**HOLIDAY, "current_price": 720_000}).json()
    assert item["status"] == "auto_applied"

    overridden = client.post(
        f"/recommendations/{item['id']}/override", json={"price": 750_000, "note": "regulars"}
    )
    assert overridden.status_code == 200
    assert overridden.json()["final_price"] == 750_000
    assert client.get(f"/recommendations/{item['id']}").json()["status"] == "overridden"


def test_reject(client: TestClient) -> None:
    item = client.post("/recommendations", json={**HOLIDAY, "current_price": 650_000}).json()
    rejected = client.post(f"/recommendations/{item['id']}/reject").json()
    assert rejected["status"] == "rejected"
    assert rejected["final_price"] == 650_000


@pytest.mark.parametrize(
    ("method", "path", "payload", "status"),
    [
        ("post", "/quote", {**HOLIDAY, "room_type": "penthouse"}, 404),
        ("post", "/quote", {**HOLIDAY, "as_of": "2026-05-02"}, 422),
        ("post", "/quote", {**HOLIDAY, "rooms_booked": -1}, 422),
        ("get", "/recommendations/42", None, 404),
        ("post", "/recommendations/42/override", {"price": 0}, 422),
    ],
)
def test_errors(
    client: TestClient, method: str, path: str, payload: dict[str, object] | None, status: int
) -> None:
    response = client.request(method, path, json=payload)
    assert response.status_code == status
