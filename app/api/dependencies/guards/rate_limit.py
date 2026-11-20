from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, Request

from app.api.dependencies.guards.auth import CurrentUser
from app.api.dependencies.providers.core import RedisDep
from app.core.config import settings
from app.core.rate_limit import check_rate_limit

_RATE_LIMIT = settings.RATE_LIMIT


def _make_rate_limiter(
    times: int,
    seconds: int,
    *,
    bucket: str | None = None,
) -> Callable[..., Awaitable[None]]:
    """Rate limit 依賴工廠，回傳可直接用於 Depends 的 async 函式。"""

    async def _check(request: Request, redis: RedisDep) -> None:
        await check_rate_limit(request, redis, times=times, seconds=seconds, bucket=bucket)

    return _check


LoginRateLimitDep = Annotated[
    None,
    Depends(_make_rate_limiter(times=_RATE_LIMIT.login_times, seconds=_RATE_LIMIT.login_seconds)),
]

RegisterRateLimitDep = Annotated[
    None,
    Depends(_make_rate_limiter(times=_RATE_LIMIT.register_times, seconds=_RATE_LIMIT.register_seconds)),
]

ResendVerificationRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.resend_verification_times,
            seconds=_RATE_LIMIT.resend_verification_seconds,
        )
    ),
]

CompleteRegistrationRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.complete_registration_times,
            seconds=_RATE_LIMIT.complete_registration_seconds,
            bucket="complete_registration",
        )
    ),
]

GoogleOAuthLoginRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.google_oauth_login_times,
            seconds=_RATE_LIMIT.google_oauth_login_seconds,
        )
    ),
]

GoogleOAuthCallbackRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.google_oauth_callback_times,
            seconds=_RATE_LIMIT.google_oauth_callback_seconds,
        )
    ),
]

DietLogBatchRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.diet_log_batch_times,
            seconds=_RATE_LIMIT.diet_log_batch_seconds,
        )
    ),
]

WorkoutWriteRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.workout_write_times,
            seconds=_RATE_LIMIT.workout_write_seconds,
            bucket="workout_write",
        )
    ),
]

PublicNoteReadRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.public_note_read_times,
            seconds=_RATE_LIMIT.public_note_read_seconds,
            bucket="public_note_read",
        )
    ),
]

ShopPublicReadRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.shop_public_read_times,
            seconds=_RATE_LIMIT.shop_public_read_seconds,
            bucket="shop_public_read",
        )
    ),
]


async def _check_shop_order_create(request: Request, redis: RedisDep, current_user: CurrentUser) -> None:
    """建立 Order 以 User 為限流身分，換 IP 不會取得新額度；額度於請求時讀取設定。"""
    await check_rate_limit(
        request,
        redis,
        times=_RATE_LIMIT.shop_order_create_times,
        seconds=_RATE_LIMIT.shop_order_create_seconds,
        bucket="shop_order_create",
        identity=f"user:{current_user.user_id}",
    )


ShopOrderCreateRateLimitDep = Annotated[None, Depends(_check_shop_order_create)]


async def _check_shop_payment_start(request: Request, redis: RedisDep, current_user: CurrentUser) -> None:
    """發起 Payment 依 User 限流；額度於請求時讀取，變更 IP 不會重置。"""
    await check_rate_limit(
        request,
        redis,
        times=_RATE_LIMIT.shop_payment_start_times,
        seconds=_RATE_LIMIT.shop_payment_start_seconds,
        bucket="shop_payment_start",
        identity=f"user:{current_user.user_id}",
    )


ShopPaymentStartRateLimitDep = Annotated[None, Depends(_check_shop_payment_start)]


ShopPaymentNotifyRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.shop_payment_notify_times,
            seconds=_RATE_LIMIT.shop_payment_notify_seconds,
            bucket="shop_payment_notify",
        )
    ),
]


ShopStoreMapRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.shop_store_map_times,
            seconds=_RATE_LIMIT.shop_store_map_seconds,
            bucket="shop_store_map",
        )
    ),
]

FinanceBudgetWriteRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.finance_budget_write_times,
            seconds=_RATE_LIMIT.finance_budget_write_seconds,
            bucket="finance_budget_write",
        )
    ),
]

PushSubscriptionWriteRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.push_subscription_write_times,
            seconds=_RATE_LIMIT.push_subscription_write_seconds,
            bucket="push_subscription_write",
        )
    ),
]

CommentWriteRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.comment_write_times,
            seconds=_RATE_LIMIT.comment_write_seconds,
            bucket="comment_write",
        )
    ),
]

ChatRoomCreateRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.chat_room_create_times,
            seconds=_RATE_LIMIT.chat_room_create_seconds,
            bucket="chat_room_create",
        )
    ),
]

ChatMessageWriteRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.chat_message_write_times,
            seconds=_RATE_LIMIT.chat_message_write_seconds,
            bucket="chat_message_write",
        )
    ),
]

AdminTestEmailRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.admin_test_email_times,
            seconds=_RATE_LIMIT.admin_test_email_seconds,
            bucket="admin_test_email",
        )
    ),
]

DateInviteGuestRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.date_invite_guest_times,
            seconds=_RATE_LIMIT.date_invite_guest_seconds,
            bucket="date_invite_guest",
        )
    ),
]

CoachingInvitationTokenRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.coaching_invitation_token_times,
            seconds=_RATE_LIMIT.coaching_invitation_token_seconds,
            bucket="coaching_invitation_token",
        )
    ),
]

ImageTransformCreateRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.image_transform_create_times,
            seconds=_RATE_LIMIT.image_transform_create_seconds,
            bucket="image_transform_create",
        )
    ),
]

FoodRecommendationRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.food_recommendation_times,
            seconds=_RATE_LIMIT.food_recommendation_seconds,
            bucket="food_recommendation",
        )
    ),
]

FileUploadRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.file_upload_times,
            seconds=_RATE_LIMIT.file_upload_seconds,
            bucket="file_upload",
        )
    ),
]

AuthRefreshRateLimitDep = Annotated[
    None,
    Depends(
        _make_rate_limiter(
            times=_RATE_LIMIT.auth_refresh_times,
            seconds=_RATE_LIMIT.auth_refresh_seconds,
            bucket="auth_refresh",
        )
    ),
]
