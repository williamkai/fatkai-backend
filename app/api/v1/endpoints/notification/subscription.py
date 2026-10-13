from fastapi import APIRouter

from app.api.dependencies import CurrentUser, NotificationServiceDep, PushSubscriptionWriteRateLimitDep
from app.api.v1.docs.notification import subscription as subscription_doc
from app.features.notification.schemas.push_subscription_schema import (
    PushSubscriptionCreate,
    PushSubscriptionDelete,
    PushSubscriptionRead,
)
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
    _: PushSubscriptionWriteRateLimitDep,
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
    data: PushSubscriptionDelete,
    service: NotificationServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.unsubscribe(current_user, data.endpoint)
    return ResponseSchema[bool](data=result)
