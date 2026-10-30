from uuid import uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AccessDeniedError, ConflictError, DatabaseError, NotFoundError
from app.database.postgres import safe_constraint_name
from app.features.fitness.models import Exercise
from app.features.fitness.repositories import ExerciseRepository
from app.features.fitness.schemas.exercise_schema import (
    AdminExerciseSearchParams,
    ExerciseCreate,
    ExerciseRead,
    ExerciseSearchParams,
    ExerciseSyncParams,
    ExerciseSyncRead,
    ExerciseUpdate,
)
from app.features.fitness.utils import fork_exercise
from app.shared.base_schema import PageData
from app.shared.security import TokenUser
from app.utils.date_utils import now_utc

_DUPLICATE_EXERCISE_MESSAGE = "相同名稱與部位的動作已存在，請勿重複建立。"
_CLIENT_UUID_UNIQUE_INDEX = "ix_exercises_client_uuid"


class ExerciseService:
    def __init__(
        self,
        session: AsyncSession,
        exercise_repo: ExerciseRepository,
    ) -> None:
        self.session = session
        self.exercise_repo = exercise_repo

    async def search_exercises(self, user_id: int, params: ExerciseSearchParams) -> PageData[ExerciseRead]:
        page_exercise_data = await self.exercise_repo.search_exercises(
            user_id=user_id,
            keyword=params.keyword,
            scope=params.scope,
            page=params.page,
            per_page=params.per_page,
            sort_by=params.sort_by,
            order=params.order,
            mine_first=params.mine_first,
        )

        return PageData.from_pagination(
            page_exercise_data,
            [ExerciseRead.model_validate(m) for m in page_exercise_data.items],
        )

    async def sync_exercises(self, user_id: int, params: ExerciseSyncParams) -> PageData[ExerciseSyncRead]:
        """
        [PWA 本地鏡像] 依 updated_at 游標回傳異動的公開動作庫與自己的私人項目（含已刪除），供裝置分頁追上伺服器狀態。
        """
        page_exercise_data = await self.exercise_repo.list_changed_since(
            user_id=user_id,
            since=params.since,
            after_id=params.after_id,
            page=params.page,
            per_page=params.per_page,
        )
        return PageData.from_pagination(
            page_exercise_data,
            [ExerciseSyncRead.model_validate(m) for m in page_exercise_data.items],
        )

    async def search_exercises_for_admin(self, params: AdminExerciseSearchParams) -> PageData[ExerciseRead]:
        page_exercise_data = await self.exercise_repo.search_exercises_for_admin(
            keyword=params.keyword,
            is_public=params.is_public,
            creator_id=params.creator_id,
            page=params.page,
            per_page=params.per_page,
            sort_by=params.sort_by,
            order=params.order,
        )
        return PageData.from_pagination(
            page_exercise_data,
            [ExerciseRead.model_validate(exercise) for exercise in page_exercise_data.items],
        )

    async def get_exercise_by_id(self, exercise_id: int, current_user: TokenUser) -> ExerciseRead:
        exercise = await self._get_authorized_exercise(exercise_id, current_user)

        return ExerciseRead.model_validate(exercise)

    async def create_exercise(self, user_id: int, obj_in: ExerciseCreate) -> ExerciseRead:
        """
        [建立即分支] 手打全新動作一律回傳使用者自己的私人 fork，不是公開根項目本身——
        動作庫是共筆 wiki，即使是自己剛建立的公開項目，實際要用時也要透過私人 fork，
        避免之後有人（或自己）改動公開資料回頭影響已經在用的紀錄。
        """
        # 離線同步冪等鍵：重送同一個 client_uuid（例如網路不確定是否已送達）直接回傳既有資源。
        # 必須排在名稱／部位查詢之前 —— 否則同一筆重送會被誤判成新建立。
        existing = await self.exercise_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
        if existing:
            return ExerciseRead.model_validate(existing)

        existing_public = await self.exercise_repo.get_public_by_name_and_part(obj_in.name, obj_in.part)
        if existing_public:
            return await self._fork_public_with_own_details(existing_public.id, user_id, obj_in)

        data = obj_in.model_dump()
        data["creator_id"] = user_id
        data["last_editor_id"] = user_id
        data["is_public"] = True
        data["parent_id"] = None
        # 根項目自己的 client_uuid 用新產生的值，把 obj_in.client_uuid 留給下面的 fork——
        # 這樣離線重送時的冪等查詢才會直接命中 fork，而不是命中公開根項目本身。
        data["client_uuid"] = uuid4()
        try:
            async with self.session.begin_nested():
                exercise_obj = await self.exercise_repo.create(data)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                # race：可能是同一個 client_uuid 的重送已經完成（fork 已建立），
                # 也可能是另一個併發請求搶先建立了同名同部位的公開項目。
                raced = await self.exercise_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
                if raced:
                    return ExerciseRead.model_validate(raced)
                raced_public = await self.exercise_repo.get_public_by_name_and_part(obj_in.name, obj_in.part)
                if raced_public:
                    return await self._fork_public_with_own_details(raced_public.id, user_id, obj_in)
                raise ConflictError(message=_DUPLICATE_EXERCISE_MESSAGE) from db_err
            raise

        forked = await fork_exercise(
            self.session, self.exercise_repo, exercise_obj.id, user_id, client_uuid=obj_in.client_uuid
        )
        result = await self._serialize_forked(forked.id)
        await self.session.commit()
        return result

    async def update_exercise(self, exercise_id: int, current_user: TokenUser, obj_in: ExerciseUpdate) -> ExerciseRead:
        """
        [公開項目編輯策略 - Wiki 協作模式]
        公開動作（is_public=True）允許任何已開通動作庫（EXERCISE_LIB）模組的登入用戶修改內容，類似 Wiki 協作編輯。
        修改時記錄 last_editor_id 保留編輯軌跡，但不轉移所有權。
        刪除權限仍僅限建立者／Admin，防止他人誤刪公共資源。
        ※ 此為刻意設計，非權限漏洞。
        """
        exercise = await self._get_authorized_exercise_for_update(exercise_id, current_user)

        update_data = obj_in.model_dump(exclude_unset=True)
        actual_updates = {k: v for k, v in update_data.items() if getattr(exercise, k, None) != v}

        if not actual_updates:
            return ExerciseRead.model_validate(exercise)

        if (
            ("name" in actual_updates or "part" in actual_updates)
            and exercise.is_public
            and await self.exercise_repo.is_exercise_exists(
                actual_updates.get("name", exercise.name),
                actual_updates.get("part", exercise.part),
                exclude_id=exercise_id,
            )
        ):
            raise ConflictError(message=_DUPLICATE_EXERCISE_MESSAGE)

        actual_updates["last_editor_id"] = current_user.user_id
        try:
            await self.exercise_repo.update(exercise_id, actual_updates)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                raise ConflictError(message=_DUPLICATE_EXERCISE_MESSAGE) from db_err
            raise
        updated_exercise = await self.exercise_repo.get_read_by_id_fresh(exercise_id)
        if not updated_exercise:
            raise NotFoundError(message="找不到該動作項目")
        result = ExerciseRead.model_validate(updated_exercise)
        await self.session.commit()
        return result

    async def delete_exercise(self, exercise_id: int, current_user: TokenUser) -> bool:
        """
        [刪除機制] 一律軟刪除並保留 tombstone，讓 PWA 增量同步能通知其他裝置移除。
        有訓練紀錄關聯 → 保留圖片引用（歷史仍要顯示）
        從未使用過 → 同時釋放圖片引用
        """
        if not (exercise := await self.exercise_repo.get_by_id_for_update(record_id=exercise_id)):
            raise NotFoundError(message="找不到該動作項目")

        if exercise.creator_id != current_user.user_id:
            # 他人的私人動作對非 owner 不可見：與「不存在」同為 404，不洩漏 id 存在性
            if not exercise.is_public:
                raise NotFoundError(message="找不到該動作項目")
            is_public_root = exercise.is_public and exercise.parent_id is None
            if not (is_public_root and current_user.is_admin):
                raise AccessDeniedError(message="您無權刪除此動作")

        # 一律軟刪除：實體刪除會讓其他裝置的本地鏡像永遠收不到刪除通知。
        # 沒有任何引用（誤建）時順便釋放圖片引用，讓檔案可被孤兒檔清理回收。
        if not await self.exercise_repo.has_dependencies(exercise_id):
            exercise.image_file_id = None
        exercise.soft_delete()
        # 明確更新 updated_at，不依賴 Column onupdate：同一 transaction 內 Postgres 的 now() 是
        # 凍結的，光靠 onupdate=func.now() 不保證比建立當下的 updated_at 更新，PWA 本地鏡像同步的
        # since 游標會因此漏掉這筆刪除。
        exercise.updated_at = now_utc()

        await self.session.commit()
        return True

    async def _serialize_forked(self, forked_id: int) -> ExerciseRead:
        """Fork 完成、commit 前重新查詢：`create()`/`update_instance()` 的 `db.refresh()` 不會
        補載入從未載入過的 `image_file` relationship，直接序列化剛建立的 Fork 在代表圖片非
        null 時會因 `lazy="raise"` 500（M-NUT/FIT-01）；改用已有 joinedload(image_file) 的
        `get_read_by_id_fresh()`（PATCH 流程已在用同一個方法）重查後再序列化。"""
        fresh = await self.exercise_repo.get_read_by_id_fresh(forked_id)
        if not fresh:
            raise NotFoundError(message="找不到該動作項目")
        return ExerciseRead.model_validate(fresh)

    async def _apply_own_details(self, forked: Exercise, obj_in: ExerciseCreate) -> Exercise:
        """
        撞名（同名同部位）分支後，把使用者送出的動作類型/說明覆寫進私人 fork——分支的意義就是讓使用者的
        版本可以跟公開版分道揚鑣，不該被既有公開項目的舊資料蓋過。name/part 不覆寫（本來就是靠這兩者查到撞名）。
        只覆寫實際送出的欄位（exclude_unset）：沒送的欄位保留 fork 既有內容，
        使用者先前自訂的內容不會因為這次 payload 省略而被清成 None。
        """
        own_data = obj_in.model_dump(exclude={"name", "part", "client_uuid"}, exclude_unset=True)
        # M-001：重用既有 Fork 時 Fork 帶的是舊鍵，必須換成這次的 client_uuid，離線重送同一個鍵才會在
        # create_exercise 開頭的冪等查詢命中，而不是再走一次覆寫（會蓋掉期間在其他裝置做的編輯）。
        own_data["client_uuid"] = obj_in.client_uuid
        try:
            return await self.exercise_repo.update_instance(forked, own_data)
        except DatabaseError as db_err:
            # client_uuid 全表唯一：新鍵若已屬於其他 User，回 409 而非 500
            if isinstance(db_err.__cause__, IntegrityError) and (
                safe_constraint_name(db_err.__cause__) == _CLIENT_UUID_UNIQUE_INDEX
            ):
                raise ConflictError(message="用戶端識別碼衝突，請重新產生後再試一次。") from db_err
            raise

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _fork_public_with_own_details(self, public_id: int, user_id: int, obj_in: ExerciseCreate) -> ExerciseRead:
        """撞名分支：fork 既有公開項目並寫入使用者送出的類型／說明，commit 後回傳私人 fork。"""
        # 先鎖 Public root 再以 client_uuid 重查：同 key 並行重送若在等鎖期間已建立 Fork 並 commit，
        # 直接回傳既有結果，不再以本次 payload 覆寫。fork_* 會在同一交易內再鎖同一列，不會等待。
        await self.exercise_repo.get_by_id_for_update(record_id=public_id)
        if raced := await self.exercise_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid):
            return ExerciseRead.model_validate(raced)
        forked = await fork_exercise(
            self.session, self.exercise_repo, public_id, user_id, client_uuid=obj_in.client_uuid
        )
        forked = await self._apply_own_details(forked, obj_in)
        result = await self._serialize_forked(forked.id)
        await self.session.commit()
        return result

    async def _get_authorized_exercise(self, exercise_id: int, current_user: TokenUser) -> Exercise:
        """[內部共用] 取得動作 ORM 實例並驗證權限"""
        if not (exercise := await self.exercise_repo.get_read_by_id(record_id=exercise_id)):
            raise NotFoundError(message="找不到該動作項目")

        # Private Exercise 只有 creator 能讀寫，Admin 也不例外，與 FoodItem 一致（Admin 管理目錄走 /admin 路由）
        if not exercise.is_public and exercise.creator_id != current_user.user_id:
            # 與「不存在」回同一個 404，避免非 owner 藉 403／404 差異枚舉他人私人動作 id
            raise NotFoundError(message="找不到該動作項目")

        return exercise

    async def _get_authorized_exercise_for_update(self, exercise_id: int, current_user: TokenUser) -> Exercise:
        """PATCH 專用：鎖定 Exercise row，避免並行 hard DELETE 造成 stale UPDATE。"""
        if not (exercise := await self.exercise_repo.get_read_by_id_for_update(record_id=exercise_id)):
            raise NotFoundError(message="找不到該動作項目")

        # 與 _get_authorized_exercise（讀取路徑）的 owner 規則一致
        if not exercise.is_public and exercise.creator_id != current_user.user_id:
            # 與「不存在」回同一個 404，避免非 owner 藉 403／404 差異枚舉他人私人動作 id
            raise NotFoundError(message="找不到該動作項目")

        return exercise
