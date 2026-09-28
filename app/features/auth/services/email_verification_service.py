"""註冊暫存與重發驗證信（僅 Redis／寄信；建帳編排見 VerifyEmailUseCase）。"""

from __future__ import annotations

from typing import Protocol

from app.core.exceptions import ConflictError
from app.features.auth.services.pending_registration_store import (
    PendingRegistrationStore,
)
from app.features.auth.types import (
    PendingRegistrationConflict,
    PendingRegistrationData,
)
from app.features.user.repositories import UserRepository
from app.features.user.schemas.user_schema import UserCreate
from app.shared.security import hash_password


class VerificationEmailSender(Protocol):
    async def send_verification_email(
        self,
        to_email: str,
        verify_link: str,
    ) -> None: ...


class EmailVerificationService:
    def __init__(
        self,
        user_repo: UserRepository,
        pending_store: PendingRegistrationStore,
        email_sender: VerificationEmailSender,
    ) -> None:
        self.user_repo = user_repo
        self.pending_store = pending_store
        self.email_sender = email_sender

    async def register_user_with_email_verification(self, user_in: UserCreate) -> dict[str, str]:
        """
        1. 檢查 email/username 是否已存在於 user 表
        2. 原子保留 Redis 中的待驗證 email/username
        3. 寄送驗證信
        """
        conflicts = await self.user_repo.get_registration_conflicts(
            email=user_in.email,
            username=user_in.username,
        )

        if conflicts.email_exists:
            raise ConflictError(message="此 Email 已經被註冊")
        if conflicts.username_exists:
            raise ConflictError(message="此使用者名稱已經被使用")

        token = self.pending_store.generate_token()
        data: PendingRegistrationData = {
            "email": user_in.email,
            "username": user_in.username,
            "password_hash": hash_password(user_in.password),
        }

        conflict = await self.pending_store.reserve_registration(
            token=token,
            data=data,
        )

        if conflict is PendingRegistrationConflict.EMAIL:
            raise ConflictError(message="此 Email 已在等待驗證中，請至信箱完成驗證或重新寄送驗證信")
        if conflict is PendingRegistrationConflict.USERNAME:
            raise ConflictError(message="此使用者名稱已在等待驗證中，請稍後再試或使用其他名稱")

        await self.email_sender.send_verification_email(
            to_email=user_in.email,
            verify_link=self.pending_store.build_verify_link(token),
        )

        return {"message": "驗證信已寄出，請至信箱完成驗證以建立帳號"}

    async def resend_verification(self, email: str) -> dict[str, str]:
        """
        1. 依 email 取得目前待驗證 token
        2. 若存在則由 Store 原子換發 token 並重寄驗證信
        3. 無論該 email 是否有待驗證資料，一律回傳相同外觀，避免枚舉帳號狀態
        """
        if (old_token := await self.pending_store.get_token_by_email(email)) is not None:
            new_token = await self.pending_store.rotate_registration_token(old_token=old_token, email=email)
            if new_token is not None:
                verify_link = self.pending_store.build_verify_link(new_token)
                await self.email_sender.send_verification_email(
                    to_email=email,
                    verify_link=verify_link,
                )

        return {"message": "若該信箱有待驗證的註冊資料，系統已寄出驗證信"}
