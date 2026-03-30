# tests/services/test_admin_service.py
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.core.constants import ModuleAccessStatus, ModuleCode, RoleName
from app.core.exceptions.types import BusinessError, ConflictError, NotFoundError
from app.models import SystemModule, User, UserModuleAccess, UserRole
from app.schemas.admin_schema import (
    ModuleAccessInput,
    SystemModuleCreate,
    SystemModuleUpdate,
    UserRoleCreate,
    UserRoleUpdate,
    UserSearchParams,
    UserUpdateAdmin,
)
from app.services.admin_service import AdminService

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


def make_role(
    *,
    id: int = 1,
    name: str = "user",
    is_default: bool = False,
    permissions: list[str] | None = None,
) -> UserRole:
    return UserRole(
        id=id,
        name=name,
        display_name=f"{name} 顯示名稱",
        is_default=is_default,
        permissions=permissions or [],
    )


def make_module(*, id: int = 1, code: str = "diet_log", is_active: bool = True) -> SystemModule:
    return SystemModule(id=id, code=code, name="飲食紀錄", description="記錄每日飲食", is_active=is_active)


def make_access(
    *, id: int = 1, user_id: int = 1, module_id: int = 1, status: str = ModuleAccessStatus.PENDING
) -> UserModuleAccess:
    now = datetime.now(UTC)
    return UserModuleAccess(
        id=id,
        user_id=user_id,
        module_id=module_id,
        status=status,
        created_at=now,
        updated_at=now,
    )


# ──────────────────────────────────────────────
#  Fixtures
# ──────────────────────────────────────────────


@pytest.fixture
def mock_module_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def mock_access_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def mock_user_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def mock_role_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def service(
    mock_module_repo: AsyncMock,
    mock_access_repo: AsyncMock,
    mock_user_repo: AsyncMock,
    mock_role_repo: AsyncMock,
) -> AdminService:
    return AdminService(
        system_module_repo=mock_module_repo,
        user_module_access_repo=mock_access_repo,
        user_repo=mock_user_repo,
        role_repo=mock_role_repo,
    )


# ──────────────────────────────────────────────
#  使用者管理
# ──────────────────────────────────────────────


class TestGetUsers:
    """AdminService.get_users — 使用者列表查詢"""

    async def test_delegates_to_repo_with_correct_params(
        self,
        service: AdminService,
        mock_user_repo: AsyncMock,
    ) -> None:
        """應將所有查詢參數正確傳遞給 user_repo"""
        # Mock Repository 回傳的分頁物件
        mock_page_data = MagicMock()
        mock_page_data.items = []
        mock_page_data.total = 0
        mock_page_data.page = 2
        mock_page_data.per_page = 10
        mock_page_data.total_pages = 0
        mock_user_repo.get_all_users.return_value = mock_page_data

        params = UserSearchParams(page=2, per_page=10, keyword="kai", is_active=True)

        await service.get_users(params)

        mock_user_repo.get_all_users.assert_called_once_with(
            page=2, per_page=10, keyword="kai", is_active=True, role_id=None
        )


class TestUpdateUserStatus:
    """AdminService.update_user_status — 管理員修改使用者狀態"""

    async def test_returns_updated_user_on_success(
        self,
        service: AdminService,
        mock_user_repo: AsyncMock,
    ) -> None:
        user = make_user()
        updated_user = make_user(is_active=False)
        mock_user_repo.get_by_id.return_value = user
        mock_user_repo.update.return_value = updated_user

        result = await service.update_user_status(1, UserUpdateAdmin(is_active=False))

        assert result.is_active is False
        mock_user_repo.update.assert_called_once_with(1, {"is_active": False})

    async def test_raises_when_user_not_found(
        self,
        service: AdminService,
        mock_user_repo: AsyncMock,
    ) -> None:
        mock_user_repo.get_by_id.return_value = None
        mock_user_repo.update.return_value = None

        with pytest.raises(NotFoundError, match="使用者不存在"):
            await service.update_user_status(999, UserUpdateAdmin(is_active=False))

    async def test_only_sends_set_fields_to_repo(
        self,
        service: AdminService,
        mock_user_repo: AsyncMock,
    ) -> None:
        user = make_user()
        mock_user_repo.get_by_id.return_value = user
        mock_user_repo.update.return_value = user

        await service.update_user_status(1, UserUpdateAdmin(is_active=True))

        call_data = mock_user_repo.update.call_args[0][1]
        assert "is_active" in call_data
        assert "role_id" not in call_data


