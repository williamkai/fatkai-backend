"""信箱驗證成功後建帳：編排 pending 檢查 + UserProvisioning，擁有唯一 commit。"""

from __future__ import annotations

import json

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthenticationError, ConflictError, DatabaseError
from app.features.auth.services.pending_registration_store import PendingRegistrationData, PendingRegistrationStore
from app.features.auth.services.user_provisioning_service import UserProvisioningService
from app.features.user.repositories import UserRepository


class VerifyEmailUseCase:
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

    async def execute(self, token: str) -> dict[str, str]:
        """
        1. 用 token 從 Redis 取出暫存資料
        2. 冪等／race 檢查後交由 provisioning 建帳
        3. commit 並清除 Redis
        """
        raw = await self.pending_store.get_raw_by_token(token)
        if not raw:
            raise AuthenticationError(message="驗證連結無效或已過期")

        data: PendingRegistrationData = json.loads(raw)

        existing = await self.user_repo.get_by_email(data["email"])
        if existing:
            await self.pending_store.delete(token, data["email"], data.get("username"))
            return {"message": "驗證成功，請至登入頁面登入"}

        if (username := data["username"]) and await self.user_repo.get_by_username(username):
            raise ConflictError(message="此使用者名稱已被使用，請重新以其他名稱註冊")

        try:
            await self.user_provisioning.provision_new_user_uncommitted(
                user_data={**data, "is_active": True},
            )
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                return await self._resolve_verify_unique_conflict(token, data)
            raise

        await self.session.commit()
        await self.pending_store.delete(token, data["email"], data.get("username"))
        return {"message": "驗證成功，請至登入頁面登入"}

    async def _resolve_verify_unique_conflict(self, token: str, data: PendingRegistrationData) -> dict[str, str]:
        """DB unique constraint 競態：rollback 後依 email/username 判定冪等成功或 ConflictError。"""
        await self.session.rollback()
        existing = await self.user_repo.get_by_email(data["email"])
        if existing:
            await self.pending_store.delete(token, data["email"], data.get("username"))
            return {"message": "驗證成功，請至登入頁面登入"}
        if (username := data["username"]) and await self.user_repo.get_by_username(username):
            raise ConflictError(message="此使用者名稱已被使用，請重新以其他名稱註冊")
        raise ConflictError(message="此使用者名稱或 Email 已被使用，請重新以其他資訊註冊")
