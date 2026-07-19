"""待驗證註冊資料的 Redis 存取（register／resend／verify 共用）。"""

from __future__ import annotations

import json
import secrets
from typing import TypedDict

from redis.asyncio import Redis

from app.core.config import settings
from app.features.auth.constants import EMAIL_VERIFICATION_TOKEN_BYTES

# pending_reg:{token}             → 註冊資料 (email, username, password_hash)
# pending_reg_email:{email}       → 反查 token
# pending_reg_username:{username} → 防止兩個 pending 用相同 username

_PREFIX = "pending_reg:"
_EMAIL_PREFIX = "pending_reg_email:"
_USERNAME_PREFIX = "pending_reg_username:"
_TTL = settings.EMAIL_VERIFICATION_EXPIRE_HOURS * 3600


class PendingRegistrationData(TypedDict):
    """暫存於 Redis 的註冊資料（register／resend／verify 共用契約）。"""

    email: str
    username: str | None
    password_hash: str


class PendingRegistrationStore:
    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    @staticmethod
    def build_verify_link(token: str) -> str:
        base_url = str(settings.FRONTEND_URL).rstrip("/")
        return f"{base_url}/verify?token={token}"

    @staticmethod
    def generate_token() -> str:
        return secrets.token_urlsafe(EMAIL_VERIFICATION_TOKEN_BYTES)

    def token_key(self, token: str) -> str:
        return f"{_PREFIX}{token}"

    def email_key(self, email: str) -> str:
        return f"{_EMAIL_PREFIX}{email}"

    def username_key(self, username: str) -> str:
        return f"{_USERNAME_PREFIX}{username}"

    async def get_raw_by_token(self, token: str) -> str | None:
        return await self.redis.get(self.token_key(token))

    async def get_token_by_email(self, email: str) -> str | None:
        return await self.redis.get(self.email_key(email))

    async def has_pending_username(self, username: str) -> bool:
        return bool(await self.redis.get(self.username_key(username)))

    async def store(self, token: str, email: str, data: PendingRegistrationData) -> None:
        """同時寫入 token／email（＋ username）key，TTL 一致。"""
        async with self.redis.pipeline(transaction=True) as pipe:
            await pipe.set(self.token_key(token), json.dumps(data), ex=_TTL)
            await pipe.set(self.email_key(email), token, ex=_TTL)
            if username := data["username"]:
                await pipe.set(self.username_key(username), token, ex=_TTL)
            await pipe.execute()

    async def delete(self, token: str, email: str, username: str | None = None) -> None:
        """驗證成功或換發 token 時清除相關 key。"""
        async with self.redis.pipeline(transaction=True) as pipe:
            await pipe.delete(self.token_key(token))
            await pipe.delete(self.email_key(email))
            if username:
                await pipe.delete(self.username_key(username))
            await pipe.execute()

    async def delete_email_key(self, email: str) -> None:
        await self.redis.delete(self.email_key(email))
