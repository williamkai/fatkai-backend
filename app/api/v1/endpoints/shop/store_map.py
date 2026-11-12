from typing import Annotated

from fastapi import APIRouter, Form, Path
from starlette.responses import RedirectResponse

from app.api.dependencies import CurrentUser, ShopStoreMapRateLimitDep, StoreMapServiceDep
from app.api.v1.docs.shop import store_map as map_doc
from app.features.shop.schemas.store_map_schema import (
    SelectedStoreRead,
    StoreMapCallbackForm,
    StoreMapCreate,
    StoreMapSessionRead,
)
from app.shared.base_schema import ResponseSchema

# ─────────────────────────────────────────────────────────────────────────────
# 門市地圖 Router：session 建立與領取需登入，跨站 callback 公開。
# ─────────────────────────────────────────────────────────────────────────────
router = APIRouter()


@router.post(
    "/sessions",
    response_model=ResponseSchema[StoreMapSessionRead],
    summary=map_doc.CREATE_SUMMARY,
    description=map_doc.CREATE_DESC,
    responses=map_doc.CREATE_RESPONSES,
)
async def create_store_map_session(
    obj_in: StoreMapCreate, current_user: CurrentUser, service: StoreMapServiceDep, _: ShopStoreMapRateLimitDep
) -> ResponseSchema[StoreMapSessionRead]:
    return ResponseSchema(data=await service.create_session(current_user.user_id, obj_in.store_brand))


# Public：ECPay 透過瀏覽器跨站 POST，不能依賴登入 Cookie。
@router.post(
    "/callback",
    response_class=RedirectResponse,
    status_code=303,
    summary=map_doc.CALLBACK_SUMMARY,
    description=map_doc.CALLBACK_DESC,
    responses=map_doc.CALLBACK_RESPONSES,
)
async def store_map_callback(
    obj_in: Annotated[StoreMapCallbackForm, Form()], service: StoreMapServiceDep, _: ShopStoreMapRateLimitDep
) -> RedirectResponse:
    return RedirectResponse(await service.handle_callback(obj_in), status_code=303)


@router.get(
    "/sessions/{token}",
    response_model=ResponseSchema[SelectedStoreRead],
    summary=map_doc.FETCH_SUMMARY,
    description=map_doc.FETCH_DESC,
    responses=map_doc.FETCH_RESPONSES,
)
async def fetch_store_map_selection(
    token: Annotated[str, Path(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9_-]+$")],
    current_user: CurrentUser,
    service: StoreMapServiceDep,
) -> ResponseSchema[SelectedStoreRead]:
    return ResponseSchema(data=await service.consume_selection(current_user.user_id, token))
