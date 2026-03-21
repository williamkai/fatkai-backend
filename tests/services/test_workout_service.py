# tests/services/test_workout_service.py
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.core.exceptions.types import NotFoundError
from app.models import Exercise, User, UserRole, WorkoutSession, WorkoutSet
from app.schemas.workout_schema import WorkoutSessionCreate, WorkoutSessionUpdate, WorkoutSetCreate
from app.services.exercise_service import ExerciseService
from app.services.workout_service import WorkoutService

# ──────────────────────────────────────────────
#  Helpers
# ──────────────────────────────────────────────


def make_user(*, id: int = 1) -> User:
    role = UserRole(id=1, name="user", display_name="一般會員", is_default=True, permissions=[])
    user = User(
        id=id,
        user_uuid=str(uuid4()),
        email=f"user{id}@example.com",
        username=f"user{id}",
        password_hash="hashed",
        is_active=True,
        role_id=1,
    )
    user.role = role
    user.profile = None
    user.module_access = []
    return user


def make_exercise(*, id: int = 1, creator_id: int = 1, is_public: bool = False) -> Exercise:
    ex = Exercise(
        id=id,
        name="槓鈴臥推",
        part="胸",
        exercise_type="槓鈴",
        creator_id=creator_id,
        last_editor_id=creator_id,
        is_public=is_public,
        parent_id=None,
    )
    ex.deleted_at = None
    return ex


def make_session(*, id: int = 1, user_id: int = 1) -> WorkoutSession:
    session = WorkoutSession(
        id=id,
        user_id=user_id,
        title="胸背超級組",
        note=None,
        start_time=datetime(2026, 3, 20, 9, 0, tzinfo=UTC),
        end_time=datetime(2026, 3, 20, 10, 30, tzinfo=UTC),
    )
    session.sets = []
    return session


def make_set(*, id: int = 1, session_id: int = 1, exercise_id: int = 1) -> WorkoutSet:
    return WorkoutSet(
        id=id,
        session_id=session_id,
        exercise_id=exercise_id,
        set_order=1,
        weight=80.0,
        reps=8,
    )


def make_session_create(
    *,
    exercise_ids: list[int] | None = None,
    include_sets: bool = True,
) -> WorkoutSessionCreate:
    sets = []
    if include_sets:
        for ex_id in exercise_ids or [1, 2]:
            sets.append(WorkoutSetCreate(exercise_id=ex_id, reps=8, weight=80.0, set_order=1))
    return WorkoutSessionCreate(
        title="胸背超級組",
        start_time=datetime(2026, 3, 20, 9, 0, tzinfo=UTC),
        sets=sets,
    )


# ──────────────────────────────────────────────
#  Fixtures
# ──────────────────────────────────────────────


@pytest.fixture
def mock_session_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def mock_set_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def mock_exercise_service() -> AsyncMock:
    return AsyncMock(spec=ExerciseService)


@pytest.fixture
def service(
    mock_db: AsyncMock,
    mock_session_repo: AsyncMock,
    mock_set_repo: AsyncMock,
    mock_exercise_service: AsyncMock,
) -> WorkoutService:
    return WorkoutService(
        db=mock_db,
        session_repo=mock_session_repo,
        set_repo=mock_set_repo,
        exercise_service=mock_exercise_service,
    )


# ──────────────────────────────────────────────
#  create_session
# ──────────────────────────────────────────────


