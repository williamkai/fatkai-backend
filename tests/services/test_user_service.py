# tests/services/test_user_service.py
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.core.constants import ModuleAccessStatus, ModuleCode
from app.core.exceptions.types import NotFoundError
from app.models import SystemModule, User, UserModuleAccess, UserRole
from app.schemas.user_schema import UserProfileUpdate
from app.services.user_service import UserService

# ──────────────────────────────────────────────
#  Helpers
# ──────────────────────────────────────────────


def make_user(*, id: int = 1, is_active: bool = True) -> User:
    role = UserRole(id=1, name="user", display_name="一般會員", is_default=True, permissions=[])
    user = User(
        id=id,
        user_uuid=str(uuid4()),
        email=f"user{id}@example.com",
        username=f"user{id}",
        password_hash="hashed",
        is_active=is_active,
        role_id=1,
    )
    user.role = role
    user.profile = None
    user.module_access = []
    return user


def make_role(*, id: int = 1, name: str = "user") -> UserRole:
    return UserRole(id=id, name=name, display_name="一般會員", is_default=True, permissions=[])


def make_module(*, id: int = 1, code: ModuleCode = ModuleCode.DIET_LOG, is_active: bool = True) -> SystemModule:
    return SystemModule(
        id=id,
        code=code,
        name="飲食紀錄",
        description="記錄每日飲食",
        is_active=is_active,
    )


def make_access(
    *,
    id: int = 1,
    module_id: int = 1,
    status: str = "pending",
    module: SystemModule | None = None,
) -> UserModuleAccess:
    access = UserModuleAccess(id=id, user_id=1, module_id=module_id, status=status)
    if module is not None:
        access.module = module
        access.module_id = module.id
    return access


# ──────────────────────────────────────────────
#  Fixtures
# ──────────────────────────────────────────────


@pytest.fixture
def mock_user_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def mock_role_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def mock_profile_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def mock_module_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def mock_access_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def service(
    mock_user_repo: AsyncMock,
    mock_role_repo: AsyncMock,
    mock_profile_repo: AsyncMock,
    mock_module_repo: AsyncMock,
    mock_access_repo: AsyncMock,
) -> UserService:
    return UserService(
        user_repo=mock_user_repo,
        role_repo=mock_role_repo,
        user_profile_repo=mock_profile_repo,
        system_module_repo=mock_module_repo,
        user_module_access_repo=mock_access_repo,
    )


# ──────────────────────────────────────────────
#  get_me
# ──────────────────────────────────────────────


class TestGetMe:
    """UserService.get_me — 查詢當前使用者"""

    async def test_returns_user_when_found(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
    ) -> None:
        user = make_user(id=5)
        mock_user_repo.get_by_uuid.return_value = user

        result = await service.get_me(user.user_uuid)

        assert result.user_uuid == user.user_uuid
        assert result.username == user.username
        assert result.email == user.email
        assert result.role_name == "user"
        assert result.active_modules == []
        mock_user_repo.get_by_uuid.assert_called_once_with(user.user_uuid)

    async def test_raises_when_user_not_found(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
    ) -> None:
        mock_user_repo.get_by_uuid.return_value = None

        with pytest.raises(NotFoundError, match="使用者不存在"):
            await service.get_me("unknown-uuid")


# ──────────────────────────────────────────────
#  update_me
# ──────────────────────────────────────────────


class TestUpdateMe:
    """UserService.update_me — 更新個人資料"""

    async def test_updates_profile_and_returns_user_read_model(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
    ) -> None:
        """應呼叫 update_profile，並回傳 UserRead"""
        user = make_user()

        mock_user_repo.update_profile.return_value = user
        result = await service.update_me(user.user_uuid, UserProfileUpdate(nickname="凱哥", gender="M"))

        mock_user_repo.update_profile.assert_called_once()
        _, kwargs = mock_user_repo.update_profile.call_args
        assert kwargs["user_uuid"] == user.user_uuid
        assert kwargs["profile_data"]["nickname"] == "凱哥"
        assert kwargs["profile_data"]["gender"] == "M"
        assert result.user_uuid == user.user_uuid

    async def test_only_sends_set_fields_to_upsert(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
    ) -> None:
        """未傳入的欄位不應出現在 update_profile 的資料中（依賴 exclude_unset）"""
        user = make_user()
        mock_user_repo.update_profile.return_value = user

        await service.update_me(user.user_uuid, UserProfileUpdate(nickname="測試暱稱"))

        _, kwargs = mock_user_repo.update_profile.call_args
        call_data = kwargs["profile_data"]
        assert "nickname" in call_data
        assert "gender" not in call_data
        assert "birthday" not in call_data


# ──────────────────────────────────────────────
#  get_available_modules
# ──────────────────────────────────────────────


