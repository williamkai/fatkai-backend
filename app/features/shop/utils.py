from app.features.shop.models import Order, ProductVariant
from app.features.shop.schemas.order_schema import OrderDetailRead, OrderLineRead


def is_variant_purchasable(variant: ProductVariant) -> bool:
    """Cart 與 Checkout 共用同一可購買規則；呼叫端須載入商品及分類。"""
    product = variant.product
    return (
        product.deleted_at is None
        and product.is_listed
        and product.category.is_active
        and variant.deleted_at is None
        and variant.is_listed
    )


def to_order_detail(order: Order) -> OrderDetailRead:
    """Order 與已載入的 Order Lines 轉為回應；Checkout 與 Order 查詢共用，呼叫端須載入 lines。"""
    lines = [
        OrderLineRead(
            id=line.id,
            variant_id=line.product_variant_id,
            product_name=line.product_name,
            variant_name=line.product_variant_name,
            unit_price=line.unit_price,
            quantity=line.quantity,
            line_total=line.unit_price * line.quantity,
        )
        for line in sorted(order.lines, key=lambda line: line.id)
    ]
    values = {name: getattr(order, name) for name in OrderDetailRead.model_fields if name != "lines"}
    return OrderDetailRead.model_validate(values | {"lines": lines})
