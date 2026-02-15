# app/services/auth_service.py
from app.core.exceptions.types import AuthenticationError
from app.core.security import verify_password
from app.models import User
from app.repositories import UserRepository
from app.schemas.auth_schema import LoginRequest, Token
from app.services.token_service import TokenService


class AuthService:
    # 依賴宣告 (給 IDE 看)
    user_repo: UserRepository
    token_service: TokenService

    def __init__(self, user_repo: UserRepository, token_service: TokenService):
        self.user_repo = user_repo
        self.token_service = token_service

    async def login(self, data: LoginRequest) -> Token:
        """
        使用者登入邏輯
        """
        # 1. 尋找使用者 (IO -> async)
        user = await self.user_repo.get_by_username(data.username)

        # 2. 驗證密碼與存在性 (CPU -> sync)
        # 注意：利用 Python 的短路特性，若 user 為 None，後面不會執行，安全且高效
        if not user or not verify_password(data.password, user.password_hash):
            raise AuthenticationError(message="帳號或密碼錯誤")

        # 3. 檢查帳號狀態
        if not user.is_active:
            raise AuthenticationError(message="帳號已被停用")

        # 4. 發放 Token (提取 uuid 變數，讓下面整齊一點)
        # 假設你的 TokenService 已經優化過，這裡就很乾淨
        sub = user.user_uuid
        return Token(
            access_token=self.token_service.create_access_token(sub),
            refresh_token=self.token_service.create_refresh_token(sub),
            token_type="bearer"
        )

    async def get_current_user(self, token: str) -> User:
        """
        解析 Token 並回傳當前使用者
        """
        # 1. 解析 Token (若過期會自動拋出 TokenExpiredError)
        user_uuid = self.token_service.decode_token(token)

        # 2. 查找用戶 (IO -> async)
        user = await self.user_repo.get_by_uuid(user_uuid)

        # 3. 雙重確認 (防止 Token 有效但 DB 使用者已被刪除)
        if not user:
            raise AuthenticationError(message="用戶不存在")

        if not user.is_active:
            raise AuthenticationError(message="帳號已被停用")

        return user