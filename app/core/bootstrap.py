from typing import Any

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import exceptions as exc
from app.core.config import settings
from app.database.postgres import transactional
from app.features.user.repositories.system_module_repo import SystemModuleRepository
from app.features.user.repositories.user_repo import UserRepository
from app.features.user.repositories.user_role_repo import UserRoleRepository
from app.shared.constants import MODULE_CATALOG, ModuleCode, Permission, RoleName
from app.shared.security import hash_password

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


async def init_system_data(session: AsyncSession) -> None:
    """系統啟動時的初始化任務 (原子性)"""
    logger.info("⚙️ Running System Bootstrap...")
    try:
        async with transactional(session):
            await _init_roles(session)
            await _init_system_modules(session)
            await _init_superuser(session)
            await _init_test_user(session)  # 新增測試使用者初始化
        logger.info("✅ System Bootstrap completed successfully.")
    except Exception as e:
        logger.critical(f"❌ Bootstrap Failed (Rollbacked): {e}")
        raise exc.DatabaseError(message=f"系統初始化失敗，程序中斷: {str(e)}") from e


async def _init_system_modules(session: AsyncSession) -> None:
    repo = SystemModuleRepository(session)
    for code in ModuleCode:
        if await repo.get_by_code(code):
            continue
        meta = MODULE_CATALOG.get(code, {"name": code.value, "description": ""})
        logger.info(f"   ↳ Buffering SystemModule: {code}")
        await repo.create(
            {
                "code": code,
                "name": meta["name"],
                "description": meta["description"],
                "is_active": True,
            }
        )


async def _init_roles(session: AsyncSession) -> None:
    repo = UserRoleRepository(session)
    for role_data in INITIAL_ROLES:
        if not await repo.get_by_name(role_data["name"]):
            logger.info(f"   ↳ Buffering '{role_data['name']}' role...")
            await repo.create(role_data)


async def _init_superuser(session: AsyncSession) -> None:
    user_repo = UserRepository(session)
    role_repo = UserRoleRepository(session)

    admin_email = settings.PROJECT.init_admin.email
    if await user_repo.get_by_email(admin_email):
        return

    admin_role = await role_repo.get_by_name(RoleName.ADMIN)
    if not admin_role:
        raise exc.RoleMissingError(message="無法建立超級管理員：找不到 'admin' 角色")

    logger.info(f"   ↳ Buffering Superuser: {admin_email}")
    await user_repo.create(
        {
            "username": settings.PROJECT.init_admin.username,
            "email": admin_email,
            "password_hash": hash_password(settings.PROJECT.init_admin.password),
            "is_active": True,
            "role_id": admin_role.id,
        },
    )


async def _init_test_user(session: AsyncSession) -> None:
    """初始化測試使用者（僅限非生產環境）"""
    if settings.MODE != "testing":
        return

    user_repo = UserRepository(session)
    role_repo = UserRoleRepository(session)

    test_username = "ts666"
    test_email = "ts666@example.com"

    # 檢查是否已存在
    if await user_repo.get_by_username(test_username):
        return

    user_role = await role_repo.get_by_name(RoleName.USER)
    if not user_role:
        raise exc.RoleMissingError(message="無法建立測試使用者：找不到 'user' 角色")

    logger.info(f"   ↳ Buffering Test User: {test_username}")
    await user_repo.create(
        {
            "username": test_username,
            "email": test_email,
            "password_hash": hash_password("123123"),
            "is_active": True,
            "role_id": user_role.id,
        },
    )
