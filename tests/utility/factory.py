from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

import app.models  # noqa: F401  確保所有 ORM mapper 已註冊，單獨執行測試時 relationship 才找得到對應類別
from app.core.exceptions import AppExceptionError
from app.features.chat.models import ChatMessage, ChatRoom, ChatRoomMember
from app.features.coaching.models import (
    CoachingInvitation,
    CoachingRelationship,
    TrainingOverride,
    TrainingProgram,
    TrainingProgramDay,
    TrainingTemplate,
)
from app.features.date_invite.models import DateInvite
from app.features.fitness.models import Exercise
from app.features.health.models.body_metric_log import BodyMetricLog
from app.features.note.models import Note
from app.features.nutrition.models import DietLog, FoodCategory, FoodItem, FoodVendor, FoodVendorItem
from app.features.restaurant.models import Cart, CartItem, MealSession, MealSessionItem, MenuItem, RestaurantSettings
from app.features.user.models import SystemModule, User, UserModuleAccess, UserProfile, UserRole, UserSocialAccount
from app.shared.constants import (
    CartStatus,
    MealSessionStatus,
    MealType,
    ModuleAccessStatus,
    ModuleCode,
    NoteVisibility,
    RoleName,
    VendorChannel,
)
from app.shared.security import hash_password
from app.utils.date_utils import TPE_TZ, today_tpe
from tests.support.integration_database import AsyncSessionFactory

_DEFAULT_PASSWORD = "password123"


class TestFactoryError(AppExceptionError):
    """測試資料 factory 無法建立符合 domain invariant 的資料。"""

    status_code = 500
    code = "TEST_FACTORY_ERROR"
    message = "測試資料建立失敗"


@dataclass(frozen=True, slots=True)
class ApiUserCredentials:
    user_id: int
    username: str
    email: str
    password: str


def build_user(*, role_id: int, username: str | None, email: str, password: str) -> User:
    """建立尚未加入 Session 的 User。"""
    return User(
        user_uuid=uuid4(),
        username=username,
        email=email,
        password_hash=hash_password(password),
        is_active=True,
        role_id=role_id,
        permission_epoch=0,
    )


def build_user_social_account(*, user_id: int, provider: str, provider_id: str) -> UserSocialAccount:
    """建立尚未加入 Session 的第三方登入綁定。"""
    return UserSocialAccount(user_id=user_id, provider=provider, provider_id=provider_id, email=None)


def build_user_role(*, name: str, is_default: bool) -> UserRole:
    """建立尚未加入 Session 的角色（v1 API 不允許建立自訂角色，僅供 DB 約束測試）。"""
    return UserRole(name=name, display_name=name, permissions=[], is_default=is_default)


def build_user_module_access(
    *,
    user_id: int,
    module_id: int,
    status: ModuleAccessStatus = ModuleAccessStatus.ACTIVE,
) -> UserModuleAccess:
    """建立指定狀態的 Module access。"""
    return UserModuleAccess(
        user_id=user_id,
        module_id=module_id,
        status=status,
    )


def build_chat_room(*, owner_id: int, name: str, is_public: bool = True, password_hash: str | None = None) -> ChatRoom:
    """建立尚未加入 Session 的聊天室，供獨立連線並行測試使用；非公開房間可帶密碼雜湊。"""
    return ChatRoom(owner_id=owner_id, name=name, is_public=is_public, password_hash=password_hash)


def build_chat_room_member(*, room_id: int, user_id: int, banned_at: datetime | None = None) -> ChatRoomMember:
    """建立尚未加入 Session 的聊天室成員。"""
    return ChatRoomMember(room_id=room_id, user_id=user_id, banned_at=banned_at)


