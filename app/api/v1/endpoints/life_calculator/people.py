from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, LifeCalculatorPersonServiceDep
from app.api.v1.docs.life_calculator import people as people_doc
from app.features.life_calculator.schemas._types import LifeCalculatorRecordId
from app.features.life_calculator.schemas.life_calculator_person_schema import (
    LifeCalculatorPersonCreate,
    LifeCalculatorPersonRead,
    LifeCalculatorPersonSyncParams,
    LifeCalculatorPersonSyncRead,
    LifeCalculatorPersonUpdate,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=ResponseSchema[list[LifeCalculatorPersonRead]],
    summary=people_doc.LIST_PEOPLE_SUMMARY,
    description=people_doc.LIST_PEOPLE_DESC,
    responses=people_doc.AUTH_RESPONSES,
)
async def list_people(
    service: LifeCalculatorPersonServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[list[LifeCalculatorPersonRead]]:
    result = await service.list_people(user_id=current_user.user_id)
    return ResponseSchema[list[LifeCalculatorPersonRead]](data=result)


@router.get(
    "/sync",
    response_model=PageResponseSchema[LifeCalculatorPersonSyncRead],
    summary=people_doc.SYNC_PEOPLE_SUMMARY,
    description=people_doc.SYNC_PEOPLE_DESC,
    responses=people_doc.AUTH_RESPONSES,
)
async def sync_people(
    service: LifeCalculatorPersonServiceDep,
    current_user: CurrentUser,
    params: LifeCalculatorPersonSyncParams = Depends(),
) -> PageResponseSchema[LifeCalculatorPersonSyncRead]:
    result = await service.sync_people(user_id=current_user.user_id, params=params)
    return PageResponseSchema[LifeCalculatorPersonSyncRead](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[LifeCalculatorPersonRead],
    summary=people_doc.CREATE_PERSON_SUMMARY,
    description=people_doc.CREATE_PERSON_DESC,
    responses=people_doc.CREATE_PERSON_RESPONSES,
)
async def create_person(
    data: LifeCalculatorPersonCreate,
    service: LifeCalculatorPersonServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[LifeCalculatorPersonRead]:
    result = await service.create_person(user_id=current_user.user_id, obj_in=data)
    return ResponseSchema[LifeCalculatorPersonRead](data=result)


@router.patch(
    "/{person_id}",
    response_model=ResponseSchema[LifeCalculatorPersonRead],
    summary=people_doc.UPDATE_PERSON_SUMMARY,
    description=people_doc.UPDATE_PERSON_DESC,
    responses=people_doc.ITEM_RESPONSES,
)
async def update_person(
    person_id: LifeCalculatorRecordId,
    data: LifeCalculatorPersonUpdate,
    service: LifeCalculatorPersonServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[LifeCalculatorPersonRead]:
    result = await service.update_person(person_id=person_id, current_user=current_user, obj_in=data)
    return ResponseSchema[LifeCalculatorPersonRead](data=result)


@router.delete(
    "/{person_id}",
    response_model=ResponseSchema[bool],
    summary=people_doc.DELETE_PERSON_SUMMARY,
    description=people_doc.DELETE_PERSON_DESC,
    responses=people_doc.ITEM_RESPONSES,
)
async def delete_person(
    person_id: LifeCalculatorRecordId,
    service: LifeCalculatorPersonServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.delete_person(person_id=person_id, current_user=current_user)
    return ResponseSchema[bool](data=result)