class TestGetAvailableModules:
    """UserService.get_available_modules — 取得可申請模組列表"""

    async def test_returns_active_modules_with_status_none_when_not_applied(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
        mock_module_repo: AsyncMock,
    ) -> None:
        """未申請的模組，current_status 應為 'none'"""
        user = make_user()
        user.module_access = []
        mock_user_repo.get_by_uuid.return_value = user
        module = make_module(id=1, code=ModuleCode.DIET_LOG)
        mock_module_repo.get_all_active.return_value = [module]

        result = await service.get_available_modules(user.user_uuid)

        assert len(result) == 1
        assert result[0].code == ModuleCode.DIET_LOG.value
        assert result[0].current_status == "none"

    async def test_excludes_inactive_modules(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
        mock_module_repo: AsyncMock,
    ) -> None:
        """is_active=False 的模組不應出現在結果中"""
        user = make_user()
        user.module_access = []
        mock_user_repo.get_by_uuid.return_value = user
        mock_module_repo.get_all.return_value = [
            make_module(id=1, code=ModuleCode.DIET_LOG, is_active=True),
            make_module(id=2, code=ModuleCode.NOTE, is_active=False),
        ]
        mock_module_repo.get_all_active.return_value = [
            make_module(id=1, code=ModuleCode.DIET_LOG, is_active=True),
        ]

        result = await service.get_available_modules(user.user_uuid)

        assert len(result) == 1
        assert result[0].code == ModuleCode.DIET_LOG.value
        mock_module_repo.get_all.assert_not_called()

    async def test_reflects_existing_access_status(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
        mock_module_repo: AsyncMock,
    ) -> None:
        """使用者已有的申請紀錄，應正確顯示對應狀態"""
        user = make_user()
        module = make_module(id=1, code=ModuleCode.DIET_LOG)
        user.module_access = [make_access(module_id=1, status="active", module=module)]
        mock_user_repo.get_by_uuid.return_value = user
        mock_module_repo.get_all_active.return_value = [module]

        result = await service.get_available_modules(user.user_uuid)

        assert result[0].current_status == "active"

    async def test_returns_empty_list_when_no_modules_exist(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
        mock_module_repo: AsyncMock,
    ) -> None:
        user = make_user()
        mock_user_repo.get_by_uuid.return_value = user
        mock_module_repo.get_all_active.return_value = []

        result = await service.get_available_modules(user.user_uuid)

        assert result == []


# ──────────────────────────────────────────────
#  apply_module
# ──────────────────────────────────────────────


class TestApplyModule:
    """UserService.apply_module — 申請開通模組"""

    async def test_creates_new_application_on_first_apply(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
        mock_module_repo: AsyncMock,
        mock_access_repo: AsyncMock,
    ) -> None:
        """第一次申請應建立新紀錄並回傳成功訊息"""
        user = make_user()
        mock_user_repo.get_by_uuid.return_value = user
        mock_module_repo.get_by_code.return_value = make_module()
        mock_access_repo.get_record.return_value = None

        result = await service.apply_module(user.user_uuid, ModuleCode.DIET_LOG)

        assert result.detail == "申請已送出"
        mock_access_repo.create.assert_called_once()

    async def test_raises_when_module_not_found(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
        mock_module_repo: AsyncMock,
    ) -> None:
        """模組不存在應拋出 NotFoundError"""
        user = make_user()
        mock_module_repo.get_by_code.return_value = None

        with pytest.raises(NotFoundError, match="該模組不存在或未開放申請"):
            await service.apply_module(user.user_uuid, ModuleCode.DIET_LOG)

    async def test_raises_when_module_is_inactive(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
        mock_module_repo: AsyncMock,
    ) -> None:
        """模組已停用應拋出 NotFoundError"""
        user = make_user()
        mock_user_repo.get_by_uuid.return_value = user
        mock_module_repo.get_by_code.return_value = make_module(is_active=False)

        with pytest.raises(NotFoundError):
            await service.apply_module(user.user_uuid, ModuleCode.DIET_LOG)

    async def test_returns_message_when_already_active(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
        mock_module_repo: AsyncMock,
        mock_access_repo: AsyncMock,
    ) -> None:
        """已擁有權限時應回傳提示，不建立新紀錄"""
        user = make_user()
        mock_user_repo.get_by_uuid.return_value = user
        mock_module_repo.get_by_code.return_value = make_module()
        mock_access_repo.get_record.return_value = make_access(status="active")

        result = await service.apply_module(user.user_uuid, ModuleCode.DIET_LOG)

        assert result.detail == "您已擁有此權限，無需重複申請"
        mock_access_repo.create.assert_not_called()

    async def test_returns_message_when_already_pending(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
        mock_module_repo: AsyncMock,
        mock_access_repo: AsyncMock,
    ) -> None:
        """審核中時應回傳提示，不重複建立"""
        user = make_user()
        mock_user_repo.get_by_uuid.return_value = user
        mock_module_repo.get_by_code.return_value = make_module()
        mock_access_repo.get_record.return_value = make_access(status="pending")

        result = await service.apply_module(user.user_uuid, ModuleCode.DIET_LOG)

        assert result.detail == "申請審核中，請耐心等候"
        mock_access_repo.create.assert_not_called()

    async def test_resubmits_application_when_previously_rejected(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
        mock_module_repo: AsyncMock,
        mock_access_repo: AsyncMock,
    ) -> None:
        """被拒絕的申請可重送，應將狀態重置為 pending"""
        user = make_user()
        mock_user_repo.get_by_uuid.return_value = user
        mock_module_repo.get_by_code.return_value = make_module()
        existing = make_access(status="rejected")
        mock_access_repo.get_record.return_value = existing

        result = await service.apply_module(user.user_uuid, ModuleCode.DIET_LOG)

        assert result.detail == "已重新送出申請"
        mock_access_repo.update.assert_called_once_with(
            existing.id,
            {"status": ModuleAccessStatus.PENDING, "admin_note": None},
        )
