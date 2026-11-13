from fastapi import APIRouter, Depends

from app.api.dependencies import require_shop_enabled
from app.api.v1.endpoints.shop import (
    checkout,
    order,
    payment,
    product,
    product_category,
    shipping_address,
    shipping_method,
    store_map,
)

# SHOP_ENABLED 關閉時整組路由回 404（ADR-0015）
shop_router = APIRouter(prefix="/shop", dependencies=[Depends(require_shop_enabled)])
shop_router.include_router(product_category.router, prefix="/categories", tags=["Shop (Public)"])
shop_router.include_router(product.router, prefix="/products", tags=["Shop (Public)"])
shop_router.include_router(shipping_method.router, prefix="/shipping-methods", tags=["Shop (Public)"])
shop_router.include_router(shipping_address.router, prefix="/shipping-addresses", tags=["Shop"])
shop_router.include_router(store_map.router, prefix="/store-map", tags=["Shop"])
shop_router.include_router(checkout.router, prefix="/checkout", tags=["Shop"])
shop_router.include_router(order.router, prefix="/orders", tags=["Shop"])
shop_router.include_router(payment.router, prefix="/payments", tags=["Shop"])


def register_routes(api_router: APIRouter) -> None:
    """掛載 Shop 公開瀏覽與登入後配送路由；Admin 管理路由見 endpoints/admin。"""
    api_router.include_router(shop_router)
