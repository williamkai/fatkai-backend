# app/core/bootstrap.py
from loguru import logger

from app.core.config import settings
from app.core.security import hash_password
from app.database.session import AsyncSessionLocal
from app.models.user import User
from app.models.user_role import UserRole
from app.repositories import UserRepository, UserRoleRepository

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


async def init_system_data() -> None:
    """
    [系統啟動初始化入口]
    這裡負責呼叫各種初始化函式，避免汙染 factory.py
    """
    logger.info("⚙️ Running System Bootstrap...")

    async with AsyncSessionLocal() as session:
        try:
            # 1. 初始化角色
            await _init_roles(session)
            # 2. 初始化超級管理員
            await _init_superuser(session)

            # 未來可以在這裡加更多：
            # await _init_system_modules(session)

        except Exception as e:
            logger.error(f"❌ Bootstrap Failed: {e}")
            # 視需求決定是否要 raise e 讓系統啟動失敗 (目前選擇僅紀錄 Log)


async def _init_roles(session):
    repo = UserRoleRepository(UserRole, session)

    # 🔥 [優化] 用迴圈取代重複的 if 判斷
    for role_data in INITIAL_ROLES:
        if not await repo.get_by_name(role_data["name"]):
            logger.info(f"   ↳ Creating '{role_data['name']}' role...")
            await repo.create(role_data)


async def _init_superuser(session):
    user_repo = UserRepository(User, session)
    role_repo = UserRoleRepository(UserRole, session)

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
        "hashed_password": hash_password(settings.project.init_admin.password),
        "is_active": True,
        "role_id": admin_role.id
    })
