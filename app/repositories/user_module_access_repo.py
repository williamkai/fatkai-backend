from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import joinedload

from app.models import SystemModule, User, UserModuleAccess
from app.repositories.base import BaseRepository


class UserModuleAccessRepository(BaseRepository[UserModuleAccess]):
    def __init__(self, db):
        super().__init__(model=UserModuleAccess, db=db)

    async def get_record(self, user_id: int, module_id: int) -> UserModuleAccess | None:
        stmt = select(self.model).where(
            self.model.user_id == user_id,
            self.model.module_id == module_id
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def search_access_records(
            self,
            keyword: str | None = None,  # 搜尋使用者 email 或 username
            module_code: str | None = None,  # 過濾特定模組 (如: diet)
            status: str | None = None,  # 過濾狀態 (如: pending)
            page: int = 1,
            per_page: int = 20
    ) -> dict[str, Any]:
        """
        後台專用的多功能搜尋
        """
        stmt = (
            select(self.model)
            .options(
                joinedload(self.model.user),  # 🔥 預先載入 User，避免 N+1
                joinedload(self.model.module)  # 🔥 預先載入 Module
            )
        )

        # 1. 加入模組過濾 (需要 Join SystemModule 才能查 code)
        if module_code:
            stmt = stmt.join(self.model.module).where(SystemModule.code == module_code)

        # 2. 加入狀態過濾
        if status:
            stmt = stmt.where(self.model.status == status)

        # 3. 加入關鍵字搜尋 (查 Username 或 Email)
        if keyword:
            # 這裡需要 Join User
            stmt = stmt.join(self.model.user).where(
                (User.email.ilike(f"%{keyword}%")) |
                (User.username.ilike(f"%{keyword}%"))
            )

        # 4. 排序：優先顯示「待審核 (pending)」，其次按更新時間倒序
        stmt = stmt.order_by(
            self.model.status == "pending",  # True 在 SQL 會被視為 1, 這裡可能需要根據 DB 調整排序邏輯
            desc(self.model.updated_at)
        )

        # 如果排序邏輯比較複雜，可以簡化為只按時間倒序：
        # stmt = stmt.order_by(desc(self.model.updated_at))

        return await self.get_with_pagination_query(stmt, page, per_page)
