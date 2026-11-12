from fastapi import APIRouter, Depends

from app.api.dependencies import get_current_superuser, require_shop_enabled
from app.api.v1.endpoints.admin import (
    email,
    exercise,
    file,
    food_category,
    food_item,
    food_vendor,
    image_transform,
    note,
    role,
    shop_category,
    shop_order,
    shop_product,
    shop_shipping_method,
    system_module,
    user,
)

# ─────────────────────────────────────────────────────────────────────────────
# Admin Router 組裝
# 統一掛載 get_current_superuser；子路由 users / roles / modules
# ─────────────────────────────────────────────────────────────────────────────
admin_router = APIRouter(dependencies=[Depends(get_current_superuser)])

admin_router.include_router(user.router, prefix="/users", tags=["Admin - Users"])
admin_router.include_router(role.router, prefix="/roles", tags=["Admin - Roles"])
admin_router.include_router(system_module.router, prefix="/modules", tags=["Admin - Modules"])
admin_router.include_router(food_item.router, prefix="/food-items", tags=["Admin - FoodItems"])
admin_router.include_router(food_vendor.router, prefix="/food-vendors", tags=["Admin - FoodVendors"])
admin_router.include_router(food_category.router, prefix="/food-categories", tags=["Admin - FoodCategories"])
admin_router.include_router(exercise.router, prefix="/exercises", tags=["Admin - Exercises"])
admin_router.include_router(file.router, prefix="/files", tags=["Admin - Files"])
admin_router.include_router(email.router, prefix="/email", tags=["Admin - Email"])
admin_router.include_router(note.router, prefix="/notes", tags=["Admin - Notes"])
admin_router.include_router(image_transform.router, prefix="/image-transform", tags=["Admin - Image Transform"])

# Shop 管理路由：先過 Admin 檢查，SHOP_ENABLED 關閉時再回 404（ADR-0015）
_shop_admin_router = APIRouter(prefix="/shop", dependencies=[Depends(require_shop_enabled)])
_shop_admin_router.include_router(shop_category.router, prefix="/categories", tags=["Admin - Shop"])
_shop_admin_router.include_router(shop_product.router, prefix="/products", tags=["Admin - Shop"])
_shop_admin_router.include_router(shop_shipping_method.router, prefix="/shipping-methods", tags=["Admin - Shop"])
_shop_admin_router.include_router(shop_order.router, prefix="/orders", tags=["Admin - Shop"])
admin_router.include_router(_shop_admin_router)


def register_routes(api_router: APIRouter) -> None:
    """掛載管理後台路由。"""
    api_router.include_router(admin_router, prefix="/admin")
