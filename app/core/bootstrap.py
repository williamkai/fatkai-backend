from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import exceptions as exc
from app.core.config import settings
from app.core.constants import RoleName
from app.core.security import hash_password
from app.database.session import transactional
from app.repositories.user_repo import UserRepository
from app.repositories.user_role_repo import UserRoleRepository

INITIAL_ROLES = [
    {
        "name": RoleName.ADMIN.value,
        "display_name": "超級管理員",
        "permissions": ["all"],
        "is_default": False,
    },
    {
        "name": RoleName.USER.value,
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
            await _init_superuser(session)
        logger.info("✅ System Bootstrap completed successfully.")
    except Exception as e:
        logger.critical(f"❌ Bootstrap Failed (Rollbacked): {e}")
        raise exc.DatabaseError(message=f"系統初始化失敗，程序中斷: {str(e)}") from e


async def _init_roles(session: AsyncSession) -> None:
    repo = UserRoleRepository(session)
    for role_data in INITIAL_ROLES:
        if not await repo.get_by_name(role_data["name"]):
            logger.info(f"   ↳ Buffering '{role_data['name']}' role...")
            await repo.create(role_data, use_flush=True)


async def _init_superuser(session: AsyncSession) -> None:
    user_repo = UserRepository(session)
    role_repo = UserRoleRepository(session)

    admin_email = settings.project.init_admin.email
    if await user_repo.get_by_email(admin_email):
        return

    admin_role = await role_repo.get_by_name(RoleName.ADMIN.value)
    if not admin_role:
        raise exc.DatabaseError(message="無法建立超級管理員：找不到 'admin' 角色")

    logger.info(f"   ↳ Buffering Superuser: {admin_email}")
    await user_repo.create(
        {
            "username": settings.project.init_admin.username,
            "email": admin_email,
            "password_hash": hash_password(settings.project.init_admin.password),
            "is_active": True,
            "role_id": admin_role.id,
        },
        use_flush=True,
    )
