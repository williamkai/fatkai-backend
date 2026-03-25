from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from app.core.config import settings
from app.core.constants import RoleName
from app.core.exceptions.types import AuthenticationError, BusinessError, ConflictError, DatabaseError, NotFoundError
from app.core.security import hash_password
from app.models import User
from app.repositories import UserRepository, UserRoleRepository
from app.repositories.email_verification_token_repo import EmailVerificationTokenRepository
from app.schemas.user_schema import UserCreate


class VerificationEmailSender(Protocol):
    async def send_verification_email(self, to_email: str, verify_link: str) -> None: ...


class EmailVerificationService:
    DEFAULT_ROLE_NAME = RoleName.USER

    def __init__(
        self,
        user_repo: UserRepository,
        role_repo: UserRoleRepository,
        token_repo: EmailVerificationTokenRepository,
        email_sender: VerificationEmailSender,
    ) -> None:
        self.user_repo = user_repo
        self.role_repo = role_repo
        self.token_repo = token_repo
        self.email_sender = email_sender

    @staticmethod
    def _hash_token(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    @staticmethod
    def _generate_token() -> str:
        # token_urlsafe 會內含 URL safe 字元，適合直接放 query string
        return secrets.token_urlsafe(32)

    async def cleanup_expired_unverified_users(self) -> None:
        """刪除過期未驗證帳號與其 token，避免 DB 堆積。"""
        cutoff = datetime.now(UTC) - timedelta(hours=settings.EMAIL_VERIFICATION_EXPIRE_HOURS)

        # 1) 先清 token（只刪未使用且已過期的）
        await self.token_repo.delete_expired_unused_tokens(now=datetime.now(UTC))

        # 2) 再清 users：非啟用且建立時間早於 cutoff 的
        await self.user_repo.delete_inactive_users_created_before(cutoff=cutoff)

    async def register_user_with_email_verification(self, user_in: UserCreate) -> dict[str, str]:
        """
        建立未啟用帳號並寄送驗證信
        1. 清理過期未驗證帳號與其 token
        2. 檢查 Email 是否已經被註冊
        3. 檢查使用者名稱是否已經被使用
        4. 建立未啟用帳號
        5. 生成驗證 token
        6. 寄送驗證信
        7. 返回寄信訊息
        """
        await self.cleanup_expired_unverified_users()

        if await self.user_repo.get_by_email(user_in.email):
            raise ConflictError(message="此 Email 已經被註冊")

        if await self.user_repo.get_by_username(user_in.username):
            raise ConflictError(message="此使用者名稱已經被使用")

        role = await self.role_repo.get_by_name(self.DEFAULT_ROLE_NAME)
        if not role:
            raise NotFoundError(message=f"系統錯誤：找不到預設角色 '{self.DEFAULT_ROLE_NAME}'")

        user_data = user_in.model_dump(exclude={"password"})
        user_data["password_hash"] = hash_password(user_in.password)
        user_data["role_id"] = role.id
        user_data["is_active"] = False

        user = await self.user_repo.create(user_data)

        token_plain = self._generate_token()
        token_hash = self._hash_token(token_plain)

        expires_at = datetime.now(UTC) + timedelta(hours=settings.EMAIL_VERIFICATION_EXPIRE_HOURS)

        await self.token_repo.create(
            {
                "user_id": user.id,
                "token_hash": token_hash,
                "expires_at": expires_at,
            }
        )

        verify_link = f"{settings.FRONTEND_URL}/verify?token={token_plain}"

        await self.email_sender.send_verification_email(to_email=user.email, verify_link=verify_link)

        return {"message": "帳號已建立，請到信箱進行驗證"}

    async def verify_email(self, token: str) -> User:
        await self.cleanup_expired_unverified_users()

        token_hash = self._hash_token(token)
        token_record = await self.token_repo.get_by_token_hash(token_hash)
        if not token_record:
            raise AuthenticationError(message="驗證 token 無效")

        now = datetime.now(UTC)
        if token_record.used_at is not None:
            raise AuthenticationError(message="此驗證連結已使用")
        if token_record.revoked_at is not None:
            raise AuthenticationError(message="此驗證連結已失效")
        if token_record.expires_at <= now:
            raise AuthenticationError(message="此驗證連結已過期")

        user = await self.user_repo.get_by_id(token_record.user_id)
        if not user:
            raise AuthenticationError(message="用戶不存在")

        updated_user = await self.user_repo.update(user.id, {"is_active": True})
        if not updated_user:
            raise DatabaseError(message="啟用帳號失敗")
        await self.token_repo.mark_token_used(token_id=token_record.id, used_at=now)
        await self.token_repo.revoke_tokens_for_user(user_id=updated_user.id, revoked_at=now)

        return updated_user

    async def resend_verification(self, email: str) -> dict[str, Any]:
        """
        重送驗證信：避免帳號枚舉，若 Email 不存在或已啟用，回傳一致訊息。
        """
        await self.cleanup_expired_unverified_users()

        user = await self.user_repo.get_by_email(email)
        if not user or user.is_active:
            raise BusinessError(code="RESEND_VERIFICATION_DENIED", message="若帳號存在且尚未驗證，我們已重新寄出驗證信")

        # resend 時撤銷舊 token 並發新 token
        now = datetime.now(UTC)
        await self.token_repo.revoke_tokens_for_user(user_id=user.id, revoked_at=now)

        token_plain = self._generate_token()
        token_hash = self._hash_token(token_plain)

        expires_at = now + timedelta(hours=settings.EMAIL_VERIFICATION_EXPIRE_HOURS)

        await self.token_repo.create(
            {
                "user_id": user.id,
                "token_hash": token_hash,
                "expires_at": expires_at,
            }
        )

        verify_link = f"{settings.FRONTEND_URL}/verify?token={token_plain}"
        await self.email_sender.send_verification_email(to_email=user.email, verify_link=verify_link)

        return {"message": "已重新寄出驗證信"}
