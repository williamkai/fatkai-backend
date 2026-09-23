from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, NotFoundError
from app.features.date_invite.repositories import (
    DateInviteGuestRepository,
    DateInviteLocationRepository,
    DateInviteRepository,
)
from app.features.date_invite.schemas.finalize_schema import FinalizeRequest
from app.features.date_invite.schemas.invite_schema import InviteRead
from app.shared.constants import DateInviteGuestStatus, DateInviteStatus
from app.utils.date_utils import to_tpe_calendar_date


class FinalizeDateInviteUseCase:
    """host 綜合所有訪客回覆後定案：跨 DateInvite／DateInviteLocation／DateInviteGuest 三張表協調，
    單一 commit。比照 close_finance_account_use_case.py 的單一 feature 跨 repository 協調模式。
    """

    def __init__(
        self,
        session: AsyncSession,
        invite_repo: DateInviteRepository,
        invite_location_repo: DateInviteLocationRepository,
        guest_repo: DateInviteGuestRepository,
    ) -> None:
        self.session = session
        self.invite_repo = invite_repo
        self.invite_location_repo = invite_location_repo
        self.guest_repo = guest_repo

    async def execute(self, host_user_id: int, invite_id: int, payload: FinalizeRequest) -> InviteRead:
        invite = await self.invite_repo.get_by_host_and_id_for_update(host_user_id, invite_id)
        if not invite:
            raise NotFoundError(message="找不到該約會邀請任務")
        if invite.status != DateInviteStatus.OPEN.value:
            raise BusinessError(message="此任務已定案")

        location_link = next((link for link in invite.locations if link.id == payload.location_id), None)
        if not location_link:
            raise NotFoundError(message="選擇的地點不屬於此任務")

        available_start_date = to_tpe_calendar_date(invite.available_start_at)
        available_end_date = to_tpe_calendar_date(invite.available_end_at)
        if not (available_start_date <= payload.finalized_date <= available_end_date):
            raise BusinessError(message="定案日期不在可赴約區間內")

        await self.invite_location_repo.mark_finalized(invite.id, location_link.id)
        await self.invite_repo.update_instance(
            invite,
            {
                "status": DateInviteStatus.FINALIZED.value,
                "finalized_date": payload.finalized_date,
                "finalized_period": payload.finalized_period.value,
            },
        )

        target_slot = {"date": payload.finalized_date.isoformat(), "period": payload.finalized_period.value}
        for guest in invite.guests:
            if guest.status != DateInviteGuestStatus.RESPONDED.value or guest.response is None:
                continue
            matches_location = guest.response.selected_location_id == location_link.id
            matches_time = target_slot in (guest.response.selected_time_slots or [])
            if matches_location and matches_time:
                await self.guest_repo.update_instance(guest, {"status": DateInviteGuestStatus.CONFIRMED.value})

        result = await self.invite_repo.get_by_host_and_id(host_user_id, invite_id)
        if result is None:
            raise NotFoundError(message="找不到該約會邀請任務")
        read = InviteRead.model_validate(result)
        await self.session.commit()
        return read
