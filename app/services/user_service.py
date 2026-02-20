# app/services/user_service.py

from app.core.exceptions.types import ConflictError, NotFoundError
from app.core.security import hash_password
from app.models import User
from app.repositories import (
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserProfileRepository,
    UserRepository,
    UserRoleRepository,
)
from app.schemas.user_schema import AvailableModuleRead, UserCreate, UserProfileUpdate


class UserService:
    # 宣告依賴
    user_repo: UserRepository
    role_repo: UserRoleRepository
    user_profile_repo: UserProfileRepository
    system_module_repo: SystemModuleRepository
    user_module_access_repo: UserModuleAccessRepository

    # 🔥 [優化] 定義預設角色名稱常數，避免在邏輯中寫死字串
    DEFAULT_ROLE_NAME = "user"

    def __init__(
        self,
        user_repo: UserRepository,
        role_repo: UserRoleRepository,
        user_profile_repo: UserProfileRepository,
        system_module_repo: SystemModuleRepository,      # 👈 新增
        user_module_access_repo: UserModuleAccessRepository # 👈 新增
    ):
        self.user_repo = user_repo
        self.role_repo = role_repo
        self.user_profile_repo = user_profile_repo
        self.system_module_repo = system_module_repo
        self.user_module_access_repo = user_module_access_repo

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

    # =========================
    #  個人檔案管理 (Profile)
    # =========================
    async def get_me(self, user_id: int) -> User:
        """取得當前使用者的完整資訊 (含 Profile)"""
        # Repo 裡面的 get_by_id 最好確認有 join profile，如果沒有可能要微調 Repo
        # 不過因為 User model 的 profile 設為 lazy="selectin"，所以這裡直接讀取沒問題
        user = await self.user_repo.get_by_id(user_id)
        if not user:
            raise NotFoundError(message="使用者不存在")
        return user

    async def update_me(self, user: User, obj_in: UserProfileUpdate) -> User:
        """更新個人檔案 (UserProfile)"""

        # 1. 準備資料
        update_data = obj_in.model_dump(exclude_unset=True)

        # 2. 呼叫 Repo 處理 DB 邏輯 (Upsert)
        # 🔥 修改處：原本的一大坨 DB 操作，現在變成一行優雅的呼叫
        await self.user_profile_repo.upsert(user.id, update_data)

        # 3. 為了確保回傳的 User 物件包含最新的 Profile，我們重新 Refresh 或撈取
        # 因為 user.profile 已經被修改，重新撈取可以確保關聯正確
        await self.user_repo.db.refresh(user)

        return user

    # =========================
    #  模組申請 (Self-Service)
    # =========================
    async def get_available_modules(self, user: User) -> list[AvailableModuleRead]:
        """
        取得所有開放模組，並標註該使用者的申請狀態
        """
        # 1. 取得所有啟用中的系統模組
        all_modules = await self.system_module_repo.get_all()  # 假設 Repo 有這個方法

        # 2. 取得使用者目前的申請紀錄
        # 因為 user.module_access 是 lazy="selectin"，可以直接讀
        my_access_map = {
            access.module_id: access.status
            for access in user.module_access
        }

        # 3. 組裝結果
        result = []
        for mod in all_modules:
            if not mod.is_active:
                continue  # 跳過系統停用的模組

            status = my_access_map.get(mod.id, "none")  # 預設狀態為 none

            result.append(AvailableModuleRead(
                code=mod.code,
                name=mod.name,
                description=mod.description,
                current_status=status
            ))

        return result

    async def apply_module(self, user: User, module_code: str) -> str:
        """申請開通模組"""
        # 1. 找模組
        module = await self.system_module_repo.get_by_code(module_code)
        if not module or not module.is_active:
            raise NotFoundError(message="該模組不存在或未開放申請")

        # 2. 檢查是否已申請過
        existing = await self.user_module_access_repo.get_record(user.id, module.id)
        if existing:
            if existing.status == "active":
                return "您已擁有此權限，無需重複申請"
            if existing.status == "pending":
                return "申請審核中，請耐心等候"
            if existing.status == "rejected":
                # 被拒絕後是否允許重送？這裡假設允許，重置為 pending
                await self.user_module_access_repo.update(existing.id, {"status": "pending", "admin_note": None})
                return "已重新送出申請"

        # 3. 建立新申請
        await self.user_module_access_repo.create({
            "user_id": user.id,
            "module_id": module.id,
            "status": "pending"  # 預設需要審核，如果要自動通過可改 active
        })

        return "申請已送出"


