# app/services/food_item_service.py

from sqlalchemy import inspect

from app.core.exceptions.types import AccessDeniedError, ConflictError, NotFoundError
from app.models import FoodItem, User
from app.repositories import FoodItemRepository, UserRepository
from app.schemas.base import PageData
from app.schemas.food_item_schema import FoodCreate, FoodRead, FoodSearchParams, FoodUpdate


class FoodItemService:
    def __init__(
        self,
        food_item_repo: FoodItemRepository,
        user_repo: UserRepository,
    ) -> None:
        self.food_item_repo = food_item_repo
        self.user_repo = user_repo

    async def _get_authorized_food(self, food_id: int, user: User) -> FoodItem:
        """[內部共用] 取得食物 ORM 實例並驗證權限"""
        food = await self.food_item_repo.get_by_id(record_id=food_id)
        if not food:
            raise NotFoundError(message="找不到該食物項目")

        if not food.is_public and food.creator_id != user.id and not user.is_admin:
            raise AccessDeniedError(message="您無權查看或修改此私人食物")

        return food

    async def search_foods(
        self,
        user_uuid: str,
        params: FoodSearchParams,
    ) -> PageData[FoodRead]:
        user = await self.user_repo.get_by_uuid(user_uuid)
        page_food_item_data = await self.food_item_repo.search_foods(
            user_id=user.id,
            keyword=params.keyword,
            scope=params.scope,
            page=params.page,
            per_page=params.per_page,
            sort_by=params.sort_by,
            order=params.order,
        )
        return PageData[FoodRead](
            items=[FoodRead.model_validate(m) for m in page_food_item_data.items],
            total=page_food_item_data.total,
            page=page_food_item_data.page,
            per_page=page_food_item_data.per_page,
            total_pages=page_food_item_data.total_pages,
        )

    async def get_food_by_id(self, food_id: int, user_uuid: str) -> FoodRead:
        """獲取單一食物 (含權限檢查)"""
        user = await self.user_repo.get_by_uuid(user_uuid)
        food_item = await self._get_authorized_food(food_id, user)

        return FoodRead.model_validate(food_item)

    async def create_food(self, user_uuid: str, obj_in: FoodCreate) -> FoodRead:
        """建立食物"""
        user = await self.user_repo.get_by_uuid(user_uuid)
        if await self.food_item_repo.is_food_exists(obj_in.name, obj_in.brand, user.id):
            raise ConflictError(message="相同名稱與品牌的食物已存在，請勿重複建立。")

        data = obj_in.model_dump()
        data["creator_id"] = user.id
        data["last_editor_id"] = user.id
        data["is_public"] = True
        data["parent_id"] = None
        food_item = await self.food_item_repo.create(data)

        return FoodRead.model_validate(food_item)

    async def update_food(self, food_id: int, user_uuid: str, obj_in: FoodUpdate) -> FoodRead:
        """
        [公開項目編輯策略 - Wiki 協作模式]
        公開食物（is_public=True）允許任何登入用戶修改內容，類似 Wiki 協作編輯。
        修改時記錄 last_editor_id 保留編輯軌跡，但不轉移所有權。
        刪除權限仍僅限建立者／Admin，防止他人誤刪公共資源。
        ※ 此為刻意設計，非權限漏洞。
        """
        user = await self.user_repo.get_by_uuid(user_uuid)
        food_item = await self._get_authorized_food(food_id=food_id, user=user)

        update_data = obj_in.model_dump(exclude_unset=True)
        actual_updates = {k: v for k, v in update_data.items() if getattr(food_item, k, None) != v}

        if not actual_updates:
            return FoodRead.model_validate(food_item)

        actual_updates["last_editor_id"] = user.id
        updated_food = await self.food_item_repo.update_instance(food_item, actual_updates)
        return FoodRead.model_validate(updated_food)

    async def delete_food(self, food_id: int, user_uuid: str) -> bool:
        """刪除食物"""
        user = await self.user_repo.get_by_uuid(user_uuid)
        food = await self.food_item_repo.get_by_id(food_id)
        if not food:
            raise NotFoundError(message="找不到該食物項目")

        if food.creator_id != user.id and not user.is_admin:
            raise AccessDeniedError(message="您無權刪除此食物")

        return await self.food_item_repo.delete(food_id)

    async def fork_food(self, food_id: int, user: User) -> FoodItem:
        """
        [業務邏輯] 準備將食物加入飲食紀錄前的處理 (Fork 機制)
        """
        # 1. 取得原始食物
        original_food = await self.food_item_repo.get_by_id(record_id=food_id)
        if not original_food:
            raise NotFoundError(message="找不到該食物項目")
        # 2. 邏輯判斷：如果這已經是「我的」且是「私有的」，直接回傳
        # (代表這已經是之前 Fork 出來或者是你自己建的私有食物)
        if not original_food.is_public and original_food.creator_id == user.id:
            return original_food

        # 3. 邏輯判斷：檢查是否已經 Fork 過這個原始食物
        # (避免每次加入飲食紀錄都產生一個新的 Snapshot)
        existing_fork = await self.food_item_repo.get_forked_item(user.id, original_food.id)
        if existing_fork:
            return existing_fork

        # 4. 資料複製處理 (Data Clone)
        # 使用 SQLAlchemy 的 inspect 來獲取真正的資料表欄位，避免複製到 relationship 或其他屬性
        mapper = inspect(FoodItem)

        # 這些欄位絕對不能複製，必須重設或忽略
        exclude_fields = {"id", "creator_id", "last_editor_id", "parent_id", "is_public", "created_at", "updated_at"}

        # 開始複製：只複製存在於 Table 的欄位
        food_data = {}
        for column in mapper.columns:
            key = column.key
            if key not in exclude_fields:
                food_data[key] = getattr(original_food, key)

        # 5. 覆蓋關鍵業務欄位
        food_data.update(
            {
                "creator_id": user.id,  # 變成我的
                "last_editor_id": user.id,  # 最後編輯者是我
                "parent_id": original_food.id,  # 標記來源 (Foreign Key)
                "is_public": False,  # 🔥 Fork 出來的必定是私有
            }
        )

        # 注意：你的 Model 沒有 images 的欄位複製邏輯
        # Fork 出來的食物預設不會有圖片 (因為圖片是另外一張表 FileResource)
        # 這符合通常的設計 (Snapshot 不一定要佔用圖片空間，或者之後再處理)

        # 6. 呼叫 Repo 建立
        return await self.food_item_repo.create(food_data)
