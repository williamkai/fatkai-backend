from __future__ import annotations

import json
import secrets
from typing import Protocol

from redis.asyncio import Redis
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AuthenticationError, BusinessError, ConflictError, DatabaseError, NotFoundError
from app.features.user.models import UserProfile
from app.features.user.repositories import (
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserRepository,
    UserRoleRepository,
)
from app.features.user.schemas.user_schema import UserCreate
from app.shared.constants import DEFAULT_ACTIVE_MODULES, ModuleAccessStatus
from app.shared.security import hash_password

# Redis key 設計
# pending_reg:{token}            → 存註冊資料 (email, username, password_hash)
# pending_reg_email:{email}      → 反查用，值是 token，方便 resend 找到舊 token
# pending_reg_username:{username} → 防止兩個 pending 用相同 username，值是 token

_PREFIX = "pending_reg:"
_EMAIL_PREFIX = "pending_reg_email:"
_USERNAME_PREFIX = "pending_reg_username:"
_TTL = settings.EMAIL_VERIFICATION_EXPIRE_HOURS * 3600


class VerificationEmailSender(Protocol):
    async def send_verification_email(self, to_email: str, verify_link: str) -> None: ...


class EmailVerificationService:
    def __init__(  # noqa: PLR0913
        self,
        session: AsyncSession,
        user_repo: UserRepository,
        role_repo: UserRoleRepository,
        system_module_repo: SystemModuleRepository,
        user_module_access_repo: UserModuleAccessRepository,
        redis: Redis,
        email_sender: VerificationEmailSender,
    ) -> None:
        self.session = session
        self.user_repo = user_repo
        self.role_repo = role_repo
        self.system_module_repo = system_module_repo
        self.user_module_access_repo = user_module_access_repo
        self.redis = redis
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

        # 防止兩個不同 email 用相同 username 同時在 pending 狀態（不同 email 無法被 email_key 擋住）
        if user_in.username and await self.redis.get(self._username_key(user_in.username)):
            raise ConflictError(message="此使用者名稱已在等待驗證中，請稍後再試或使用其他名稱")

        token = self._generate_token()
        data = {
            "email": user_in.email,
            "username": user_in.username,
            "password_hash": hash_password(user_in.password),
        }
        await self._store_pending(token, user_in.email, data)
        verify_link = self._build_verify_link(token)
        await self.email_sender.send_verification_email(to_email=user_in.email, verify_link=verify_link)

        return {"message": "帳號已建立，請到信箱進行驗證"}

    async def verify_email(self, token: str) -> dict[str, str]:
        """
        1. 用 token 從 Redis 取出暫存資料
        2. 查預設 role
        3. 寫入 DB，is_active=True
        4. 清除 Redis
        """
        token_key = self._token_key(token)
        raw = await self.redis.get(token_key)
        if not raw:
            raise AuthenticationError(message="驗證連結無效或已過期")

        data: dict = json.loads(raw)

        role = await self.role_repo.get_default_role()
        if not role:
            raise NotFoundError(message="系統錯誤：找不到預設角色")

        # 冪等保護：並發重試或重複驗證時，若 email 已存在直接視為成功
        existing = await self.user_repo.get_by_email(data["email"])
        if existing:
            await self._delete_pending(token, data["email"], data.get("username"))
            return {"message": "驗證成功，請至登入頁面登入"}

        # Race condition 防護（第二層）：極少數情況下兩個 verify 幾乎同時抵達，DB 仍無記錄
        if data.get("username") and await self.user_repo.get_by_username(data["username"]):
            raise ConflictError(message="此使用者名稱已被使用，請重新以其他名稱註冊")

        try:
            new_user = await self.user_repo.create(
                {
                    **data,
                    "role_id": role.id,
                    "is_active": True,
                }
            )
        except DatabaseError as db_err:
            # save_to_db 會把 flush 的 IntegrityError 包成 DatabaseError（見 postgres.py）
            if isinstance(db_err.__cause__, IntegrityError):
                return await self._resolve_verify_unique_conflict(token, data)
            raise

        if not new_user:
            raise DatabaseError(message="建立帳號失敗")

        active_modules = await self.system_module_repo.get_active_by_codes(DEFAULT_ACTIVE_MODULES)
        for module in active_modules:
            await self.user_module_access_repo.create(
                {
                    "user_id": new_user.id,
                    "module_id": module.id,
                    "status": ModuleAccessStatus.ACTIVE,
                }
            )

        profile = UserProfile(user_id=new_user.id)
        self.session.add(profile)

        await self.session.commit()
        await self._delete_pending(token, data["email"], data.get("username"))
        return {"message": "驗證成功，請至登入頁面登入"}

    async def resend_verification(self, email: str) -> dict[str, str]:
        """
        1. 用 email 查 Redis 反查 key
        2. 沒有 → 叫去 /register（可能已過期或根本沒註冊）
        3. 有 → 刪舊的兩個 key，產新 token，重存，重寄
        """
        email_key = self._email_key(email)
        old_token = await self.redis.get(email_key)

        if not old_token:
            raise BusinessError(
                code="RESEND_NOT_FOUND",
                message="查無待驗證的註冊資料，請重新註冊",
            )

        # 取出原本的資料
        old_data_raw = await self.redis.get(self._token_key(old_token))
        if not old_data_raw:
            # email key 還在但 token key 已過期，視為過期
            await self.redis.delete(email_key)
            raise BusinessError(
                code="RESEND_NOT_FOUND",
                message="查無待驗證的註冊資料，請重新註冊",
            )

        data: dict = json.loads(old_data_raw)

        # 清舊的，存新的（username key 一併更新）
        await self._delete_pending(old_token, email, data.get("username"))

        new_token = self._generate_token()
        await self._store_pending(new_token, email, data)
        verify_link = self._build_verify_link(new_token)
        await self.email_sender.send_verification_email(to_email=email, verify_link=verify_link)

        return {"message": "已重新寄出驗證信"}

    # ── 私有 ────────────────────────────────────────────────────────────────
    @staticmethod
    def _build_verify_link(token: str) -> str:
        base_url = str(settings.FRONTEND_URL).rstrip("/")
        return f"{base_url}/verify?token={token}"

    @staticmethod
    def _generate_token() -> str:
        return secrets.token_urlsafe(32)

    def _token_key(self, token: str) -> str:
        return f"{_PREFIX}{token}"

    def _email_key(self, email: str) -> str:
        return f"{_EMAIL_PREFIX}{email}"

    def _username_key(self, username: str) -> str:
        return f"{_USERNAME_PREFIX}{username}"

    async def _store_pending(self, token: str, email: str, data: dict) -> None:
        """同時寫入 token key + email key（+ username key），TTL 一致"""
        token_key = self._token_key(token)
        email_key = self._email_key(email)
        async with self.redis.pipeline(transaction=True) as pipe:
            await pipe.set(token_key, json.dumps(data), ex=_TTL)
            await pipe.set(email_key, token, ex=_TTL)
            if data.get("username"):
                await pipe.set(self._username_key(data["username"]), token, ex=_TTL)
            await pipe.execute()

    async def _delete_pending(self, token: str, email: str, username: str | None = None) -> None:
        """驗證成功或換發 token 時，清除所有相關 key"""
        async with self.redis.pipeline(transaction=True) as pipe:
            await pipe.delete(self._token_key(token))
            await pipe.delete(self._email_key(email))
            if username:
                await pipe.delete(self._username_key(username))
            await pipe.execute()

    async def _resolve_verify_unique_conflict(self, token: str, data: dict) -> dict[str, str]:
        """DB unique constraint 競態：rollback 後依 email/username 判定冪等成功或 ConflictError。"""
        await self.session.rollback()
        existing = await self.user_repo.get_by_email(data["email"])
        if existing:
            await self._delete_pending(token, data["email"], data.get("username"))
            return {"message": "驗證成功，請至登入頁面登入"}
        if data.get("username") and await self.user_repo.get_by_username(data["username"]):
            raise ConflictError(message="此使用者名稱已被使用，請重新以其他名稱註冊")
        raise ConflictError(message="此使用者名稱或 Email 已被使用，請重新以其他資訊註冊")
