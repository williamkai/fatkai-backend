"""拒絕申請前應以鎖定後的最新狀態判斷撤銷與 epoch 行為。"""

import pytest
from sqlalchemy import select, update

from app.features.user.models import User, UserModuleAccess
from app.features.user.repositories import (
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserRepository,
    UserRoleRepository,
)
from app.features.user.schemas.admin_schema import ModuleAccessInput
from app.features.user.services.admin_service import AdminService
from app.shared.constants import ModuleAccessStatus, ModuleCode
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_revoke_module_access_given_stale_pending_identity_will_revoke_latest_active_and_bump_epoch(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    credentials = await api_user_factory.create(module_accesses={ModuleCode.FOOD_LIB: ModuleAccessStatus.PENDING})
    async with transactional_session_factory() as session:
        access_repo = UserModuleAccessRepository(session)
        service = AdminService(
            session, SystemModuleRepository(session), access_repo, UserRepository(session), UserRoleRepository(session)
        )
        records = await access_repo.get_records_by_user_id(credentials.user_id)
        stale_record = records[0]
        # 保留 identity map 的舊值，模擬預載後狀態已被另一個操作核准。
        await session.execute(
            update(UserModuleAccess)
            .where(
                UserModuleAccess.user_id == credentials.user_id, UserModuleAccess.module_id == stale_record.module_id
            )
            .values(status=ModuleAccessStatus.ACTIVE)
            .execution_options(synchronize_session=False)
        )
        assert stale_record.status == ModuleAccessStatus.PENDING

        record, new_epoch = await service._revoke_module_access_uncommitted(
            credentials.user_id, ModuleAccessInput(module_code=ModuleCode.FOOD_LIB)
        )

        assert record.status == ModuleAccessStatus.REVOKED
        assert record.admin_note == "管理員手動撤銷"
        assert new_epoch == 1
        assert await session.scalar(select(User.permission_epoch).where(User.id == credentials.user_id)) == 1
