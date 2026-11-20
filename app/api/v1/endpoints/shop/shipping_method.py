from fastapi import APIRouter

from app.api.dependencies import ShippingMethodServiceDep, ShopPublicReadRateLimitDep
from app.api.v1.docs.shop import shipping_method as shipping_doc
from app.features.shop.schemas.shipping_method_schema import ShippingMethodPublicRead
from app.shared.base_schema import ResponseSchema

# 全檔 Public；掛載於 /v1/shop/shipping-methods
router = APIRouter()


@router.get(
    "/",
    response_model=ResponseSchema[list[ShippingMethodPublicRead]],
    summary=shipping_doc.LIST_SUMMARY,
    description=shipping_doc.LIST_DESC,
    responses=shipping_doc.LIST_RESPONSES,
)
async def list_shipping_methods(
    service: ShippingMethodServiceDep, _: ShopPublicReadRateLimitDep
) -> ResponseSchema[list[ShippingMethodPublicRead]]:
    result = await service.list_methods(include_inactive=False)
    return ResponseSchema(data=[ShippingMethodPublicRead.model_validate(row) for row in result])
