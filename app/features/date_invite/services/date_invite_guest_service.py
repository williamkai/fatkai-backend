from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, NotFoundError
from app.features.date_invite.constants import FINALIZED_GUEST_ACCESS_DAYS
from app.features.date_invite.models import DateInvite, DateInviteGuest
from app.features.date_invite.repositories import (
    DateInviteGuestRepository,
    DateInviteLocationRepository,
    DateInviteResponseRepository,
)
from app.features.date_invite.schemas.guest_public_schema import (
    GuestInviteLocationRead,
    GuestLocationRead,
    GuestResponseSubmit,
    GuestRsvpRequest,
    GuestView,
    GuestViewRead,
    TimeSlotRead,
)
from app.shared.constants import DateInviteGuestStatus, DateInviteStatus
from app.utils.date_utils import now_utc, to_tpe_calendar_date, today_tpe


class DateInviteGuestService:
    """訪客端（免登入，靠 token）邏輯：狀態機規則見 app/features/date_invite/ 設計討論。

    「定案後是否還能改」用 Calendar 邊界（today_tpe() vs finalized_date）判斷，
    不用精確時間點——finalized_period 只是粗顆粒度標籤（全天/上午/下午/晚上），
    沒有必要也無法推回一個精確的 UTC 截止時間。
    """

    def __init__(
        self,
        session: AsyncSession,
        guest_repo: DateInviteGuestRepository,
        invite_location_repo: DateInviteLocationRepository,
        response_repo: DateInviteResponseRepository,
    ) -> None:
        self.session = session
        self.guest_repo = guest_repo
        self.invite_location_repo = invite_location_repo
        self.response_repo = response_repo

    async def get_view(self, token: str) -> GuestViewRead:
        guest = await self._get_guest_by_token(token)
        return self._build_view(guest)

    async def submit_response(self, token: str, payload: GuestResponseSubmit) -> GuestViewRead:
        guest = await self._get_guest_by_token(token, for_update=True)
        invite = guest.invite
        if invite.status != DateInviteStatus.OPEN.value:
            raise BusinessError(message="此邀請已定案，請改用確認出席功能")
        if now_utc() > invite.expires_at:
            raise BusinessError(message="邀請已過期")

        if not payload.attending:
            # 撤回時一併清空舊選擇，避免 remove_invite_location 的
            # exists_by_selected_location 誤判「仍有訪客選擇此地點」而永久擋下移除
            await self.response_repo.upsert_for_guest(
                guest.id,
                {
                    "selected_location_id": None,
                    "selected_time_slots": None,
                    "message": payload.message,
                    "submitted_at": now_utc(),
                },
            )
            await self.guest_repo.update_instance(guest, {"status": DateInviteGuestStatus.WITHDRAWN.value})
            return await self._commit_view(token)

        selected_location_id = payload.selected_location_id
        if selected_location_id is None:
            # schema 的 model_validator 已保證 attending=True 時必填，這裡是型別窄化用的防呆
            raise BusinessError(message="attending=True 時必須提供 selected_location_id")
        location_link = await self.invite_location_repo.get_by_invite_and_id(invite.id, selected_location_id)
        if not location_link:
            raise NotFoundError(message="選擇的地點不屬於此任務")

        available_start_date = to_tpe_calendar_date(invite.available_start_at)
        available_end_date = to_tpe_calendar_date(invite.available_end_at)
        for slot in payload.selected_time_slots:
            if not (available_start_date <= slot.date <= available_end_date):
                raise BusinessError(message=f"日期 {slot.date} 不在可赴約區間內")

        await self.response_repo.upsert_for_guest(
            guest.id,
            {
                "selected_location_id": selected_location_id,
                "selected_time_slots": [slot.model_dump(mode="json") for slot in payload.selected_time_slots],
                "message": payload.message,
                "submitted_at": now_utc(),
            },
        )
        await self.guest_repo.update_instance(guest, {"status": DateInviteGuestStatus.RESPONDED.value})
        return await self._commit_view(token)

    async def rsvp(self, token: str, payload: GuestRsvpRequest) -> GuestViewRead:
        guest = await self._get_guest_by_token(token, for_update=True)
        invite = guest.invite
        if invite.status != DateInviteStatus.FINALIZED.value:
            raise BusinessError(message="此邀請尚未定案")
        if invite.finalized_date is None:
            raise BusinessError(message="任務狀態異常：已定案但缺少定案日期")
        if today_tpe() > invite.finalized_date:
            raise BusinessError(message="活動已結束，無法再變更")
        new_status = (
            DateInviteGuestStatus.CONFIRMED.value if payload.attending else DateInviteGuestStatus.WITHDRAWN.value
        )
        await self.guest_repo.update_instance(guest, {"status": new_status})
        return await self._commit_view(token)

    async def _commit_view(self, token: str) -> GuestViewRead:
        # 持有父邀請列鎖時建立回傳值，避免提交後的刪除讓已成功寫入的請求變成 404。
        result = await self.get_view(token)
        await self.session.commit()
        return result

    async def _get_guest_by_token(self, token: str, *, for_update: bool = False) -> DateInviteGuest:
        guest = await self.guest_repo.get_by_token(token, for_update=for_update)
        if not guest:
            raise NotFoundError(message="邀請連結無效")
        invite = guest.invite
        if (
            invite.status == DateInviteStatus.FINALIZED.value
            and invite.finalized_date is not None
            and today_tpe() > invite.finalized_date + timedelta(days=FINALIZED_GUEST_ACCESS_DAYS)
        ):
            raise NotFoundError(message="邀請連結無效")
        return guest

    def _build_view(self, guest: DateInviteGuest) -> GuestViewRead:
        invite = guest.invite
        view = self._resolve_view(invite, guest)
        if view == GuestView.EXPIRED:
            # 過期後連結視同失效：只回 view，不洩漏標題、候選地點與訪客先前的回覆
            return GuestViewRead(view=view)

        response = guest.response
        selected_time_slots = (
            [TimeSlotRead.model_validate(slot) for slot in (response.selected_time_slots or [])] if response else []
        )

        finalized_location: GuestLocationRead | None = None
        if invite.finalized_date is not None:
            finalized_link = next((link for link in invite.locations if link.is_finalized), None)
            if finalized_link:
                finalized_location = GuestLocationRead.model_validate(
                    finalized_link.location_snapshot or finalized_link.location
                )

        return GuestViewRead(
            view=view,
            title=invite.title,
            style=invite.style,  # type: ignore[arg-type]
            style_extra=invite.style_extra,
            available_start_at=invite.available_start_at,
            available_end_at=invite.available_end_at,
            locations=[
                GuestInviteLocationRead(
                    id=link.id,
                    location=GuestLocationRead.model_validate(link.location),
                    custom_message=link.custom_message,
                )
                for link in invite.locations
            ],
            selected_location_id=response.selected_location_id if response else None,
            selected_time_slots=selected_time_slots,
            message=response.message if response else None,
            finalized_location=finalized_location,
            finalized_date=invite.finalized_date,
            finalized_period=invite.finalized_period,  # type: ignore[arg-type]
        )

    @staticmethod
    def _resolve_view(invite: DateInvite, guest: DateInviteGuest) -> GuestView:
        if invite.status == DateInviteStatus.FINALIZED.value:
            return DateInviteGuestService._resolve_finalized_view(invite, guest)

        if now_utc() > invite.expires_at:
            return GuestView.EXPIRED
        if guest.status == DateInviteGuestStatus.WITHDRAWN.value:
            return GuestView.WITHDRAWN
        return GuestView.FORM

    @staticmethod
    def _resolve_finalized_view(invite: DateInvite, guest: DateInviteGuest) -> GuestView:
        if invite.finalized_date is None:
            raise BusinessError(message="任務狀態異常：已定案但缺少定案日期")
        if today_tpe() > invite.finalized_date:
            return GuestView.TRIP_RECAP
        if guest.status == DateInviteGuestStatus.CONFIRMED.value:
            return GuestView.FINALIZED_CONFIRMED
        if guest.status == DateInviteGuestStatus.WITHDRAWN.value:
            return GuestView.WITHDRAWN
        return GuestView.FINALIZED_RSVP
