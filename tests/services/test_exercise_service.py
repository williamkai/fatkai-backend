# tests/services/test_exercise_service.py
"""ExerciseService 單元測試（Repository 以 mock、ORM 以 SimpleNamespace 模擬）。"""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import AccessDeniedError, ConflictError, DatabaseError, NotFoundError
from app.features.fitness.repositories import ExerciseRepository
from app.features.fitness.schemas.exercise_schema import (
    AdminExerciseSearchParams,
    ExerciseCreate,
    ExerciseSearchParams,
    ExerciseUpdate,
)
from app.features.fitness.services import ExerciseService
from app.models import Exercise
from app.shared.constants import RoleName, SearchScope
from app.shared.security import TokenUser
from app.shared.types import PaginationResult


def _exercise_row(
    *,
    id: int = 1,
    name: str = "深蹲",
    part: str | None = "腿",
    exercise_type: str | None = None,
    description: str | None = None,
    is_public: bool = True,
    creator_id: int | None = 1,
    parent_id: int | None = None,
    client_uuid: object = None,
    updated_at: datetime | None = None,
) -> Exercise:
    """建立可供 ExerciseRead.model_validate 使用的假動作物件。"""
    return Exercise(
        id=id,
        name=name,
        part=part,
        exercise_type=exercise_type,
        description=description,
        is_public=is_public,
        creator_id=creator_id,
        parent_id=parent_id,
        client_uuid=client_uuid or uuid4(),
        updated_at=updated_at or datetime(2026, 1, 1, tzinfo=UTC),
    )


def _token(user_id: int, *, admin: bool = False) -> TokenUser:
    role = RoleName.ADMIN if admin else RoleName.USER
    return TokenUser(user_id=user_id, user_uuid="u", jti="test-jti", role_name=role, active_modules=[])


def _stub_begin_nested(mock_db: AsyncMock) -> None:
    """模擬 SAVEPOINT，供 create_exercise 的 begin_nested 路徑使用。"""
    nested = AsyncMock()
    nested.__aenter__ = AsyncMock(return_value=None)
    nested.__aexit__ = AsyncMock(return_value=None)
    mock_db.begin_nested = MagicMock(return_value=nested)


