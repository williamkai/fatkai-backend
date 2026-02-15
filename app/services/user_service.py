# app/services/user_service.py
from app.core.exceptions.types import ConflictError, NotFoundError
from app.core.security import hash_password
from app.models.user import User
from app.repositories import UserRepository, UserRoleRepository
from app.schemas.user_schema import UserCreate


class UserService:
    def __init__(self, user_repo: UserRepository, role_repo: UserRoleRepository):
        self.user_repo = user_repo
        self.role_repo = role_repo

    async def register_user(self, obj_in: UserCreate) -> User:
        """
        使用者註冊邏輯
        """
        # 1. 檢查 Email 是否已存在 (Guard Clause)
        if await self.user_repo.get_by_email(obj_in.email):
            raise ConflictError(message="此 Email 已經被註冊")

        # 2. 檢查 Username 是否已存在
        if await self.user_repo.get_by_username(obj_in.username):
            raise ConflictError(message="此使用者名稱已經被使用")

        # 3. 取得預設角色 (user)
        # 系統初始化時應該要有 user 角色，若無則代表系統資料庫異常
        role = await self.role_repo.get_by_name("user")
        if not role:
            raise NotFoundError(message="系統錯誤：找不到預設角色設定")

        # 4. 密碼加密與資料準備
        user_data = obj_in.model_dump()
        user_data["hashed_password"] = hash_password(obj_in.password)
        user_data["role_id"] = role.id

        # 移除明文密碼，避免寫入 DB (雖然 Model 有定義 hashed_password，但乾淨一點比較好)
        del user_data["password"]

        # 5. 寫入資料庫
        return await self.user_repo.create(user_data)
