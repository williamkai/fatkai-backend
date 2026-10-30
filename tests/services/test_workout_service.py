# tests/services/test_workout_service.py
"""WorkoutService 單元測試（Repository 以 mock、ORM 以 SimpleNamespace 模擬）。"""

from datetime import UTC, date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import BusinessError, ConflictError, DatabaseError, NotFoundError
from app.features.fitness.repositories import (
    ExerciseRepository,
    WorkoutSessionRepository,
    WorkoutSetRepository,
)
from app.features.fitness.schemas.workout_schema import WorkoutSearchParams, WorkoutSessionCreate, WorkoutSessionUpdate
from app.features.fitness.services import WorkoutService
from app.shared.types import PaginationResult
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


def _session_read_ns(
    *,
    session_id: int = 1,
    user_id: int = 1,
    title: str | None = "腿日",
    sets: list | None = None,
) -> SimpleNamespace:
    """可供 WorkoutSessionRead.model_validate 使用的假場次（含 sets）。"""
    t = datetime(2026, 1, 10, 10, 0, 0, tzinfo=UTC)
    return SimpleNamespace(
        id=session_id,
        user_id=user_id,
        title=title,
        note=None,
        start_time=t,
        end_time=None,
        total_volume=100.0,
        duration_minutes=45,
        sets=sets if sets is not None else [],
        client_uuid=uuid4(),
        updated_at=t,
    )


def _raise_db_unique_violation(*_args: object, **_kwargs: object) -> None:
    raise DatabaseError() from IntegrityError("unique violation", {}, Exception())