def build_coaching_relationship(
    *,
    coach_user_id: int,
    trainee_user_id: int,
    consent_version: int = 1,
    ended_at: datetime | None = None,
    ended_by_user_id: int | None = None,
    created_at: datetime | None = None,
) -> CoachingRelationship:
    """建立尚未加入 Session 的指導關係；預設為有效關係。"""
    relationship = CoachingRelationship(
        coach_user_id=coach_user_id,
        trainee_user_id=trainee_user_id,
        consent_version=consent_version,
        ended_at=ended_at,
        ended_by_user_id=ended_by_user_id,
    )
    if created_at is not None:
        relationship.created_at = created_at
    return relationship


def build_coaching_invitation(  # noqa: PLR0913
    *,
    coach_user_id: int,
    expires_at: datetime,
    token_hash: str | None = None,
    consent_version: int = 1,
    revoked_at: datetime | None = None,
    accepted_by_user_id: int | None = None,
    accepted_at: datetime | None = None,
    relationship_id: int | None = None,
    created_at: datetime | None = None,
) -> CoachingInvitation:
    """建立尚未加入 Session 的邀請；token_hash 省略時產生隨機 64 字元 hex。"""
    invitation = CoachingInvitation(
        coach_user_id=coach_user_id,
        token_hash=token_hash or uuid4().hex + uuid4().hex,
        expires_at=expires_at,
        consent_version=consent_version,
        revoked_at=revoked_at,
        accepted_by_user_id=accepted_by_user_id,
        accepted_at=accepted_at,
        relationship_id=relationship_id,
    )
    if created_at is not None:
        invitation.created_at = created_at
    return invitation


def build_exercise(*, creator_id: int, name: str, part: str | None = None, is_public: bool = True) -> Exercise:
    """建立尚未加入 Session 的動作（預設為 Public root）。"""
    return Exercise(
        name=name,
        part=part,
        is_public=is_public,
        creator_id=creator_id,
        last_editor_id=creator_id,
        parent_id=None,
        client_uuid=uuid4(),
    )


def build_food_vendor(
    *, code: str, name: str, channel: VendorChannel = VendorChannel.CONVENIENCE_STORE, is_active: bool = True
) -> FoodVendor:
    """建立尚未加入 Session 的食物廠商。"""
    return FoodVendor(code=code, name=name, channel=channel.value, is_active=is_active, sort_order=0)


def build_food_category(*, code: str, name: str, is_active: bool = True) -> FoodCategory:
    """建立尚未加入 Session 的食物分類。"""
    return FoodCategory(code=code, name=name, is_active=is_active, sort_order=0)


def build_diet_log(*, user_id: int, food_item_id: int, name: str, calories: Decimal) -> DietLog:
    """建立尚未加入 Session 的飲食紀錄（快照欄位寫入當下的名稱與熱量）。"""
    return DietLog(
        user_id=user_id,
        food_item_id=food_item_id,
        meal_type="lunch",
        record_at=datetime(2026, 10, 1, 12, 0, tzinfo=UTC),
        serving_count=Decimal("1.00"),
        snapshot_food_name=name,
        snapshot_unit="公克",
        logged_calories=calories,
        logged_protein=Decimal("1.00"),
        logged_fat=Decimal("1.00"),
        logged_carbs=Decimal("1.00"),
        logged_sodium=Decimal("0"),
        client_uuid=uuid4(),
    )


def build_food_vendor_item(
    *, vendor_id: int, food_item_id: int | None = None, vendor_product_code: str | None = None, raw: str | None = None
) -> FoodVendorItem:
    """建立尚未加入 Session 的食物廠商關聯。"""
    return FoodVendorItem(
        food_item_id=food_item_id,
        vendor_id=vendor_id,
        vendor_product_code=vendor_product_code,
        vendor_category_raw=raw,
    )


