from uuid import uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AccessDeniedError, ConflictError, DatabaseError, NotFoundError
from app.features.nutrition.models import FoodItem
from app.features.nutrition.repositories import FoodItemRepository
from app.features.nutrition.schemas.food_item_schema import (
    AdminFoodSearchParams,
    FoodCreate,
    FoodRead,
    FoodSearchParams,
    FoodSyncParams,
    FoodSyncRead,
    FoodUpdate,
)
from app.features.nutrition.utils import fork_food_item, normalize_food_nutrients
from app.shared.base_schema import PageData
from app.shared.security import TokenUser
from app.utils.date_utils import now_utc

_DUPLICATE_FOOD_MESSAGE = "相同名稱與品牌的食物已存在，請勿重複建立。"


class FoodItemService:
    def __init__(
        self,
        session: AsyncSession,
        food_item_repo: FoodItemRepository,
    ) -> None:
        self.session = session
        self.food_item_repo = food_item_repo

    async def search_foods(
        self,
        user_id: int,
        params: FoodSearchParams,
    ) -> PageData[FoodRead]:
        page_food_item_data = await self.food_item_repo.search_foods(
            user_id=user_id,
            keyword=params.keyword,
            scope=params.scope,
            page=params.page,
            per_page=params.per_page,
            sort_by=params.sort_by,
            order=params.order,
        )
        return PageData.from_pagination(
            page_food_item_data,
            [FoodRead.model_validate(m) for m in page_food_item_data.items],
        )

    async def sync_foods(self, user_id: int, params: FoodSyncParams) -> PageData[FoodSyncRead]:
        """
        [PWA 本地鏡像] 依 updated_at 游標回傳異動的公開食物庫與自己的私人項目（含已刪除），供裝置分頁追上伺服器狀態。
        """
        page_food_item_data = await self.food_item_repo.list_changed_since(
            user_id=user_id,
            since=params.since,
            after_id=params.after_id,
            page=params.page,
            per_page=params.per_page,
        )
        return PageData.from_pagination(
            page_food_item_data,
            [FoodSyncRead.model_validate(m) for m in page_food_item_data.items],
        )

    async def search_food_items_for_admin(self, params: AdminFoodSearchParams) -> PageData[FoodRead]:
        """查詢 Admin 可管理的全部 Public 與 Private FoodItem。"""
        page_data = await self.food_item_repo.search_food_items_for_admin(
            keyword=params.keyword,
            is_public=params.is_public,
            creator_id=params.creator_id,
            page=params.page,
            per_page=params.per_page,
            sort_by=params.sort_by,
            order=params.order,
        )
        return PageData.from_pagination(
            page_data,
            [FoodRead.model_validate(food_item) for food_item in page_data.items],
        )

    async def get_food_by_id(self, food_id: int, current_user: TokenUser) -> FoodRead:
        """獲取單一食物 (含權限檢查)"""
        food_item = await self._get_authorized_food(food_id, current_user)

        return FoodRead.model_validate(food_item)

    async def create_food(self, user_id: int, obj_in: FoodCreate) -> FoodRead:
        """
        [建立即分支] 手打全新食物一律回傳使用者自己的私人 fork，不是公開根項目本身——
        食物庫是共筆 wiki，即使是自己剛建立的公開項目，實際要用時也要透過私人 fork，
        避免之後有人（或自己）改動公開資料回頭影響已經在用的紀錄。
        """
        # 離線同步冪等鍵：重送同一個 client_uuid（例如網路不確定是否已送達）直接回傳既有資源。
        # 必須排在名稱／品牌查詢之前 —— 否則同一筆重送會被誤判成新建立。
        existing = await self.food_item_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
        if existing:
            return FoodRead.model_validate(existing)

        existing_public = await self.food_item_repo.get_public_by_name_and_brand(obj_in.name, obj_in.brand)
        if existing_public:
            return await self._fork_public_with_own_nutrients(existing_public.id, user_id, obj_in)

        data = obj_in.model_dump()
        normalize_food_nutrients(data)
        data["creator_id"] = user_id
        data["last_editor_id"] = user_id
        data["is_public"] = True
        data["parent_id"] = None
        # 根項目自己的 client_uuid 用新產生的值，把 obj_in.client_uuid 留給下面的 fork——
        # 這樣離線重送時的冪等查詢才會直接命中 fork，而不是命中公開根項目本身。
        data["client_uuid"] = uuid4()
        try:
            async with self.session.begin_nested():
                food_item = await self.food_item_repo.create(data)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                # race：可能是同一個 client_uuid 的重送已經完成（fork 已建立），
                # 也可能是另一個併發請求搶先建立了同名同品牌的公開項目。
                raced = await self.food_item_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
                if raced:
                    return FoodRead.model_validate(raced)
                raced_public = await self.food_item_repo.get_public_by_name_and_brand(obj_in.name, obj_in.brand)
                if raced_public:
                    return await self._fork_public_with_own_nutrients(raced_public.id, user_id, obj_in)
                raise ConflictError(message=_DUPLICATE_FOOD_MESSAGE) from db_err
            raise

        forked = await fork_food_item(
            self.session, self.food_item_repo, food_item.id, user_id, client_uuid=obj_in.client_uuid
        )
        result = await self._serialize_forked(forked.id)
        await self.session.commit()
        return result

    async def _serialize_forked(self, forked_id: int) -> FoodRead:
        """Fork 完成、commit 前重新查詢：`create()`/`update_instance()` 的 `db.refresh()` 不會
        補載入從未載入過的 `image_file` relationship，直接序列化剛建立的 Fork 在代表圖片非
        null 時會因 `lazy="raise"` 500（M-NUT-01）；改用有 joinedload(image_file) 且
        populate_existing 的 `get_read_by_id_fresh()` 重查後再序列化。"""
        fresh = await self.food_item_repo.get_read_by_id_fresh(forked_id)
        if not fresh:
            raise NotFoundError(message="找不到該食物項目")
        return FoodRead.model_validate(fresh)

    async def _apply_own_nutrients(self, forked: FoodItem, obj_in: FoodCreate) -> FoodItem:
        """
        撞名分支後，把使用者送出的營養素/業務欄位覆寫進私人 fork——分支的意義就是讓使用者的版本可以
        跟公開版分道揚鑣，不該被既有公開項目的舊數值蓋過。name/brand 不覆寫（本來就是靠這兩者查到撞名）。
        """
        own_data = obj_in.model_dump(exclude={"name", "brand", "client_uuid"})
        normalize_food_nutrients(own_data)
        return await self.food_item_repo.update_instance(forked, own_data)

    async def update_food(self, food_id: int, current_user: TokenUser, obj_in: FoodUpdate) -> FoodRead:
        """
        [公開項目編輯策略 - Wiki 協作模式]
        公開食物（is_public=True）允許任何登入用戶修改內容，類似 Wiki 協作編輯。
        修改時記錄 last_editor_id 保留編輯軌跡，但不轉移所有權。
        刪除權限仍僅限建立者，防止他人誤刪公共資源。
        ※ 此為刻意設計，非權限漏洞。
        """
        food_item = await self._get_authorized_food_for_update(food_id=food_id, current_user=current_user)

        update_data = obj_in.model_dump(exclude_unset=True)
        normalize_food_nutrients(update_data)
        actual_updates = {k: v for k, v in update_data.items() if getattr(food_item, k, None) != v}

        if not actual_updates:
            return FoodRead.model_validate(food_item)

        if (
            ("name" in actual_updates or "brand" in actual_updates)
            and food_item.is_public
            and await self.food_item_repo.is_food_exists(
                actual_updates.get("name", food_item.name),
                actual_updates.get("brand", food_item.brand),
                exclude_id=food_id,
            )
        ):
            raise ConflictError(message=_DUPLICATE_FOOD_MESSAGE)

        actual_updates["last_editor_id"] = current_user.user_id
        try:
            updated_food = await self.food_item_repo.update_instance(food_item, actual_updates)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                raise ConflictError(message=_DUPLICATE_FOOD_MESSAGE) from db_err
            raise
        await self.session.commit()
        return FoodRead.model_validate(updated_food)

    async def delete_food(self, food_id: int, current_user: TokenUser) -> bool:
        if not (food := await self.food_item_repo.get_by_id_for_update(food_id)):
            raise NotFoundError(message="找不到該食物項目")

        if food.creator_id != current_user.user_id:
            is_public_root = food.is_public and food.parent_id is None
            if not (is_public_root and current_user.is_admin):
                raise AccessDeniedError(message="您無權刪除此食物")

        if food.is_public and await self.food_item_repo.has_forks(food_id):
            food.soft_delete()
            # 明確更新 updated_at，不依賴 Column onupdate：這裡走的是同一個 transaction 內的 ORM
            # instance flush，Postgres 的 now() 在同一 transaction 內是凍結的，光靠 onupdate=func.now()
            # 不保證比建立當下的 updated_at 更新，PWA 本地鏡像同步的 since 游標會因此漏掉這筆刪除。
            food.updated_at = now_utc()

        else:
            try:
                if not await self.food_item_repo.delete(food_id):
                    raise NotFoundError(message="找不到該食物項目")
            except DatabaseError as db_err:
                if not isinstance(db_err.__cause__, IntegrityError):
                    raise

                # DELETE 已造成交易失敗，必須先 rollback 才能繼續使用 Session
                await self.session.rollback()

                # rollback 後，原本的 `food` 物件狀態已過期，必須透過 repo 執行軟刪除
                if not await self.food_item_repo.soft_delete(food_id):
                    raise NotFoundError(message="找不到該食物項目") from db_err

        await self.session.commit()
        return True

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _fork_public_with_own_nutrients(self, public_id: int, user_id: int, obj_in: FoodCreate) -> FoodRead:
        """撞名分支：fork 既有公開項目並寫入使用者送出的營養素，commit 後回傳私人 fork。"""
        # 先鎖 Public root 再以 client_uuid 重查：同 key 並行重送若在等鎖期間已建立 Fork 並 commit，
        # 直接回傳既有結果，不再以本次 payload 覆寫（L-042）。fork_* 會在同一交易內再鎖同一列，不會等待。
        await self.food_item_repo.get_by_id_for_update(record_id=public_id)
        if raced := await self.food_item_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid):
            return FoodRead.model_validate(raced)
        forked = await fork_food_item(
            self.session, self.food_item_repo, public_id, user_id, client_uuid=obj_in.client_uuid
        )
        forked = await self._apply_own_nutrients(forked, obj_in)
        result = await self._serialize_forked(forked.id)
        await self.session.commit()
        return result

    async def _get_authorized_food(self, food_id: int, current_user: TokenUser) -> FoodItem:
        """[內部共用] 取得食物 ORM 實例並驗證權限"""
        if not (food := await self.food_item_repo.get_read_by_id(record_id=food_id)):
            raise NotFoundError(message="找不到該食物項目")

        if not food.is_public and food.creator_id != current_user.user_id:
            raise AccessDeniedError(message="您無權查看或修改此私人食物")

        return food

    async def _get_authorized_food_for_update(self, food_id: int, current_user: TokenUser) -> FoodItem:
        """PATCH 專用：鎖定 FoodItem row，避免並行 hard DELETE 造成 stale UPDATE。"""
        if not (food := await self.food_item_repo.get_read_by_id_for_update(record_id=food_id)):
            raise NotFoundError(message="找不到該食物項目")

        if not food.is_public and food.creator_id != current_user.user_id:
            raise AccessDeniedError(message="您無權查看或修改此私人食物")

        return food
