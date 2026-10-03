import asyncio
import secrets

import bcrypt
from pydantic import BaseModel

from app.core.exceptions import AuthenticationError, PasswordTooLongError
from app.shared.constants import RoleName
from app.shared.password import validate_bcrypt_password_bytes


class TokenUser(BaseModel):
    """
    從 JWT 解析出來的輕量使用者物件。
    取代 ORM User，避免每次請求都查 DB。
    """

    model_config = {"frozen": True}

    user_id: int
    user_uuid: str
    jti: str
    role_name: str
    active_modules: list[str] = []
    # 簽發時的 permission epoch；長連線（WebSocket）據此在後續訊息重驗撤銷狀態
    perm_epoch: int = 0

    @property
    def is_admin(self) -> bool:
        return self.role_name == RoleName.ADMIN


def hash_password(password: str) -> str:
    try:
        password_bytes = validate_bcrypt_password_bytes(password).encode("utf-8")
        return bcrypt.hashpw(password_bytes, bcrypt.gensalt(rounds=12)).decode("utf-8")
    except ValueError as exc:
        raise PasswordTooLongError() from exc


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        password_bytes = validate_bcrypt_password_bytes(plain_password).encode("utf-8")
        return bcrypt.checkpw(password_bytes, hashed_password.encode("utf-8"))
    except ValueError as exc:
        raise AuthenticationError(message="帳號或密碼錯誤") from exc


# bcrypt 是純 CPU 運算：丟到執行緒池避免卡住事件迴圈，並限制每個 worker 同時雜湊的數量，
# 避免登入尖峰占滿預設執行緒池而拖慢寄信、檔案掃描等其他 to_thread 工作（known-design §32）
_BCRYPT_MAX_CONCURRENCY = 4
_bcrypt_semaphore = asyncio.Semaphore(_BCRYPT_MAX_CONCURRENCY)


async def hash_password_async(password: str) -> str:
    """hash_password 的非阻塞版本；例外行為與同步版相同。"""
    async with _bcrypt_semaphore:
        return await asyncio.to_thread(hash_password, password)


async def verify_password_async(plain_password: str, hashed_password: str) -> bool:
    """verify_password 的非阻塞版本；例外行為與同步版相同。"""
    async with _bcrypt_semaphore:
        return await asyncio.to_thread(verify_password, plain_password, hashed_password)


def generate_secure_token(num_bytes: int = 32) -> str:
    """產生 URL-safe 的高熵隨機字串，供免登入的一次性／時效性連結 token 使用。"""
    return secrets.token_urlsafe(num_bytes)
