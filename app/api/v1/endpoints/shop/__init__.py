from fastapi import APIRouter, Depends

from app.api.dependencies import require_shop_enabled
from app.api.v1.endpoints.shop import product, product_category

# SHOP_ENABLED 關閉時整組路由回 404（ADR-0015）
shop_router = APIRouter(prefix="/shop", dependencies=[Depends(require_shop_enabled)])
shop_router.include_router(product_category.router, prefix="/categories", tags=["Shop (Public)"])
shop_router.include_router(product.router, prefix="/products", tags=["Shop (Public)"])


def register_routes(api_router: APIRouter) -> None:
    """掛載 Shop 前台路由（公開瀏覽）；Admin 管理路由見 endpoints/admin。"""
    api_router.include_router(shop_router)
