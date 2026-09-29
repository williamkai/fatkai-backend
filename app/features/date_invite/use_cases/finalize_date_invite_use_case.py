from sqlalchemy.ext.asyncio import AsyncSession

from app.features.date_invite.schemas.finalize_schema import FinalizeRequest
from app.features.date_invite.schemas.invite_schema import InviteRead
from app.features.date_invite.services import DateInviteService


class FinalizeDateInviteUseCase:
    """host 綜合所有訪客回覆後定案：定案規則（狀態、地點、日期區間、自動確認吻合的訪客）由
    DateInviteService 的 uncommitted 路徑負責，這裡只負責單一 commit 的交易邊界（S-004）。
    """

    def __init__(self, session: AsyncSession, invite_service: DateInviteService) -> None:
        self.session = session
        self.invite_service = invite_service

    async def execute(self, host_user_id: int, invite_id: int, payload: FinalizeRequest) -> InviteRead:
        invite = await self.invite_service._finalize_invite_uncommitted(host_user_id, invite_id, payload)
        read = InviteRead.model_validate(invite)
        await self.session.commit()
        return read
