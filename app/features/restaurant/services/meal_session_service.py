from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, ConflictError, DatabaseError, NotFoundError
from app.features.restaurant.constants import MEAL_SESSION_CANCELLED_MESSAGE, MEAL_SESSION_NOT_FOUND_MESSAGE
from app.features.restaurant.models import MealSession
from app.features.restaurant.repositories import CartRepository, MealSessionItemRepository, MealSessionRepository
from app.features.restaurant.schemas.meal_session_schema import (
    AdminMealSessionListParams,
    MealSessionCreate,
    MealSessionRead,
    MealSessionUpdate,
)
from app.shared.base_schema import PageData
from app.shared.constants import MealSessionStatus
from app.utils.date_utils import now_utc, to_tpe_calendar_date

# 前端直接顯示 message，文字固定（issue #18 第 6 節）
_CUTOFF_AFTER_PICKUP_MESSAGE = "收單截止不能晚於取餐開始時間"
_INVALID_PICKUP_WINDOW_MESSAGE = "取餐結束時間必須晚於取餐開始時間"
_PICKUP_DATE_MESSAGE = "取餐時間必須在供餐日當天（台北時間）"
_PAST_CUTOFF_MESSAGE = "收單截止必須晚於現在"
_DUPLICATE_SLOT_MESSAGE = "這個供餐日已有相同餐別的訂購餐次"
_LOCKED_SLOT_MESSAGE = "訂購餐次發布後不能修改供餐日或餐別"
_PUBLISH_STATUS_MESSAGE = "只有草稿或已收單的訂購餐次可以發布"
_PUBLISH_CUTOFF_MESSAGE = "已過收單截止，請先延後收單截止再發布"
_PUBLISH_ITEMS_MESSAGE = "至少要有一道開放新增的菜色才能發布"  # issue #19 規則 6
_CLOSE_STATUS_MESSAGE = "只有已發布的訂購餐次可以收單"
_CLOSE_CUTOFF_MESSAGE = "已過收單截止，餐次已自動停止接單"
_CANCEL_STATUS_MESSAGE = "只有已發布或已收單的訂購餐次可以取消；草稿請直接刪除"
_DELETE_STATUS_MESSAGE = "只能刪除草稿；已發布過的訂購餐次請改為取消"