# ──────────────────────────────────────────────
#  System Module 管理
# ──────────────────────────────────────────────


class TestInitModule:
    """AdminService.init_module — 建立系統模組"""

    async def test_creates_module_with_is_active_true(
        self,
        service: AdminService,
        mock_module_repo: AsyncMock,
    ) -> None:
        mock_module_repo.get_by_code.return_value = None
        expected = make_module()
        mock_module_repo.create.return_value = expected

        result = await service.init_module(SystemModuleCreate(code=ModuleCode.DIET_LOG, name="飲食紀錄"))

        assert result.id == expected.id
        create_data = mock_module_repo.create.call_args[0][0]
        assert create_data["is_active"] is True

    async def test_raises_when_module_code_already_exists(
        self,
        service: AdminService,
        mock_module_repo: AsyncMock,
    ) -> None:
        mock_module_repo.get_by_code.return_value = make_module()

        with pytest.raises(ConflictError, match="已存在"):
            await service.init_module(SystemModuleCreate(code=ModuleCode.DIET_LOG, name="飲食紀錄"))

        mock_module_repo.create.assert_not_called()


class TestUpdateModule:
    """AdminService.update_module — 更新系統模組"""

    async def test_returns_updated_module_on_success(
        self,
        service: AdminService,
        mock_module_repo: AsyncMock,
    ) -> None:
        mock_module_repo.get_by_id.return_value = make_module()
        updated = make_module(is_active=False)
        mock_module_repo.update.return_value = updated

        result = await service.update_module(1, SystemModuleUpdate(is_active=False))

        assert result.is_active is False

    async def test_raises_when_module_not_found(
        self,
        service: AdminService,
        mock_module_repo: AsyncMock,
    ) -> None:
        mock_module_repo.get_by_id.return_value = None

        with pytest.raises(NotFoundError, match="找不到該模組"):
            await service.update_module(999, SystemModuleUpdate(name="新名稱"))


class TestDeleteModule:
    """AdminService.delete_module — 刪除系統模組"""

    async def test_returns_true_on_success(
        self,
        service: AdminService,
        mock_module_repo: AsyncMock,
    ) -> None:
        mock_module_repo.get_by_id.return_value = make_module()
        mock_module_repo.delete.return_value = True

        result = await service.delete_module(1)

        assert result is True
        mock_module_repo.delete.assert_called_once_with(1)

    async def test_raises_when_module_not_found(
        self,
        service: AdminService,
        mock_module_repo: AsyncMock,
    ) -> None:
        mock_module_repo.get_by_id.return_value = None

        with pytest.raises(NotFoundError, match="找不到該模組"):
            await service.delete_module(999)


# ──────────────────────────────────────────────
#  User Module Access 授權管理
# ──────────────────────────────────────────────