def build_food_item(  # noqa: PLR0913
    *,
    name: str,
    id: int | None = None,
    creator_id: int | None = None,
    last_editor_id: int | None = None,
    brand: str | None = None,
    category_id: int | None = None,
    manufacturer: str | None = None,
    calories: Decimal = Decimal("100.0"),
    protein: Decimal = Decimal("1.00"),
    fat: Decimal = Decimal("1.00"),
    carbohydrates: Decimal = Decimal("1.00"),
    total_servings: Decimal = Decimal("1.00"),
    is_public: bool = True,
    parent_id: int | None = None,
    allergens: list[str] | None = None,
) -> FoodItem:
    """建立尚未加入 Session 的食物（預設 Public root；營養素用最小合法值，可覆寫；過敏原預設 NULL=未知）。"""
    return FoodItem(
        id=id,
        name=name,
        brand=brand,
        category_id=category_id,
        manufacturer=manufacturer,
        calories=calories,
        protein=protein,
        fat=fat,
        carbohydrates=carbohydrates,
        serving_amount=Decimal("100.00"),
        serving_unit="公克",
        total_servings=total_servings,
        is_public=is_public,
        creator_id=creator_id,
        last_editor_id=last_editor_id,
        parent_id=parent_id,
        allergens=allergens,
        client_uuid=uuid4(),
    )


def build_restaurant_settings(*, id: int) -> RestaurantSettings:
    """餐廳設定只有一列（由 migration 建立）；這裡只供驗證單列約束的測試建立多餘的列。"""
    return RestaurantSettings(id=id)


def build_restaurant_menu_item(*, name: str) -> MenuItem:
    """建立真實並行測試所需的 Menu Item。"""
    return MenuItem(
        name=name,
        price=120,
        calories=Decimal("650.5"),
        protein=Decimal("32.25"),
        fat=Decimal("20.50"),
        carbohydrates=Decimal("80.75"),
        sodium=Decimal("900"),
    )


def build_training_set_row[T](
    model: Callable[..., T],
    *,
    exercise_id: int,
    set_order: int = 1,
    reps: int = 10,
    weight: Decimal | None = None,
    rpe: Decimal | None = None,
    rest_seconds: int | None = None,
) -> T:
    """建立模板、計畫某天或特別安排的一組目標（model 為三張組數子表之一）。"""
    return model(
        exercise_id=exercise_id,
        set_order=set_order,
        reps=reps,
        weight=weight,
        rpe=rpe,
        rest_seconds=rest_seconds,
    )


def build_training_template(*, coach_user_id: int, title: str | None = None) -> TrainingTemplate:
    return TrainingTemplate(coach_user_id=coach_user_id, title=title, version=1, sets=[])


def build_training_program(*, relationship_id: int, days: list[TrainingProgramDay] | None = None) -> TrainingProgram:
    return TrainingProgram(relationship_id=relationship_id, version=1, days=days or [])


def build_training_day(*, weekday: int, sets: list[Any] | None = None) -> TrainingProgramDay:
    return TrainingProgramDay(weekday=weekday, sets=sets or [])


def build_training_override(
    *, relationship_id: int, override_date: date, sets: list[Any] | None = None
) -> TrainingOverride:
    return TrainingOverride(relationship_id=relationship_id, override_date=override_date, sets=sets or [])


def build_user_profile(*, user_id: int, nickname: str | None) -> UserProfile:
    """建立尚未加入 Session 的 UserProfile。"""
    return UserProfile(user_id=user_id, nickname=nickname)


def build_note(
    *,
    user_id: int,
    title: str,
    content: str,
    tags: list[str] | None,
    visibility: NoteVisibility,
    updated_at: datetime | None = None,
) -> Note:
    """建立尚未加入 Session 的 Note。"""
    note = Note(
        client_uuid=uuid4(),
        user_id=user_id,
        title=title,
        content=content,
        tags=tags,
        visibility=visibility.value,
    )
    if updated_at is not None:
        note.updated_at = updated_at
    return note