class MealSessionService:
    def __init__(
        self,
        session: AsyncSession,
        meal_session_repo: MealSessionRepository,
        meal_session_item_repo: MealSessionItemRepository,
        cart_repo: CartRepository,
    ) -> None:
        self.session = session
        self.meal_session_repo = meal_session_repo
        self.meal_session_item_repo = meal_session_item_repo
        self.cart_repo = cart_repo

    async def list_meal_sessions_for_admin(self, params: AdminMealSessionListParams) -> PageData[MealSessionRead]:
        result = await self.meal_session_repo.list_for_admin(**params.model_dump())
        return PageData.from_pagination(result, [MealSessionRead.model_validate(item) for item in result.items])

    async def get_meal_session(self, meal_session_id: int) -> MealSessionRead:
        return MealSessionRead.model_validate(await self._get_or_raise(meal_session_id))

    async def create_meal_session(self, obj_in: MealSessionCreate) -> MealSessionRead:
        self._validate_times(obj_in, cutoff_changed=True)
        if await self.meal_session_repo.is_slot_taken(obj_in.service_date, obj_in.meal_type):
            raise ConflictError(message=_DUPLICATE_SLOT_MESSAGE)
        with _translate_slot_conflict():
            meal_session = await self.meal_session_repo.create(
                obj_in.model_dump() | {"status": MealSessionStatus.DRAFT}
            )
        await self.session.commit()
        return MealSessionRead.model_validate(meal_session)

    async def update_meal_session(self, meal_session_id: int, obj_in: MealSessionUpdate) -> MealSessionRead:
        meal_session = await self._get_or_raise(meal_session_id, for_update=True)
        changes = {k: v for k, v in obj_in.model_dump(exclude_unset=True).items() if getattr(meal_session, k) != v}
        if meal_session.status == MealSessionStatus.CANCELLED:
            raise ConflictError(message=MEAL_SESSION_CANCELLED_MESSAGE)
        slot_changed = bool({"service_date", "meal_type"} & changes.keys())
        if meal_session.status != MealSessionStatus.DRAFT and slot_changed:
            raise ConflictError(message=_LOCKED_SLOT_MESSAGE)
        if not changes:
            return MealSessionRead.model_validate(meal_session)
        merged = MealSessionCreate.model_validate(
            {field: getattr(meal_session, field) for field in MealSessionCreate.model_fields} | changes
        )
        self._validate_times(merged, cutoff_changed="order_cutoff_at" in changes)
        if slot_changed and await self.meal_session_repo.is_slot_taken(
            merged.service_date, merged.meal_type, exclude_id=meal_session_id
        ):
            raise ConflictError(message=_DUPLICATE_SLOT_MESSAGE)
        with _translate_slot_conflict():
            meal_session = await self.meal_session_repo.update_instance(meal_session, changes)
        await self.session.commit()
        return MealSessionRead.model_validate(meal_session)

    async def delete_meal_session(self, meal_session_id: int) -> bool:
        meal_session = await self._get_or_raise(meal_session_id, for_update=True)
        if meal_session.status != MealSessionStatus.DRAFT:
            raise ConflictError(message=_DELETE_STATUS_MESSAGE)
        await self.meal_session_repo.soft_delete(meal_session_id)
        await self.session.commit()
        return True

    async def publish_meal_session(self, meal_session_id: int) -> MealSessionRead:
        meal_session = await self._get_or_raise(meal_session_id, for_update=True)
        if meal_session.status not in {MealSessionStatus.DRAFT, MealSessionStatus.CLOSED}:
            raise ConflictError(message=_PUBLISH_STATUS_MESSAGE)
        if now_utc() >= meal_session.order_cutoff_at:
            raise ConflictError(message=_PUBLISH_CUTOFF_MESSAGE)
        if not await self.meal_session_item_repo.has_open_item(meal_session_id):
            raise ConflictError(message=_PUBLISH_ITEMS_MESSAGE)
        return await self._set_status(meal_session, MealSessionStatus.PUBLISHED)

    async def close_meal_session(self, meal_session_id: int) -> MealSessionRead:
        meal_session = await self._get_or_raise(meal_session_id, for_update=True)
        if meal_session.status != MealSessionStatus.PUBLISHED:
            raise ConflictError(message=_CLOSE_STATUS_MESSAGE)
        if now_utc() >= meal_session.order_cutoff_at:
            raise ConflictError(message=_CLOSE_CUTOFF_MESSAGE)
        return await self._set_status(meal_session, MealSessionStatus.CLOSED)

    async def cancel_meal_session(self, meal_session_id: int) -> MealSessionRead:
        meal_session = await self._get_or_raise(meal_session_id, for_update=True)
        if meal_session.status not in {MealSessionStatus.PUBLISHED, MealSessionStatus.CLOSED}:
            raise ConflictError(message=_CANCEL_STATUS_MESSAGE)
        # 「仍有 paid Order 時拒絕」待第 3 批加入（issue #18 規則 3）。
        await self.cart_repo.abandon_session(meal_session_id)
        return await self._set_status(meal_session, MealSessionStatus.CANCELLED)

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _get_or_raise(self, meal_session_id: int, *, for_update: bool = False) -> MealSession:
        read = self.meal_session_repo.get_by_id_for_update if for_update else self.meal_session_repo.get_by_id
        if not (meal_session := await read(meal_session_id)):
            raise NotFoundError(message=MEAL_SESSION_NOT_FOUND_MESSAGE)
        return meal_session

    async def _set_status(self, meal_session: MealSession, status: MealSessionStatus) -> MealSessionRead:
        updated = await self.meal_session_repo.update_instance(meal_session, {"status": status})
        await self.session.commit()
        return MealSessionRead.model_validate(updated)

    @staticmethod
    def _validate_times(values: MealSessionCreate, *, cutoff_changed: bool) -> None:
        if values.order_cutoff_at > values.pickup_start_at:
            raise BusinessError(message=_CUTOFF_AFTER_PICKUP_MESSAGE)
        if values.pickup_end_at <= values.pickup_start_at:
            raise BusinessError(message=_INVALID_PICKUP_WINDOW_MESSAGE)
        if (
            to_tpe_calendar_date(values.pickup_start_at) != values.service_date
            or to_tpe_calendar_date(values.pickup_end_at) != values.service_date
        ):
            raise BusinessError(message=_PICKUP_DATE_MESSAGE)
        if cutoff_changed and values.order_cutoff_at <= now_utc():
            raise BusinessError(message=_PAST_CUTOFF_MESSAGE)


@contextmanager
def _translate_slot_conflict() -> Iterator[None]:
    """預檢通過後撞到部分唯一索引（並行新增或修改）時也回 409。"""
    try:
        yield
    except DatabaseError as db_err:
        if isinstance(db_err.__cause__, IntegrityError):
            raise ConflictError(message=_DUPLICATE_SLOT_MESSAGE) from db_err
        raise
