# tests/services/test_body_metric_service.py
from datetime import UTC, date, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.core.exceptions.types import AccessDeniedError, ConflictError, NotFoundError
from app.models import BodyMetricLog, User, UserProfile, UserRole
from app.schemas.body_metric_schema import BodyMetricCreate, BodyMetricUpdate
from app.services.body_metric_service import BodyMetricService

# ──────────────────────────────────────────────
#  Helpers
# ──────────────────────────────────────────────


def make_user(
    *,
    id: int = 1,
    role_name: str = "user",
    gender: str | None = "M",
    birthday: date | None = None,
) -> User:
    role = UserRole(id=1, name=role_name, display_name="一般會員", is_default=True, permissions=[])
    today = datetime.now(UTC).date()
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
    user.module_access = []
    user.profile = UserProfile(
        id=1,
        user_id=id,
        gender=gender,
        birthday=birthday or date(today.year - 30, today.month, today.day),
    )
    return user


def make_log(
    *,
    id: int = 1,
    user_id: int = 1,
    weight: float = 70.0,
    height: float | None = 175.0,
    activity_level: str | None = "moderate",
    record_date: date | None = None,
) -> BodyMetricLog:
    return BodyMetricLog(
        id=id,
        user_id=user_id,
        weight=weight,
        height=height,
        activity_level=activity_level,
        record_date=record_date or datetime.now(UTC).date(),
        bmr=1648.75,
        tdee=2555.56,
    )


# ──────────────────────────────────────────────
#  Fixtures
# ──────────────────────────────────────────────


@pytest.fixture
def mock_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def mock_user_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def service(mock_repo: AsyncMock, mock_user_repo: AsyncMock) -> BodyMetricService:
    return BodyMetricService(body_metric_repo=mock_repo, user_repo=mock_user_repo)


# ──────────────────────────────────────────────
#  _calculate_tdee  (純邏輯，直接呼叫)
# ──────────────────────────────────────────────


class TestCalculateTdee:
    """BodyMetricService._calculate_tdee — Mifflin-St Jeor 公式"""

    def test_male_bmr_formula(self, service: BodyMetricService) -> None:
        """男性 BMR = (10*w) + (6.25*h) - (5*age) + 5"""
        bmr, _ = service._calculate_tdee(70, 175, 30, "M", "sedentary")
        assert bmr == round((10 * 70) + (6.25 * 175) - (5 * 30) + 5, 2)

    def test_female_bmr_formula(self, service: BodyMetricService) -> None:
        """女性 BMR = (10*w) + (6.25*h) - (5*age) - 161"""
        bmr, _ = service._calculate_tdee(55, 160, 25, "F", "sedentary")
        assert bmr == round((10 * 55) + (6.25 * 160) - (5 * 25) - 161, 2)

    def test_tdee_applies_activity_multiplier(self, service: BodyMetricService) -> None:
        """TDEE = BMR × 活動量乘數"""
        bmr, tdee = service._calculate_tdee(70, 175, 30, "M", "moderate")
        assert tdee == round(bmr * 1.55, 2)

    def test_unknown_activity_level_defaults_to_sedentary(self, service: BodyMetricService) -> None:
        """未知活動量應 fallback 到久坐乘數 1.2"""
        bmr, tdee = service._calculate_tdee(70, 175, 30, "M", "unknown_level")
        assert tdee == round(bmr * 1.2, 2)

    def test_returns_rounded_values(self, service: BodyMetricService) -> None:
        """回傳值應四捨五入到小數點後 2 位"""
        bmr, tdee = service._calculate_tdee(70, 175, 30, "M", "moderate")
        assert bmr == round(bmr, 2)
        assert tdee == round(tdee, 2)


# ──────────────────────────────────────────────
#  _calculate_age  (純邏輯，直接呼叫)
# ──────────────────────────────────────────────


class TestCalculateAge:
    """BodyMetricService._calculate_age — 精確年齡計算"""

    def test_returns_correct_age_before_birthday(self, service: BodyMetricService) -> None:
        """生日還沒到，年齡應少一歲"""
        today = datetime.now(UTC).date()
        # 往前一天代表生日還沒到
        birthday_not_yet = date(today.year - 30, today.month, today.day)
        age = service._calculate_age(birthday_not_yet)
        assert age == 30

    def test_birthday_gender_case_insensitive(self, service: BodyMetricService) -> None:
        """gender 大寫 M 和小寫 m 都應能正確計算 BMR"""
        bmr_upper, _ = service._calculate_tdee(70, 175, 30, "M", "sedentary")
        bmr_lower, _ = service._calculate_tdee(70, 175, 30, "m", "sedentary")
        assert bmr_upper == bmr_lower


