# app/services/user_service.py
from app.core.exceptions.types import ConflictError, NotFoundError
from app.core.security import hash_password
from app.models.user import User
from app.repositories import UserRepository, UserRoleRepository
from app.schemas.user_schema import UserCreate


class UserService:
    # 宣告依賴
    user_repo: UserRepository
    role_repo: UserRoleRepository

    # 🔥 [優化] 定義預設角色名稱常數，避免在邏輯中寫死字串
    DEFAULT_ROLE_NAME = "user"

    def __init__(self, user_repo: UserRepository, role_repo: UserRoleRepository):
        self.user_repo = user_repo
        self.role_repo = role_repo

    async def register_user(self, obj_in: UserCreate) -> User:
        """
        使用者註冊邏輯
        """
        # 1. 檢查 Email 是否已存在 (IO -> async)
        # 這裡雖然 DB 有 Unique Constraint，但在 Service 層先檢查可以回傳更友善的錯誤訊息
        if await self.user_repo.get_by_email(obj_in.email):
            raise ConflictError(message="此 Email 已經被註冊")

        # 2. 檢查 Username 是否已存在 (IO -> async)
        if await self.user_repo.get_by_username(obj_in.username):
            raise ConflictError(message="此使用者名稱已經被使用")

        # 3. 取得預設角色 (IO -> async)
        role = await self.role_repo.get_by_name(self.DEFAULT_ROLE_NAME)
        if not role:
            # 這是嚴重的系統設定錯誤，通常代表 DB Migration 沒跑好
            raise NotFoundError(message=f"系統錯誤：找不到預設角色 '{self.DEFAULT_ROLE_NAME}'")

        # 4. 資料處理 (CPU -> sync)
        # 使用 model_dump 排除密碼，確保乾淨
        user_data = obj_in.model_dump(exclude={"password"})
        user_data["password_hash"] = hash_password(obj_in.password)
        user_data["role_id"] = role.id

        # 5. 寫入資料庫 (IO -> async)
        return await self.user_repo.create(user_data)