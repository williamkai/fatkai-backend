# tests/services/test_user_service.py
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.core.exceptions.types import ConflictError, NotFoundError
from app.core.security import verify_password
from app.models import SystemModule, User, UserModuleAccess, UserRole
from app.schemas.user_schema import UserCreate, UserProfileUpdate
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


def make_module(*, id: int = 1, code: str = "diet_log", is_active: bool = True) -> SystemModule:
    return SystemModule(id=id, code=code, name="飲食紀錄", description="記錄每日飲食", is_active=is_active)


def make_access(*, id: int = 1, module_id: int = 1, status: str = "pending") -> UserModuleAccess:
    return UserModuleAccess(id=id, user_id=1, module_id=module_id, status=status)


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
#  register_user
# ──────────────────────────────────────────────


class TestRegisterUser:
    """UserService.register_user — 使用者註冊流程"""

    async def test_returns_user_on_success(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
        mock_role_repo: AsyncMock,
    ) -> None:
        """email/username 皆不重複且角色存在時，應成功建立使用者"""
        mock_user_repo.get_by_email.return_value = None
        mock_user_repo.get_by_username.return_value = None
        mock_role_repo.get_by_name.return_value = make_role()
        expected_user = make_user()
        mock_user_repo.create.return_value = expected_user

        result = await service.register_user(
            UserCreate(username="newuser", email="new@example.com", password="password123")
        )

        assert result.id == expected_user.id
        mock_user_repo.create.assert_called_once()

    async def test_stores_hashed_password_not_plaintext(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
        mock_role_repo: AsyncMock,
    ) -> None:
        """存入 DB 的密碼必須是雜湊值，且可被 verify_password 驗證"""
        mock_user_repo.get_by_email.return_value = None
        mock_user_repo.get_by_username.return_value = None
        mock_role_repo.get_by_name.return_value = make_role()

        captured: dict = {}

        async def capture_create(data: dict) -> User:
            captured.update(data)
            return make_user()

        mock_user_repo.create.side_effect = capture_create

        plain_password = "password123"
        await service.register_user(UserCreate(username="newuser", email="new@example.com", password=plain_password))

        assert captured.get("password_hash") != plain_password
        assert verify_password(plain_password, captured["password_hash"])

    async def test_assigns_role_id_from_default_role(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
        mock_role_repo: AsyncMock,
    ) -> None:
        """建立的使用者 role_id 應對應到查詢到的預設角色"""
        mock_user_repo.get_by_email.return_value = None
        mock_user_repo.get_by_username.return_value = None
        mock_role_repo.get_by_name.return_value = make_role(id=99)

        captured: dict = {}

        async def capture_create(data: dict) -> User:
            captured.update(data)
            return make_user()

        mock_user_repo.create.side_effect = capture_create

        await service.register_user(UserCreate(username="newuser", email="new@example.com", password="password123"))

        assert captured["role_id"] == 99

    async def test_raises_when_email_already_exists(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
    ) -> None:
        """Email 重複應立即拋出 ConflictError，不繼續往下檢查"""
        mock_user_repo.get_by_email.return_value = make_user()

        with pytest.raises(ConflictError, match="Email 已經被註冊"):
            await service.register_user(
                UserCreate(username="newuser", email="existing@example.com", password="password123")
            )

        mock_user_repo.get_by_username.assert_not_called()

    async def test_raises_when_username_already_exists(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
    ) -> None:
        """Username 重複應拋出 ConflictError"""
        mock_user_repo.get_by_email.return_value = None
        mock_user_repo.get_by_username.return_value = make_user()

        with pytest.raises(ConflictError, match="使用者名稱已經被使用"):
            await service.register_user(
                UserCreate(username="existinguser", email="new@example.com", password="password123")
            )

    async def test_raises_when_default_role_not_configured(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
        mock_role_repo: AsyncMock,
    ) -> None:
        """找不到預設角色代表系統設定錯誤，應拋出 NotFoundError"""
        mock_user_repo.get_by_email.return_value = None
        mock_user_repo.get_by_username.return_value = None
        mock_role_repo.get_by_name.return_value = None

        with pytest.raises(NotFoundError, match="找不到預設角色"):
            await service.register_user(UserCreate(username="newuser", email="new@example.com", password="password123"))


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
        mock_user_repo.get_by_id.return_value = user

        result = await service.get_me(5)

        assert result.id == 5
        mock_user_repo.get_by_id.assert_called_once_with(5)

    async def test_raises_when_user_not_found(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
    ) -> None:
        mock_user_repo.get_by_id.return_value = None

        with pytest.raises(NotFoundError, match="使用者不存在"):
            await service.get_me(999)


# ──────────────────────────────────────────────
#  update_me
# ──────────────────────────────────────────────


