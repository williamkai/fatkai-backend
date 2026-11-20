import secrets
from datetime import timedelta
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    CheckoutShippingMismatchError,
    CheckoutTotalMismatchError,
    CheckoutVariantsError,
    DatabaseError,
    NotFoundError,
    OrderAmountLimitError,
    OrderNumberUnavailableError,
)
from app.database.postgres import safe_constraint_name
from app.features.shop.constants import (
    ORDER_AMOUNT_MAX,
    ORDER_NUMBER_ALPHABET,
    ORDER_NUMBER_ATTEMPTS,
    ORDER_NUMBER_PREFIX,
    ORDER_NUMBER_RANDOM_LENGTH,
    ORDER_NUMBER_UNIQUE_CONSTRAINT,
    ORDER_PAYMENT_HOURS,
)
from app.features.shop.models import Order, ShippingAddress, ShippingMethod
from app.features.shop.repositories.order_repo import OrderRepository
from app.features.shop.repositories.product_variant_repo import ProductVariantRepository
from app.features.shop.repositories.shipping_address_repo import ShippingAddressRepository
from app.features.shop.repositories.shipping_method_repo import ShippingMethodRepository
from app.features.shop.schemas.checkout_schema import (
    CheckoutCreate,
    CheckoutItem,
    CheckoutLineRead,
    CheckoutPreviewCreate,
    CheckoutPreviewRead,
)
from app.features.shop.schemas.order_schema import OrderDetailRead
from app.features.shop.utils import is_variant_purchasable, to_order_detail
from app.utils.date_utils import now_utc, today_tpe


class CheckoutUseCase:
    def __init__(  # noqa: PLR0913
        self,
        session: AsyncSession,
        variants: ProductVariantRepository,
        methods: ShippingMethodRepository,
        addresses: ShippingAddressRepository,
        orders: OrderRepository,
    ) -> None:
        self.session, self.variants, self.methods = session, variants, methods
        self.addresses, self.orders = addresses, orders

    async def preview(self, obj_in: CheckoutPreviewCreate) -> CheckoutPreviewRead:
        lines = await self._calculate_lines(obj_in.items)
        method = await self._get_method(obj_in.shipping_method_id) if obj_in.shipping_method_id is not None else None
        return self._calculate_amounts(lines, method)

    async def create_order(self, user_id: int, obj_in: CheckoutCreate) -> OrderDetailRead:
        await self.addresses.lock_owner(user_id)
        lines = await self._calculate_lines(obj_in.items)
        method = await self._get_method(obj_in.shipping_method_id)
        address = await self.addresses.get_owned(user_id, obj_in.shipping_address_id)
        if address is None:
            raise NotFoundError(message="找不到該收件資料")
        if (method.kind, method.store_brand) != (address.kind, address.store_brand):
            raise CheckoutShippingMismatchError()
        preview = self._calculate_amounts(lines, method)
        amounts = {"subtotal": preview.subtotal, "shipping_fee": preview.shipping_fee, "total": preview.total}
        if obj_in.expected_total != preview.total:
            raise CheckoutTotalMismatchError(data=amounts)
        values = self._order_values(user_id, obj_in, method, address) | amounts
        order = await self._create_header(values)
        await self.orders.create_lines(
            order.id,
            [
                {
                    "product_variant_id": line.variant_id,
                    "product_name": line.product_name,
                    "product_variant_name": line.variant_name,
                    "unit_price": line.unit_price,
                    "quantity": line.quantity,
                }
                for line in lines
            ],
        )
        detail = await self.orders.get_detail(order.order_number, user_id=user_id)
        if detail is None:
            raise DatabaseError(message="無法載入新建立的訂單")
        result = to_order_detail(detail)
        await self.session.commit()
        return result

    async def _calculate_lines(self, items: list[CheckoutItem]) -> list[CheckoutLineRead]:
        rows = {
            row.variant.id: row for row in await self.variants.list_for_display([item.variant_id for item in items])
        }
        unavailable = [
            {
                "variant_id": item.variant_id,
                "product_name": rows[item.variant_id].variant.product.name if item.variant_id in rows else None,
                "variant_name": rows[item.variant_id].variant.name if item.variant_id in rows else None,
            }
            for item in items
            if item.variant_id not in rows or not is_variant_purchasable(rows[item.variant_id].variant)
        ]
        if unavailable:
            raise CheckoutVariantsError(data={"variants": unavailable})
        return [
            CheckoutLineRead(
                product_id=rows[item.variant_id].variant.product_id,
                product_name=rows[item.variant_id].variant.product.name,
                variant_id=item.variant_id,
                variant_name=rows[item.variant_id].variant.name,
                unit_price=rows[item.variant_id].variant.price,
                quantity=item.quantity,
                line_total=rows[item.variant_id].variant.price * item.quantity,
                cover_image_url=rows[item.variant_id].cover_image_url,
            )
            for item in items
        ]

    async def _get_method(self, method_id: int) -> ShippingMethod:
        method = await self.methods.get_by_id(method_id)
        if method is None or not method.is_active:
            raise NotFoundError(message="找不到該貨運方式")
        return method

    async def _create_header(self, values: dict[str, Any]) -> Order:
        for _ in range(ORDER_NUMBER_ATTEMPTS):
            try:
                async with self.session.begin_nested():
                    return await self.orders.create(values | {"order_number": self._new_number()})
            except DatabaseError as error:
                cause = error.__cause__
                if (
                    not isinstance(cause, IntegrityError)
                    or safe_constraint_name(cause) != ORDER_NUMBER_UNIQUE_CONSTRAINT
                ):
                    raise
        raise OrderNumberUnavailableError()

    @staticmethod
    def _new_number() -> str:
        random_part = "".join(secrets.choice(ORDER_NUMBER_ALPHABET) for _ in range(ORDER_NUMBER_RANDOM_LENGTH))
        return f"{ORDER_NUMBER_PREFIX}{today_tpe():%Y%m%d}{random_part}"

    @staticmethod
    def _calculate_amounts(lines: list[CheckoutLineRead], method: ShippingMethod | None) -> CheckoutPreviewRead:
        subtotal = sum(line.line_total for line in lines)
        fee = None
        if method is not None:
            fee = (
                0
                if method.free_shipping_threshold is not None and subtotal >= method.free_shipping_threshold
                else method.fee
            )
        total = subtotal + fee if fee is not None else None
        if max(subtotal, total or 0) > ORDER_AMOUNT_MAX:
            raise OrderAmountLimitError()
        return CheckoutPreviewRead(lines=lines, subtotal=subtotal, shipping_fee=fee, total=total)

    @staticmethod
    def _order_values(
        user_id: int,
        obj_in: CheckoutCreate,
        method: ShippingMethod,
        address: ShippingAddress,
    ) -> dict[str, Any]:
        fields = (
            "recipient_name",
            "recipient_phone",
            "postal_code",
            "city",
            "district",
            "address_line",
            "store_brand",
            "store_id",
            "store_name",
            "store_address",
        )
        return {field: getattr(address, field) for field in fields} | {
            "user_id": user_id,
            "shipping_method_name": method.name,
            "shipping_kind": method.kind,
            "buyer_note": obj_in.buyer_note,
            "payment_deadline": now_utc() + timedelta(hours=ORDER_PAYMENT_HOURS),
        }
