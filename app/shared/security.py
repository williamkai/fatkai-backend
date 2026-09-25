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


def generate_secure_token(num_bytes: int = 32) -> str:
    """產生 URL-safe 的高熵隨機字串，供免登入的一次性／時效性連結 token 使用。"""
    return secrets.token_urlsafe(num_bytes)
