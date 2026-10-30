"""待驗證註冊資料的 Redis 存取（register／resend／verify 共用契約）。"""

from __future__ import annotations

import asyncio
import json
import secrets
from typing import Any, cast

from redis.asyncio import Redis
from redis.asyncio.client import Pipeline
from redis.exceptions import RedisError, WatchError

from app.core.config import settings
from app.core.exceptions import RedisUnavailableError
from app.features.auth.constants import EMAIL_VERIFICATION_TOKEN_BYTES
from app.features.auth.types import PendingRegistrationConflict, PendingRegistrationData

# pending_reg:{token}             → 註冊資料
# pending_reg_email:{email}       → 反查 token
# pending_reg_username:{lower(username)} → 防止待驗證資料使用僅大小寫不同的 username

_PREFIX = "pending_reg:"
_EMAIL_PREFIX = "pending_reg_email:"
_USERNAME_PREFIX = "pending_reg_username:"
_TTL = settings.EMAIL_VERIFICATION_EXPIRE_HOURS * 3600

# WATCH/MULTI 樂觀鎖競爭重試上限；超過即視為異常高併發，回傳明確錯誤而非無限自旋
_WATCH_RETRY_MAX_ATTEMPTS = 20
_WATCH_RETRY_DELAY_SECONDS = 0.01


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
        return f"{_EMAIL_PREFIX}{email.lower()}"

    def username_key(self, username: str) -> str:
        return f"{_USERNAME_PREFIX}{username.lower()}"

    async def get_raw_by_token(self, token: str) -> str | None:
        try:
            return await self._get_str(self.redis, self.token_key(token))
        except RedisError as error:
            raise RedisUnavailableError() from error

    async def get_token_by_email(self, email: str) -> str | None:
        try:
            return await self._get_str(self.redis, self.email_key(email))
        except RedisError as error:
            raise RedisUnavailableError() from error

    async def reserve_registration(
        self,
        *,
        token: str,
        data: PendingRegistrationData,
    ) -> PendingRegistrationConflict | None:
        """在 email 與 username 均未被保留時，原子建立待驗證資料。"""
        email = data["email"]
        username = data["username"]

        token_key = self.token_key(token)
        email_key = self.email_key(email)
        username_key = self.username_key(username)
        payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))

        for attempt in range(_WATCH_RETRY_MAX_ATTEMPTS):
            async with self.redis.pipeline() as pipe:
                try:
                    await pipe.watch(email_key, username_key)

                    pending_email_token, pending_username_token = await pipe.mget(
                        email_key,
                        username_key,
                    )

                    if pending_email_token is not None:
                        await pipe.unwatch()
                        return PendingRegistrationConflict.EMAIL

                    if pending_username_token is not None:
                        await pipe.unwatch()
                        return PendingRegistrationConflict.USERNAME

                    pipe.multi()
                    pipe.set(token_key, payload, ex=_TTL)
                    pipe.set(email_key, token, ex=_TTL)
                    pipe.set(username_key, token, ex=_TTL)

                    await pipe.execute()
                    return None

                except WatchError:
                    if attempt < _WATCH_RETRY_MAX_ATTEMPTS - 1:
                        await asyncio.sleep(_WATCH_RETRY_DELAY_SECONDS)
                    continue
                except RedisError as error:
                    raise RedisUnavailableError() from error
        raise RedisUnavailableError()

    async def rotate_registration_token(
        self,
        *,
        old_token: str,
        email: str,
    ) -> str | None:
        """在索引仍屬於 old_token 時，原子換發驗證 token。"""
        for attempt in range(_WATCH_RETRY_MAX_ATTEMPTS):
            async with self.redis.pipeline() as pipe:
                try:
                    return await self._rotate_token_in_pipeline(pipe, old_token=old_token, email=email)
                except WatchError:
                    if attempt < _WATCH_RETRY_MAX_ATTEMPTS - 1:
                        await asyncio.sleep(_WATCH_RETRY_DELAY_SECONDS)
                    continue
                except RedisError as error:
                    raise RedisUnavailableError() from error
        raise RedisUnavailableError()

    async def delete(self, token: str, email: str, username: str) -> None:
        """索引仍指向指定 token 時，原子刪除待驗證資料。"""
        token_key = self.token_key(token)
        email_key = self.email_key(email)
        username_key = self.username_key(username)

        for attempt in range(_WATCH_RETRY_MAX_ATTEMPTS):
            async with self.redis.pipeline() as pipe:
                try:
                    await pipe.watch(token_key, email_key, username_key)

                    current_email_token, current_username_token = await pipe.mget(
                        email_key,
                        username_key,
                    )

                    if current_email_token != token or current_username_token != token:
                        await pipe.unwatch()
                        return

                    pipe.multi()
                    pipe.delete(token_key)
                    pipe.delete(email_key)
                    pipe.delete(username_key)

                    await pipe.execute()
                    return

                except WatchError:
                    if attempt < _WATCH_RETRY_MAX_ATTEMPTS - 1:
                        await asyncio.sleep(_WATCH_RETRY_DELAY_SECONDS)
                    continue
                except RedisError as error:
                    raise RedisUnavailableError() from error
        raise RedisUnavailableError()

    async def _rotate_token_in_pipeline(self, pipe: Pipeline, *, old_token: str, email: str) -> str | None:
        """單次 WATCH／MULTI 嘗試；索引已不屬於 old_token 時回傳 None，WatchError 交由呼叫端重試。"""
        old_token_key = self.token_key(old_token)
        email_key = self.email_key(email)
        await pipe.watch(old_token_key, email_key)
        current_raw, current_email_token = await pipe.mget(old_token_key, email_key)

        if current_email_token != old_token:
            await pipe.unwatch()
            return None
        if current_raw is None:
            pipe.multi()
            pipe.delete(email_key)
            await pipe.execute()
            return None

        data = self.parse_registration_data(cast("str", current_raw))
        if data is None or data["email"] != email:
            await pipe.unwatch()
            return None

        username_key = self.username_key(data["username"])
        await pipe.watch(username_key)
        if await pipe.get(username_key) != old_token:
            await pipe.unwatch()
            return None

        new_token = self.generate_token()
        # 以解析後的資料重新序列化，換發時順便丟棄升級前舊資料可能帶有的 password_hash
        payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        pipe.multi()
        pipe.delete(old_token_key)
        pipe.set(self.token_key(new_token), payload, ex=_TTL)
        pipe.set(email_key, new_token, ex=_TTL)
        pipe.set(username_key, new_token, ex=_TTL)
        await pipe.execute()
        return new_token

    @staticmethod
    async def _get_str(redis: Redis, key: str) -> str | None:
        """
        連線池設定 decode_responses=True，執行期回傳一定是 str；
        redis-py 8.x 型別標註變寬鬆（統一含 bytes），此處用 cast 收斂回實際型別。
        """
        return cast("str | None", await redis.get(key))

    @staticmethod
    def parse_registration_data(raw: str) -> PendingRegistrationData | None:
        """解析並驗證 Redis 中的待驗證註冊資料。"""
        try:
            decoded: Any = json.loads(raw)
        except json.JSONDecodeError, TypeError:
            return None

        if not isinstance(decoded, dict):
            return None

        email = decoded.get("email")
        username = decoded.get("username")

        if not isinstance(email, str) or not email:
            return None
        if not isinstance(username, str) or not username:
            return None

        # 刻意只取 email／username：升級前寫入的舊資料可能還帶 password_hash，一律忽略，不沿用發起人預先決定的密碼
        return {"email": email, "username": username}
