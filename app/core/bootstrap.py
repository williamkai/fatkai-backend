from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import exceptions as exc
from app.core.config import settings
from app.core.security import hash_password
from app.repositories.user_repo import UserRepository
from app.repositories.user_role_repo import UserRoleRepository

INITIAL_ROLES = [
    {"name": "admin", "display_name": "超級管理員", "permissions": ["all"], "is_default": False},
    {"name": "user", "display_name": "一般會員", "permissions": [], "is_default": True},
]


async def init_system_data(session: AsyncSession) -> None:
    """
    系統啟動時的初始化任務 (原子性優化版本)
    """
    logger.info("⚙️ Running System Bootstrap...")
    try:
        # 1. 執行子任務，全部使用 use_flush=True
        await _init_roles(session)
        await _init_superuser(session)

        # 💡 2. 只有走到這裡，才正式「結帳」
        await session.commit()
        logger.info("✅ System Bootstrap completed successfully.")

    except Exception as e:
        # 💡 3. 只要任何一步出錯，全部撤銷，保證資料庫乾淨
        await session.rollback()
        logger.critical(f"❌ Bootstrap Failed (Rollbacked): {e}")
        # 💡 4. 拋出異常，讓 lifespan 捕捉並強制中斷啟動，避免殭屍服務
        raise exc.DatabaseError(message=f"系統初始化失敗，程序中斷: {str(e)}") from e


async def _init_roles(session: AsyncSession) -> None:
    repo = UserRoleRepository(session)
    for role_data in INITIAL_ROLES:
        if not await repo.get_by_name(role_data["name"]):
            logger.info(f"   ↳ Buffering '{role_data['name']}' role...")
            # 💡 使用 use_flush=True，資料先存入 Buffer，尚未正式 Commit
            await repo.create(role_data, use_flush=True)


async def _init_superuser(session: AsyncSession) -> None:
    user_repo = UserRepository(session)
    role_repo = UserRoleRepository(session)

    admin_email = settings.project.init_admin.email
    if await user_repo.get_by_email(admin_email):
        return

    admin_role = await role_repo.get_by_name("admin")
    if not admin_role:
        # 這裡不需要 rollback，因為外層的 init_system_data 會處理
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
        use_flush=True,  # 💡 同樣先放進購物車
    )
