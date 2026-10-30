from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AccessDeniedError, BusinessError, ConflictError, DatabaseError, NotFoundError
from app.features.finance.models import FinanceCategory
from app.features.finance.repositories import FinanceCategoryRepository
from app.features.finance.schemas.category_schema import (
    CategoryCreate,
    CategoryRead,
    CategorySyncParams,
    CategorySyncRead,
    CategoryUpdate,
)
from app.shared.base_schema import PageData


class FinanceCategoryService:
    def __init__(
        self,
        session: AsyncSession,
        category_repo: FinanceCategoryRepository,
    ) -> None:
        self.session = session
        self.category_repo = category_repo

    async def create_category(self, user_id: int, obj_in: CategoryCreate) -> CategoryRead:
        """建立自訂分類（系統分類由 bootstrap 建立，使用者不可直接建立 is_system=True）。"""
        # 離線同步冪等鍵：重送同一個 client_uuid（例如網路不確定是否已送達）直接回傳既有資源。
        # 必須排在其餘驗證之前——否則同一筆重送可能被誤判成名稱重複或其他業務衝突。
        existing = await self.category_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
        if existing:
            return CategoryRead.model_validate(existing)

        if obj_in.parent_id is not None:
            # 與 delete_category 鎖同一列：parent 若已被並行刪除，鎖定後重讀會查無而回 404；
            # 若本請求先鎖到，delete 會等本交易 commit 後看到新 child 而回 409。
            parent = await self.category_repo.get_by_user_and_id_for_update(user_id, obj_in.parent_id)
            if not parent:
                raise NotFoundError(message="找不到父層分類")
            if parent.category_type != obj_in.category_type:
                raise BusinessError(message="子分類的 category_type 必須與父層相同")
            if parent.parent_id is not None:
                raise BusinessError(message="僅支援兩層分類結構，不可繼續往下建子分類")
            # 已持有 parent row lock：同 key 的並行重送可能在等鎖期間由另一請求建立並 commit，
            # 須在 name_exists 預檢前再查一次，否則會把重送誤判成名稱重複的 409。
            raced_before_insert = await self.category_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
            if raced_before_insert:
                return CategoryRead.model_validate(raced_before_insert)

        if await self.category_repo.name_exists(
            user_id=user_id,
            name=obj_in.name,
            category_type=obj_in.category_type,
            parent_id=obj_in.parent_id,
        ):
            raise ConflictError(message=self._duplicate_name_message(obj_in.name))

        data = obj_in.model_dump()
        data["user_id"] = user_id
        data["is_system"] = False
        try:
            async with self.session.begin_nested():
                category = await self.category_repo.create(data)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                # race：可能是 client_uuid 被併發請求搶先建立，也可能是名稱/父層唯一約束。
                raced = await self.category_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
                if raced:
                    return CategoryRead.model_validate(raced)
                if obj_in.parent_id is not None and not await self.category_repo.get_by_user_and_id(
                    user_id, obj_in.parent_id
                ):
                    raise NotFoundError(message="找不到父層分類") from db_err
                raise ConflictError(message=self._duplicate_name_message(obj_in.name)) from db_err
            raise
        refreshed = await self._get_accessible_category(user_id, category.id)
        result = CategoryRead.model_validate(refreshed)
        await self.session.commit()
        return result

    async def list_system_categories(self) -> list[CategoryRead]:
        """[分類預設] 系統預設分類清單，跟使用者無關；供不需要 FINANCE 模組權限的 category_defaults 端點使用。"""
        categories = await self.category_repo.list_system_categories()
        return [CategoryRead.model_validate(c) for c in categories]

    async def list_categories(
        self,
        user_id: int,
        category_type: str | None = None,
        page: int = 1,
        per_page: int = 50,
    ) -> PageData[CategoryRead]:
        """分頁列出系統分類 + 使用者自訂分類（可依類型篩選）。"""
        result = await self.category_repo.paginate_for_user(
            user_id=user_id, category_type=category_type, page=page, per_page=per_page
        )
        return PageData.from_pagination(
            result,
            [CategoryRead.model_validate(c) for c in result.items],
        )

    async def get_category(self, user_id: int, category_id: int) -> CategoryRead:
        """取得單一分類詳細資訊。"""
        category = await self._get_accessible_category(user_id, category_id)
        return CategoryRead.model_validate(category)

    async def sync_categories(self, user_id: int, params: CategorySyncParams) -> PageData[CategorySyncRead]:
        """[PWA 本地鏡像] 依 updated_at 游標回傳異動的自訂分類（含已刪除），不含系統分類（見
        repo.list_changed_since 的說明）。"""
        page_data_models = await self.category_repo.list_changed_since(
            user_id=user_id,
            since=params.since,
            after_id=params.after_id,
            page=params.page,
            per_page=params.per_page,
        )
        return PageData.from_pagination(
            page_data_models,
            [CategorySyncRead.model_validate(m) for m in page_data_models.items],
        )

    async def update_category(self, user_id: int, category_id: int, obj_in: CategoryUpdate) -> CategoryRead:
        """修改自訂分類（系統分類不可修改）。"""
        # 先鎖定列：與並行的 delete_category（FOR UPDATE）序列化，避免改到剛被軟刪除的分類
        category = await self._get_accessible_category_for_update(user_id, category_id)
        self._ensure_not_system(category)

        update_data = obj_in.model_dump(exclude_unset=True)

        if (
            "name" in update_data
            and update_data["name"] != category.name
            and await self.category_repo.name_exists(
                user_id=user_id,
                name=update_data["name"],
                category_type=category.category_type,
                parent_id=category.parent_id,
                exclude_id=category_id,
            )
        ):
            raise ConflictError(message=self._duplicate_name_message(update_data["name"]))

        try:
            await self.category_repo.update(category_id, update_data)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError) and "name" in update_data:
                raise ConflictError(message=self._duplicate_name_message(update_data["name"])) from db_err
            raise
        refreshed = await self._get_accessible_category(user_id, category_id)
        result = CategoryRead.model_validate(refreshed)
        await self.session.commit()
        return result

    async def delete_category(self, user_id: int, category_id: int) -> bool:
        """只刪除未被任何資料引用的自訂分類。"""
        category = await self._get_accessible_category_for_update(user_id, category_id)
        self._ensure_not_system(category)
        if await self.category_repo.has_delete_references(category.id):
            raise ConflictError(message="此分類仍被使用（子分類、交易或預算），無法刪除")
        await self.category_repo.soft_delete(category.id)
        await self.session.commit()
        return True

    async def _get_accessible_category(self, user_id: int, category_id: int) -> FinanceCategory:
        """取得使用者可存取的分類（含系統分類），不存在時拋出 NotFoundError。"""
        category = await self.category_repo.get_by_user_and_id(user_id=user_id, category_id=category_id)
        if not category:
            raise NotFoundError(message="找不到該分類")
        return category

    async def _get_accessible_category_for_update(self, user_id: int, category_id: int) -> FinanceCategory:
        """取得並鎖定使用者可存取的分類，不存在時拋出 NotFoundError。"""
        category = await self.category_repo.get_by_user_and_id_for_update(
            user_id=user_id,
            category_id=category_id,
        )
        if not category:
            raise NotFoundError(message="找不到該分類")
        return category

    @staticmethod
    def _duplicate_name_message(name: str) -> str:
        return f"同層已存在名稱為「{name}」的分類"

    @staticmethod
    def _ensure_not_system(category: FinanceCategory) -> None:
        """系統分類不允許任何寫入操作。"""
        if category.is_system:
            raise AccessDeniedError(message="系統預設分類不可修改或刪除")
