"""收支分類 API：/v1/finance/categories。

薄封裝 FinanceCategoryService。列表含 bootstrap 建立的系統分類；
POST/PATCH/DELETE 僅限使用者自訂分類（is_system=false）。
"""

from fastapi import APIRouter, Query

from app.api.dependencies import CurrentUser
from app.api.dependencies.providers.services import FinanceCategoryServiceDep
from app.api.v1.docs import finance_doc
from app.features.finance.schemas.category_schema import CategoryCreate, CategoryRead, CategoryUpdate
from app.shared.base_schema import PageResponseSchema, ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=PageResponseSchema[CategoryRead],
    summary=finance_doc.CATEGORY_LIST_SUMMARY,
    description=finance_doc.CATEGORY_LIST_DESC,
    responses=finance_doc.CATEGORY_RESPONSES,
)
async def list_categories(
    service: FinanceCategoryServiceDep,
    current_user: CurrentUser,
    category_type: str | None = Query(None, description="篩選類型 (income / expense)"),
    page: int = Query(default=1, ge=1, description="當前頁碼"),
    per_page: int = Query(default=50, ge=1, le=100, description="每頁筆數"),
) -> PageResponseSchema[CategoryRead]:
    result = await service.list_categories(
        user_id=current_user.user_id, category_type=category_type, page=page, per_page=per_page
    )
    return PageResponseSchema[CategoryRead](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[CategoryRead],
    summary=finance_doc.CATEGORY_CREATE_SUMMARY,
    description=finance_doc.CATEGORY_CREATE_DESC,
    responses=finance_doc.CATEGORY_RESPONSES,
)
async def create_category(
    data: CategoryCreate,
    service: FinanceCategoryServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[CategoryRead]:
    result = await service.create_category(user_id=current_user.user_id, obj_in=data)
    return ResponseSchema[CategoryRead](data=result)


@router.get(
    "/{category_id}",
    response_model=ResponseSchema[CategoryRead],
    summary="取得單一分類",
    description="透過 `category_id` 取得分類詳細資訊（含子分類列表）。",
    responses=finance_doc.CATEGORY_ITEM_RESPONSES,
)
async def get_category(
    category_id: int,
    service: FinanceCategoryServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[CategoryRead]:
    result = await service.get_category(user_id=current_user.user_id, category_id=category_id)
    return ResponseSchema[CategoryRead](data=result)


@router.patch(
    "/{category_id}",
    response_model=ResponseSchema[CategoryRead],
    summary=finance_doc.CATEGORY_UPDATE_SUMMARY,
    description=finance_doc.CATEGORY_UPDATE_DESC,
    responses=finance_doc.CATEGORY_ITEM_RESPONSES,
)
async def update_category(
    category_id: int,
    data: CategoryUpdate,
    service: FinanceCategoryServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[CategoryRead]:
    result = await service.update_category(user_id=current_user.user_id, category_id=category_id, obj_in=data)
    return ResponseSchema[CategoryRead](data=result)


@router.delete(
    "/{category_id}",
    response_model=ResponseSchema[bool],
    summary=finance_doc.CATEGORY_DELETE_SUMMARY,
    description=finance_doc.CATEGORY_DELETE_DESC,
    responses=finance_doc.CATEGORY_ITEM_RESPONSES,
)
async def delete_category(
    category_id: int,
    service: FinanceCategoryServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.delete_category(user_id=current_user.user_id, category_id=category_id)
    return ResponseSchema[bool](data=result)
