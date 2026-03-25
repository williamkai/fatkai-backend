# tests/services/test_exercise_service.py
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.core.exceptions.types import AccessDeniedError, ConflictError, NotFoundError
from app.models import Exercise, User, UserRole
from app.schemas.exercise_schema import ExerciseCreate, ExerciseUpdate
from app.services.exercise_service import ExerciseService

# ──────────────────────────────────────────────
#  Helpers
# ──────────────────────────────────────────────


def make_user(*, id: int = 1, role_name: str = "user") -> User:
    role = UserRole(id=1, name=role_name, display_name="一般會員", is_default=True, permissions=[])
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


def make_exercise(
    *,
    id: int = 1,
    creator_id: int = 1,
    is_public: bool = True,
    parent_id: int | None = None,
    deleted_at: datetime | None = None,
) -> Exercise:
    ex = Exercise(
        id=id,
        name="槓鈴臥推",
        part="胸",
        exercise_type="槓鈴",
        creator_id=creator_id,
        last_editor_id=creator_id,
        is_public=is_public,
        parent_id=parent_id,
    )
    ex.deleted_at = deleted_at
    return ex


# ──────────────────────────────────────────────
#  Fixtures
# ──────────────────────────────────────────────


@pytest.fixture
def mock_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def service(mock_repo: AsyncMock) -> ExerciseService:
    return ExerciseService(exercise_repo=mock_repo)


# ──────────────────────────────────────────────
#  get_exercise_by_id
# ──────────────────────────────────────────────


class TestGetExerciseById:
    """ExerciseService.get_exercise_by_id — 查詢動作（含權限）"""

    async def test_returns_public_exercise_to_any_user(self, service: ExerciseService, mock_repo: AsyncMock) -> None:
        mock_repo.get_by_id.return_value = make_exercise(is_public=True, creator_id=99)

        result = await service.get_exercise_by_id(1, make_user(id=1))

        assert result.id == 1

    async def test_returns_private_exercise_to_owner(self, service: ExerciseService, mock_repo: AsyncMock) -> None:
        mock_repo.get_by_id.return_value = make_exercise(is_public=False, creator_id=1)

        result = await service.get_exercise_by_id(1, make_user(id=1))

        assert result.id == 1

    async def test_admin_can_view_any_private_exercise(self, service: ExerciseService, mock_repo: AsyncMock) -> None:
        mock_repo.get_by_id.return_value = make_exercise(is_public=False, creator_id=99)

        result = await service.get_exercise_by_id(1, make_user(id=1, role_name="admin"))

        assert result.id == 1

    async def test_raises_when_exercise_not_found(self, service: ExerciseService, mock_repo: AsyncMock) -> None:
        mock_repo.get_by_id.return_value = None

        with pytest.raises(NotFoundError, match="找不到該動作項目"):
            await service.get_exercise_by_id(999, make_user())

    async def test_raises_when_accessing_others_private_exercise(
        self, service: ExerciseService, mock_repo: AsyncMock
    ) -> None:
        mock_repo.get_by_id.return_value = make_exercise(is_public=False, creator_id=99)

        with pytest.raises(AccessDeniedError, match="您無權查看此私人動作"):
            await service.get_exercise_by_id(1, make_user(id=1))


# ──────────────────────────────────────────────
#  create_exercise
# ──────────────────────────────────────────────


class TestCreateExercise:
    """ExerciseService.create_exercise — 建立動作"""

    async def test_creates_exercise_with_correct_metadata(self, service: ExerciseService, mock_repo: AsyncMock) -> None:
        """建立的動作應包含 creator_id、is_public=True、parent_id=None"""
        mock_repo.is_exercise_exists.return_value = False

        captured: dict = {}

        async def capture_create(data: dict) -> Exercise:
            captured.update(data)
            return make_exercise()

        mock_repo.create.side_effect = capture_create

        await service.create_exercise(
            make_user(id=1),
            ExerciseCreate(name="槓鈴臥推", part="胸"),
        )

        assert captured["creator_id"] == 1
        assert captured["last_editor_id"] == 1
        assert captured["is_public"] is True
        assert captured["parent_id"] is None

    async def test_raises_when_duplicate_exercise_exists(self, service: ExerciseService, mock_repo: AsyncMock) -> None:
        mock_repo.is_exercise_exists.return_value = True

        with pytest.raises(ConflictError, match="相同名稱與部位的動作已存在"):
            await service.create_exercise(make_user(), ExerciseCreate(name="槓鈴臥推", part="胸"))

        mock_repo.create.assert_not_called()


# ──────────────────────────────────────────────
#  update_exercise
# ──────────────────────────────────────────────


class TestUpdateExercise:
    """ExerciseService.update_exercise — 更新動作"""

    async def test_updates_exercise_when_user_is_creator(self, service: ExerciseService, mock_repo: AsyncMock) -> None:
        exercise = make_exercise(creator_id=1, is_public=True)
        mock_repo.get_by_id.return_value = exercise
        mock_repo.update.return_value = exercise

        await service.update_exercise(1, make_user(id=1), ExerciseUpdate(name="新名稱"))

        update_data = mock_repo.update.call_args[0][1]
        assert update_data["last_editor_id"] == 1
        assert update_data["name"] == "新名稱"

    async def test_admin_can_update_any_exercise(self, service: ExerciseService, mock_repo: AsyncMock) -> None:
        exercise = make_exercise(creator_id=99, is_public=True)
        mock_repo.get_by_id.return_value = exercise
        mock_repo.update.return_value = exercise

        await service.update_exercise(1, make_user(id=1, role_name="admin"), ExerciseUpdate(name="新名稱"))

        mock_repo.update.assert_called_once()

    async def test_raises_when_user_is_not_creator(self, service: ExerciseService, mock_repo: AsyncMock) -> None:
        # 公開動作是 wiki 模式：非建立者允許更新；因此這裡用私有動作驗證權限拒絕行為
        mock_repo.get_by_id.return_value = make_exercise(creator_id=99, is_public=False)

        # update_exercise 會先經 get_exercise_by_id 做「查看」權限檢查
        with pytest.raises(AccessDeniedError, match="您無權查看此私人動作"):
            await service.update_exercise(1, make_user(id=1), ExerciseUpdate(name="新名稱"))