# ──────────────────────────────────────────────
#  create_log
# ──────────────────────────────────────────────


class TestCreateLog:
    """BodyMetricService.create_log — 建立身體數據紀錄"""

    async def test_creates_log_with_calculated_bmr_and_tdee(
        self,
        service: BodyMetricService,
        mock_repo: AsyncMock,
        mock_user_repo: AsyncMock,
    ) -> None:
        """完整個人資料時，應自動計算並寫入 BMR 與 TDEE"""
        user = make_user(gender="M")
        mock_user_repo.get_by_uuid.return_value = user
        mock_repo.get_by_date.return_value = None
        mock_repo.create.side_effect = lambda data: BodyMetricLog(id=1, **data)

        result = await service.create_log(
            user.user_uuid, BodyMetricCreate(weight=70.0, height=175.0, activity_level="moderate")
        )

        assert result.bmr is not None
        assert result.tdee is not None
        assert result.bmr > 0

    async def test_raises_when_log_already_exists_for_date(
        self,
        service: BodyMetricService,
        mock_repo: AsyncMock,
        mock_user_repo: AsyncMock,
    ) -> None:
        """同一天已有紀錄應拋出 ConflictError"""
        user = make_user()
        mock_user_repo.get_by_uuid.return_value = user
        mock_repo.get_by_date.return_value = make_log()

        with pytest.raises(ConflictError, match="該日期已存在"):
            await service.create_log(user.user_uuid, BodyMetricCreate(weight=70.0))

        mock_repo.create.assert_not_called()

    async def test_creates_log_without_bmr_when_profile_incomplete(
        self,
        service: BodyMetricService,
        mock_repo: AsyncMock,
        mock_user_repo: AsyncMock,
    ) -> None:
        """個人資料不完整（無 gender）時，bmr/tdee 應為 None 但仍允許建立"""
        user = make_user(gender=None)
        mock_user_repo.get_by_uuid.return_value = user
        mock_repo.get_by_date.return_value = None
        mock_repo.create.side_effect = lambda data: BodyMetricLog(id=1, **data)

        result = await service.create_log(
            user.user_uuid, BodyMetricCreate(weight=70.0, height=175.0, activity_level="moderate")
        )

        assert result.bmr is None
        assert result.tdee is None

    async def test_inherits_height_from_latest_log_when_not_provided(
        self,
        service: BodyMetricService,
        mock_repo: AsyncMock,
        mock_user_repo: AsyncMock,
    ) -> None:
        """未傳入身高時，應從最近一筆紀錄繼承"""
        user = make_user()
        mock_user_repo.get_by_uuid.return_value = user
        mock_repo.get_by_date.return_value = None
        mock_repo.get_latest_log.return_value = make_log(height=180.0)

        captured: dict = {}

        async def capture_create(data: dict) -> BodyMetricLog:
            captured.update(data)
            return BodyMetricLog(id=1, **data)

        mock_repo.create.side_effect = capture_create

        # 只傳 weight，不傳 height
        await service.create_log(user.user_uuid, BodyMetricCreate(weight=72.0, activity_level="moderate"))

        assert captured.get("height") == 180.0

    async def test_uses_today_as_default_record_date(
        self,
        service: BodyMetricService,
        mock_repo: AsyncMock,
        mock_user_repo: AsyncMock,
    ) -> None:
        """未指定日期時，應預設為今日"""
        user = make_user()
        mock_user_repo.get_by_uuid.return_value = user
        mock_repo.get_by_date.return_value = None
        mock_repo.create.side_effect = lambda data: BodyMetricLog(**data)

        captured: dict = {}

        async def capture_create(data: dict) -> BodyMetricLog:
            captured.update(data)
            return BodyMetricLog(id=1, **data)

        # weight 以外的欄位未提供時，Service 會向 get_latest_log 補 height/activity_level
        mock_repo.get_latest_log.return_value = make_log(height=175.0, activity_level="moderate")

        mock_repo.create.side_effect = capture_create
        await service.create_log(user.user_uuid, BodyMetricCreate(weight=70.0))

        assert captured["record_date"] == datetime.now(UTC).date()


# ──────────────────────────────────────────────
#  update_log
# ──────────────────────────────────────────────