class TestCreateSession:
    """WorkoutService.create_session — 建立訓練場次"""

    async def test_creates_session_and_forks_each_exercise(
        self,
        service: WorkoutService,
        mock_session_repo: AsyncMock,
        mock_set_repo: AsyncMock,
        mock_exercise_service: AsyncMock,
    ) -> None:
        """每個 set 的動作都應各自執行 fork，並綁定 fork 後的 exercise_id"""
        user = make_user(id=1)
        new_session = make_session(id=10, user_id=1)
        forked_ex1 = make_exercise(id=101)
        forked_ex2 = make_exercise(id=102)

        mock_session_repo.create.return_value = new_session
        mock_exercise_service.fork_exercise.side_effect = [forked_ex1, forked_ex2]
        mock_session_repo.get_session_with_details.return_value = new_session

        await service.create_session(user, make_session_create(exercise_ids=[1, 2]))

        # fork 應被呼叫兩次（每個 set 各一次）
        assert mock_exercise_service.fork_exercise.call_count == 2
        mock_exercise_service.fork_exercise.assert_any_call(1, user)
        mock_exercise_service.fork_exercise.assert_any_call(2, user)

    async def test_sets_are_bound_to_forked_exercise_ids(
        self,
        service: WorkoutService,
        mock_session_repo: AsyncMock,
        mock_set_repo: AsyncMock,
        mock_exercise_service: AsyncMock,
    ) -> None:
        """建立的 set 應綁定 fork 後的 exercise_id，而非原始 ID"""
        user = make_user(id=1)
        new_session = make_session(id=10)
        forked_ex = make_exercise(id=999)  # fork 後 ID 不同

        mock_session_repo.create.return_value = new_session
        mock_exercise_service.fork_exercise.return_value = forked_ex
        mock_session_repo.get_session_with_details.return_value = new_session

        await service.create_session(user, make_session_create(exercise_ids=[1]))

        set_data = mock_set_repo.create.call_args[0][0]
        assert set_data["exercise_id"] == 999  # 應是 forked ID
        assert set_data["session_id"] == new_session.id

    async def test_session_data_excludes_sets_field(
        self,
        service: WorkoutService,
        mock_session_repo: AsyncMock,
        mock_set_repo: AsyncMock,
        mock_exercise_service: AsyncMock,
    ) -> None:
        """建立 session 主表時，不應把 sets 欄位傳給 repo"""
        user = make_user()
        new_session = make_session(id=1)
        mock_session_repo.create.return_value = new_session
        mock_exercise_service.fork_exercise.return_value = make_exercise()
        mock_session_repo.get_session_with_details.return_value = new_session

        await service.create_session(user, make_session_create(exercise_ids=[1]))

        session_data = mock_session_repo.create.call_args[0][0]
        assert "sets" not in session_data
        assert session_data["user_id"] == user.id

    async def test_creates_session_with_no_sets(
        self,
        service: WorkoutService,
        mock_session_repo: AsyncMock,
        mock_set_repo: AsyncMock,
        mock_exercise_service: AsyncMock,
    ) -> None:
        """sets 為空列表時應正常建立 session，不呼叫 fork"""
        user = make_user()
        new_session = make_session(id=1)
        mock_session_repo.create.return_value = new_session
        mock_session_repo.get_session_with_details.return_value = new_session

        await service.create_session(user, make_session_create(include_sets=False))

        mock_exercise_service.fork_exercise.assert_not_called()
        mock_set_repo.create.assert_not_called()

    async def test_returns_session_with_full_details(
        self,
        service: WorkoutService,
        mock_session_repo: AsyncMock,
        mock_set_repo: AsyncMock,
        mock_exercise_service: AsyncMock,
    ) -> None:
        """最終應回傳含組數詳情的完整 session（呼叫 get_session_with_details）"""
        user = make_user(id=1)
        new_session = make_session(id=10)
        full_session = make_session(id=10)
        full_session.sets = [make_set(session_id=10)]

        mock_session_repo.create.return_value = new_session
        mock_exercise_service.fork_exercise.return_value = make_exercise()
        mock_session_repo.get_session_with_details.return_value = full_session

        result = await service.create_session(user, make_session_create(exercise_ids=[1]))

        assert result is full_session
        mock_session_repo.get_session_with_details.assert_called_once_with(new_session.id, user.id)


# ──────────────────────────────────────────────
#  get_session
# ──────────────────────────────────────────────


class TestGetSession:
    """WorkoutService.get_session — 查詢單一訓練場次"""

    async def test_returns_session_when_found(
        self,
        service: WorkoutService,
        mock_session_repo: AsyncMock,
    ) -> None:
        session = make_session(id=1, user_id=1)
        mock_session_repo.get_session_with_details.return_value = session

        result = await service.get_session(1, make_user(id=1))

        assert result is session
        mock_session_repo.get_session_with_details.assert_called_once_with(1, 1)

    async def test_raises_when_session_not_found(
        self,
        service: WorkoutService,
        mock_session_repo: AsyncMock,
    ) -> None:
        """session 不存在或不屬於該使用者應拋出 NotFoundError"""
        mock_session_repo.get_session_with_details.return_value = None

        with pytest.raises(NotFoundError, match="找不到該訓練紀錄"):
            await service.get_session(999, make_user(id=1))


# ──────────────────────────────────────────────
#  update_session
# ──────────────────────────────────────────────