# ──────────────────────────────────────────────
#  delete_exercise  (智慧刪除)
# ──────────────────────────────────────────────


class TestDeleteExercise:
    """ExerciseService.delete_exercise — 智慧刪除（軟刪除 vs 實體刪除）"""

    async def test_soft_deletes_when_exercise_has_dependencies(
        self, service: ExerciseService, mock_repo: AsyncMock
    ) -> None:
        """有被訓練紀錄使用過的動作應執行軟刪除"""
        mock_repo.get_by_id.return_value = make_exercise(creator_id=1, is_public=True)
        mock_repo.has_dependencies.return_value = True
        mock_repo.update.return_value = make_exercise()

        await service.delete_exercise(1, make_user(id=1))

        update_data = mock_repo.update.call_args[0][1]
        assert "deleted_at" in update_data
        mock_repo.delete.assert_not_called()

    async def test_hard_deletes_when_exercise_has_no_dependencies(
        self, service: ExerciseService, mock_repo: AsyncMock
    ) -> None:
        """從未使用過的動作應執行實體刪除"""
        mock_repo.get_by_id.return_value = make_exercise(creator_id=1, is_public=True)
        mock_repo.has_dependencies.return_value = False
        mock_repo.delete.return_value = True

        await service.delete_exercise(1, make_user(id=1))

        mock_repo.delete.assert_called_once_with(1)
        mock_repo.update.assert_not_called()

    async def test_raises_when_user_is_not_creator(self, service: ExerciseService, mock_repo: AsyncMock) -> None:
        mock_repo.get_by_id.return_value = make_exercise(creator_id=99, is_public=True)

        with pytest.raises(AccessDeniedError, match="您無權刪除此動作"):
            await service.delete_exercise(1, make_user(id=1))


# ──────────────────────────────────────────────
#  fork_exercise
# ──────────────────────────────────────────────


class TestForkExercise:
    """ExerciseService.fork_exercise — Fork 動作（含復活機制）"""

    async def test_returns_own_private_exercise_directly(self, service: ExerciseService, mock_repo: AsyncMock) -> None:
        """已是本人的私有動作，直接回傳"""
        own_exercise = make_exercise(creator_id=1, is_public=False)
        mock_repo.get_by_id.return_value = own_exercise

        result = await service.fork_exercise(1, make_user(id=1))

        assert result is own_exercise
        mock_repo.create.assert_not_called()

    async def test_returns_existing_fork_when_already_forked(
        self, service: ExerciseService, mock_repo: AsyncMock
    ) -> None:
        """已 fork 過的動作不應重複建立"""
        original = make_exercise(id=1, creator_id=99, is_public=True)
        existing_fork = make_exercise(id=2, creator_id=1, is_public=False, parent_id=1)
        existing_fork.deleted_at = None
        mock_repo.get_by_id.return_value = original
        mock_repo.get_forked_item_include_deleted.return_value = existing_fork

        result = await service.fork_exercise(1, make_user(id=1))

        assert result is existing_fork
        mock_repo.create.assert_not_called()

    async def test_restores_soft_deleted_fork(self, service: ExerciseService, mock_repo: AsyncMock) -> None:
        """找到已軟刪除的 fork 時，應復活它而非重新建立"""
        original = make_exercise(id=1, creator_id=99, is_public=True)
        soft_deleted_fork = make_exercise(
            id=2, creator_id=1, is_public=False, parent_id=1, deleted_at=datetime(2026, 1, 1, tzinfo=UTC)
        )
        mock_repo.get_by_id.return_value = original
        mock_repo.get_forked_item_include_deleted.return_value = soft_deleted_fork
        mock_repo.update.return_value = make_exercise(id=2, creator_id=1, is_public=False)

        await service.fork_exercise(1, make_user(id=1))

        mock_repo.update.assert_called_once_with(2, {"deleted_at": None})
        mock_repo.create.assert_not_called()

    async def test_creates_new_fork_from_public_exercise(self, service: ExerciseService, mock_repo: AsyncMock) -> None:
        """第一次 fork 公開動作應建立新的私有副本"""
        original = make_exercise(id=1, creator_id=99, is_public=True)
        new_fork = make_exercise(id=2, creator_id=1, is_public=False, parent_id=1)
        mock_repo.get_by_id.return_value = original
        mock_repo.get_forked_item_include_deleted.return_value = None
        mock_repo.create.return_value = new_fork

        result = await service.fork_exercise(1, make_user(id=1))

        assert result is new_fork
        create_data = mock_repo.create.call_args[0][0]
        assert create_data["creator_id"] == 1
        assert create_data["is_public"] is False
        assert create_data["parent_id"] == 1
