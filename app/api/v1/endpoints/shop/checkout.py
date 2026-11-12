from fastapi import APIRouter

from app.api.dependencies import CheckoutUseCaseDep, CurrentUser
from app.api.v1.docs.shop import checkout as checkout_doc
from app.features.shop.schemas.checkout_schema import CheckoutPreviewCreate, CheckoutPreviewRead
from app.shared.base_schema import ResponseSchema

router = APIRouter()


@router.post(
    "/preview",
    response_model=ResponseSchema[CheckoutPreviewRead],
    summary=checkout_doc.PREVIEW_SUMMARY,
    description=checkout_doc.PREVIEW_DESC,
    responses=checkout_doc.PREVIEW_RESPONSES,
)
async def preview_checkout(
    obj_in: CheckoutPreviewCreate, current_user: CurrentUser, use_case: CheckoutUseCaseDep
) -> ResponseSchema[CheckoutPreviewRead]:
    return ResponseSchema(data=await use_case.preview(obj_in))
