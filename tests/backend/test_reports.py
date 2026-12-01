"""
Tests for reports API endpoints.
"""
import pytest

import main

ENDPOINTS = ["/api/reports/quarterly", "/api/reports/monthly-trends"]


def count_field(endpoint):
    return "total_orders" if "quarterly" in endpoint else "order_count"


def revenue_field(endpoint):
    return "total_revenue" if "quarterly" in endpoint else "revenue"


def make_order(order_date, total_value=100.0, status="Delivered"):
    return {
        "order_date": order_date,
        "total_value": total_value,
        "status": status,
        "warehouse": "Tokyo",
        "category": "Sensors",
    }


class TestReportsEndpoints:
    """Test suite for report endpoints."""

    @pytest.mark.parametrize("endpoint", ENDPOINTS)
    @pytest.mark.parametrize("query", [
        "",
        "warehouse=Tokyo",
        "category=sensors",
        "status=delivered",
        "month=2025-01",
        "month=Q2-2025",
        "warehouse=London&status=shipped&month=Q1-2025",
        "warehouse=all&category=all&status=all&month=all",
    ])
    def test_reports_match_filtered_orders(self, client, endpoint, query):
        """Report totals equal the orders endpoint under the same filters."""
        orders = client.get(f"/api/orders?{query}").json()
        response = client.get(f"{endpoint}?{query}")
        assert response.status_code == 200
        rows = response.json()

        assert sum(row[count_field(endpoint)] for row in rows) == len(orders)
        assert abs(
            sum(row[revenue_field(endpoint)] for row in rows)
            - sum(order["total_value"] for order in orders)
        ) < 0.01

    @pytest.mark.parametrize("endpoint", ENDPOINTS)
    def test_reports_with_no_matches(self, client, endpoint):
        """A filter matching nothing returns an empty list."""
        response = client.get(f"{endpoint}?warehouse=Nowhere")
        assert response.status_code == 200
        assert response.json() == []

    def test_monthly_trends_fills_gaps_with_zero(self, client, monkeypatch):
        """Months without orders are reported as zero, across a year boundary."""
        monkeypatch.setattr(main, "orders", [
            make_order("2025-11-05T00:00:00"),
            make_order("2026-02-05T00:00:00"),
        ])
        rows = client.get("/api/reports/monthly-trends").json()

        assert [row["month"] for row in rows] == ["2025-11", "2025-12", "2026-01", "2026-02"]
        assert [row["order_count"] for row in rows] == [1, 0, 0, 1]

    def test_quarterly_sorted_by_year_then_quarter(self, client, monkeypatch):
        """Quarters from any year are included, in chronological order."""
        monkeypatch.setattr(main, "orders", [
            make_order("2026-01-05T00:00:00"),
            make_order("2025-04-05T00:00:00", status="Processing"),
        ])
        rows = client.get("/api/reports/quarterly").json()

        assert [row["quarter"] for row in rows] == ["Q2-2025", "Q1-2026"]
        assert [row["fulfillment_rate"] for row in rows] == [0.0, 100.0]
