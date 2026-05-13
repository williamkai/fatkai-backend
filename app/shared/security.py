import bcrypt
from pydantic import BaseModel

from app.shared.constants import RoleName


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

    @property
    def is_admin(self) -> bool:
        return self.role_name == RoleName.ADMIN


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
