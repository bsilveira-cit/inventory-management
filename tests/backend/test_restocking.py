"""
Tests for restocking API endpoints.
"""
from datetime import datetime

import pytest

import main


@pytest.fixture(autouse=True)
def clear_restocking_orders():
    """Submitted orders are module state, so reset it around each test."""
    main.restocking_orders.clear()
    yield
    main.restocking_orders.clear()


def recommend(client, budget):
    response = client.get(f"/api/restocking/recommendations?budget={budget}")
    assert response.status_code == 200
    return response.json()


class TestRestockingRecommendations:
    """Test suite for restocking recommendations."""

    def test_zero_budget_returns_no_items(self, client):
        data = recommend(client, 0)
        assert data["items"] == []
        assert data["total_cost"] == 0
        assert data["full_restock_cost"] > 0

    @pytest.mark.parametrize("budget", [10, 500, 2500, 7777.77])
    def test_stays_within_budget(self, client, budget):
        data = recommend(client, budget)
        assert data["total_cost"] <= budget
        assert abs(sum(i["line_total"] for i in data["items"]) - data["total_cost"]) < 0.01
        assert abs(data["total_cost"] + data["remaining_budget"] - budget) < 0.01
        for item in data["items"]:
            assert 0 < item["quantity"] <= item["demand_gap"]

    def test_ranked_by_demand_gap(self, client):
        gaps = [i["demand_gap"] for i in recommend(client, 1_000_000)["items"]]
        assert gaps == sorted(gaps, reverse=True)

    def test_full_budget_covers_every_gap(self, client):
        full = recommend(client, 0)["full_restock_cost"]
        data = recommend(client, full)
        assert data["total_cost"] == full
        assert all(i["quantity"] == i["demand_gap"] for i in data["items"])
        # Decreasing demand (MTR-304) must never be restocked
        assert "MTR-304" not in [i["item_sku"] for i in data["items"]]

    def test_partial_fill(self, client):
        top = recommend(client, 1_000_000)["items"][0]
        data = recommend(client, top["unit_cost"] * 3)
        assert data["items"][0]["item_sku"] == top["item_sku"]
        assert data["items"][0]["quantity"] == 3

    @pytest.mark.parametrize("budget", ["-1", "inf", "nan", "abc"])
    def test_invalid_budget_rejected(self, client, budget):
        response = client.get(f"/api/restocking/recommendations?budget={budget}")
        assert response.status_code == 422


class TestRestockingOrders:
    """Test suite for submitting restocking orders."""

    def test_submit_order(self, client):
        expected = recommend(client, 5000)
        response = client.post("/api/restocking/orders", json={"budget": 5000})
        assert response.status_code == 201

        order = response.json()
        assert order["order_number"] == "RST-0001"
        assert order["status"] == "Submitted"
        assert order["items"] == expected["items"]
        assert order["total_value"] == expected["total_cost"]
        assert order["lead_time_days"] == max(i["lead_time_days"] for i in order["items"])

        delivery = datetime.fromisoformat(order["expected_delivery"])
        placed = datetime.fromisoformat(order["order_date"])
        assert (delivery - placed).days == order["lead_time_days"]

    def test_orders_listed_newest_first(self, client):
        client.post("/api/restocking/orders", json={"budget": 1000})
        client.post("/api/restocking/orders", json={"budget": 2000})
        numbers = [o["order_number"] for o in client.get("/api/restocking/orders").json()]
        assert numbers == ["RST-0002", "RST-0001"]

    def test_customer_orders_unaffected(self, client):
        before = len(client.get("/api/orders").json())
        client.post("/api/restocking/orders", json={"budget": 1000})
        assert len(client.get("/api/orders").json()) == before

    def test_budget_too_low(self, client):
        response = client.post("/api/restocking/orders", json={"budget": 1})
        assert response.status_code == 400
        assert client.get("/api/restocking/orders").json() == []

    @pytest.mark.parametrize("payload", [{}, {"budget": 0}, {"budget": -5}])
    def test_invalid_payload(self, client, payload):
        assert client.post("/api/restocking/orders", json=payload).status_code == 422
