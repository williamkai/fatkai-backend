# tests/services/test_fitness_fork_utils.py
"""fork_exercise 共用函式單元測試（Repository 以 mock、ORM 以 SimpleNamespace 模擬）。

從 WorkoutService._fork_exercise 抽出後（見 待辦 A），這裡是它唯一的直接單元測試來源；
WorkoutService/ExerciseService 對它的呼叫都透過各自的既有 Repository mock 間接覆蓋。
"""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import ConflictError, DatabaseError, NotFoundError
from app.features.fitness.repositories import ExerciseRepository
from app.features.fitness.utils import fork_exercise
from tests.support.sqlalchemy_stubs import stub_begin_nested


def _exercise_ns(
    *,
    id: int = 1,
    is_public: bool = True,
    creator_id: int | None = 99,
    name: str = "臥推",
    image_file_id: int | None = None,
) -> SimpleNamespace:
    """對齊 Exercise mapper 欄位，供 fork_exercise 的 inspect 複製路徑使用。"""
    now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
    return SimpleNamespace(
        id=id,
        parent_id=None,
        name=name,
        part="胸",
        exercise_type="槓鈴",
        description=None,
        is_public=is_public,
        creator_id=creator_id,
        last_editor_id=creator_id,
        image_file_id=image_file_id,
        created_at=now,
        updated_at=now,
        deleted_at=None,
    )


def _raise_db_unique_violation(*_args: object, **_kwargs: object) -> None:
    raise DatabaseError() from IntegrityError("unique violation", {}, Exception())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_exercise_given_original_missing_will_raise_not_found(mock_db: AsyncMock) -> None:
    """原始動作不存在時拋 NotFoundError。"""
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update = AsyncMock(return_value=None)

    with pytest.raises(NotFoundError, match="找不到該動作"):
        await fork_exercise(mock_db, exercise_repo, 1, 1)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_exercise_given_private_own_will_return_same_instance(mock_db: AsyncMock) -> None:
    """已是本人私有動作時直接回傳，不另建 Fork。"""
    mine = _exercise_ns(id=5, is_public=False, creator_id=1)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update = AsyncMock(return_value=mine)

    got = await fork_exercise(mock_db, exercise_repo, 5, 1)

    assert got.id == 5
    exercise_repo.get_forked_item_for_update.assert_not_awaited()
    exercise_repo.create.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_exercise_given_private_other_user_will_raise_not_found(mock_db: AsyncMock) -> None:
    """他人私人動作時與不存在同拋 NotFoundError（IDOR 防護，不洩漏 id 存在性）。"""
    others_private = _exercise_ns(id=5, is_public=False, creator_id=99)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update = AsyncMock(return_value=others_private)

    with pytest.raises(NotFoundError, match="找不到該動作項目"):
        await fork_exercise(mock_db, exercise_repo, 5, 1)

    exercise_repo.get_forked_item_for_update.assert_not_awaited()
    exercise_repo.create.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_exercise_given_existing_fork_will_return_fork(mock_db: AsyncMock) -> None:
    """已 Fork 過則回傳既有私有複本，不重複建立。"""
    public_src = _exercise_ns(id=10, is_public=True, creator_id=999)
    forked = _exercise_ns(id=20, is_public=False, creator_id=1)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update = AsyncMock(return_value=public_src)
    exercise_repo.get_forked_item_for_update = AsyncMock(return_value=forked)

    got = await fork_exercise(mock_db, exercise_repo, 10, 1)

    assert got.id == 20
    exercise_repo.create.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_exercise_given_public_no_fork_yet_will_clone_and_create(mock_db: AsyncMock) -> None:
    """公開庫動作首次引用時複製為私有並 create，client_uuid 未指定時隨機產生。"""
    stub_begin_nested(mock_db)
    public_src = _exercise_ns(id=10, is_public=True, creator_id=999)
    new_fork = _exercise_ns(id=30, is_public=False, creator_id=1)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update = AsyncMock(return_value=public_src)
    exercise_repo.get_forked_item_for_update = AsyncMock(return_value=None)
    exercise_repo.create = AsyncMock(return_value=new_fork)

    got = await fork_exercise(mock_db, exercise_repo, 10, 1)

    assert got.id == 30
    exercise_repo.create.assert_awaited_once()
    call_data = exercise_repo.create.await_args[0][0]
    assert call_data["parent_id"] == 10
    assert call_data["is_public"] is False
    assert call_data["creator_id"] == 1
    assert call_data["client_uuid"] is not None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_exercise_given_client_uuid_will_use_it_on_new_fork(mock_db: AsyncMock) -> None:
    """呼叫端指定 client_uuid 時（例如 ExerciseService.create_exercise），新建 fork 要用這個值，不隨機產生。"""
    stub_begin_nested(mock_db)
    requested_uuid = uuid4()
    public_src = _exercise_ns(id=10, is_public=True, creator_id=999)
    new_fork = _exercise_ns(id=30, is_public=False, creator_id=1)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update = AsyncMock(return_value=public_src)
    exercise_repo.get_forked_item_for_update = AsyncMock(return_value=None)
    exercise_repo.create = AsyncMock(return_value=new_fork)

    await fork_exercise(mock_db, exercise_repo, 10, 1, client_uuid=requested_uuid)

    call_data = exercise_repo.create.await_args[0][0]
    assert call_data["client_uuid"] == requested_uuid


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_exercise_given_integrity_error_will_return_existing_fork(mock_db: AsyncMock) -> None:
    """併發 UNIQUE 衝突時冪等回傳既有 fork。"""
    stub_begin_nested(mock_db)
    public = _exercise_ns(id=5, is_public=True, creator_id=2)
    forked = _exercise_ns(id=50, is_public=False, creator_id=7)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update = AsyncMock(return_value=public)
    exercise_repo.get_forked_item_for_update = AsyncMock(side_effect=[None, forked])
    exercise_repo.create = AsyncMock(side_effect=_raise_db_unique_violation)

    got = await fork_exercise(mock_db, exercise_repo, 5, 7)

    assert got.id == 50
    assert exercise_repo.get_forked_item_for_update.await_count == 2


class _ClientUuidUniqueViolationError(Exception):
    """模擬 asyncpg 回報的 client_uuid 唯一索引違反，附上可辨識的 constraint_name。"""

    constraint_name = "ix_exercises_client_uuid"


def _raise_db_client_uuid_violation(*_args: object, **_kwargs: object) -> None:
    raise DatabaseError() from IntegrityError("unique violation", {}, _ClientUuidUniqueViolationError("dup"))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_exercise_given_client_uuid_owned_by_other_user_will_raise_conflict(mock_db: AsyncMock) -> None:
    """INSERT 撞 client_uuid 唯一索引且查無自己的 Fork（該值屬於他人）→ 409 ConflictError 而非 500 DatabaseError。"""
    stub_begin_nested(mock_db)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update = AsyncMock(return_value=_exercise_ns(id=5, is_public=True, creator_id=2))
    exercise_repo.get_forked_item_for_update = AsyncMock(return_value=None)
    exercise_repo.create = AsyncMock(side_effect=_raise_db_client_uuid_violation)

    with pytest.raises(ConflictError, match="用戶端識別碼衝突"):
        await fork_exercise(mock_db, exercise_repo, 5, 7, client_uuid=uuid4())