def _svc(
    mock_db: AsyncMock,
    *,
    workout_session_repo: AsyncMock | None = None,
    workout_set_repo: AsyncMock | None = None,
    exercise_repo: AsyncMock | None = None,
) -> WorkoutService:
    stub_begin_nested(mock_db)
    return WorkoutService(
        mock_db,
        workout_session_repo or AsyncMock(spec=WorkoutSessionRepository),
        workout_set_repo or AsyncMock(spec=WorkoutSetRepository),
        exercise_repo or AsyncMock(spec=ExerciseRepository),
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_session_given_no_record_will_raise_not_found(mock_db: AsyncMock) -> None:
    """get_session：get_session_with_details 無資料時拋 NotFoundError。"""
    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.get_session_with_details = AsyncMock(return_value=None)
    svc = _svc(mock_db, workout_session_repo=workout_session_repo)

    with pytest.raises(NotFoundError, match="找不到該訓練紀錄"):
        await svc.get_session(1, user_id=1)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_session_given_ok_will_return_read(mock_db: AsyncMock) -> None:
    """get_session：有資料時回傳 WorkoutSessionRead。"""
    detail = _session_read_ns()
    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.get_session_with_details = AsyncMock(return_value=detail)
    svc = _svc(mock_db, workout_session_repo=workout_session_repo)

    out = await svc.get_session(1, user_id=1)
    assert out.id == 1
    assert out.title == "腿日"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_session_given_sets_will_fork_commit_and_return_read(mock_db: AsyncMock) -> None:
    """create_session：建立場次與組數、Fork 動作、commit 後再取詳情。"""
    orig = _exercise_ns(id=5, is_public=True, creator_id=2)
    forked = _exercise_ns(id=50, is_public=False, creator_id=7)

    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    new_sess = SimpleNamespace(id=1, user_id=7)
    workout_session_repo.create = AsyncMock(return_value=new_sess)
    final_detail = _session_read_ns(session_id=1, user_id=7)
    workout_session_repo.get_session_with_details = AsyncMock(return_value=final_detail)

    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update = AsyncMock(return_value=orig)
    exercise_repo.get_forked_item_for_update = AsyncMock(return_value=None)
    exercise_repo.create = AsyncMock(return_value=forked)

    workout_set_repo = AsyncMock(spec=WorkoutSetRepository)

    svc = _svc(
        mock_db,
        workout_session_repo=workout_session_repo,
        workout_set_repo=workout_set_repo,
        exercise_repo=exercise_repo,
    )

    start = datetime(2026, 2, 1, 9, 0, 0, tzinfo=UTC)
    body = WorkoutSessionCreate.model_validate(
        {
            "title": "胸",
            "note": None,
            "start_time": start,
            "end_time": None,
            "sets": [{"exercise_id": 5, "reps": 10, "weight": 60.0}],
        }
    )
    out = await svc.create_session(7, body)

    exercise_repo.create.assert_awaited_once()
    workout_set_repo.create.assert_awaited_once()
    mock_db.commit.assert_awaited_once()
    assert out.id == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_session_given_private_own_exercise_will_not_fork_new(mock_db: AsyncMock) -> None:
    """create_session：動作為本人私有時直接使用原動作，不呼叫 exercise_repo.create。"""
    mine = _exercise_ns(id=3, is_public=False, creator_id=7)

    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    workout_session_repo.create = AsyncMock(return_value=SimpleNamespace(id=2, user_id=7))
    workout_session_repo.get_session_with_details = AsyncMock(return_value=_session_read_ns(session_id=2, user_id=7))

    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update = AsyncMock(return_value=mine)

    workout_set_repo = AsyncMock(spec=WorkoutSetRepository)
    svc = _svc(
        mock_db,
        workout_session_repo=workout_session_repo,
        workout_set_repo=workout_set_repo,
        exercise_repo=exercise_repo,
    )

    body = WorkoutSessionCreate.model_validate(
        {
            "title": "拉",
            "note": None,
            "start_time": datetime(2026, 2, 2, 9, 0, 0, tzinfo=UTC),
            "end_time": None,
            "sets": [{"exercise_id": 3, "reps": 8, "weight": 40.0}],
        }
    )
    await svc.create_session(7, body)

    exercise_repo.get_forked_item_for_update.assert_not_awaited()
    exercise_repo.create.assert_not_awaited()
    call_kw = workout_set_repo.create.await_args[0][0]
    assert call_kw["exercise_id"] == 3


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_session_given_existing_fork_will_reuse_fork(mock_db: AsyncMock) -> None:
    """create_session：已存在 fork 時直接沿用，不再次 create。"""
    public = _exercise_ns(id=4, is_public=True)
    forked = _exercise_ns(id=40, is_public=False, creator_id=7)

    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    workout_session_repo.create = AsyncMock(return_value=SimpleNamespace(id=3, user_id=7))
    workout_session_repo.get_session_with_details = AsyncMock(return_value=_session_read_ns(session_id=3, user_id=7))

    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update = AsyncMock(return_value=public)
    exercise_repo.get_forked_item_for_update = AsyncMock(return_value=forked)

    workout_set_repo = AsyncMock(spec=WorkoutSetRepository)
    svc = _svc(
        mock_db,
        workout_session_repo=workout_session_repo,
        workout_set_repo=workout_set_repo,
        exercise_repo=exercise_repo,
    )

    body = WorkoutSessionCreate.model_validate(
        {
            "title": "肩",
            "note": None,
            "start_time": datetime(2026, 2, 3, 9, 0, 0, tzinfo=UTC),
            "end_time": None,
            "sets": [{"exercise_id": 4, "reps": 12, "weight": 20.0}],
        }
    )
    await svc.create_session(7, body)

    exercise_repo.create.assert_not_awaited()
    assert workout_set_repo.create.await_args[0][0]["exercise_id"] == 40


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_session_given_exercise_missing_will_raise_not_found(mock_db: AsyncMock) -> None:
    """create_session：動作 ID 不存在時拋 NotFoundError。"""
    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    workout_session_repo.create = AsyncMock(return_value=SimpleNamespace(id=9, user_id=1))

    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update = AsyncMock(return_value=None)

    svc = _svc(mock_db, workout_session_repo=workout_session_repo, exercise_repo=exercise_repo)

    body = WorkoutSessionCreate.model_validate(
        {
            "title": "x",
            "note": None,
            "start_time": datetime(2026, 3, 1, 8, 0, 0, tzinfo=UTC),
            "end_time": None,
            "sets": [{"exercise_id": 999, "reps": 5, "weight": 0.0}],
        }
    )
    with pytest.raises(NotFoundError, match="找不到該動作"):
        await svc.create_session(1, body)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_session_given_final_fetch_none_will_raise_not_found(mock_db: AsyncMock) -> None:
    """create_session：建立後 get_session_with_details 仍為 None 時拋 NotFoundError。"""
    ex = _exercise_ns(id=1, is_public=False, creator_id=7)
    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    workout_session_repo.create = AsyncMock(return_value=SimpleNamespace(id=10, user_id=7))
    workout_session_repo.get_session_with_details = AsyncMock(return_value=None)

    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update = AsyncMock(return_value=ex)

    svc = _svc(mock_db, workout_session_repo=workout_session_repo, exercise_repo=exercise_repo)

    body = WorkoutSessionCreate.model_validate(
        {
            "title": "y",
            "note": None,
            "start_time": datetime(2026, 4, 1, 8, 0, 0, tzinfo=UTC),
            "end_time": None,
            "sets": [{"exercise_id": 1, "reps": 5, "weight": 10.0}],
        }
    )
    with pytest.raises(NotFoundError, match="找不到該健身紀錄"):
        await svc.create_session(7, body)

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_session_given_existing_client_uuid_will_short_circuit_without_sets_loop(
    mock_db: AsyncMock,
) -> None:
    """create_session：重送相同 client_uuid 時直接回傳既有場次，不重跑 sets 的 Fork+建立迴圈。"""
    existing_session = SimpleNamespace(id=5, user_id=7)
    existing_detail = _session_read_ns(session_id=5, user_id=7)

    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.get_by_user_and_client_uuid = AsyncMock(return_value=existing_session)
    workout_session_repo.get_session_with_details = AsyncMock(return_value=existing_detail)

    exercise_repo = AsyncMock(spec=ExerciseRepository)
    workout_set_repo = AsyncMock(spec=WorkoutSetRepository)

    svc = _svc(
        mock_db,
        workout_session_repo=workout_session_repo,
        workout_set_repo=workout_set_repo,
        exercise_repo=exercise_repo,
    )

    body = WorkoutSessionCreate.model_validate(
        {
            "title": "腿",
            "note": None,
            "start_time": datetime(2026, 5, 1, 9, 0, 0, tzinfo=UTC),
            "end_time": None,
            "sets": [{"exercise_id": 1, "reps": 10, "weight": 50.0}],
        }
    )
    out = await svc.create_session(7, body)

    assert out.id == 5
    workout_session_repo.create.assert_not_awaited()
    exercise_repo.get_by_id_for_update.assert_not_awaited()
    workout_set_repo.create.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_session_given_client_uuid_race_will_return_existing(mock_db: AsyncMock) -> None:
    """create_session：INSERT 撞到 client_uuid 唯一約束（併發重送）時，回查到既有場次並回傳。"""
    existing_session = SimpleNamespace(id=6, user_id=7)
    existing_detail = _session_read_ns(session_id=6, user_id=7)

    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.get_by_user_and_client_uuid = AsyncMock(side_effect=[None, existing_session])
    workout_session_repo.create = AsyncMock(side_effect=_raise_db_unique_violation)
    workout_session_repo.get_session_with_details = AsyncMock(return_value=existing_detail)

    svc = _svc(mock_db, workout_session_repo=workout_session_repo)

    body = WorkoutSessionCreate.model_validate(
        {
            "title": "腿",
            "note": None,
            "start_time": datetime(2026, 5, 2, 9, 0, 0, tzinfo=UTC),
            "end_time": None,
            "sets": [],
        }
    )
    out = await svc.create_session(7, body)

    assert out.id == 6
    assert workout_session_repo.get_by_user_and_client_uuid.await_count == 2


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_sessions_given_repo_page_will_map_to_page_data(mock_db: AsyncMock) -> None:
    """search_sessions：將 Repository 分頁結果轉成 PageData[WorkoutSessionRead]。"""
    row = _session_read_ns(session_id=5)
    page = PaginationResult(items=[row], total=1, page=1, per_page=20, total_pages=1)
    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.search_user_sessions = AsyncMock(return_value=page)
    svc = _svc(mock_db, workout_session_repo=workout_session_repo)

    params = WorkoutSearchParams.model_validate(
        {"keyword": "腿", "start_date": date(2026, 1, 1), "end_date": date(2026, 1, 31), "page": 1, "per_page": 20}
    )
    result = await svc.search_sessions(3, params)

    workout_session_repo.search_user_sessions.assert_awaited_once_with(
        user_id=3,
        page=1,
        per_page=20,
        start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 31),
        keyword="腿",
    )
    assert result.items[0].id == 5


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_session_given_missing_will_raise_not_found(mock_db: AsyncMock) -> None:
    """update_session：場次不存在時拋 NotFoundError。"""
    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.get_session_with_details_for_update = AsyncMock(return_value=None)
    svc = _svc(mock_db, workout_session_repo=workout_session_repo)

    obj_in = WorkoutSessionUpdate.model_validate({"title": "改"})
    with pytest.raises(NotFoundError, match="找不到該訓練紀錄"):
        await svc.update_session(1, 1, obj_in)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_session_given_title_only_will_update_instance(mock_db: AsyncMock) -> None:
    """update_session：僅更新標題時呼叫 update_instance 與 commit。"""
    session_obj = _session_read_ns(session_id=1)
    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.get_session_with_details_for_update = AsyncMock(return_value=session_obj)
    updated = _session_read_ns(session_id=1, title="新標")
    workout_session_repo.get_session_with_details = AsyncMock(return_value=updated)

    svc = _svc(mock_db, workout_session_repo=workout_session_repo)

    obj_in = WorkoutSessionUpdate.model_validate({"title": "新標"})
    out = await svc.update_session(1, 1, obj_in)

    workout_session_repo.update_instance.assert_awaited_once_with(session_obj, {"title": "新標"})
    mock_db.commit.assert_awaited_once()
    assert out.title == "新標"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_session_given_end_before_persisted_start_will_reject_before_write(mock_db: AsyncMock) -> None:
    """update_session：只改end也必須與locked start合併驗證。"""
    session_obj = _session_read_ns(session_id=2)
    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.get_session_with_details_for_update = AsyncMock(return_value=session_obj)
    svc = _svc(mock_db, workout_session_repo=workout_session_repo)

    obj_in = WorkoutSessionUpdate.model_validate({"end_time": "2026-01-10T09:59:59Z"})
    with pytest.raises(BusinessError, match="結束時間不可早於開始時間"):
        await svc.update_session(2, 1, obj_in)

    workout_session_repo.update_instance.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_session_given_start_after_persisted_end_will_reject_before_write(mock_db: AsyncMock) -> None:
    """update_session：只改start也必須與locked end合併驗證。"""
    session_obj = _session_read_ns(session_id=3)
    session_obj.end_time = datetime(2026, 1, 10, 11, 0, 0, tzinfo=UTC)
    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.get_session_with_details_for_update = AsyncMock(return_value=session_obj)
    svc = _svc(mock_db, workout_session_repo=workout_session_repo)

    obj_in = WorkoutSessionUpdate.model_validate({"start_time": "2026-01-10T11:00:01Z"})
    with pytest.raises(BusinessError, match="結束時間不可早於開始時間"):
        await svc.update_session(3, 1, obj_in)

    workout_session_repo.update_instance.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_session_given_sets_will_delete_and_recreate(mock_db: AsyncMock) -> None:
    """update_session：提供 sets 時先 delete_by_session_id 再依序 create（含 Fork）。"""
    session_obj = _session_read_ns(session_id=8)
    ex = _exercise_ns(id=2, is_public=False, creator_id=1)
    final = _session_read_ns(session_id=8)

    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.get_session_with_details_for_update = AsyncMock(return_value=session_obj)
    workout_session_repo.get_session_with_details = AsyncMock(return_value=final)

    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update = AsyncMock(return_value=ex)

    workout_set_repo = AsyncMock(spec=WorkoutSetRepository)

    svc = _svc(
        mock_db,
        workout_session_repo=workout_session_repo,
        workout_set_repo=workout_set_repo,
        exercise_repo=exercise_repo,
    )

    obj_in = WorkoutSessionUpdate.model_validate(
        {
            "sets": [
                {"exercise_id": 2, "reps": 10, "weight": 50.0},
            ]
        }
    )
    await svc.update_session(8, 1, obj_in)

    workout_set_repo.delete_by_session_id.assert_awaited_once_with(8)
    assert workout_set_repo.create.await_count == 1
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_session_given_only_sets_will_still_bump_updated_at(mock_db: AsyncMock) -> None:
    """update_session：只改 sets、沒有任何 session 純量欄位變動時，仍要顯式推進 updated_at（供未來 sync 游標使用）。"""
    session_obj = _session_read_ns(session_id=9)
    ex = _exercise_ns(id=2, is_public=False, creator_id=1)
    final = _session_read_ns(session_id=9)

    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.get_session_with_details_for_update = AsyncMock(return_value=session_obj)
    workout_session_repo.get_session_with_details = AsyncMock(return_value=final)

    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update = AsyncMock(return_value=ex)

    workout_set_repo = AsyncMock(spec=WorkoutSetRepository)

    svc = _svc(
        mock_db,
        workout_session_repo=workout_session_repo,
        workout_set_repo=workout_set_repo,
        exercise_repo=exercise_repo,
    )

    obj_in = WorkoutSessionUpdate.model_validate({"sets": [{"exercise_id": 2, "reps": 10, "weight": 50.0}]})
    await svc.update_session(9, 1, obj_in)

    workout_session_repo.update_instance.assert_awaited_once()
    call_args = workout_session_repo.update_instance.await_args[0]
    assert call_args[0] is session_obj
    assert set(call_args[1].keys()) == {"updated_at"}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_session_given_no_fields_and_no_sets_will_not_touch_updated_at(mock_db: AsyncMock) -> None:
    """update_session：完全沒有欄位變動時不應該無謂呼叫 update_instance。"""
    session_obj = _session_read_ns(session_id=10)
    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.get_session_with_details_for_update = AsyncMock(return_value=session_obj)
    workout_session_repo.get_session_with_details = AsyncMock(return_value=_session_read_ns(session_id=10))
    svc = _svc(mock_db, workout_session_repo=workout_session_repo)

    obj_in = WorkoutSessionUpdate.model_validate({})
    await svc.update_session(10, 1, obj_in)

    workout_session_repo.update_instance.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_session_given_refetch_none_will_raise_not_found(mock_db: AsyncMock) -> None:
    """update_session：更新後再次取得詳情為 None 時拋 NotFoundError。"""
    session_obj = _session_read_ns(session_id=1)
    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.get_session_with_details_for_update = AsyncMock(return_value=session_obj)
    workout_session_repo.get_session_with_details = AsyncMock(return_value=None)

    svc = _svc(mock_db, workout_session_repo=workout_session_repo)

    obj_in = WorkoutSessionUpdate.model_validate({"note": "心得"})
    with pytest.raises(NotFoundError, match="更新後無法獲取紀錄"):
        await svc.update_session(1, 1, obj_in)

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_session_given_missing_will_raise_not_found(mock_db: AsyncMock) -> None:
    """delete_session：場次不存在時拋 NotFoundError。"""
    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.get_session_with_details = AsyncMock(return_value=None)
    svc = _svc(mock_db, workout_session_repo=workout_session_repo)

    with pytest.raises(NotFoundError, match="找不到該訓練紀錄"):
        await svc.delete_session(99, 1)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_session_given_ok_will_delete_and_commit(mock_db: AsyncMock) -> None:
    """delete_session：呼叫 delete 與 commit。"""
    session_obj = _session_read_ns(session_id=12)
    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.get_session_with_details = AsyncMock(return_value=session_obj)
    workout_session_repo.soft_delete = AsyncMock(return_value=True)
    workout_set_repo = AsyncMock(spec=WorkoutSetRepository)

    svc = _svc(mock_db, workout_session_repo=workout_session_repo, workout_set_repo=workout_set_repo)

    ok = await svc.delete_session(12, 1)

    assert ok is True
    workout_session_repo.soft_delete.assert_awaited_once_with(12)
    workout_set_repo.soft_delete_by_session_id.assert_awaited_once_with(12)
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_session_given_repo_returns_false_will_raise_not_found(mock_db: AsyncMock) -> None:
    """delete_session：刪除目標在競態中消失時不得 commit。"""
    session_obj = _session_read_ns(session_id=13)
    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.get_session_with_details = AsyncMock(return_value=session_obj)
    workout_session_repo.soft_delete = AsyncMock(return_value=False)
    svc = _svc(mock_db, workout_session_repo=workout_session_repo)

    with pytest.raises(NotFoundError, match="找不到該訓練紀錄"):
        await svc.delete_session(13, 1)

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fork_exercises_in_lock_order_given_unordered_duplicate_sets_will_fork_each_id_once_ascending(
    mock_db: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """不同請求以相反順序引用 [A, B] 與 [B, A] 時，fork（鎖 Public 動作列）一律依遞增 id，避免死結。"""
    forked_order: list[int] = []

    async def _fake_fork(_session: object, _repo: object, exercise_id: int, _user_id: int) -> SimpleNamespace:
        forked_order.append(exercise_id)
        return SimpleNamespace(id=exercise_id + 100)

    monkeypatch.setattr("app.features.fitness.services.workout_service.fork_exercise", _fake_fork)
    svc = _svc(mock_db)
    sets = [SimpleNamespace(exercise_id=exercise_id) for exercise_id in (7, 3, 7, 5)]

    result = await svc._fork_exercises_in_lock_order(1, sets)  # type: ignore[arg-type]

    assert forked_order == [3, 5, 7]
    assert {key: value.id for key, value in result.items()} == {3: 103, 5: 105, 7: 107}


class _ConstraintOrigError(Exception):
    """模擬 driver 例外：safe_constraint_name 由 orig.constraint_name 取得違反的索引名稱。"""

    def __init__(self, constraint_name: str) -> None:
        super().__init__("unique violation")
        self.constraint_name = constraint_name


def _raise_set_integrity(constraint_name: str) -> AsyncMock:
    def _raiser(*_args: object, **_kwargs: object) -> None:
        raise DatabaseError() from IntegrityError("insert", {}, _ConstraintOrigError(constraint_name))

    return AsyncMock(side_effect=_raiser)


def _create_body_with_one_set() -> WorkoutSessionCreate:
    return WorkoutSessionCreate.model_validate(
        {
            "start_time": datetime(2026, 5, 3, 9, 0, 0, tzinfo=UTC),
            "sets": [{"exercise_id": 2, "reps": 10, "weight": 50.0}],
        }
    )


def _svc_for_set_write(mock_db: AsyncMock, workout_set_repo: AsyncMock) -> tuple[WorkoutService, AsyncMock]:
    workout_session_repo = AsyncMock(spec=WorkoutSessionRepository)
    workout_session_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    workout_session_repo.create = AsyncMock(return_value=SimpleNamespace(id=9))
    workout_session_repo.get_session_with_details_for_update = AsyncMock(return_value=_session_read_ns(session_id=9))
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.get_by_id_for_update = AsyncMock(return_value=_exercise_ns(id=2, is_public=False, creator_id=1))
    svc = _svc(
        mock_db,
        workout_session_repo=workout_session_repo,
        workout_set_repo=workout_set_repo,
        exercise_repo=exercise_repo,
    )
    return svc, workout_session_repo


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_session_given_set_client_uuid_unique_violation_will_raise_conflict_without_commit(
    mock_db: AsyncMock,
) -> None:
    workout_set_repo = AsyncMock(spec=WorkoutSetRepository)
    workout_set_repo.create = _raise_set_integrity("ix_workout_sets_client_uuid")
    svc, _ = _svc_for_set_write(mock_db, workout_set_repo)

    with pytest.raises(ConflictError, match="組數的用戶端識別碼衝突"):
        await svc.create_session(1, _create_body_with_one_set())

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_session_given_other_set_integrity_error_will_not_translate_to_conflict(
    mock_db: AsyncMock,
) -> None:
    workout_set_repo = AsyncMock(spec=WorkoutSetRepository)
    workout_set_repo.create = _raise_set_integrity("fk_workout_sets_exercise_id_exercises")
    svc, _ = _svc_for_set_write(mock_db, workout_set_repo)

    with pytest.raises(DatabaseError):
        await svc.create_session(1, _create_body_with_one_set())

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_session_given_set_client_uuid_unique_violation_will_raise_conflict_without_commit(
    mock_db: AsyncMock,
) -> None:
    workout_set_repo = AsyncMock(spec=WorkoutSetRepository)
    workout_set_repo.create = _raise_set_integrity("ix_workout_sets_client_uuid")
    svc, _ = _svc_for_set_write(mock_db, workout_set_repo)
    obj_in = WorkoutSessionUpdate.model_validate({"sets": [{"exercise_id": 2, "reps": 5}]})

    with pytest.raises(ConflictError, match="組數的用戶端識別碼衝突"):
        await svc.update_session(9, 1, obj_in)

    mock_db.commit.assert_not_awaited()