class TestUpdateSession:
    """WorkoutService.update_session — 更新訓練場次"""

    async def test_updates_session_metadata_only_when_sets_not_provided(
        self,
        service: WorkoutService,
        mock_session_repo: AsyncMock,
        mock_set_repo: AsyncMock,
        mock_exercise_service: AsyncMock,
    ) -> None:
        """只傳 title/note 時不應動到 sets（不清空、不重建）"""
        session = make_session(id=1, user_id=1)
        mock_session_repo.get_session_with_details.return_value = session
        mock_session_repo.update.return_value = session

        await service.update_session(
            1,
            make_user(id=1),
            WorkoutSessionUpdate(title="新標題"),
        )

        mock_session_repo.update.assert_called_once_with(1, {"title": "新標題"})
        mock_set_repo.delete_by_session_id.assert_not_called()
        mock_exercise_service.fork_exercise.assert_not_called()

    async def test_replaces_sets_completely_when_sets_provided(
        self,
        service: WorkoutService,
        mock_session_repo: AsyncMock,
        mock_set_repo: AsyncMock,
        mock_exercise_service: AsyncMock,
    ) -> None:
        """明確傳入 sets 時，應先清空舊的再重建"""
        session = make_session(id=1, user_id=1)
        forked_ex = make_exercise(id=50)
        mock_session_repo.get_session_with_details.return_value = session
        mock_exercise_service.fork_exercise.return_value = forked_ex

        new_sets = [WorkoutSetCreate(exercise_id=1, reps=10, weight=60.0, set_order=1)]
        await service.update_session(
            1,
            make_user(id=1),
            WorkoutSessionUpdate(sets=new_sets),
        )

        mock_set_repo.delete_by_session_id.assert_called_once_with(1)
        mock_set_repo.create.assert_called_once()
        set_data = mock_set_repo.create.call_args[0][0]
        assert set_data["exercise_id"] == forked_ex.id

    async def test_skips_session_update_when_no_metadata_changes(
        self,
        service: WorkoutService,
        mock_session_repo: AsyncMock,
        mock_set_repo: AsyncMock,
        mock_exercise_service: AsyncMock,
    ) -> None:
        """只傳 sets 沒有其他欄位時，session 主表不應呼叫 update"""
        session = make_session(id=1, user_id=1)
        mock_session_repo.get_session_with_details.return_value = session
        mock_exercise_service.fork_exercise.return_value = make_exercise()

        new_sets = [WorkoutSetCreate(exercise_id=1, reps=5, weight=100.0, set_order=1)]
        await service.update_session(
            1,
            make_user(id=1),
            WorkoutSessionUpdate(sets=new_sets),
        )

        mock_session_repo.update.assert_not_called()

    async def test_raises_when_session_not_found(
        self,
        service: WorkoutService,
        mock_session_repo: AsyncMock,
    ) -> None:
        mock_session_repo.get_session_with_details.return_value = None

        with pytest.raises(NotFoundError):
            await service.update_session(999, make_user(), WorkoutSessionUpdate(title="不存在"))

    async def test_returns_refreshed_session_after_update(
        self,
        service: WorkoutService,
        mock_session_repo: AsyncMock,
        mock_set_repo: AsyncMock,
        mock_exercise_service: AsyncMock,
    ) -> None:
        """更新後應回傳重新撈取的最新 session（含完整 sets）"""
        session = make_session(id=1, user_id=1)
        refreshed = make_session(id=1, user_id=1)
        refreshed.sets = [make_set()]

        # 第一次給 get_session，第二次給最後回傳
        mock_session_repo.get_session_with_details.side_effect = [session, refreshed]
        mock_session_repo.update.return_value = session

        result = await service.update_session(1, make_user(id=1), WorkoutSessionUpdate(title="新標題"))

        assert result is refreshed


# ──────────────────────────────────────────────
#  delete_session
# ──────────────────────────────────────────────


class TestDeleteSession:
    """WorkoutService.delete_session — 刪除訓練場次"""

    async def test_deletes_session_successfully(
        self,
        service: WorkoutService,
        mock_session_repo: AsyncMock,
    ) -> None:
        """刪除 session 時應呼叫 repo.delete 並傳入正確 ID"""
        session = make_session(id=5, user_id=1)
        mock_session_repo.get_session_with_details.return_value = session
        mock_session_repo.delete.return_value = True

        result = await service.delete_session(5, make_user(id=1))

        assert result is True
        mock_session_repo.delete.assert_called_once_with(5)

    async def test_raises_when_session_not_found(
        self,
        service: WorkoutService,
        mock_session_repo: AsyncMock,
    ) -> None:
        """session 不存在或不屬於該使用者應拋出 NotFoundError"""
        mock_session_repo.get_session_with_details.return_value = None

        with pytest.raises(NotFoundError):
            await service.delete_session(999, make_user(id=1))

    async def test_uses_get_session_for_ownership_check(
        self,
        service: WorkoutService,
        mock_session_repo: AsyncMock,
    ) -> None:
        """應透過 get_session（包含 user_id 過濾）來達到隱性的擁有者驗證"""
        session = make_session(id=1, user_id=1)
        mock_session_repo.get_session_with_details.return_value = session
        mock_session_repo.delete.return_value = True

        await service.delete_session(1, make_user(id=1))

        # 確認有帶 user_id 去查，這樣其他人的 session 自然就會 404
        mock_session_repo.get_session_with_details.assert_called_once_with(1, 1)
