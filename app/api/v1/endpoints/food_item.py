# app/api/v1/endpoints/food_item.py
from fastapi import APIRouter, Depends, Query

# 1. 引入共用依賴 (User)
from app.api.dependencies import CurrentUser, FoodItemServiceDep
from app.api.dependencies.permissions import require_module

# 2. 引入文檔
from app.api.v1.docs import food_item_doc

# 3. 引入 Schemas
from app.schemas.food_item_schema import FoodCreate, FoodRead, FoodUpdate
from app.schemas.response import PageResponseSchema, ResponseSchema

router = APIRouter(dependencies=[Depends(require_module("food_item"))])

@router.get(
    "/",
    response_model=PageResponseSchema[FoodRead],
    summary=food_item_doc.SEARCH_SUMMARY,
    description=food_item_doc.SEARCH_DESC,
    responses=food_item_doc.SEARCH_RESPONSES,
)
async def search_foods(  # noqa: PLR0913
    service: FoodItemServiceDep,  # 👈 乾淨的依賴注入
    current_user: CurrentUser,
    keyword: str | None = Query(None, description="關鍵字搜尋"),
    scope: str = Query("smart", description="搜尋範圍: smart (智慧), mine (我的), all (全部公開)"),
    page: int = Query(1, ge=1, description="頁碼"),
    size: int = Query(20, ge=1, le=100, description="每頁筆數"),
):
    result = await service.search_foods(current_user, keyword, scope, page, size)
    return ResponseSchema(data=result)


@router.post(
    "/",
    response_model=ResponseSchema[FoodRead],
    summary=food_item_doc.CREATE_SUMMARY,
    description=food_item_doc.CREATE_DESC,
    responses=food_item_doc.CREATE_RESPONSES,
)
async def create_food(
    service: FoodItemServiceDep,
    current_user: CurrentUser,
    data: FoodCreate,
):
    new_food = await service.create_food(current_user, data)
    return ResponseSchema(data=new_food)


@router.get(
    "/{food_id}",
    response_model=ResponseSchema[FoodRead],
    summary=food_item_doc.GET_SUMMARY,
    responses=food_item_doc.GET_RESPONSES,
)
async def get_food(
    food_id: int,
    service: FoodItemServiceDep,
    current_user: CurrentUser,
):
    food = await service.get_food_by_id(food_id, current_user)
    return ResponseSchema(data=food)


@router.patch(
    "/{food_id}",
    response_model=ResponseSchema[FoodRead],
    summary=food_item_doc.UPDATE_SUMMARY,
    # 🧹 刪除了錯誤的 description
    responses=food_item_doc.UPDATE_RESPONSES,
)
async def update_food(
    food_id: int,
    service: FoodItemServiceDep,
    current_user: CurrentUser,
    data: FoodUpdate,
):
    updated_food = await service.update_food(food_id, current_user, data)
    return ResponseSchema(data=updated_food)


@router.delete(
    "/{food_id}",
    response_model=ResponseSchema[bool],
    summary=food_item_doc.DELETE_SUMMARY,
    # 🧹 刪除了錯誤的 description
    responses=food_item_doc.DELETE_RESPONSES,
)
async def delete_food(
    food_id: int,
    service: FoodItemServiceDep,
    current_user: CurrentUser,
):
    result = await service.delete_food(food_id, current_user)
    return ResponseSchema(data=result)