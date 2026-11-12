from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ShippingAddressLimitError, ShippingFieldsError
from app.features.shop.constants import SHIPPING_ADDRESS_MAX_ROWS
from app.features.shop.models import ShippingAddress
from app.features.shop.repositories.shipping_address_repo import ShippingAddressRepository
from app.features.shop.schemas.shipping_address_schema import (
    ShippingAddressCreate,
    ShippingAddressQuery,
    ShippingAddressRead,
    ShippingAddressUpdate,
)
from app.shared.constants import ShippingKind
from app.utils.date_utils import now_utc


class ShippingAddressService:
    def __init__(self, session: AsyncSession, repo: ShippingAddressRepository) -> None:
        self.session = session
        self.repo = repo

    async def list_addresses(self, user_id: int, query: ShippingAddressQuery) -> list[ShippingAddressRead]:
        return [
            ShippingAddressRead.model_validate(row)
            for row in await self.repo.list_owned(user_id, kind=query.kind, store_brand=query.store_brand)
        ]

    async def create_address(self, user_id: int, obj_in: ShippingAddressCreate) -> ShippingAddressRead:
        await self.repo.lock_owner(user_id)
        rows = await self.repo.list_owned(user_id)
        if len(rows) >= SHIPPING_ADDRESS_MAX_ROWS:
            raise ShippingAddressLimitError()
        is_default = obj_in.is_default or not any(row.kind == obj_in.kind for row in rows)
        if is_default:
            await self.repo.clear_default(user_id, obj_in.kind)
        address = await self.repo.create(obj_in.model_dump() | {"user_id": user_id, "is_default": is_default})
        await self.session.commit()
        return ShippingAddressRead.model_validate(address)

    async def update_address(self, user_id: int, address_id: int, obj_in: ShippingAddressUpdate) -> ShippingAddressRead:
        await self.repo.lock_owner(user_id)
        address = await self._get_or_raise(user_id, address_id)
        values = ShippingAddressCreate.model_validate(address).model_dump() | obj_in.model_dump(exclude_unset=True)
        try:
            validated = ShippingAddressCreate.model_validate(values)
        except ValidationError as error:
            raise ShippingFieldsError() from error
        if validated.is_default:
            await self.repo.clear_default(user_id, ShippingKind(address.kind))
        address = await self.repo.update_instance(address, validated.model_dump())
        await self.session.commit()
        return ShippingAddressRead.model_validate(address)

    async def delete_address(self, user_id: int, address_id: int) -> bool:
        await self.repo.lock_owner(user_id)
        address = await self._get_or_raise(user_id, address_id)
        await self.repo.update_instance(address, {"deleted_at": now_utc(), "is_default": False})
        await self.session.commit()
        return True

    async def _get_or_raise(self, user_id: int, address_id: int) -> ShippingAddress:
        address = await self.repo.get_owned(user_id, address_id)
        if address is None:
            raise NotFoundError(message="找不到該收件資料")
        return address
