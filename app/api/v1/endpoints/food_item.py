from typing import Annotated

from fastapi import APIRouter, Depends, Query, Path

from app.api.dependencies import CurrentUser, get_food_item_service
from app.schemas.food_item_schema import FoodRead, FoodCreate, FoodUpdate
from app.schemas.response import ResponseSchema, PageResponseSchema
from app.services.food_item_service import FoodItemService

router = APIRouter()

# 定義 Service 依賴類型 (這樣下面參數比較短)
FoodServiceDep = Annotated[FoodItemService, Depends(get_food_item_service)]

@router.get("/", response_model=PageResponseSchema[FoodRead], summary="搜尋食物庫")
async def search_foods(
    service: FoodServiceDep,
    current_user: CurrentUser,
    keyword: str | None = Query(None, description="關鍵字搜尋"),
    scope: str = Query("smart", description="搜尋範圍: smart, mine, all"),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
):
    """
    搜尋食物，支援 Smart Scope (自動過濾已 Fork 的公開食物)。
    """
    result = await service.search_foods(current_user, keyword, scope, page, size)
    return ResponseSchema(data=result)

@router.post("/", response_model=ResponseSchema[FoodRead], summary="建立新食物")
async def create_food(
    service: FoodServiceDep,
    current_user: CurrentUser,
    data: FoodCreate,
):
    new_food = await service.create_food(current_user, data)
    return ResponseSchema(data=new_food)

@router.get("/{food_id}", response_model=ResponseSchema[FoodRead], summary="取得單一食物詳情")
async def get_food(
    food_id: int,
    service: FoodServiceDep,
    current_user: CurrentUser,
):
    food = await service.get_food_by_id(food_id, current_user)
    return ResponseSchema(data=food)

@router.patch("/{food_id}", response_model=ResponseSchema[FoodRead], summary="更新食物資訊")
async def update_food(
    food_id: int,
    service: FoodServiceDep,
    current_user: CurrentUser,
    data: FoodUpdate,
):
    updated_food = await service.update_food(food_id, current_user, data)
    return ResponseSchema(data=updated_food)

@router.delete("/{food_id}", response_model=ResponseSchema[bool], summary="刪除食物")
async def delete_food(
    food_id: int,
    service: FoodServiceDep,
    current_user: CurrentUser,
):
    result = await service.delete_food(food_id, current_user)
    return ResponseSchema(data=result)