class TestGrantModuleAccess:
    """AdminService.grant_module_access — 授予模組權限"""

    async def test_creates_new_access_record_when_none_exists(
        self,
        service: AdminService,
        mock_module_repo: AsyncMock,
        mock_user_repo: AsyncMock,
        mock_access_repo: AsyncMock,
    ) -> None:
        mock_module_repo.get_by_code.return_value = make_module(id=10)
        mock_user_repo.get_by_id.return_value = make_user(id=1)

        # 第一次查詢回傳 None，觸發 create。第二次查詢回傳新建的紀錄
        expected = make_access(status=ModuleAccessStatus.ACTIVE)
        mock_access_repo.get_record.side_effect = [None, expected]

        result = await service.grant_module_access(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

        assert result.status == ModuleAccessStatus.ACTIVE
        mock_access_repo.create.assert_called_once_with(
            {"user_id": 1, "module_id": 10, "status": ModuleAccessStatus.ACTIVE}
        )

    async def test_updates_existing_non_active_record_to_active(
        self,
        service: AdminService,
        mock_module_repo: AsyncMock,
        mock_user_repo: AsyncMock,
        mock_access_repo: AsyncMock,
    ) -> None:
        mock_module_repo.get_by_code.return_value = make_module(id=10)
        mock_user_repo.get_by_id.return_value = make_user(id=1)

        existing = make_access(id=5, status=ModuleAccessStatus.REVOKED)
        expected = make_access(id=5, status=ModuleAccessStatus.ACTIVE)
        # 第一次查到 revoked，觸發 update。第二次回傳更新後的紀錄
        mock_access_repo.get_record.side_effect = [existing, expected]

        await service.grant_module_access(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

        mock_access_repo.update.assert_called_once_with(5, {"status": ModuleAccessStatus.ACTIVE})

    async def test_returns_existing_record_when_already_active(
        self,
        service: AdminService,
        mock_module_repo: AsyncMock,
        mock_user_repo: AsyncMock,
        mock_access_repo: AsyncMock,
    ) -> None:
        mock_module_repo.get_by_code.return_value = make_module()
        mock_user_repo.get_by_id.return_value = make_user()
        existing = make_access(status=ModuleAccessStatus.ACTIVE)
        mock_access_repo.get_record.return_value = existing

        result = await service.grant_module_access(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

        assert result.id == existing.id
        mock_access_repo.update.assert_not_called()
        mock_access_repo.create.assert_not_called()

    async def test_raises_when_module_not_found(
        self,
        service: AdminService,
        mock_module_repo: AsyncMock,
    ) -> None:
        mock_module_repo.get_by_code.return_value = None

        with pytest.raises(NotFoundError, match="模組不存在"):
            await service.grant_module_access(1, ModuleAccessInput(module_code=ModuleCode.NOTE))

    async def test_raises_when_user_not_found(
        self,
        service: AdminService,
        mock_module_repo: AsyncMock,
        mock_user_repo: AsyncMock,
    ) -> None:
        mock_module_repo.get_by_code.return_value = make_module()
        mock_user_repo.get_by_id.return_value = None

        with pytest.raises(NotFoundError, match="使用者不存在"):
            await service.grant_module_access(999, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))


class TestRevokeModuleAccess:
    """AdminService.revoke_module_access — 撤銷模組授權"""

    async def test_updates_status_to_revoked_with_note(
        self,
        service: AdminService,
        mock_module_repo: AsyncMock,
        mock_access_repo: AsyncMock,
    ) -> None:
        mock_module_repo.get_by_code.return_value = make_module(id=10)
        existing = make_access(id=5, status=ModuleAccessStatus.ACTIVE)
        expected = make_access(id=5, status=ModuleAccessStatus.REVOKED)
        mock_access_repo.get_record.side_effect = [existing, expected]

        await service.revoke_module_access(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

        mock_access_repo.update.assert_called_once_with(
            5, {"status": ModuleAccessStatus.REVOKED, "admin_note": "管理員手動撤銷"}
        )

    async def test_raises_when_module_not_found(
        self,
        service: AdminService,
        mock_module_repo: AsyncMock,
    ) -> None:
        mock_module_repo.get_by_code.return_value = None

        with pytest.raises(NotFoundError, match="模組不存在"):
            await service.revoke_module_access(1, ModuleAccessInput(module_code=ModuleCode.NOTE))

    async def test_raises_when_access_record_not_found(
        self,
        service: AdminService,
        mock_module_repo: AsyncMock,
        mock_access_repo: AsyncMock,
    ) -> None:
        mock_module_repo.get_by_code.return_value = make_module()
        mock_access_repo.get_record.return_value = None

        with pytest.raises(NotFoundError, match="原本就沒有此模組權限"):
            await service.revoke_module_access(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))


# ──────────────────────────────────────────────
#  User Role 管理
# ──────────────────────────────────────────────


class TestCreateRole:
    """AdminService.create_role — 建立角色"""

    async def test_creates_role_on_success(
        self,
        service: AdminService,
        mock_role_repo: AsyncMock,
    ) -> None:
        mock_role_repo.get_by_name.return_value = None
        expected = make_role(id=5, name="editor")
        mock_role_repo.create.return_value = expected

        result = await service.create_role(UserRoleCreate(name="editor", display_name="編輯者", permissions=[]))

        assert result.name == "editor"
        mock_role_repo.create.assert_called_once()

    async def test_raises_when_role_name_already_exists(
        self,
        service: AdminService,
        mock_role_repo: AsyncMock,
    ) -> None:
        mock_role_repo.get_by_name.return_value = make_role(name="editor")

        with pytest.raises(ConflictError, match="已存在"):
            await service.create_role(UserRoleCreate(name="editor", display_name="編輯者", permissions=[]))

        mock_role_repo.create.assert_not_called()


class TestUpdateRole:
    """AdminService.update_role — 更新角色"""

    async def test_updates_regular_role_on_success(
        self,
        service: AdminService,
        mock_role_repo: AsyncMock,
    ) -> None:
        mock_role_repo.get_by_id.return_value = make_role(name="editor")
        updated = make_role(name="editor")
        mock_role_repo.update.return_value = updated

        result = await service.update_role(1, UserRoleUpdate(display_name="進階編輯者"))

        assert result.id == updated.id

    async def test_raises_when_role_not_found(
        self,
        service: AdminService,
        mock_role_repo: AsyncMock,
    ) -> None:
        mock_role_repo.get_by_id.return_value = None

        with pytest.raises(NotFoundError, match="角色不存在"):
            await service.update_role(999, UserRoleUpdate(display_name="不存在"))

    async def test_raises_when_removing_all_permission_from_admin_role(
        self,
        service: AdminService,
        mock_role_repo: AsyncMock,
    ) -> None:
        mock_role_repo.get_by_id.return_value = make_role(name=RoleName.ADMIN, permissions=["all"])

        with pytest.raises(BusinessError, match="無法移除超級管理員的權限"):
            await service.update_role(1, UserRoleUpdate(permissions=["read_only"]))

    async def test_allows_updating_admin_role_when_all_permission_retained(
        self,
        service: AdminService,
        mock_role_repo: AsyncMock,
    ) -> None:
        mock_role_repo.get_by_id.return_value = make_role(name=RoleName.ADMIN, permissions=["all"])
        mock_role_repo.update.return_value = make_role(name=RoleName.ADMIN)

        result = await service.update_role(1, UserRoleUpdate(permissions=["all", "extra"]))

        assert result is not None
        mock_role_repo.update.assert_called_once()


class TestDeleteRole:
    """AdminService.delete_role — 刪除角色"""

    async def test_deletes_regular_role_on_success(
        self,
        service: AdminService,
        mock_role_repo: AsyncMock,
    ) -> None:
        mock_role_repo.get_by_id.return_value = make_role(name="editor", is_default=False)
        mock_role_repo.delete.return_value = True

        result = await service.delete_role(1)

        assert result is True
        mock_role_repo.delete.assert_called_once_with(1)

    async def test_raises_when_role_not_found(
        self,
        service: AdminService,
        mock_role_repo: AsyncMock,
    ) -> None:
        mock_role_repo.get_by_id.return_value = None

        with pytest.raises(NotFoundError, match="角色不存在"):
            await service.delete_role(999)

    async def test_raises_when_deleting_admin_role(
        self,
        service: AdminService,
        mock_role_repo: AsyncMock,
    ) -> None:
        mock_role_repo.get_by_id.return_value = make_role(name=RoleName.ADMIN, is_default=False)

        with pytest.raises(BusinessError, match="無法刪除系統預設管理員角色"):
            await service.delete_role(1)

        mock_role_repo.delete.assert_not_called()

    async def test_raises_when_deleting_default_role(
        self,
        service: AdminService,
        mock_role_repo: AsyncMock,
    ) -> None:
        mock_role_repo.get_by_id.return_value = make_role(name="user", is_default=True)

        with pytest.raises(BusinessError, match="無法刪除系統預設會員角色"):
            await service.delete_role(1)

        mock_role_repo.delete.assert_not_called()
