# app/services/auth_service.py
from app.core.exceptions.types import AuthenticationError
from app.core.security import verify_password
from app.models.user import User
from app.repositories import UserRepository, UserRoleRepository
from app.schemas.auth_schema import LoginRequest, Token
from app.services.token_service import TokenService


class AuthService:
    def __init__(
            self,
            user_repo: UserRepository,
            role_repo: UserRoleRepository,
            token_service: TokenService
    ):
        self.user_repo = user_repo
        self.role_repo = role_repo
        self.token_service = token_service

    async def login(self, data: LoginRequest) -> Token:
        """
        使用者登入邏輯
        """
        # 1. 尋找使用者 & 2. 驗證密碼 (利用 Short-circuit logic 簡化)
        user = await self.user_repo.get_by_username(data.username)

        # 🔥 [優化] 將 "找不到人" 或 "密碼錯" 合併處理，邏輯更像自然語言，且更安全
        if not user or not verify_password(data.password, user.hashed_password):
            raise AuthenticationError(message="帳號或密碼錯誤")

        # 3. 檢查帳號狀態 (Guard Clause)
        if not user.is_active:
            raise AuthenticationError(message="帳號已被停用")

        # 4. 發放 Token
        return Token(
            access_token=self.token_service.create_access_token(subject=user.uuid),
            refresh_token=self.token_service.create_refresh_token(subject=user.uuid),
            token_type="bearer"  # noqa: S106
        )

    async def get_current_user(self, token: str) -> User:
        """
        解析 Token 並回傳當前使用者
        """
        # 1. 解析 Token (TokenService 會自動拋出 TokenExpiredError)
        user_uuid = self.token_service.decode_token(token)

        # 2. 查找用戶
        user = await self.user_repo.get_by_uuid(user_uuid)

        # 3. 業務驗證 (Guard Clauses)
        # 🔥 [優化] 這裡無法用字典映射，因為是檢查 '是否存在'，使用 Guard Clause 最清晰
        if not user:
            raise AuthenticationError(message="用戶不存在")

        if not user.is_active:
            raise AuthenticationError(message="帳號已被停用")

        return user
