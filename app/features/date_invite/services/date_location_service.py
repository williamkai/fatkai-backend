from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.features.date_invite.models import DateLocation
from app.features.date_invite.repositories import DateLocationRepository
from app.features.date_invite.schemas.location_schema import LocationCreate, LocationRead, LocationUpdate
from app.shared.base_schema import PageData


class DateLocationService:
    def __init__(self, session: AsyncSession, location_repo: DateLocationRepository) -> None:
        self.session = session
        self.location_repo = location_repo

    async def create_location(self, host_user_id: int, obj_in: LocationCreate) -> LocationRead:
        data = obj_in.model_dump()
        data["host_user_id"] = host_user_id
        location = await self.location_repo.create(data)
        result = LocationRead.model_validate(location)
        await self.session.commit()
        return result

    async def list_locations(self, host_user_id: int, page: int = 1, per_page: int = 20) -> PageData[LocationRead]:
        result = await self.location_repo.paginate_by_host(host_user_id, page=page, per_page=per_page)
        items = [LocationRead.model_validate(loc) for loc in result.items]
        return PageData.from_pagination(result, items)

    async def update_location(self, host_user_id: int, location_id: int, obj_in: LocationUpdate) -> LocationRead:
        location = await self._get_authorized_location(host_user_id, location_id)
        update_data = obj_in.model_dump(exclude_unset=True)
        if update_data:
            location = await self.location_repo.update_instance(location, update_data)
        result = LocationRead.model_validate(location)
        await self.session.commit()
        return result

    async def delete_location(self, host_user_id: int, location_id: int) -> bool:
        location = await self._get_authorized_location(host_user_id, location_id)
        await self.location_repo.soft_delete(location.id)
        await self.session.commit()
        return True

    async def _get_authorized_location(self, host_user_id: int, location_id: int) -> DateLocation:
        location = await self.location_repo.get_by_host_and_id(host_user_id, location_id)
        if not location:
            raise NotFoundError(message="找不到該地點")
        return location
