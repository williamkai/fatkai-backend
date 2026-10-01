# tests/integration/service/test_admin_service_bulk_grant_integration.py
"""AdminService 批量授權併發衝突整合測試（真實 AsyncSession + Repository，不經 HTTP）。

H-01 迴歸：驗證 `_resolve_grant_insert_conflict` 改用 `session.begin_nested()`（SAVEPOINT）後，
批次迴圈中某使用者的並行 INSERT 衝突只會回滾該使用者自己的 SAVEPOINT，不會波及同一 session、
同一批次中排在他前面、已 flush 但尚未 commit 的其他使用者資料。
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.user.models import SystemModule, UserModuleAccess
from app.features.user.repositories import (
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserRepository,
    UserRoleRepository,
)
from app.features.user.schemas.admin_schema import ModuleAccessInput
from app.features.user.services import AdminService
from app.shared.constants import ModuleAccessStatus, ModuleCode
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory, build_user_module_access

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


def _admin_service(session: AsyncSession) -> AdminService:
    return AdminService(
        session,
        SystemModuleRepository(session),
        UserModuleAccessRepository(session),
        UserRepository(session),
        UserRoleRepository(session),
    )


async def _module_id(session: AsyncSession, code: ModuleCode) -> int:
    module_id = await session.scalar(select(SystemModule.id).where(SystemModule.code == code.value))
    assert module_id is not None
    return module_id


async def test_grant_module_access_uncommitted_given_conflict_on_later_user_will_keep_earlier_flushed_grant(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """H-01 迴歸：批次共用同一 session 處理 A 後（僅 flush 未 commit），
    B 因並行 INSERT 撞到唯一約束觸發衝突解決；解決後對整批唯一一次 commit，
    A 的授權列必須真實落地於 DB，而不是被 B 的衝突回滾波及、靜默消失。"""
    user_a = await api_user_factory.create()
    user_b = await api_user_factory.create()
    module_input = ModuleAccessInput(module_code=ModuleCode.DIET_LOG)

    async with transactional_session_factory() as session:
        module_id = await _module_id(session, ModuleCode.DIET_LOG)
        admin_svc = _admin_service(session)

        # 批次處理 A：僅 flush，模擬 bulk 迴圈尚未 commit 前的狀態。
        access_a, _epoch_a = await admin_svc._grant_module_access_uncommitted(user_a.user_id, module_input)
        assert access_a.status == ModuleAccessStatus.ACTIVE

        # 模擬「B 的 INSERT 在另一個並行請求（例如使用者自己呼叫 apply_module）搶先落地」：
        # 在同一 session 內先真的建立這筆衝突列，讓後續 admin_svc 對 B 的 create() 觸發真實 IntegrityError。
        session.add(
            build_user_module_access(user_id=user_b.user_id, module_id=module_id, status=ModuleAccessStatus.PENDING)
        )
        await session.flush()

        # 讓 B 這次呼叫的「初次存在性檢查」查無資料（模擬 race window），
        # 之後（衝突解決與最終讀回）都改用真實查詢，才能真正走到 create() 觸發衝突。
        umar = admin_svc.user_module_access_repo
        real_get_record = umar.get_record
        call_count = {"n": 0}

        async def _get_record_first_call_misses(user_id: int, mid: int) -> UserModuleAccess | None:
            call_count["n"] += 1
            if call_count["n"] == 1:
                return None
            return await real_get_record(user_id, mid)

        monkeypatch.setattr(umar, "get_record", _get_record_first_call_misses)

        # 批次處理 B：應該撞到唯一約束、走 `_resolve_grant_insert_conflict`，
        # 只回滾 B 這筆 SAVEPOINT，把既有 PENDING winner 升為 ACTIVE。
        access_b, _epoch_b = await admin_svc._grant_module_access_uncommitted(user_b.user_id, module_input)
        assert access_b.status == ModuleAccessStatus.ACTIVE

        # 對應 `_commit_bulk_with_epochs`：整批僅在最後 commit 一次。
        await session.commit()

    # 用全新 session 重新查詢，確認 A 的授權列在 commit 後真的落地於 DB，
    # 沒有被 B 觸發的 SAVEPOINT 回滾靜默抹除。
    async with transactional_session_factory() as verify_session:
        persisted_a = await UserModuleAccessRepository(verify_session).get_record(user_a.user_id, module_id)
        assert persisted_a is not None
        assert persisted_a.status == ModuleAccessStatus.ACTIVE
