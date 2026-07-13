"""註冊暫存與重發驗證信（僅 Redis／寄信；建帳編排見 VerifyEmailUseCase）。"""

from __future__ import annotations

import json
from typing import Protocol

from app.core.exceptions import BusinessError, ConflictError
from app.features.auth.services.pending_registration_store import PendingRegistrationData, PendingRegistrationStore
from app.features.user.repositories import UserRepository
from app.features.user.schemas.user_schema import UserCreate
from app.shared.security import hash_password


class VerificationEmailSender(Protocol):
    async def send_verification_email(self, to_email: str, verify_link: str) -> None: ...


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
        1. 檢查 email/username 是否已在 user 表（已驗證帳號）
        2. 不寫 DB，把註冊資料暫存到 Redis
        3. 寄驗證信
        """
        if await self.user_repo.get_by_email(user_in.email):
            raise ConflictError(message="此 Email 已經被註冊")

        if user_in.username and await self.user_repo.get_by_username(user_in.username):
            raise ConflictError(message="此使用者名稱已經被使用")

        if user_in.username and await self.pending_store.has_pending_username(user_in.username):
            raise ConflictError(message="此使用者名稱已在等待驗證中，請稍後再試或使用其他名稱")

        token = self.pending_store.generate_token()
        data: PendingRegistrationData = {
            "email": user_in.email,
            "username": user_in.username,
            "password_hash": hash_password(user_in.password),
        }
        await self.pending_store.store(token, user_in.email, data)
        verify_link = self.pending_store.build_verify_link(token)
        await self.email_sender.send_verification_email(to_email=user_in.email, verify_link=verify_link)

        return {"message": "帳號已建立，請到信箱進行驗證"}

    async def resend_verification(self, email: str) -> dict[str, str]:
        """
        1. 用 email 查 Redis 反查 key
        2. 沒有 → 叫去 /register（可能已過期或根本沒註冊）
        3. 有 → 刪舊 key，產新 token，重存，重寄
        """
        old_token = await self.pending_store.get_token_by_email(email)

        if not old_token:
            raise BusinessError(
                code="RESEND_NOT_FOUND",
                message="查無待驗證的註冊資料，請重新註冊",
            )

        old_data_raw = await self.pending_store.get_raw_by_token(old_token)
        if not old_data_raw:
            await self.pending_store.delete_email_key(email)
            raise BusinessError(
                code="RESEND_NOT_FOUND",
                message="查無待驗證的註冊資料，請重新註冊",
            )

        data: PendingRegistrationData = json.loads(old_data_raw)

        await self.pending_store.delete(old_token, email, data.get("username"))

        new_token = self.pending_store.generate_token()
        await self.pending_store.store(new_token, email, data)
        verify_link = self.pending_store.build_verify_link(new_token)
        await self.email_sender.send_verification_email(to_email=email, verify_link=verify_link)

        return {"message": "已重新寄出驗證信"}
