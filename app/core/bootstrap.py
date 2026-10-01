from typing import Any
from uuid import NAMESPACE_DNS, UUID, uuid4, uuid5

from loguru import logger
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import exceptions as exc
from app.core.config import settings
from app.database.postgres import transactional
from app.features.user.services.module_availability_service import ModuleAvailabilityService
from app.models import FinanceCategory, SystemModule, User, UserRole
from app.shared.constants import MODULE_CATALOG, FinanceCategoryType, ModuleCode, Permission, RoleName
from app.shared.security import hash_password

# 系統預設分類
_I = FinanceCategoryType.INCOME
_E = FinanceCategoryType.EXPENSE
_SYSTEM_CATEGORIES: list[dict[str, Any]] = [
    # ── 收入分類 ──
    {"category_type": _I, "name": "薪資收入", "icon": "💼", "color": "#4CAF50", "sort_order": 1},
    {"category_type": _I, "name": "獎金/紅利", "icon": "🎁", "color": "#66BB6A", "sort_order": 2},
    {"category_type": _I, "name": "投資收益", "icon": "📈", "color": "#26A69A", "sort_order": 3},
    {"category_type": _I, "name": "副業收入", "icon": "🛠️", "color": "#42A5F5", "sort_order": 4},
    {"category_type": _I, "name": "禮金/紅包", "icon": "🧧", "color": "#EF5350", "sort_order": 5},
    {"category_type": _I, "name": "退款/回饋", "icon": "💰", "color": "#AB47BC", "sort_order": 6},
    {"category_type": _I, "name": "其他收入", "icon": "📥", "color": "#78909C", "sort_order": 99},
    # ── 支出分類 ──
    {"category_type": _E, "name": "餐飲", "icon": "🍜", "color": "#FF7043", "sort_order": 1},
    {"category_type": _E, "name": "交通", "icon": "🚌", "color": "#26A69A", "sort_order": 2},
    {"category_type": _E, "name": "購物", "icon": "🛍️", "color": "#EC407A", "sort_order": 3},
    {"category_type": _E, "name": "娛樂休閒", "icon": "🎮", "color": "#7E57C2", "sort_order": 4},
    {"category_type": _E, "name": "醫療健康", "icon": "💊", "color": "#EF5350", "sort_order": 5},
    {"category_type": _E, "name": "教育學習", "icon": "📚", "color": "#42A5F5", "sort_order": 6},
    {"category_type": _E, "name": "居住", "icon": "🏠", "color": "#FFA726", "sort_order": 7},
    {"category_type": _E, "name": "通訊", "icon": "📱", "color": "#66BB6A", "sort_order": 8},
    {"category_type": _E, "name": "保險", "icon": "🛡️", "color": "#78909C", "sort_order": 9},
    {"category_type": _E, "name": "金融手續費", "icon": "🏦", "color": "#8D6E63", "sort_order": 10},
    {"category_type": _E, "name": "其他支出", "icon": "📤", "color": "#90A4AE", "sort_order": 99},
]

INITIAL_ROLES: list[dict[str, Any]] = [
    {
        "name": RoleName.ADMIN,
        "display_name": "超級管理員",
        "permissions": [Permission.ALL],
        "is_default": False,
    },
    {
        "name": RoleName.USER,
        "display_name": "一般會員",
        "permissions": [],
        "is_default": True,
    },
]


def _system_category_client_uuid(category_type: str, name: str) -> UUID:
    """系統分類固定 client_uuid，避免每次 seed 產生新 UUID。"""
    return uuid5(NAMESPACE_DNS, f"finance-system:{category_type}:{name}")


async def init_system_data(session: AsyncSession) -> None:
    """系統啟動時的初始化任務 (原子性)"""
    logger.info("⚙️ Running System Bootstrap...")
    try:
        async with transactional(session):
            await _init_roles(session)
            await _init_system_modules(session)
            await _init_superuser(session)
            await _init_test_user(session)
            await _init_finance_categories(session)
        logger.info("✅ System Bootstrap completed successfully.")
    except Exception as e:
        logger.bind(operation="bootstrap", db_exception=type(e).__name__).critical("系統初始化失敗，已回滾")
        raise exc.DatabaseError(message="系統初始化失敗，程序中斷") from e


async def sync_module_availability(session: AsyncSession, redis: Redis) -> None:
    """以 DB `SystemModule.is_active` 重建 Redis 全域停用集合；DB 為唯一資料來源。"""
    result = await session.execute(select(SystemModule.code).where(SystemModule.is_active.is_(False)))
    disabled_codes = list(result.scalars().all())
    await ModuleAvailabilityService(redis).rebuild(disabled_codes)
    logger.info("   ↳ Module availability synced (disabled={count})", count=len(disabled_codes))