class ApiUserFactory:
    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def create(
        self,
        *,
        module_codes: frozenset[ModuleCode] = frozenset(),
        module_accesses: Mapping[ModuleCode, ModuleAccessStatus] | None = None,
        nickname: str | None = None,
    ) -> ApiUserCredentials:
        access_statuses = self._merge_module_accesses(module_codes, module_accesses)
        suffix = uuid4().hex[:12]
        username = f"api_user_{suffix}"
        email = f"{username}@example.com"
        async with self._session_factory() as session:
            role_id = await self._get_user_role_id(session)
            module_ids = await self._get_module_ids(session, access_statuses)
            user = build_user(
                role_id=role_id,
                username=username,
                email=email,
                password=_DEFAULT_PASSWORD,
            )
            session.add(user)
            await session.flush()
            related: list[object] = [
                build_user_module_access(
                    user_id=user.id,
                    module_id=module_ids[code],
                    status=access_statuses[code],
                )
                for code in sorted(access_statuses, key=lambda item: item.value)
            ]
            if nickname is not None:
                related.append(build_user_profile(user_id=user.id, nickname=nickname))
            session.add_all(related)
            await session.commit()
            return ApiUserCredentials(user.id, username, email, _DEFAULT_PASSWORD)

    async def set_active(self, user_id: int, *, is_active: bool) -> None:
        """修改測試 User 狀態並提交 savepoint，讓下一個 request 可讀到 arrange。"""
        async with self._session_factory() as session:
            await session.execute(update(User).where(User.id == user_id).values(is_active=is_active))
            await session.commit()

    @staticmethod
    async def _get_user_role_id(session: AsyncSession) -> int:
        role_id = await session.scalar(select(UserRole.id).where(UserRole.name == RoleName.USER))
        if role_id is None:
            raise TestFactoryError("lifespan baseline 缺少 User Role")
        return role_id

    @staticmethod
    async def _get_module_ids(
        session: AsyncSession,
        module_codes: Collection[ModuleCode],
    ) -> dict[ModuleCode, int]:
        if not module_codes:
            return {}
        modules = (await session.scalars(select(SystemModule).where(SystemModule.code.in_(module_codes)))).all()
        module_ids = {ModuleCode(module.code): module.id for module in modules}
        missing = set(module_codes).difference(module_ids)
        if missing:
            missing_codes = ", ".join(sorted(code.value for code in missing))
            raise TestFactoryError(f"lifespan baseline 缺少 Modules: {missing_codes}")
        return module_ids

    @staticmethod
    def _merge_module_accesses(
        module_codes: frozenset[ModuleCode],
        module_accesses: Mapping[ModuleCode, ModuleAccessStatus] | None,
    ) -> dict[ModuleCode, ModuleAccessStatus]:
        access_statuses = {code: ModuleAccessStatus.ACTIVE for code in module_codes}
        if module_accesses is None:
            return access_statuses
        duplicate_codes = module_codes.intersection(module_accesses)
        if duplicate_codes:
            duplicate_values = ", ".join(sorted(code.value for code in duplicate_codes))
            raise TestFactoryError(f"Module access 重複指定: {duplicate_values}")
        access_statuses.update(module_accesses)
        return access_statuses


class LegacyRoleFactory:
    """直接以 ORM 建立 v1 API 已不允許建立、但可能殘留於 DB 的歷史自訂角色，供 Admin Role 刪除規則測試。"""

    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def create_unbound(self, *, name: str) -> int:
        async with self._session_factory() as session:
            role = UserRole(name=name, display_name=name, permissions=[], is_default=False)
            session.add(role)
            await session.commit()
            return role.id

    async def create_bound(self, *, name: str) -> int:
        async with self._session_factory() as session:
            role = UserRole(name=name, display_name=name, permissions=[], is_default=False)
            session.add(role)
            await session.flush()
            suffix = uuid4().hex[:12]
            user = build_user(
                role_id=role.id,
                username=f"legacy_{suffix}",
                email=f"legacy_{suffix}@example.com",
                password=_DEFAULT_PASSWORD,
            )
            session.add(user)
            await session.commit()
            return role.id


