from datetime import UTC, datetime

from app.stores.order_store import OrderStore
from fastapi import APIRouter

router = APIRouter(tags=["health"])

_order_store = OrderStore()


@router.get("/")
async def root():
    return {"service": "Order Management API", "docs": "/docs", "health": "/health"}


@router.get("/health")
async def health():
    return {
        "status": "healthy",
        "version": "1.0.0",
        "cosmos_connected": _order_store._container is not None,
        "timestamp": datetime.now(UTC).isoformat(),
    }
