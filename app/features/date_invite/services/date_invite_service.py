from datetime import date, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, NotFoundError
from app.features.date_invite.constants import INVITE_LOCATIONS_MAX_ITEMS
from app.features.date_invite.models import DateInvite
from app.features.date_invite.repositories import (
    DateInviteGuestRepository,
    DateInviteLocationRepository,
    DateInviteRepository,
    DateInviteResponseRepository,
    DateLocationRepository,
)
from app.features.date_invite.schemas.finalize_schema import FinalizeRequest
from app.features.date_invite.schemas.guest_schema import GuestCreate, GuestRead
from app.features.date_invite.schemas.invite_schema import (
    InviteCreate,
    InviteListRead,
    InviteLocationInput,
    InviteLocationsBatchUpdate,
    InviteRead,
    InviteUpdate,
)
from app.features.date_invite.schemas.location_schema import LocationRead
from app.shared.base_schema import PageData
from app.shared.constants import DateInviteGuestStatus, DateInviteStatus
from app.shared.security import generate_secure_token
from app.utils.date_utils import now_utc, to_tpe_calendar_date, today_tpe

_REPLIED_GUEST_STATUSES = frozenset({DateInviteGuestStatus.RESPONDED.value, DateInviteGuestStatus.CONFIRMED.value})