class FoodCatalogFactory:
    """以 ORM 建立已提交（相對於測試外層交易）的 Vendor 與 Public 食物，供食物推薦 API E2E 的 arrange 使用。"""

    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def create_vendor(
        self, *, is_active: bool = True, channel: VendorChannel = VendorChannel.CONVENIENCE_STORE
    ) -> int:
        suffix = uuid4().hex[:8]
        async with self._session_factory() as session:
            vendor = build_food_vendor(code=f"v_{suffix}", name=f"廠商{suffix}", channel=channel, is_active=is_active)
            session.add(vendor)
            await session.flush()
            vendor_id = vendor.id
            await session.commit()
            return vendor_id

    async def create_category(self) -> int:
        suffix = uuid4().hex[:8]
        async with self._session_factory() as session:
            category = build_food_category(code=f"c_{suffix}", name=f"分類{suffix}")
            session.add(category)
            await session.flush()
            category_id = category.id
            await session.commit()
            return category_id

    async def create_food(  # noqa: PLR0913
        self,
        *,
        name: str,
        vendor_ids: list[int],
        calories: str = "100.0",
        protein: str = "1.00",
        fat: str = "1.00",
        carbohydrates: str = "1.00",
        total_servings: str = "1.00",
        is_public: bool = True,
        creator_id: int | None = None,
        category_id: int | None = None,
        allergens: list[str] | None = None,
    ) -> int:
        async with self._session_factory() as session:
            food = build_food_item(
                name=name,
                creator_id=creator_id,
                category_id=category_id,
                allergens=allergens,
                calories=Decimal(calories),
                protein=Decimal(protein),
                fat=Decimal(fat),
                carbohydrates=Decimal(carbohydrates),
                total_servings=Decimal(total_servings),
                is_public=is_public,
            )
            session.add(food)
            await session.flush()
            session.add_all([build_food_vendor_item(vendor_id=v, food_item_id=food.id) for v in vendor_ids])
            food_id = food.id
            await session.commit()
            return food_id


class ChatFactory:
    """直接以 ORM 建立聊天室 / 成員 / 訊息，繞過 WS `authorize_and_join`，
    供 REST 端點授權矩陣測試的 arrange 使用。"""

    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def create_room(
        self,
        *,
        owner_id: int,
        name: str = "測試房間",
        is_public: bool = True,
    ) -> int:
        async with self._session_factory() as session:
            room = ChatRoom(owner_id=owner_id, name=name, is_public=is_public)
            session.add(room)
            await session.flush()
            room_id = room.id
            await session.commit()
            return room_id

    async def add_member(
        self,
        *,
        room_id: int,
        user_id: int,
        display_name: str | None = "成員",
        banned_at: datetime | None = None,
    ) -> int:
        async with self._session_factory() as session:
            member = ChatRoomMember(room_id=room_id, user_id=user_id, display_name=display_name, banned_at=banned_at)
            session.add(member)
            await session.flush()
            member_id = member.id
            await session.commit()
            return member_id

    async def create_message(self, *, room_id: int, user_id: int, content: str = "hello") -> int:
        async with self._session_factory() as session:
            message = ChatMessage(room_id=room_id, user_id=user_id, content=content)
            session.add(message)
            await session.flush()
            message_id = message.id
            await session.commit()
            return message_id


class DateInviteFactory:
    """[測試專用] 直接改寫既有約會邀請的資料庫欄位，模擬 Pydantic 建立驗證會擋下、
    但仍需要覆蓋到的邊界狀態（例如已過期的邀請連結）。"""

    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def age_expiry(self, *, invite_id: int, expires_at: datetime) -> None:
        async with self._session_factory() as session:
            invite = await session.get(DateInvite, invite_id)
            if invite is None:
                raise TestFactoryError("找不到指定的約會邀請任務")
            invite.expires_at = expires_at
            await session.commit()


