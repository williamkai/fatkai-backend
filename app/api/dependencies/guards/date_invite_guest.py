from typing import Annotated

from fastapi import Depends, Header

from app.api.dependencies.providers.repos import DateInviteGuestRepoDep, UserRepoDep
from app.api.dependencies.providers.services import ModuleAvailabilityServiceDep
from app.core.exceptions import AuthenticationError, NotFoundError
from app.shared.constants import ModuleCode


async def require_date_invite_guest_available(
    token: Annotated[str, Header(alias="X-Guest-Token", min_length=1, max_length=255)],
    guest_repo: DateInviteGuestRepoDep,
    user_repo: UserRepoDep,
    availability: ModuleAvailabilityServiceDep,
) -> None:
    """Guest 無 JWT，依連結的 Host 確認帳號狀態，再套用共用 Module 維護檢查。"""
    guest = await guest_repo.get_by_token(token)
    if guest is None:
        raise NotFoundError(message="邀請連結無效")
    host = await user_repo.get_by_id(guest.invite.host_user_id)
    if host is None or not host.is_active:
        raise AuthenticationError(message="帳號已被停用")
    await availability.ensure_available((ModuleCode.DATE_INVITE,))


DateInviteGuestAvailableDep = Annotated[None, Depends(require_date_invite_guest_available)]
