"""信箱驗證後完成註冊：使用者在驗證連結頁自行設定密碼，編排 pending 檢查 + UserProvisioning，擁有唯一 commit。"""

from __future__ import annotations

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthenticationError, ConflictError, DatabaseError
from app.features.auth.services.pending_registration_store import PendingRegistrationData, PendingRegistrationStore
from app.features.auth.services.user_provisioning_service import UserProvisioningService
from app.features.auth.types import NewUserData
from app.features.user.models import User
from app.features.user.repositories import UserRepository
from app.shared.security import hash_password_async, verify_password_async

_REGISTERED_MESSAGE = "註冊完成，請至登入頁面登入"
_EMAIL_ALREADY_REGISTERED_MESSAGE = "此 Email 已完成註冊，請直接登入"


class CompleteRegistrationUseCase:
    def __init__(
        self,
        session: AsyncSession,
        user_repo: UserRepository,
        user_provisioning: UserProvisioningService,
        pending_store: PendingRegistrationStore,
    ) -> None:
        self.session = session
        self.user_repo = user_repo
        self.user_provisioning = user_provisioning
        self.pending_store = pending_store

    async def execute(self, token: str, password: str) -> dict[str, str]:
        """
        1. 用 token 從 Redis 取出暫存資料（只含 email／username，不含密碼）
        2. 衝突與 race 檢查通過後，才雜湊使用者剛設定的密碼並交由 provisioning 建帳
        3. commit 並清除 Redis

        密碼只能在這一步由持有驗證信連結的本人設定：驗證信證明的是信箱所有權，
        不是註冊發起人預先決定的密碼。
        """
        data = await self._load_pending(token)

        if existing := await self.user_repo.get_by_email(data["email"]):
            return await self._finish_already_registered(token, data, existing, password)

        if await self.user_repo.get_by_username(data["username"]):
            raise ConflictError(message="此使用者名稱已被使用，請重新以其他名稱註冊")

        password_hash = await hash_password_async(password)
        try:
            await self.user_provisioning.provision_new_user_uncommitted(
                user_data=NewUserData(
                    email=data["email"],
                    username=data["username"],
                    password_hash=password_hash,
                    is_active=True,
                ),
            )
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                return await self._resolve_unique_conflict(token, data, password)
            raise

        await self.session.commit()
        await self.pending_store.delete(token, data["email"], data["username"])
        return {"message": _REGISTERED_MESSAGE}

    async def _load_pending(self, token: str) -> PendingRegistrationData:
        raw = await self.pending_store.get_raw_by_token(token)
        data = self.pending_store.parse_registration_data(raw) if raw else None
        if data is None:
            raise AuthenticationError(message="驗證連結無效或已過期")
        return data

    async def _finish_already_registered(
        self, token: str, data: PendingRegistrationData, existing: User, password: str
    ) -> dict[str, str]:
        """Email 已有帳號：清掉待驗證資料。

        若既有帳號的密碼就是這次輸入的密碼，代表是同一個人重送（例如 commit 成功但清 Redis 失敗後重試），
        冪等回成功；否則（例如期間已改用 Google 註冊）明確告知，不可回報成功——這次輸入的密碼沒有被套用到任何帳號。
        """
        await self.pending_store.delete(token, data["email"], data["username"])
        if existing.password_hash and await verify_password_async(password, existing.password_hash):
            return {"message": _REGISTERED_MESSAGE}
        raise ConflictError(message=_EMAIL_ALREADY_REGISTERED_MESSAGE)

    async def _resolve_unique_conflict(
        self, token: str, data: PendingRegistrationData, password: str
    ) -> dict[str, str]:
        """DB unique constraint 競態：rollback 後依 email/username 判定冪等成功或 ConflictError。"""
        await self.session.rollback()
        if existing := await self.user_repo.get_by_email(data["email"]):
            return await self._finish_already_registered(token, data, existing, password)
        if await self.user_repo.get_by_username(data["username"]):
            raise ConflictError(message="此使用者名稱已被使用，請重新以其他名稱註冊")
        raise ConflictError(message="此使用者名稱或 Email 已被使用，請重新以其他資訊註冊")