class MealSessionFactory:
    """[測試專用] 直接建立任意狀態與時間的訂購餐次，供截止已過等 Service 無法建立的情境使用。"""

    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def create(
        self,
        *,
        service_date: date | None = None,
        meal_type: MealType = MealType.LUNCH,
        status: MealSessionStatus = MealSessionStatus.DRAFT,
        order_cutoff_at: datetime | None = None,
        pickup_start_at: datetime | None = None,
        pickup_end_at: datetime | None = None,
        deleted_at: datetime | None = None,
    ) -> int:
        day = service_date if service_date is not None else today_tpe() + timedelta(days=3)
        async with self._session_factory() as session:
            meal_session = MealSession(
                service_date=day,
                meal_type=meal_type,
                status=status,
                order_cutoff_at=order_cutoff_at
                if order_cutoff_at is not None
                else datetime.combine(day, time(10, 30), tzinfo=TPE_TZ),
                pickup_start_at=pickup_start_at
                if pickup_start_at is not None
                else datetime.combine(day, time(11, 30), tzinfo=TPE_TZ),
                pickup_end_at=pickup_end_at
                if pickup_end_at is not None
                else datetime.combine(day, time(13, 30), tzinfo=TPE_TZ),
                deleted_at=deleted_at,
            )
            session.add(meal_session)
            await session.flush()
            meal_session_id = meal_session.id
            await session.commit()
            return meal_session_id


class MealSessionItemFactory:
    """[測試專用] 直接建立餐次備料量，可設定已售份數並略過 Service 規則。"""

    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def create(
        self,
        *,
        meal_session_id: int,
        menu_item_id: int,
        capacity: int = 30,
        sold_qty: int = 0,
        is_open_for_new: bool = True,
    ) -> int:
        async with self._session_factory() as session:
            item = MealSessionItem(
                meal_session_id=meal_session_id,
                menu_item_id=menu_item_id,
                capacity=capacity,
                sold_qty=sold_qty,
                is_open_for_new=is_open_for_new,
            )
            session.add(item)
            await session.flush()
            item_id = item.id
            await session.commit()
            return item_id


class CartFactory:
    """直接建立任意狀態及到期時間的購物車與明細。"""

    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def create(
        self,
        *,
        user_id: int,
        meal_session_id: int,
        expires_at: datetime,
        lines: Mapping[int, int],
        status: CartStatus = CartStatus.ACTIVE,
    ) -> int:
        async with self._session_factory() as session:
            cart = Cart(user_id=user_id, meal_session_id=meal_session_id, expires_at=expires_at, status=status)
            session.add(cart)
            await session.flush()
            session.add_all(
                [
                    CartItem(cart_id=cart.id, meal_session_item_id=item_id, quantity=qty)
                    for item_id, qty in lines.items()
                ]
            )
            cart_id = cart.id
            await session.commit()
            return cart_id


class NoteFactory:
    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def create(
        self,
        *,
        user_id: int,
        title: str,
        content: str,
        tags: list[str] | None,
        visibility: NoteVisibility,
        updated_at: datetime | None = None,
    ) -> int:
        async with self._session_factory() as session:
            note = build_note(
                user_id=user_id,
                title=title,
                content=content,
                tags=tags,
                visibility=visibility,
                updated_at=updated_at,
            )
            session.add(note)
            await session.flush()
            note_id = note.id
            await session.commit()
            return note_id


class BodyMetricFactory:
    """[測試專用] 直接寫入 body_metric_logs，可覆寫 updated_at，供 Pull sync 分頁游標邊界測試
    建立大量相同 updated_at 的資料（Pydantic 建立流程一次只會用當下時間，無法控制到這個精度）。"""

    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def create(
        self,
        *,
        user_id: int,
        record_date: date,
        weight: Decimal = Decimal("70.0"),
        updated_at: datetime | None = None,
    ) -> tuple[int, str]:
        async with self._session_factory() as session:
            log = BodyMetricLog(
                client_uuid=uuid4(),
                user_id=user_id,
                record_date=record_date,
                weight=weight,
            )
            if updated_at is not None:
                log.updated_at = updated_at
            session.add(log)
            await session.flush()
            log_id = log.id
            client_uuid = str(log.client_uuid)
            await session.commit()
            return log_id, client_uuid
