from fastapi import APIRouter, Query

from app.api.dependencies import CurrentUser, NotificationServiceDep
from app.api.v1.docs.notification import subscription as subscription_doc
from app.features.notification.constants import PUSH_SUBSCRIPTION_ENDPOINT_MAX_LENGTH
from app.features.notification.schemas.push_subscription_schema import PushSubscriptionCreate, PushSubscriptionRead
from app.shared.base_schema import ResponseSchema

router = APIRouter()


@router.post(
    "",
    response_model=ResponseSchema[PushSubscriptionRead],
    summary=subscription_doc.SUBSCRIBE_SUMMARY,
    description=subscription_doc.SUBSCRIBE_DESC,
    responses=subscription_doc.SUBSCRIBE_RESPONSES,
)
async def subscribe(
    data: PushSubscriptionCreate,
    service: NotificationServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[PushSubscriptionRead]:
    result = await service.subscribe(current_user, data)
    return ResponseSchema[PushSubscriptionRead](data=result)


@router.delete(
    "",
    response_model=ResponseSchema[bool],
    summary=subscription_doc.UNSUBSCRIBE_SUMMARY,
    description=subscription_doc.UNSUBSCRIBE_DESC,
    responses=subscription_doc.UNSUBSCRIBE_RESPONSES,
)
async def unsubscribe(
    service: NotificationServiceDep,
    current_user: CurrentUser,
    endpoint: str = Query(..., min_length=1, max_length=PUSH_SUBSCRIPTION_ENDPOINT_MAX_LENGTH),
) -> ResponseSchema[bool]:
    result = await service.unsubscribe(current_user, endpoint)
    return ResponseSchema[bool](data=result)
