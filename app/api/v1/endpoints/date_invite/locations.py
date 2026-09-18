from fastapi import APIRouter, Query

from app.api.dependencies import CurrentUser, DateLocationServiceDep
from app.api.v1.docs.date_invite import locations as locations_doc
from app.features.date_invite.schemas.location_schema import LocationCreate, LocationRead, LocationUpdate
from app.shared.base_schema import PageResponseSchema, ResponseSchema

router = APIRouter()


@router.post(
    "/",
    response_model=ResponseSchema[LocationRead],
    summary=locations_doc.CREATE_SUMMARY,
    description=locations_doc.CREATE_DESC,
    responses=locations_doc.CREATE_RESPONSES,
)
async def create_location(
    data: LocationCreate,
    service: DateLocationServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[LocationRead]:
    result = await service.create_location(host_user_id=current_user.user_id, obj_in=data)
    return ResponseSchema[LocationRead](data=result)


@router.get(
    "/",
    response_model=PageResponseSchema[LocationRead],
    summary=locations_doc.LIST_SUMMARY,
    description=locations_doc.LIST_DESC,
    responses=locations_doc.LIST_RESPONSES,
)
async def list_locations(
    service: DateLocationServiceDep,
    current_user: CurrentUser,
    page: int = Query(default=1, ge=1, description="當前頁碼"),
    per_page: int = Query(default=20, ge=1, le=100, description="每頁筆數"),
) -> PageResponseSchema[LocationRead]:
    result = await service.list_locations(host_user_id=current_user.user_id, page=page, per_page=per_page)
    return PageResponseSchema[LocationRead](data=result)


@router.patch(
    "/{location_id}",
    response_model=ResponseSchema[LocationRead],
    summary=locations_doc.UPDATE_SUMMARY,
    description=locations_doc.UPDATE_DESC,
    responses=locations_doc.UPDATE_RESPONSES,
)
async def update_location(
    location_id: int,
    data: LocationUpdate,
    service: DateLocationServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[LocationRead]:
    result = await service.update_location(host_user_id=current_user.user_id, location_id=location_id, obj_in=data)
    return ResponseSchema[LocationRead](data=result)


@router.delete(
    "/{location_id}",
    response_model=ResponseSchema[bool],
    summary=locations_doc.DELETE_SUMMARY,
    description=locations_doc.DELETE_DESC,
    responses=locations_doc.DELETE_RESPONSES,
)
async def delete_location(
    location_id: int,
    service: DateLocationServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.delete_location(host_user_id=current_user.user_id, location_id=location_id)
    return ResponseSchema[bool](data=result)