class TestUpdateLog:
    """BodyMetricService.update_log — 更新身體數據紀錄"""

    async def test_updates_log_and_recalculates_when_weight_changes(
        self,
        service: BodyMetricService,
        mock_repo: AsyncMock,
        mock_user_repo: AsyncMock,
    ) -> None:
        """更新體重時應觸發重算 BMR/TDEE"""
        user = make_user()
        log = make_log(user_id=1, weight=70.0)
        mock_user_repo.get_by_uuid.return_value = user
        mock_repo.get_by_id.return_value = log
        mock_repo.update.return_value = log

        await service.update_log(1, user.user_uuid, BodyMetricUpdate(weight=75.0))

        update_args = mock_repo.update.call_args[0][1]
        assert "bmr" in update_args
        assert "tdee" in update_args

    async def test_raises_when_log_not_found(
        self,
        service: BodyMetricService,
        mock_repo: AsyncMock,
    ) -> None:
        mock_repo.get_by_id.return_value = None

        with pytest.raises(NotFoundError, match="找不到該紀錄"):
            await service.update_log(999, make_user().user_uuid, BodyMetricUpdate(weight=70.0))

    async def test_raises_when_user_is_not_owner(
        self,
        service: BodyMetricService,
        mock_repo: AsyncMock,
        mock_user_repo: AsyncMock,
    ) -> None:
        """非擁有者且非 admin 應拋出 AccessDeniedError"""
        log = make_log(user_id=99)
        mock_repo.get_by_id.return_value = log

        with pytest.raises(AccessDeniedError, match="無權修改此紀錄"):
            user = make_user(id=1)
            mock_user_repo.get_by_uuid.return_value = user
            await service.update_log(1, user.user_uuid, BodyMetricUpdate(weight=70.0))

    async def test_admin_can_update_others_log(
        self,
        service: BodyMetricService,
        mock_repo: AsyncMock,
        mock_user_repo: AsyncMock,
    ) -> None:
        """admin 可以修改任何人的紀錄"""
        admin = make_user(id=2, role_name="admin")
        mock_user_repo.get_by_uuid.return_value = admin
        log = make_log(user_id=1, weight=69.0)
        mock_repo.get_by_id.return_value = log
        mock_repo.update.return_value = log

        await service.update_log(1, admin.user_uuid, BodyMetricUpdate(weight=70.0))

        mock_repo.update.assert_called_once()


# ──────────────────────────────────────────────
#  delete_log
# ──────────────────────────────────────────────


class TestDeleteLog:
    """BodyMetricService.delete_log — 刪除身體數據紀錄"""

    async def test_deletes_own_log_successfully(
        self,
        service: BodyMetricService,
        mock_repo: AsyncMock,
        mock_user_repo: AsyncMock,
    ) -> None:
        log = make_log(user_id=1)
        mock_repo.get_by_id.return_value = log
        mock_repo.delete.return_value = True

        user = make_user(id=1)
        mock_user_repo.get_by_uuid.return_value = user
        result = await service.delete_log(1, user.user_uuid)

        assert result is True
        mock_repo.delete.assert_called_once_with(1)

    async def test_raises_when_log_not_found(
        self,
        service: BodyMetricService,
        mock_repo: AsyncMock,
    ) -> None:
        mock_repo.get_by_id.return_value = None

        with pytest.raises(NotFoundError, match="找不到該紀錄"):
            await service.delete_log(999, make_user().user_uuid)

    async def test_raises_when_user_is_not_owner(
        self,
        service: BodyMetricService,
        mock_repo: AsyncMock,
        mock_user_repo: AsyncMock,
    ) -> None:
        log = make_log(user_id=99)
        mock_repo.get_by_id.return_value = log

        with pytest.raises(AccessDeniedError, match="無權刪除此紀錄"):
            user = make_user(id=1)
            mock_user_repo.get_by_uuid.return_value = user
            await service.delete_log(1, user.user_uuid)

    async def test_admin_can_delete_others_log(
        self,
        service: BodyMetricService,
        mock_repo: AsyncMock,
        mock_user_repo: AsyncMock,
    ) -> None:
        admin = make_user(id=2, role_name="admin")
        mock_user_repo.get_by_uuid.return_value = admin
        log = make_log(user_id=1)
        mock_repo.get_by_id.return_value = log
        mock_repo.delete.return_value = True

        result = await service.delete_log(1, admin.user_uuid)

        assert result is True
