from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from typing import List, Optional
from pydantic import BaseModel, Field
from datetime import datetime, timedelta
from mock_data import inventory_items, orders, demand_forecasts, backlog_items, spending_summary, monthly_spending, category_spending, recent_transactions, purchase_orders

app = FastAPI(title="Factory Inventory Management System")

# Quarter mapping for date filtering
QUARTER_MAP = {
    'Q1-2025': ['2025-01', '2025-02', '2025-03'],
    'Q2-2025': ['2025-04', '2025-05', '2025-06'],
    'Q3-2025': ['2025-07', '2025-08', '2025-09'],
    'Q4-2025': ['2025-10', '2025-11', '2025-12']
}

def filter_by_month(items: list, month: Optional[str]) -> list:
    """Filter items by month/quarter based on order_date field"""
    if not month or month == 'all':
        return items

    if month.startswith('Q'):
        # Handle quarters
        if month in QUARTER_MAP:
            months = QUARTER_MAP[month]
            return [item for item in items if any(m in item.get('order_date', '') for m in months)]
    else:
        # Direct month match
        return [item for item in items if month in item.get('order_date', '')]

    return items

def apply_filters(items: list, warehouse: Optional[str] = None, category: Optional[str] = None,
                 status: Optional[str] = None) -> list:
    """Apply common filters to a list of items"""
    filtered = items

    if warehouse and warehouse != 'all':
        filtered = [item for item in filtered if item.get('warehouse') == warehouse]

    if category and category != 'all':
        filtered = [item for item in filtered if item.get('category', '').lower() == category.lower()]

    if status and status != 'all':
        filtered = [item for item in filtered if item.get('status', '').lower() == status.lower()]

    return filtered

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Data models
class InventoryItem(BaseModel):
    id: str
    sku: str
    name: str
    category: str
    warehouse: str
    quantity_on_hand: int
    reorder_point: int
    unit_cost: float
    location: str
    last_updated: str

class Order(BaseModel):
    id: str
    order_number: str
    customer: str
    items: List[dict]
    status: str
    order_date: str
    expected_delivery: str
    total_value: float
    actual_delivery: Optional[str] = None
    warehouse: Optional[str] = None
    category: Optional[str] = None

class DemandForecast(BaseModel):
    id: str
    item_sku: str
    item_name: str
    current_demand: int
    forecasted_demand: int
    trend: str
    period: str
    unit_cost: float
    lead_time_days: int

class BacklogItem(BaseModel):
    id: str
    order_id: str
    item_sku: str
    item_name: str
    quantity_needed: int
    quantity_available: int
    days_delayed: int
    priority: str
    has_purchase_order: Optional[bool] = False

class PurchaseOrder(BaseModel):
    id: str
    backlog_item_id: str
    supplier_name: str
    quantity: int
    unit_cost: float
    expected_delivery_date: str
    status: str
    created_date: str
    notes: Optional[str] = None

class CreatePurchaseOrderRequest(BaseModel):
    backlog_item_id: str
    supplier_name: str
    quantity: int
    unit_cost: float
    expected_delivery_date: str
    notes: Optional[str] = None

class QuarterlyReport(BaseModel):
    quarter: str
    total_orders: int
    total_revenue: float
    delivered_orders: int
    avg_order_value: float
    fulfillment_rate: float

class MonthlyTrend(BaseModel):
    month: str
    order_count: int
    revenue: float
    delivered_count: int

class RestockingItem(BaseModel):
    item_sku: str
    item_name: str
    trend: str
    demand_gap: int
    quantity: int
    unit_cost: float
    line_total: float
    lead_time_days: int

class RestockingRecommendation(BaseModel):
    budget: float
    total_cost: float
    remaining_budget: float
    full_restock_cost: float
    items: List[RestockingItem]

class CreateRestockingOrderRequest(BaseModel):
    # Only the budget is accepted: items and prices are recomputed server-side
    budget: float = Field(gt=0, allow_inf_nan=False)

class RestockingOrder(BaseModel):
    id: str
    order_number: str
    status: str
    order_date: str
    expected_delivery: str
    lead_time_days: int
    total_value: float
    items: List[RestockingItem]

# Submitted restocking orders live in memory only and are cleared on restart.
# Kept apart from `orders` (customer orders) so dashboard and reports are unaffected.
restocking_orders: List[dict] = []