def _svc(mock_db: AsyncMock, exercise_repo: AsyncMock) -> ExerciseService:
    return ExerciseService(mock_db, exercise_repo)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_exercise_by_id_given_not_found_will_raise_not_found(mock_db: AsyncMock) -> None:
    """get_exercise_by_id：Repository 無資料時拋 NotFoundError。"""
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_read_by_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, exercise_repo)

    with pytest.raises(NotFoundError, match="找不到該動作"):
        await svc.get_exercise_by_id(99, _token(1))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_exercise_by_id_given_private_other_user_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """get_exercise_by_id：私人動作且非建立者、非 admin 時拋 AccessDeniedError。"""
    ex = _exercise_row(id=1, is_public=False, creator_id=2)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_read_by_id = AsyncMock(return_value=ex)
    svc = _svc(mock_db, exercise_repo)

    with pytest.raises(AccessDeniedError, match="無權查看"):
        await svc.get_exercise_by_id(1, _token(9))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_exercise_by_id_given_private_creator_will_return_read(mock_db: AsyncMock) -> None:
    """get_exercise_by_id：建立者可讀取自己的私人動作。"""
    ex = _exercise_row(id=3, is_public=False, creator_id=5)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_read_by_id = AsyncMock(return_value=ex)
    svc = _svc(mock_db, exercise_repo)

    result = await svc.get_exercise_by_id(3, _token(5))
    assert result.id == 3
    assert result.is_public is False


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_exercise_by_id_given_private_admin_will_return_read(mock_db: AsyncMock) -> None:
    """get_exercise_by_id：admin 可讀取他人私人動作。"""
    ex = _exercise_row(id=4, is_public=False, creator_id=2)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_read_by_id = AsyncMock(return_value=ex)
    svc = _svc(mock_db, exercise_repo)

    result = await svc.get_exercise_by_id(4, _token(9, admin=True))
    assert result.id == 4


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_exercise_by_id_given_public_will_return_read(mock_db: AsyncMock) -> None:
    """get_exercise_by_id：公開動作任何登入使用者皆可讀。"""
    ex = _exercise_row(id=6, is_public=True, creator_id=99)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_read_by_id = AsyncMock(return_value=ex)
    svc = _svc(mock_db, exercise_repo)

    result = await svc.get_exercise_by_id(6, _token(1))
    assert result.name == "深蹲"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_exercises_given_repo_page_will_map_to_page_data(mock_db: AsyncMock) -> None:
    """search_exercises：將 Repository 分頁結果轉成 PageData[ExerciseRead]。"""
    row = _exercise_row(id=10, name="臥推")
    page = PaginationResult(
        items=[row],
        total=1,
        page=1,
        per_page=20,
        total_pages=1,
    )
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.search_exercises = AsyncMock(return_value=page)
    svc = _svc(mock_db, exercise_repo)

    params = ExerciseSearchParams.model_validate(
        {
            "keyword": "推",
            "scope": SearchScope.ALL.value,
            "page": 1,
            "per_page": 20,
            "sort_by": "name",
            "order": "asc",
        }
    )
    result = await svc.search_exercises(7, params)

    exercise_repo.search_exercises.assert_awaited_once_with(
        user_id=7,
        keyword="推",
        scope=SearchScope.ALL.value,
        page=1,
        per_page=20,
        sort_by="name",
        order="asc",
    )
    assert result.total == 1
    assert result.items[0].id == 10
    assert result.items[0].name == "臥推"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_exercises_for_admin_given_filters_will_map_page_data(mock_db: AsyncMock) -> None:
    """Admin 查詢：傳遞全域篩選並轉換分頁結果。"""
    row = _exercise_row(id=11, name="羅馬尼亞硬舉", is_public=False, creator_id=8)
    page = PaginationResult(items=[row], total=1, page=2, per_page=10, total_pages=1)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.search_exercises_for_admin = AsyncMock(return_value=page)
    svc = _svc(mock_db, exercise_repo)
    params = AdminExerciseSearchParams(
        keyword="硬舉",
        is_public=False,
        creator_id=8,
        page=2,
        per_page=10,
        sort_by="name",
        order="asc",
    )

    result = await svc.search_exercises_for_admin(params)

    exercise_repo.search_exercises_for_admin.assert_awaited_once_with(
        keyword="硬舉",
        is_public=False,
        creator_id=8,
        page=2,
        per_page=10,
        sort_by="name",
        order="asc",
    )
    assert result.items[0].id == 11
    assert result.total == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_exercise_given_duplicate_will_raise_conflict(mock_db: AsyncMock) -> None:
    """create_exercise：相同名稱與部位已存在時拋 ConflictError。"""
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    exercise_repo.is_exercise_exists = AsyncMock(return_value=True)
    svc = _svc(mock_db, exercise_repo)

    body = ExerciseCreate(name="深蹲", part="腿", exercise_type=None, description=None)
    with pytest.raises(ConflictError, match="重複建立"):
        await svc.create_exercise(1, body)


