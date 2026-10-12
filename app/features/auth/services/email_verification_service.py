"""註冊暫存與重發驗證信（僅 Redis／寄信；建帳編排見 VerifyEmailUseCase）。"""

from __future__ import annotations

from typing import Protocol

from app.core.exceptions import AppExceptionError, ConflictError
from app.features.auth.services.pending_registration_store import (
    PendingRegistrationStore,
)
from app.features.auth.types import (
    PendingRegistrationConflict,
    PendingRegistrationData,
)
from app.features.user.repositories import UserRepository
from app.features.user.schemas.user_schema import UserCreate
from app.shared.security import hash_password_async

RESEND_VERIFICATION_MESSAGE = "若該信箱有待驗證的註冊資料，系統已寄出驗證信"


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
            "password_hash": await hash_password_async(user_in.password),
        }

        conflict = await self.pending_store.reserve_registration(
            token=token,
            data=data,
        )

        if conflict is PendingRegistrationConflict.EMAIL:
            raise ConflictError(message="此 Email 已在等待驗證中，請至信箱完成驗證或重新寄送驗證信")
        if conflict is PendingRegistrationConflict.USERNAME:
            raise ConflictError(message="此使用者名稱已在等待驗證中，請稍後再試或使用其他名稱")

        try:
            await self.email_sender.send_verification_email(
                to_email=user_in.email,
                verify_link=self.pending_store.build_verify_link(token),
            )
        except AppExceptionError:
            # 寄信失敗後可直接重試註冊；Store 僅刪除仍屬於此 token 的索引，保留並行換發的資料。
            await self.pending_store.delete(token, user_in.email, user_in.username)
            raise

        return {"message": "驗證信已寄出，請至信箱完成驗證以建立帳號"}

    async def prepare_resend_verification(self, email: str) -> str | None:
        """
        1. 依 email 取得目前待驗證 token
        2. 若存在則由 Store 原子換發 token，回傳新的驗證連結；否則回傳 None
        寄信由呼叫端交給 BackgroundTasks（`send_verification_link`），使寄信成功與否不影響回應，
        無論該 email 是否有待驗證資料，對外都是相同的 200，避免藉由寄信故障枚舉帳號狀態（L-083）。
        """
        if (old_token := await self.pending_store.get_token_by_email(email)) is None:
            return None
        new_token = await self.pending_store.rotate_registration_token(old_token=old_token, email=email)
        if new_token is None:
            return None
        return self.pending_store.build_verify_link(new_token)

    async def send_verification_link(self, to_email: str, verify_link: str) -> None:
        """背景任務：寄出驗證信；失敗時例外照常往外拋給伺服器日誌與 Sentry，不影響已送出的回應。"""
        await self.email_sender.send_verification_email(to_email=to_email, verify_link=verify_link)
