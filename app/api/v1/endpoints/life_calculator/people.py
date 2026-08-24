from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, LifeCalculatorPersonServiceDep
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
    summary="列出追蹤對象",
    description="列出目前使用者的人生計算器追蹤對象（自己與家人），數量通常很少，不分頁。",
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
    summary="[PWA] 追蹤對象增量同步",
    description="依 updated_at 游標分頁查詢異動紀錄（含已刪除），供裝置本地鏡像追上伺服器狀態。",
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
    summary="新增追蹤對象",
    description="新增一個人生計算器追蹤對象（自己或家人）。",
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
    summary="修改追蹤對象",
    description="修改指定追蹤對象的關係/稱謂、生日或性別。",
)
async def update_person(
    person_id: int,
    data: LifeCalculatorPersonUpdate,
    service: LifeCalculatorPersonServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[LifeCalculatorPersonRead]:
    result = await service.update_person(person_id=person_id, current_user=current_user, obj_in=data)
    return ResponseSchema[LifeCalculatorPersonRead](data=result)


@router.delete(
    "/{person_id}",
    response_model=ResponseSchema[bool],
    summary="刪除追蹤對象",
    description="軟刪除指定追蹤對象；綁定此對象的目標會保留但解除綁定。",
)
async def delete_person(
    person_id: int,
    service: LifeCalculatorPersonServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.delete_person(person_id=person_id, current_user=current_user)
    return ResponseSchema[bool](data=result)
