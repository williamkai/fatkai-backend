# app/core/bootstrap.py
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import hash_password
from app.repositories.user_repo import UserRepository
from app.repositories.user_role_repo import UserRoleRepository

INITIAL_ROLES = [
    {
        "name": "admin",
        "display_name": "超級管理員",
        "permissions": ["all"],
        "is_default": False
    },
    {
        "name": "user",
        "display_name": "一般會員",
        "permissions": [],
        "is_default": True
    },
]


async def init_system_data(session: AsyncSession) -> None:
    """
    系統啟動時的初始化任務：
    1. 建立預設角色 (Admin, User)
    2. 建立超級管理員
    """
    logger.info("⚙️ Running System Bootstrap...")

    # 🔥 [修正] 不要並用參數 session 和內部的 AsyncSessionLocal
    # 直接使用參數傳進來的 session，讓生命週期由外部控制
    try:
        # 1. 初始化角色
        await _init_roles(session)
        # 2. 初始化超級管理員
        await _init_superuser(session)

    except Exception as e:
        logger.error(f"❌ Bootstrap Failed: {e}")
        # 視需求決定是否要 raise e
        # raise e


async def _init_roles(session: AsyncSession) -> None:
    # 🔥 [修正] Repo 已經自己綁定 Model 了，這裡只要傳 session
    repo = UserRoleRepository(session)

    for role_data in INITIAL_ROLES:
        if not await repo.get_by_name(role_data["name"]):
            logger.info(f"   ↳ Creating '{role_data['name']}' role...")
            await repo.create(role_data)


async def _init_superuser(session: AsyncSession) -> None:
    # 🔥 [修正] Repo 已經自己綁定 Model 了，這裡只要傳 session
    user_repo = UserRepository(session)
    role_repo = UserRoleRepository(session)

    admin_email = settings.project.init_admin.email

    # 如果管理員已存在，直接跳過
    if await user_repo.get_by_email(admin_email):
        return

    logger.info(f"   ↳ Creating Superuser: {admin_email}")

    # 取得 admin role 的 ID
    admin_role = await role_repo.get_by_name("admin")
    if not admin_role:
        logger.warning("⚠️ Admin role not found, skipping superuser creation.")
        return

    # 建立管理員
    await user_repo.create({
        "username": settings.project.init_admin.username,
        "email": admin_email,
        # 這裡記得 key 是 password_hash，對應 User Model
        "password_hash": hash_password(settings.project.init_admin.password),
        "is_active": True,
        "role_id": admin_role.id
    })