async def _init_roles(session: AsyncSession) -> None:
    """初始化系統角色（依賴 name 唯一約束）"""
    logger.info("   ↳ Synchronizing System Roles...")
    stmt = insert(UserRole).values(INITIAL_ROLES)
    stmt = stmt.on_conflict_do_nothing(index_elements=["name"])
    await session.execute(stmt)


async def _init_system_modules(session: AsyncSession) -> None:
    """初始化系統模組（依賴 code 唯一約束）"""
    logger.info("   ↳ Synchronizing System Modules...")
    modules_data = [
        {
            "code": code,
            "name": MODULE_CATALOG.get(code, {}).get("name", code.value),
            "description": MODULE_CATALOG.get(code, {}).get("description", ""),
            "is_active": True,
        }
        for code in ModuleCode
    ]
    stmt = insert(SystemModule).values(modules_data)
    stmt = stmt.on_conflict_do_nothing(index_elements=["code"])
    await session.execute(stmt)


async def _init_superuser(session: AsyncSession) -> None:
    """只在系統尚無 admin 時初始化唯一超級管理員。"""
    logger.info("   ↳ Synchronizing Superuser...")

    existing_admin_stmt = select(User.id).join(UserRole).where(UserRole.name == RoleName.ADMIN).limit(1)
    if (await session.execute(existing_admin_stmt)).scalar_one_or_none() is not None:
        return

    role_result = await session.execute(select(UserRole.id).where(UserRole.name == RoleName.ADMIN))
    admin_role_id = role_result.scalar_one_or_none()

    if not admin_role_id:
        raise exc.RoleMissingError(message="無法建立超級管理員：找不到 'admin' 角色")

    stmt = insert(User).values(
        user_uuid=uuid4(),
        username=settings.PROJECT.init_admin.username,
        email=settings.PROJECT.init_admin.email.lower(),
        password_hash=hash_password(settings.PROJECT.init_admin.password.get_secret_value()),
        is_active=True,
        role_id=admin_role_id,
    )
    stmt = stmt.on_conflict_do_nothing(index_elements=["email"])
    await session.execute(stmt)


async def _init_test_user(session: AsyncSession) -> None:
    """初始化測試使用者（僅限非生產環境，依賴 email 唯一約束）"""
    if settings.MODE != "testing":
        return

    logger.info("   ↳ Synchronizing Test User...")
    test_username = "ts666"
    test_email = "ts666@example.com"

    role_result = await session.execute(select(UserRole.id).where(UserRole.name == RoleName.USER))
    user_role_id = role_result.scalar_one_or_none()

    if not user_role_id:
        raise exc.RoleMissingError(message="無法建立測試使用者：找不到 'user' 角色")

    stmt = insert(User).values(
        user_uuid=uuid4(),
        username=test_username,
        email=test_email,
        password_hash=hash_password("123123"),
        is_active=True,
        role_id=user_role_id,
    )
    stmt = stmt.on_conflict_do_nothing(index_elements=["email"])
    await session.execute(stmt)


async def _init_finance_categories(session: AsyncSession) -> None:
    """初始化系統預設收支分類（partial unique index 保證冪等；併發時 ON CONFLICT DO NOTHING）。"""
    logger.info("   ↳ Synchronizing Finance Categories...")

    existing_result = await session.execute(
        select(FinanceCategory.name, FinanceCategory.category_type).where(
            FinanceCategory.is_system.is_(True),
            FinanceCategory.user_id.is_(None),
            FinanceCategory.parent_id.is_(None),
        )
    )
    existing_keys = {(row.name, row.category_type) for row in existing_result.all()}

    categories_data: list[dict[str, Any]] = []
    for cat in _SYSTEM_CATEGORIES:
        category_type = cat["category_type"].value
        name = cat["name"]
        if (name, category_type) in existing_keys:
            continue
        categories_data.append(
            {
                "user_id": None,
                "category_type": category_type,
                "name": name,
                "icon": cat.get("icon"),
                "color": cat.get("color"),
                "sort_order": cat.get("sort_order", 0),
                "is_system": True,
                "parent_id": None,
                "client_uuid": _system_category_client_uuid(category_type, name),
            }
        )

    if not categories_data:
        return

    stmt = insert(FinanceCategory).values(categories_data)
    stmt = stmt.on_conflict_do_nothing(
        index_elements=["name", "category_type"],
        index_where=text("user_id IS NULL AND parent_id IS NULL AND is_system IS TRUE AND deleted_at IS NULL"),
    )
    await session.execute(stmt)