def recommend_restock(budget: float) -> dict:
    """Allocate a budget across forecast items, largest demand increase first."""
    gaps = [(f["forecasted_demand"] - f["current_demand"], f) for f in demand_forecasts]
    gaps = sorted((g for g in gaps if g[0] > 0), key=lambda g: g[0], reverse=True)

    # Work in integer cents so float error cannot drop an affordable unit
    budget_cents = round(budget * 100)
    remaining = budget_cents
    full_cost = 0
    items = []
    for gap, forecast in gaps:
        cost = round(forecast["unit_cost"] * 100)
        full_cost += gap * cost
        # Partial fill when the whole gap is unaffordable; leftover money
        # still flows on to cheaper items further down the ranking
        quantity = min(gap, remaining // cost)
        if quantity <= 0:
            continue
        remaining -= quantity * cost
        items.append({
            "item_sku": forecast["item_sku"],
            "item_name": forecast["item_name"],
            "trend": forecast["trend"],
            "demand_gap": gap,
            "quantity": quantity,
            "unit_cost": forecast["unit_cost"],
            "line_total": quantity * cost / 100,
            "lead_time_days": forecast["lead_time_days"]
        })

    return {
        "budget": budget,
        "total_cost": (budget_cents - remaining) / 100,
        "remaining_budget": remaining / 100,
        "full_restock_cost": full_cost / 100,
        "items": items
    }

# API endpoints
@app.get("/")
def root():
    return {"message": "Factory Inventory Management System API", "version": "1.0.0"}

@app.get("/api/inventory", response_model=List[InventoryItem])
def get_inventory(
    warehouse: Optional[str] = None,
    category: Optional[str] = None
):
    """Get all inventory items with optional filtering"""
    return apply_filters(inventory_items, warehouse, category)

@app.get("/api/inventory/{item_id}", response_model=InventoryItem)
def get_inventory_item(item_id: str):
    """Get a specific inventory item"""
    item = next((item for item in inventory_items if item["id"] == item_id), None)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    return item

@app.get("/api/orders", response_model=List[Order])
def get_orders(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Get all orders with optional filtering"""
    filtered_orders = apply_filters(orders, warehouse, category, status)
    filtered_orders = filter_by_month(filtered_orders, month)
    return filtered_orders

@app.get("/api/orders/{order_id}", response_model=Order)
def get_order(order_id: str):
    """Get a specific order"""
    order = next((order for order in orders if order["id"] == order_id), None)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return order

@app.get("/api/demand", response_model=List[DemandForecast])
def get_demand_forecasts():
    """Get demand forecasts"""
    return demand_forecasts

@app.get("/api/backlog", response_model=List[BacklogItem])
def get_backlog():
    """Get backlog items with purchase order status"""
    # Add has_purchase_order flag to each backlog item
    result = []
    for item in backlog_items:
        item_dict = dict(item)
        # Check if this backlog item has a purchase order
        has_po = any(po["backlog_item_id"] == item["id"] for po in purchase_orders)
        item_dict["has_purchase_order"] = has_po
        result.append(item_dict)
    return result

@app.get("/api/restocking/recommendations", response_model=RestockingRecommendation)
def get_restocking_recommendations(budget: float = Query(0, ge=0, allow_inf_nan=False)):
    """Recommend restock quantities that fit within the budget"""
    return recommend_restock(budget)

@app.get("/api/restocking/orders", response_model=List[RestockingOrder])
def get_restocking_orders():
    """Get submitted restocking orders, newest first"""
    return restocking_orders[::-1]

@app.post("/api/restocking/orders", response_model=RestockingOrder, status_code=201)
def create_restocking_order(request: CreateRestockingOrderRequest):
    """Submit a restocking order for the recommendation at this budget"""
    recommendation = recommend_restock(request.budget)
    if not recommendation["items"]:
        raise HTTPException(status_code=400, detail="Budget is too low to restock any item")

    # The order arrives complete, so the slowest item sets the lead time
    lead_time = max(item["lead_time_days"] for item in recommendation["items"])
    now = datetime.now().replace(microsecond=0)
    number = len(restocking_orders) + 1
    order = {
        "id": str(number),
        "order_number": f"RST-{number:04d}",
        "status": "Submitted",
        "order_date": now.isoformat(),
        "expected_delivery": (now + timedelta(days=lead_time)).isoformat(),
        "lead_time_days": lead_time,
        "total_value": recommendation["total_cost"],
        "items": recommendation["items"]
    }
    restocking_orders.append(order)
    return order

@app.get("/api/dashboard/summary")
def get_dashboard_summary(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Get summary statistics for dashboard with optional filtering"""
    # Filter inventory
    filtered_inventory = apply_filters(inventory_items, warehouse, category)

    # Filter orders
    filtered_orders = apply_filters(orders, warehouse, category, status)
    filtered_orders = filter_by_month(filtered_orders, month)

    total_inventory_value = sum(item["quantity_on_hand"] * item["unit_cost"] for item in filtered_inventory)
    low_stock_items = len([item for item in filtered_inventory if item["quantity_on_hand"] <= item["reorder_point"]])
    pending_orders = len([order for order in filtered_orders if order["status"] in ["Processing", "Backordered"]])
    total_backlog_items = len(backlog_items)

    return {
        "total_inventory_value": round(total_inventory_value, 2),
        "low_stock_items": low_stock_items,
        "pending_orders": pending_orders,
        "total_backlog_items": total_backlog_items,
        "total_orders_value": sum(order["total_value"] for order in filtered_orders)
    }

@app.get("/api/spending/summary")
def get_spending_summary():
    """Get spending summary statistics"""
    return spending_summary

@app.get("/api/spending/monthly")
def get_monthly_spending():
    """Get monthly spending breakdown"""
    return monthly_spending

@app.get("/api/spending/categories")
def get_category_spending():
    """Get spending by category"""
    return category_spending

@app.get("/api/spending/transactions")
def get_recent_transactions():
    """Get recent transactions"""
    return recent_transactions

@app.get("/api/reports/quarterly", response_model=List[QuarterlyReport])
def get_quarterly_reports(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Get quarterly performance reports with optional filtering"""
    filtered_orders = filter_by_month(apply_filters(orders, warehouse, category, status), month)

    quarters = {}
    for order in filtered_orders:
        order_date = order.get('order_date', '')
        if not order_date:
            continue

        # Derive the quarter from the date itself (not a fixed year list) so this
        # report always covers the same orders as the monthly trends
        quarter = f"Q{(int(order_date[5:7]) - 1) // 3 + 1}-{order_date[:4]}"
        data = quarters.setdefault(quarter, {'total_orders': 0, 'total_revenue': 0, 'delivered_orders': 0})

        data['total_orders'] += 1
        data['total_revenue'] += order.get('total_value', 0)
        if order.get('status') == 'Delivered':
            data['delivered_orders'] += 1

    # Sort by (year, quarter): a plain string sort would put Q1-2026 before Q2-2025
    return [
        {
            'quarter': quarter,
            **data,
            'total_revenue': round(data['total_revenue'], 2),
            'avg_order_value': round(data['total_revenue'] / data['total_orders'], 2),
            'fulfillment_rate': round(data['delivered_orders'] / data['total_orders'] * 100, 1)
        }
        for quarter, data in sorted(quarters.items(), key=lambda q: (q[0][3:], q[0][:2]))
    ]

@app.get("/api/reports/monthly-trends", response_model=List[MonthlyTrend])
def get_monthly_trends(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Get month-over-month trends with optional filtering"""
    filtered_orders = filter_by_month(apply_filters(orders, warehouse, category, status), month)

    months = {}
    for order in filtered_orders:
        order_date = order.get('order_date', '')
        if not order_date:
            continue

        key = order_date[:7]  # YYYY-MM
        data = months.setdefault(key, {'order_count': 0, 'revenue': 0, 'delivered_count': 0})
        data['order_count'] += 1
        data['revenue'] += order.get('total_value', 0)
        if order.get('status') == 'Delivered':
            data['delivered_count'] += 1

    if not months:
        return []

    # Filters can leave months with no orders between the first and last match.
    # Report those as zero so each row's month-over-month change is measured
    # against the calendar month before it, not the last month that had orders
    year, number = map(int, min(months).split('-'))
    last = max(months)
    result = []
    while (key := f"{year}-{number:02d}") <= last:
        data = months.get(key, {'order_count': 0, 'revenue': 0, 'delivered_count': 0})
        result.append({'month': key, **data, 'revenue': round(data['revenue'], 2)})
        year, number = (year + 1, 1) if number == 12 else (year, number + 1)
    return result

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