def _raise_db_unique_violation(*_args: object, **_kwargs: object) -> None:
    raise DatabaseError() from IntegrityError("unique violation", {}, Exception())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_exercise_given_integrity_error_will_raise_conflict(mock_db: AsyncMock) -> None:
    """create_exercise：併發 INSERT UNIQUE 衝突、且非 client_uuid race 時拋 ConflictError（M-12）。"""
    _stub_begin_nested(mock_db)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    exercise_repo.is_exercise_exists = AsyncMock(return_value=False)
    exercise_repo.create = AsyncMock(side_effect=_raise_db_unique_violation)
    svc = _svc(mock_db, exercise_repo)

    body = ExerciseCreate(name="深蹲", part="腿", exercise_type=None, description=None)
    with pytest.raises(ConflictError, match="重複建立"):
        await svc.create_exercise(1, body)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_exercise_given_ok_will_create_commit_return_read(mock_db: AsyncMock) -> None:
    """create_exercise：寫入 creator／公開／parent_id，並 commit。"""
    _stub_begin_nested(mock_db)
    mock_db.commit = AsyncMock()
    created = _exercise_row(id=20, name="硬舉", part="背")
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    exercise_repo.is_exercise_exists = AsyncMock(return_value=False)
    exercise_repo.create = AsyncMock(return_value=created)
    svc = _svc(mock_db, exercise_repo)

    body = ExerciseCreate(name="硬舉", part="背", exercise_type="槓鈴", description="測試")
    result = await svc.create_exercise(3, body)

    exercise_repo.create.assert_awaited_once()
    payload = exercise_repo.create.await_args[0][0]
    assert payload["creator_id"] == 3
    assert payload["last_editor_id"] == 3
    assert payload["is_public"] is True
    assert payload["parent_id"] is None
    assert payload["name"] == "硬舉"
    mock_db.commit.assert_awaited_once()
    assert result.id == 20


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_exercise_given_existing_client_uuid_will_short_circuit_without_create(
    mock_db: AsyncMock,
) -> None:
    """create_exercise：重送相同 client_uuid 時直接回傳既有資源，不重新檢查名稱重複、不呼叫 create。"""
    existing = _exercise_row(id=42, name="深蹲", part="腿")
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_user_and_client_uuid = AsyncMock(return_value=existing)
    svc = _svc(mock_db, exercise_repo)

    body = ExerciseCreate(name="深蹲", part="腿", exercise_type=None, description=None)
    result = await svc.create_exercise(1, body)

    assert result.id == 42
    exercise_repo.is_exercise_exists.assert_not_awaited()
    exercise_repo.create.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_exercise_given_client_uuid_race_will_return_existing(mock_db: AsyncMock) -> None:
    """create_exercise：INSERT 撞到 client_uuid 唯一約束（併發重送）時，回查到既有資源並回傳，不當成名稱重複。"""
    _stub_begin_nested(mock_db)
    client_uuid = uuid4()
    existing = _exercise_row(id=99, name="深蹲", part="腿")
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_user_and_client_uuid = AsyncMock(side_effect=[None, existing])
    exercise_repo.is_exercise_exists = AsyncMock(return_value=False)
    exercise_repo.create = AsyncMock(side_effect=_raise_db_unique_violation)
    svc = _svc(mock_db, exercise_repo)

    body = ExerciseCreate(name="深蹲", part="腿", exercise_type=None, description=None, client_uuid=client_uuid)
    result = await svc.create_exercise(1, body)

    assert result.id == 99
    assert exercise_repo.get_by_user_and_client_uuid.await_count == 2


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_exercise_given_no_effective_change_will_skip_commit(mock_db: AsyncMock) -> None:
    """update_exercise：欄位與現值相同時不呼叫 update、不 commit。"""
    mock_db.commit = AsyncMock()
    ex = _exercise_row(id=1, name="深蹲", part="腿")
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_read_by_id_for_update = AsyncMock(return_value=ex)
    exercise_repo.update = AsyncMock()
    svc = _svc(mock_db, exercise_repo)

    obj_in = ExerciseUpdate.model_validate({"name": "深蹲"})
    await svc.update_exercise(1, _token(1), obj_in)

    exercise_repo.update.assert_not_called()
    mock_db.commit.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_exercise_given_change_will_update_last_editor_and_commit(mock_db: AsyncMock) -> None:
    """update_exercise：有實際變更時帶入 last_editor_id、commit。"""
    mock_db.commit = AsyncMock()
    ex = _exercise_row(id=2, name="舊名", part="胸")
    updated = _exercise_row(id=2, name="新名", part="胸")
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_read_by_id = AsyncMock(return_value=ex)
    exercise_repo.is_exercise_exists = AsyncMock(return_value=False)
    exercise_repo.update = AsyncMock(return_value=updated)
    exercise_repo.get_read_by_id_fresh = AsyncMock(return_value=updated)
    svc = _svc(mock_db, exercise_repo)

    obj_in = ExerciseUpdate.model_validate({"name": "新名"})
    result = await svc.update_exercise(2, _token(8), obj_in)

    exercise_repo.update.assert_awaited_once_with(2, {"name": "新名", "last_editor_id": 8})
    mock_db.commit.assert_awaited_once()
    assert result.name == "新名"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_exercise_will_build_response_from_fresh_read_not_stale_scalar_refetch(
    mock_db: AsyncMock,
) -> None:
    """M-SP2-B05-02：PATCH回應必須用get_read_by_id_fresh（joinedload image_file）建DTO，
    不可沿用update()內部scalar-only refetch（noload image_file）誤顯示image_url:null。"""
    from app.features.file.models import FileResource

    ex = _exercise_row(id=2, name="舊名", part="胸")
    stale = _exercise_row(id=2, name="新名", part="胸")  # 模擬update()內部scalar-only refetch：無image_file
    fresh = _exercise_row(id=2, name="新名", part="胸")
    fresh.image_file_id = 9
    fresh.image_file = FileResource(id=9, user_id=1, url="https://example.com/exercise.png")

    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_read_by_id = AsyncMock(return_value=ex)
    exercise_repo.is_exercise_exists = AsyncMock(return_value=False)
    exercise_repo.update = AsyncMock(return_value=stale)
    exercise_repo.get_read_by_id_fresh = AsyncMock(return_value=fresh)
    svc = _svc(mock_db, exercise_repo)

    obj_in = ExerciseUpdate.model_validate({"name": "新名"})
    result = await svc.update_exercise(2, _token(8), obj_in)

    exercise_repo.get_read_by_id_fresh.assert_awaited_once_with(2)
    assert result.image_url == "https://example.com/exercise.png"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_exercise_given_duplicate_root_key_will_raise_conflict(mock_db: AsyncMock) -> None:
    """Wiki編輯仍以原creator scope檢查root name／part衝突。"""
    ex = _exercise_row(id=2, name="舊名", part="胸", creator_id=3)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_read_by_id_for_update = AsyncMock(return_value=ex)
    exercise_repo.is_exercise_exists = AsyncMock(return_value=True)
    svc = _svc(mock_db, exercise_repo)

    with pytest.raises(ConflictError, match="重複建立"):
        await svc.update_exercise(2, _token(8), ExerciseUpdate.model_validate({"name": "重複名"}))

    exercise_repo.is_exercise_exists.assert_awaited_once_with("重複名", "胸", exclude_id=2)
    exercise_repo.update.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_exercise_given_integrity_error_will_raise_conflict(mock_db: AsyncMock) -> None:
    """Fast check後的競態UNIQUE衝突仍穩定轉成409。"""
    ex = _exercise_row(id=2, name="舊名", part="胸", creator_id=3)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_read_by_id = AsyncMock(return_value=ex)
    exercise_repo.is_exercise_exists = AsyncMock(return_value=False)
    exercise_repo.update = AsyncMock(side_effect=_raise_db_unique_violation)
    svc = _svc(mock_db, exercise_repo)

    with pytest.raises(ConflictError, match="重複建立"):
        await svc.update_exercise(2, _token(8), ExerciseUpdate.model_validate({"name": "競態名"}))

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_exercise_given_missing_will_raise_not_found(mock_db: AsyncMock) -> None:
    """delete_exercise：動作不存在時拋 NotFoundError。"""
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update = AsyncMock(return_value=None)
    svc = _svc(mock_db, exercise_repo)

    with pytest.raises(NotFoundError, match="找不到該動作"):
        await svc.delete_exercise(5, _token(1))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_exercise_given_not_creator_nor_admin_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """delete_exercise：非建立者且非 admin 不可刪除。"""
    ex = _exercise_row(id=7, creator_id=2)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update = AsyncMock(return_value=ex)
    svc = _svc(mock_db, exercise_repo)

    with pytest.raises(AccessDeniedError, match="無權刪除"):
        await svc.delete_exercise(7, _token(9))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_exercise_given_has_dependencies_will_soft_delete(mock_db: AsyncMock) -> None:
    """delete_exercise：有訓練紀錄關聯時標記 ORM Model 為軟刪除；updated_at 也要明確前進供 PWA sync 游標使用。"""
    mock_db.commit = AsyncMock()
    original_updated_at = datetime(2020, 1, 1, tzinfo=UTC)
    ex = _exercise_row(id=11, creator_id=1, updated_at=original_updated_at)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update.return_value = ex
    exercise_repo.has_dependencies.return_value = True
    exercise_repo.delete = AsyncMock()
    svc = _svc(mock_db, exercise_repo)

    ok = await svc.delete_exercise(11, _token(1))

    assert ok is True
    assert ex.deleted_at is not None
    assert ex.updated_at > original_updated_at

    exercise_repo.has_dependencies.assert_awaited_once_with(11)
    exercise_repo.delete.assert_not_awaited()
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_exercise_given_no_dependencies_will_hard_delete(mock_db: AsyncMock) -> None:
    """delete_exercise：無關聯時實體刪除。"""
    mock_db.commit = AsyncMock()
    ex = _exercise_row(id=12, creator_id=1)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update = AsyncMock(return_value=ex)
    exercise_repo.has_dependencies = AsyncMock(return_value=False)
    exercise_repo.delete = AsyncMock(return_value=True)
    svc = _svc(mock_db, exercise_repo)

    ok = await svc.delete_exercise(12, _token(1))

    assert ok is True
    exercise_repo.delete.assert_awaited_once_with(12)
    exercise_repo.soft_delete.assert_not_called()
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_exercise_given_admin_and_other_public_root_with_no_deps_will_hard_delete(
    mock_db: AsyncMock,
) -> None:
    """delete_exercise：admin 可實體刪除他人的 Public root（無關聯時）。"""
    mock_db.commit = AsyncMock()
    ex = _exercise_row(id=13, creator_id=2, is_public=True, parent_id=None)

    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update.return_value = ex
    exercise_repo.has_dependencies.return_value = False
    exercise_repo.delete.return_value = True

    svc = _svc(mock_db, exercise_repo)

    ok = await svc.delete_exercise(13, _token(99, admin=True))

    assert ok is True
    exercise_repo.delete.assert_awaited_once_with(13)
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_exercise_given_admin_and_other_public_root_with_deps_will_soft_delete(
    mock_db: AsyncMock,
) -> None:
    """delete_exercise：admin 可軟刪除他人的 Public root（有關聯時）。"""
    mock_db.commit = AsyncMock()
    ex = _exercise_row(id=14, creator_id=2, is_public=True, parent_id=None)

    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update.return_value = ex
    exercise_repo.has_dependencies.return_value = True

    svc = _svc(mock_db, exercise_repo)

    ok = await svc.delete_exercise(14, _token(99, admin=True))

    assert ok is True
    assert ex.deleted_at is not None
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_exercise_given_user_and_other_public_root_will_raise_access_denied(
    mock_db: AsyncMock,
) -> None:
    """delete_exercise：一般 User 不可刪除他人的 Public root。"""
    ex = _exercise_row(id=15, creator_id=2, is_public=True, parent_id=None)

    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update.return_value = ex

    svc = _svc(mock_db, exercise_repo)

    with pytest.raises(AccessDeniedError, match="您無權刪除此動作"):
        await svc.delete_exercise(15, _token(3))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_exercise_given_admin_and_other_private_exercise_will_raise_access_denied(
    mock_db: AsyncMock,
) -> None:
    """delete_exercise：admin 不可刪除他人的 Private Exercise (非 Public root)。"""
    ex = _exercise_row(id=16, creator_id=2, is_public=False, parent_id=None)

    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update.return_value = ex

    svc = _svc(mock_db, exercise_repo)

    with pytest.raises(AccessDeniedError, match="您無權刪除此動作"):
        await svc.delete_exercise(16, _token(99, admin=True))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_exercise_given_has_dependencies_will_mark_deleted_at_and_commit(
    mock_db: AsyncMock,
) -> None:
    ex = _exercise_row(id=14, creator_id=1)

    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update.return_value = ex
    exercise_repo.has_dependencies.return_value = True

    svc = _svc(mock_db, exercise_repo)

    await svc.delete_exercise(14, _token(1))

    assert ex.deleted_at is not None
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_exercise_given_hard_delete_returns_false_will_raise_not_found(mock_db: AsyncMock) -> None:
    """delete_exercise：競態導致實體刪除零筆時不得 commit。"""
    ex = _exercise_row(id=15, creator_id=1)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update = AsyncMock(return_value=ex)
    exercise_repo.has_dependencies = AsyncMock(return_value=False)
    exercise_repo.delete = AsyncMock(return_value=False)
    svc = _svc(mock_db, exercise_repo)

    with pytest.raises(NotFoundError, match="找不到該動作"):
        await svc.delete_exercise(15, _token(1))

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_exercise_given_fk_fallback_returns_false_will_raise_not_found(mock_db: AsyncMock) -> None:
    """delete_exercise：FK fallback 軟刪除零筆時不得 commit。"""
    ex = _exercise_row(id=16, creator_id=1)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update = AsyncMock(return_value=ex)
    exercise_repo.has_dependencies = AsyncMock(return_value=False)
    exercise_repo.delete = AsyncMock(side_effect=_raise_db_unique_violation)
    exercise_repo.soft_delete = AsyncMock(return_value=False)
    svc = _svc(mock_db, exercise_repo)

    with pytest.raises(NotFoundError, match="找不到該動作"):
        await svc.delete_exercise(16, _token(1))

    mock_db.rollback.assert_awaited_once()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_exercise_given_repo_returns_none_will_raise_not_found(mock_db: AsyncMock) -> None:
    """update_exercise：更新後fresh refetch回傳 None（並行軟刪除競態）時應拋 NotFoundError。"""
    ex = _exercise_row(id=7, creator_id=1)
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_read_by_id = AsyncMock(return_value=ex)
    exercise_repo.is_exercise_exists = AsyncMock(return_value=False)
    exercise_repo.update = AsyncMock(return_value=None)
    exercise_repo.get_read_by_id_fresh = AsyncMock(return_value=None)  # 模擬競態：更新後查不到
    svc = _svc(mock_db, exercise_repo)

    data = ExerciseUpdate.model_validate({"name": "新名稱"})
    with pytest.raises(NotFoundError, match="找不到該動作"):
        await svc.update_exercise(7, _token(1), data)
