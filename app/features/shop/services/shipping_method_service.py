from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ShippingFieldsError
from app.features.shop.models import ShippingMethod
from app.features.shop.repositories.shipping_method_repo import ShippingMethodRepository
from app.features.shop.schemas.shipping_method_schema import (
    ShippingMethodCreate,
    ShippingMethodRead,
    ShippingMethodUpdate,
)
from app.utils.date_utils import now_utc


class ShippingMethodService:
    def __init__(self, session: AsyncSession, repo: ShippingMethodRepository) -> None:
        self.session = session
        self.repo = repo

    async def list_methods(self, *, include_inactive: bool) -> list[ShippingMethodRead]:
        return [
            ShippingMethodRead.model_validate(row)
            for row in await self.repo.list_all(include_inactive=include_inactive)
        ]

    async def create_method(self, obj_in: ShippingMethodCreate) -> ShippingMethodRead:
        method = await self.repo.create(obj_in.model_dump())
        await self.session.commit()
        return ShippingMethodRead.model_validate(method)

    async def update_method(self, method_id: int, obj_in: ShippingMethodUpdate) -> ShippingMethodRead:
        method = await self._get_or_raise(method_id)
        values = ShippingMethodCreate.model_validate(method).model_dump() | obj_in.model_dump(exclude_unset=True)
        try:
            validated = ShippingMethodCreate.model_validate(values)
        except ValidationError as error:
            raise ShippingFieldsError() from error
        method = await self.repo.update_instance(method, validated.model_dump())
        await self.session.commit()
        return ShippingMethodRead.model_validate(method)

    async def delete_method(self, method_id: int) -> bool:
        method = await self._get_or_raise(method_id)
        await self.repo.update_instance(method, {"deleted_at": now_utc()})
        await self.session.commit()
        return True

    async def _get_or_raise(self, method_id: int) -> ShippingMethod:
        method = await self.repo.get_for_update(method_id)
        if method is None:
            raise NotFoundError(message="找不到該貨運方式")
        return method
