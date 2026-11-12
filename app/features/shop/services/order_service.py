from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, OrderStateConflictError
from app.features.shop.models import Order
from app.features.shop.repositories.order_repo import OrderRepository
from app.features.shop.schemas.order_schema import (
    OrderAdminDetailRead,
    OrderAdminListRead,
    OrderAdminSearchParams,
    OrderDetailRead,
    OrderListRead,
    OrderSearchParams,
)
from app.features.shop.utils import to_order_detail
from app.shared.base_schema import PageData
from app.shared.constants import OrderFulfilmentStatus, OrderStatus
from app.utils.date_utils import now_utc


class OrderService:
    def __init__(self, session: AsyncSession, repo: OrderRepository) -> None:
        self.session = session
        self.repo = repo

    async def list_orders(self, user_id: int, query: OrderSearchParams) -> PageData[OrderListRead]:
        changed = await self.repo.expire_overdue(now_utc(), user_id=user_id)
        result = await self.repo.paginate_orders(
            user_id=user_id, page=query.page, per_page=query.per_page, status=query.status
        )
        page = PageData.from_pagination(
            result, [OrderListRead.model_validate(self._list_values(row)) for row in result.items]
        )
        if changed:
            await self.session.commit()
        return page

    async def list_admin_orders(self, query: OrderAdminSearchParams) -> PageData[OrderAdminListRead]:
        changed = await self.repo.expire_overdue(now_utc(), user_id=None)
        result = await self.repo.paginate_orders(
            user_id=None,
            page=query.page,
            per_page=query.per_page,
            status=query.status,
            fulfilment_status=query.fulfilment_status,
            order_number_prefix=query.order_number,
        )
        page = PageData.from_pagination(
            result, [OrderAdminListRead.model_validate(self._list_values(row)) for row in result.items]
        )
        if changed:
            await self.session.commit()
        return page

    async def get_order(self, user_id: int, order_number: str) -> OrderDetailRead:
        order, changed = await self._load(order_number, user_id=user_id)
        result = to_order_detail(order)
        if changed:
            await self.session.commit()
        return result

    async def get_admin_order(self, order_number: str) -> OrderAdminDetailRead:
        order, changed = await self._load(order_number, user_id=None)
        result = self._to_admin_detail(order)
        if changed:
            await self.session.commit()
        return result

    async def cancel_order(self, user_id: int, order_number: str) -> OrderDetailRead:
        order, changed = await self._load(order_number, user_id=user_id)
        await self._require_state(order, order.status == OrderStatus.PENDING_PAYMENT, changed=changed)
        await self.repo.update_instance(order, {"status": OrderStatus.CANCELLED})
        result = to_order_detail(order)
        await self.session.commit()
        return result

    async def ship_order(self, order_number: str, tracking_number: str) -> OrderAdminDetailRead:
        order, changed = await self._load(order_number, user_id=None)
        allowed = order.status == OrderStatus.PAID and order.fulfilment_status == OrderFulfilmentStatus.UNFULFILLED
        await self._require_state(order, allowed, changed=changed)
        await self.repo.update_instance(
            order,
            {
                "fulfilment_status": OrderFulfilmentStatus.SHIPPED,
                "tracking_number": tracking_number,
                "shipped_at": now_utc(),
            },
        )
        result = self._to_admin_detail(order)
        await self.session.commit()
        return result

    async def complete_order(self, order_number: str) -> OrderAdminDetailRead:
        order, changed = await self._load(order_number, user_id=None)
        await self._require_state(order, order.fulfilment_status == OrderFulfilmentStatus.SHIPPED, changed=changed)
        await self.repo.update_instance(order, {"fulfilment_status": OrderFulfilmentStatus.COMPLETED})
        result = self._to_admin_detail(order)
        await self.session.commit()
        return result

    async def _load(self, order_number: str, *, user_id: int | None) -> tuple[Order, bool]:
        order = await self.repo.get_detail(order_number, user_id=user_id)
        if order is None:
            raise NotFoundError(message="找不到該訂單")
        changed = order.status == OrderStatus.PENDING_PAYMENT and order.payment_deadline <= now_utc()
        if changed:
            await self.repo.update_instance(order, {"status": OrderStatus.EXPIRED})
        return order, changed

    async def _require_state(self, order: Order, allowed: bool, *, changed: bool) -> None:
        if allowed:
            return
        if changed:
            # 操作雖被拒絕，已發生的到期仍須保存，不能隨錯誤回應回滾。
            await self.session.commit()
        raise OrderStateConflictError(data={"status": order.status, "fulfilment_status": order.fulfilment_status})

    @staticmethod
    def _list_values(order: Order) -> dict[str, Any]:
        values = {
            name: getattr(order, name) for name in OrderListRead.model_fields if name not in {"item_count", "summary"}
        }
        return values | {
            "user_id": order.user_id,
            "item_count": sum(line.quantity for line in order.lines),
            "summary": min(order.lines, key=lambda line: line.id).product_name if order.lines else "",
        }

    @staticmethod
    def _to_admin_detail(order: Order) -> OrderAdminDetailRead:
        return OrderAdminDetailRead.model_validate(to_order_detail(order).model_dump() | {"user_id": order.user_id})
