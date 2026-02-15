from app.core.exceptions.types import ConflictError, AccessDeniedError, NotFoundError
from app.models.food_item import FoodItem
from app.models.user import User
from app.repositories.food_item_repo import FoodItemRepository
from app.schemas.food_item_schema import FoodCreate, FoodUpdate


class FoodItemService:
    def __init__(self, repo: FoodItemRepository):
        self.repo = repo

    async def search_foods(self, user: User, keyword: str | None, scope: str, page: int, size: int):
        """
        搜尋食物 (業務邏輯：透傳給 Repo 的 Smart Search)
        """
        return await self.repo.search_foods(
            user_id=user.id,
            keyword=keyword,
            scope=scope,
            page=page,
            size=size
        )

    async def get_food_by_id(self, food_id: int, user: User) -> FoodItem:
        """獲取單一食物 (含權限檢查)"""
        food = await self.repo.get_by_id(food_id)
        if not food:
            raise NotFoundError(message="找不到該食物項目")

        # 權限檢查：公開或自己建立的才可見
        if not food.is_public and food.user_id != user.id:
            raise AccessDeniedError(message="您無權查看此私人食物")

        return food

    async def create_food(self, user: User, obj_in: FoodCreate) -> FoodItem:
        """建立食物 (含重複檢查)"""
        # 1. 檢查重複
        if await self.repo.is_food_exists(obj_in.name, obj_in.brand, user.id):
            raise ConflictError(message="相同名稱與品牌的食物已存在，請勿重複建立。")

        # 2. 準備寫入資料
        data = obj_in.model_dump()
        data["user_id"] = user.id
        data["last_editor_id"] = user.id

        # 預設邏輯：原創為公開 (可依需求調整)
        data["is_public"] = True
        data["original_food_id"] = None

        return await self.repo.create(data)

    async def update_food(self, food_id: int, user: User, obj_in: FoodUpdate) -> FoodItem:
        """更新食物 (含權限檢查)"""
        # 先獲取並檢查是否看得到
        food = await self.get_food_by_id(food_id, user)

        # 權限檢查：只有建立者可以修改
        if food.user_id != user.id:
            raise AccessDeniedError(message="您無權修改此食物")

        update_data = obj_in.model_dump(exclude_unset=True)
        update_data["last_editor_id"] = user.id

        return await self.repo.update(food_id, update_data)

    async def delete_food(self, food_id: int, user: User) -> bool:
        """刪除食物"""
        food = await self.get_food_by_id(food_id, user)

        if food.user_id != user.id:
            raise AccessDeniedError(message="您無權刪除此食物")

        return await self.repo.delete(food_id)