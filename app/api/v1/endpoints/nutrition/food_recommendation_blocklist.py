from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, RecommendationBlocklistServiceDep, require_module
from app.api.v1.docs.nutrition import food_recommendation_blocklist as blocklist_doc
from app.features.nutrition.schemas.recommendation_blocklist_schema import (
    BlocklistAddRequest,
    BlocklistBatchRequest,
    BlocklistBatchResult,
    BlocklistItemRead,
    BlocklistListParams,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema
from app.shared.constants import ModuleCode

router = APIRouter(dependencies=[Depends(require_module(ModuleCode.FOOD_RECOMMENDATION))])


@router.get(
    "",
    response_model=PageResponseSchema[BlocklistItemRead],
    summary=blocklist_doc.LIST_SUMMARY,
    description=blocklist_doc.LIST_DESC,
    responses=blocklist_doc.LIST_RESPONSES,
)
async def list_blocklist(
    service: RecommendationBlocklistServiceDep,
    current_user: CurrentUser,
    params: BlocklistListParams = Depends(),
) -> PageResponseSchema[BlocklistItemRead]:
    result = await service.list_entries(current_user.user_id, params)
    return PageResponseSchema[BlocklistItemRead](data=result)


@router.post(
    "",
    response_model=ResponseSchema[bool],
    summary=blocklist_doc.ADD_SUMMARY,
    description=blocklist_doc.ADD_DESC,
    responses=blocklist_doc.ADD_RESPONSES,
)
async def add_to_blocklist(
    data: BlocklistAddRequest, service: RecommendationBlocklistServiceDep, current_user: CurrentUser
) -> ResponseSchema[bool]:
    await service.add(current_user.user_id, data.food_item_id)
    return ResponseSchema[bool](data=True)


@router.post(
    "/batch",
    response_model=ResponseSchema[BlocklistBatchResult],
    summary=blocklist_doc.BATCH_ADD_SUMMARY,
    description=blocklist_doc.BATCH_ADD_DESC,
    responses=blocklist_doc.BATCH_ADD_RESPONSES,
)
async def add_many_to_blocklist(
    data: BlocklistBatchRequest, service: RecommendationBlocklistServiceDep, current_user: CurrentUser
) -> ResponseSchema[BlocklistBatchResult]:
    added = await service.add_many(current_user.user_id, data.food_item_ids)
    return ResponseSchema[BlocklistBatchResult](data=BlocklistBatchResult(affected_count=added))


# POST 而非 DELETE：DELETE 帶請求本文在部分代理與客戶端不被支援
@router.post(
    "/batch-remove",
    response_model=ResponseSchema[BlocklistBatchResult],
    summary=blocklist_doc.BATCH_REMOVE_SUMMARY,
    description=blocklist_doc.BATCH_REMOVE_DESC,
    responses=blocklist_doc.BATCH_REMOVE_RESPONSES,
)
async def remove_many_from_blocklist(
    data: BlocklistBatchRequest, service: RecommendationBlocklistServiceDep, current_user: CurrentUser
) -> ResponseSchema[BlocklistBatchResult]:
    removed = await service.remove_many(current_user.user_id, data.food_item_ids)
    return ResponseSchema[BlocklistBatchResult](data=BlocklistBatchResult(affected_count=removed))


@router.delete(
    "/{food_item_id}",
    response_model=ResponseSchema[bool],
    summary=blocklist_doc.REMOVE_SUMMARY,
    description=blocklist_doc.REMOVE_DESC,
    responses=blocklist_doc.REMOVE_RESPONSES,
)
async def remove_from_blocklist(
    food_item_id: int, service: RecommendationBlocklistServiceDep, current_user: CurrentUser
) -> ResponseSchema[bool]:
    await service.remove(current_user.user_id, food_item_id)
    return ResponseSchema[bool](data=True)