class TestUpdateMe:
    """UserService.update_me — 更新個人資料"""

    async def test_calls_upsert_then_refresh_and_returns_user(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
        mock_profile_repo: AsyncMock,
    ) -> None:
        """應依序呼叫 profile upsert、refresh user，並回傳同一個 user 物件"""
        user = make_user()
        mock_user_repo.db = AsyncMock()

        result = await service.update_me(user, UserProfileUpdate(nickname="凱哥", gender="M"))

        mock_profile_repo.upsert.assert_called_once_with(user.id, {"nickname": "凱哥", "gender": "M"})
        mock_user_repo.db.refresh.assert_called_once_with(user)
        assert result is user

    async def test_only_sends_set_fields_to_upsert(
        self,
        service: UserService,
        mock_user_repo: AsyncMock,
        mock_profile_repo: AsyncMock,
    ) -> None:
        """未傳入的欄位不應出現在 upsert 的資料中（依賴 exclude_unset）"""
        user = make_user()
        mock_user_repo.db = AsyncMock()

        await service.update_me(user, UserProfileUpdate(nickname="測試暱稱"))

        call_data = mock_profile_repo.upsert.call_args[0][1]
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
        mock_module_repo: AsyncMock,
    ) -> None:
        """未申請的模組，current_status 應為 'none'"""
        user = make_user()
        user.module_access = []
        mock_module_repo.get_all.return_value = [make_module(id=1, code="diet_log")]

        result = await service.get_available_modules(user)

        assert len(result) == 1
        assert result[0].code == "diet_log"
        assert result[0].current_status == "none"

    async def test_excludes_inactive_modules(
        self,
        service: UserService,
        mock_module_repo: AsyncMock,
    ) -> None:
        """is_active=False 的模組不應出現在結果中"""
        user = make_user()
        user.module_access = []
        mock_module_repo.get_all.return_value = [
            make_module(id=1, code="diet_log", is_active=True),
            make_module(id=2, code="old_feature", is_active=False),
        ]

        result = await service.get_available_modules(user)

        assert len(result) == 1
        assert result[0].code == "diet_log"

    async def test_reflects_existing_access_status(
        self,
        service: UserService,
        mock_module_repo: AsyncMock,
    ) -> None:
        """使用者已有的申請紀錄，應正確顯示對應狀態"""
        user = make_user()
        user.module_access = [make_access(module_id=1, status="active")]
        mock_module_repo.get_all.return_value = [make_module(id=1, code="diet_log")]

        result = await service.get_available_modules(user)

        assert result[0].current_status == "active"

    async def test_returns_empty_list_when_no_modules_exist(
        self,
        service: UserService,
        mock_module_repo: AsyncMock,
    ) -> None:
        user = make_user()
        mock_module_repo.get_all.return_value = []

        result = await service.get_available_modules(user)

        assert result == []


# ──────────────────────────────────────────────
#  apply_module
# ──────────────────────────────────────────────


class TestApplyModule:
    """UserService.apply_module — 申請開通模組"""

    async def test_creates_new_application_on_first_apply(
        self,
        service: UserService,
        mock_module_repo: AsyncMock,
        mock_access_repo: AsyncMock,
    ) -> None:
        """第一次申請應建立新紀錄並回傳成功訊息"""
        user = make_user()
        mock_module_repo.get_by_code.return_value = make_module()
        mock_access_repo.get_record.return_value = None

        result = await service.apply_module(user, "diet_log")

        assert result == "申請已送出"
        mock_access_repo.create.assert_called_once()

    async def test_raises_when_module_not_found(
        self,
        service: UserService,
        mock_module_repo: AsyncMock,
    ) -> None:
        """模組不存在應拋出 NotFoundError"""
        user = make_user()
        mock_module_repo.get_by_code.return_value = None

        with pytest.raises(NotFoundError, match="該模組不存在或未開放申請"):
            await service.apply_module(user, "nonexistent")

    async def test_raises_when_module_is_inactive(
        self,
        service: UserService,
        mock_module_repo: AsyncMock,
    ) -> None:
        """模組已停用應拋出 NotFoundError"""
        user = make_user()
        mock_module_repo.get_by_code.return_value = make_module(is_active=False)

        with pytest.raises(NotFoundError):
            await service.apply_module(user, "diet_log")

    async def test_returns_message_when_already_active(
        self,
        service: UserService,
        mock_module_repo: AsyncMock,
        mock_access_repo: AsyncMock,
    ) -> None:
        """已擁有權限時應回傳提示，不建立新紀錄"""
        user = make_user()
        mock_module_repo.get_by_code.return_value = make_module()
        mock_access_repo.get_record.return_value = make_access(status="active")

        result = await service.apply_module(user, "diet_log")

        assert result == "您已擁有此權限，無需重複申請"
        mock_access_repo.create.assert_not_called()

    async def test_returns_message_when_already_pending(
        self,
        service: UserService,
        mock_module_repo: AsyncMock,
        mock_access_repo: AsyncMock,
    ) -> None:
        """審核中時應回傳提示，不重複建立"""
        user = make_user()
        mock_module_repo.get_by_code.return_value = make_module()
        mock_access_repo.get_record.return_value = make_access(status="pending")

        result = await service.apply_module(user, "diet_log")

        assert result == "申請審核中，請耐心等候"
        mock_access_repo.create.assert_not_called()

    async def test_resubmits_application_when_previously_rejected(
        self,
        service: UserService,
        mock_module_repo: AsyncMock,
        mock_access_repo: AsyncMock,
    ) -> None:
        """被拒絕的申請可重送，應將狀態重置為 pending"""
        user = make_user()
        mock_module_repo.get_by_code.return_value = make_module()
        existing = make_access(status="rejected")
        mock_access_repo.get_record.return_value = existing

        result = await service.apply_module(user, "diet_log")

        assert result == "已重新送出申請"
        mock_access_repo.update.assert_called_once_with(existing.id, {"status": "pending", "admin_note": None})