class DateInviteService:
    def __init__(  # noqa: PLR0913
        self,
        session: AsyncSession,
        invite_repo: DateInviteRepository,
        invite_location_repo: DateInviteLocationRepository,
        location_repo: DateLocationRepository,
        guest_repo: DateInviteGuestRepository,
        response_repo: DateInviteResponseRepository,
    ) -> None:
        self.session = session
        self.invite_repo = invite_repo
        self.invite_location_repo = invite_location_repo
        self.location_repo = location_repo
        self.guest_repo = guest_repo
        self.response_repo = response_repo

    async def create_invite(self, host_user_id: int, obj_in: InviteCreate) -> InviteRead:
        """建立約會邀請任務，同時寫入候選地點關聯（皆須是 host 自己地點庫裡的項目）。"""
        owned_ids = await self.location_repo.list_ids_by_host_and_ids(
            host_user_id, [item.location_id for item in obj_in.locations]
        )
        for item in obj_in.locations:
            if item.location_id not in owned_ids:
                raise NotFoundError(message=f"找不到地點 (id={item.location_id})")

        invite = await self.invite_repo.create(
            {
                "host_user_id": host_user_id,
                "title": obj_in.title,
                "available_start_at": obj_in.available_start_at,
                "available_end_at": obj_in.available_end_at,
                "expires_at": obj_in.expires_at,
                "style": obj_in.style.value,
                "style_extra": obj_in.style_extra,
            }
        )
        for sort_order, item in enumerate(obj_in.locations):
            await self.invite_location_repo.create(
                {
                    "invite_id": invite.id,
                    "location_id": item.location_id,
                    "custom_message": item.custom_message,
                    "sort_order": sort_order,
                }
            )
        result = await self._get_read(host_user_id, invite.id)
        await self.session.commit()
        return result

    async def list_invites(self, host_user_id: int, page: int = 1, per_page: int = 20) -> PageData[InviteListRead]:
        result = await self.invite_repo.paginate_by_host(host_user_id, page=page, per_page=per_page)
        items = [InviteListRead.model_validate(inv) for inv in result.items]
        return PageData.from_pagination(result, items)

    async def get_invite(self, host_user_id: int, invite_id: int) -> InviteRead:
        return await self._get_read(host_user_id, invite_id)

    async def update_invite(self, host_user_id: int, invite_id: int, obj_in: InviteUpdate) -> InviteRead:
        """編輯任務；僅 status=open 時可修改（定案後行程已定，不應再改排程資訊）。"""
        invite = await self._get_authorized_invite_for_update(host_user_id, invite_id)
        if invite.status != DateInviteStatus.OPEN.value:
            raise BusinessError(message="此任務已定案，無法再修改")
        update_data = obj_in.model_dump(exclude_unset=True)
        start = update_data.get("available_start_at", invite.available_start_at)
        end = update_data.get("available_end_at", invite.available_end_at)
        if end <= start:
            raise BusinessError(message="available_end_at 必須晚於 available_start_at")
        if "available_end_at" in update_data and end <= now_utc():
            raise BusinessError(message="available_end_at 不可早於現在")
        if "available_start_at" in update_data or "available_end_at" in update_data:
            self._assert_responses_within_window(invite, start, end)
        if update_data:
            await self.invite_repo.update_instance(invite, update_data)
        result = await self._get_read(host_user_id, invite_id)
        await self.session.commit()
        return result

    async def update_invite_locations(
        self, host_user_id: int, invite_id: int, obj_in: InviteLocationsBatchUpdate
    ) -> InviteRead:
        """批次修改任務底下候選地點的客製化文案／顯示順序；僅 status=open 時可用（定案後地點資訊不應再變動）。

        兩個欄位各自獨立、皆選填：locations 只需帶有變動的那幾筆；order 若提供則須為全部候選地點 id 的排列，
        因為顯示順序是整份清單的相對關係，無法只描述單一筆「排第幾」。
        """
        invite = await self._get_authorized_invite_for_update(host_user_id, invite_id)
        if invite.status != DateInviteStatus.OPEN.value:
            raise BusinessError(message="此任務已定案，無法再修改候選地點")

        # invite 已 owner-scoped 並鎖列且載入 locations，直接用 id→實例 map，不再逐筆 SELECT。
        locations_by_id = {loc.id: loc for loc in invite.locations}
        # 先驗證全部 id 與 order，通過後才開始寫入。
        if obj_in.locations is not None:
            for item in obj_in.locations:
                if item.invite_location_id not in locations_by_id:
                    raise NotFoundError(message=f"找不到此任務底下的候選地點 (id={item.invite_location_id})")
        if obj_in.order is not None:
            existing_ids = set(locations_by_id)
            if len(obj_in.order) != len(existing_ids) or set(obj_in.order) != existing_ids:
                raise BusinessError(message="order 須為此任務底下全部候選地點ID的排列，不可缺漏、多餘或重複")

        if obj_in.locations is not None:
            for item in obj_in.locations:
                await self.invite_location_repo.update_instance(
                    locations_by_id[item.invite_location_id], {"custom_message": item.custom_message}
                )
        if obj_in.order is not None:
            await self.invite_location_repo.reorder(invite_id, obj_in.order)

        result = await self._get_read(host_user_id, invite_id)
        await self.session.commit()
        return result

    async def add_invite_location(self, host_user_id: int, invite_id: int, obj_in: InviteLocationInput) -> InviteRead:
        """新增一筆候選地點；僅 status=open 時可用，且不可重複新增同一個地點庫項目。"""
        invite = await self._get_authorized_invite_for_update(host_user_id, invite_id)
        if invite.status != DateInviteStatus.OPEN.value:
            raise BusinessError(message="此任務已定案，無法再新增候選地點")
        if not await self.location_repo.get_by_host_and_id(host_user_id, obj_in.location_id):
            raise NotFoundError(message=f"找不到地點 (id={obj_in.location_id})")

        existing = await self.invite_location_repo.list_by_invite(invite_id)
        if any(loc.location_id == obj_in.location_id for loc in existing):
            raise BusinessError(message="此地點已經是候選地點之一")
        if len(existing) >= INVITE_LOCATIONS_MAX_ITEMS:
            raise BusinessError(message=f"候選地點最多 {INVITE_LOCATIONS_MAX_ITEMS} 個")

        await self.invite_location_repo.create(
            {
                "invite_id": invite_id,
                "location_id": obj_in.location_id,
                "custom_message": obj_in.custom_message,
                "sort_order": max((loc.sort_order for loc in existing), default=-1) + 1,
            }
        )
        # invite.locations 在上面已被 joinedload 進 session identity map；新增的這筆是全新的一列，
        # 不像 update/delete 那樣能被 synchronize_session 同步回已載入的 collection，
        # 不 expire 的話下面 _get_read 重查會沿用同一個物件、拿到少了新地點的舊 collection。
        self.session.expire_all()
        result = await self._get_read(host_user_id, invite_id)
        await self.session.commit()
        return result

    async def remove_invite_location(self, host_user_id: int, invite_id: int, invite_location_id: int) -> InviteRead:
        """移除一筆候選地點；僅 status=open 時可用，且需保留至少一筆候選地點，
        已有訪客選擇此地點時也不可移除（避免悄悄清空訪客已送出的回覆，host 應先請訪客改選）。
        """
        invite = await self._get_authorized_invite_for_update(host_user_id, invite_id)
        if invite.status != DateInviteStatus.OPEN.value:
            raise BusinessError(message="此任務已定案，無法再移除候選地點")

        invite_location = await self.invite_location_repo.get_by_invite_and_id(invite_id, invite_location_id)
        if not invite_location:
            raise NotFoundError(message="找不到此任務底下的候選地點")

        existing = await self.invite_location_repo.list_by_invite(invite_id)
        if len(existing) <= 1:
            raise BusinessError(message="任務至少需保留一筆候選地點")
        if await self.response_repo.exists_by_selected_location(invite_location_id):
            raise BusinessError(message="已有訪客選擇此地點，請先請訪客改選後再移除")

        await self.invite_location_repo.delete(invite_location.id)
        result = await self._get_read(host_user_id, invite_id)
        await self.session.commit()
        return result

    async def delete_invite(self, host_user_id: int, invite_id: int) -> bool:
        invite = await self.invite_repo.get_by_host_and_id_for_update(host_user_id, invite_id)
        if not invite:
            raise NotFoundError(message="找不到該約會邀請任務")
        await self.invite_repo.soft_delete(invite.id)
        await self.session.commit()
        return True

    async def add_guest(self, host_user_id: int, invite_id: int, obj_in: GuestCreate) -> GuestRead:
        await self._get_authorized_invite_for_update(host_user_id, invite_id)
        guest = await self.guest_repo.create(
            {
                "invite_id": invite_id,
                "token": generate_secure_token(),
                "guest_label": obj_in.guest_label,
            }
        )
        # response 關聯是 lazy="raise"；剛建立的受邀者不可能已有回覆，直接賦值避免觸發 lazy load 例外
        guest.response = None
        result = GuestRead.model_validate(guest)
        await self.session.commit()
        return result

    async def remove_guest(self, host_user_id: int, invite_id: int, guest_id: int) -> bool:
        invite = await self._get_authorized_invite_for_update(host_user_id, invite_id)
        guest = await self.guest_repo.get_by_invite_and_id(invite_id, guest_id)
        if not guest:
            raise NotFoundError(message="找不到該受邀者")
        if invite.status == DateInviteStatus.FINALIZED.value and guest.status in _REPLIED_GUEST_STATUSES:
            raise BusinessError(message="定案後不可移除已回覆或已確認的受邀者，以免遺失其回覆")
        await self.guest_repo.delete(guest.id)
        await self.session.commit()
        return True

    async def _finalize_invite_uncommitted(
        self, host_user_id: int, invite_id: int, payload: FinalizeRequest
    ) -> DateInvite:
        """定案規則（供 FinalizeDateInviteUseCase 組合，只 flush 不 commit）：任務須為 open、地點屬於此任務、
        日期在可赴約區間內且不早於今天（不補登）；標記選定地點、任務轉 finalized，
        並把回覆與定案地點＋時段吻合的訪客自動確認。回傳重新載入完整關聯的任務。"""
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
        if payload.finalized_date < today_tpe():
            raise BusinessError(message="定案日期不可早於今天")

        snapshot = LocationRead.model_validate(location_link.location).model_dump(mode="json")
        await self.invite_location_repo.mark_finalized(invite.id, location_link.id, snapshot)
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
        return result

    @staticmethod
    def _assert_responses_within_window(invite: DateInvite, start: datetime, end: datetime) -> None:
        """改動可赴約區間時，已有訪客回覆的時段不可落在新區間（TPE 日曆日）之外；
        否則會留下矛盾的回覆，Host 需先與訪客確認或請訪客重新回覆。"""
        start_date, end_date = to_tpe_calendar_date(start), to_tpe_calendar_date(end)
        for guest in invite.guests:
            if guest.response is None:
                continue
            for slot in guest.response.selected_time_slots or []:
                if not start_date <= date.fromisoformat(slot["date"]) <= end_date:
                    raise BusinessError(message="已有訪客回覆的時段落在新的可赴約區間之外，請調整區間或請訪客重新回覆")

    async def _get_authorized_invite(self, host_user_id: int, invite_id: int) -> DateInvite:
        invite = await self.invite_repo.get_by_host_and_id(host_user_id, invite_id)
        if not invite:
            raise NotFoundError(message="找不到該約會邀請任務")
        return invite

    async def _get_authorized_invite_for_update(self, host_user_id: int, invite_id: int) -> DateInvite:
        """主人端寫入先鎖父邀請，與訪客回覆（get_by_token for_update）及定案共用同一把鎖，
        讓「檢查→寫入」不會被訪客提交交錯。"""
        invite = await self.invite_repo.get_by_host_and_id_for_update(host_user_id, invite_id)
        if not invite:
            raise NotFoundError(message="找不到該約會邀請任務")
        return invite

    async def _get_read(self, host_user_id: int, invite_id: int) -> InviteRead:
        invite = await self._get_authorized_invite(host_user_id, invite_id)
        return InviteRead.model_validate(invite)
