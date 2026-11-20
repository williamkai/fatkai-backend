"""PushSubscription endpoint 唯一約束的併發建立：兩條獨立 DB 連線同時訂閱同一個 endpoint。

harness 的 request Session 共用同一條連線，無法真的競爭唯一索引；這裡比照其他鎖交錯測試，用已提交的資料與
兩個獨立 Session，並以 pg_blocking_pids 確認落敗方確實卡在唯一索引上，之後走 IntegrityError 復原路徑。
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import delete, func, select

from app.database.postgres import AsyncSessionLocal
from app.features.notification.models import PushSubscription
from app.features.notification.repositories import PushSubscriptionRepository
from app.features.notification.schemas.push_subscription_schema import PushSubscriptionCreate
from app.features.notification.services.notification_service import NotificationService
from app.features.user.models import User
from app.integrations.webpush.client import WebPushClient
from app.shared.security import TokenUser
from tests.utility.factory import ApiUserFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


@pytest_asyncio.fixture(loop_scope="session")
async def two_committed_users(transactional_app: FastAPI) -> AsyncIterator[tuple[int, int]]:
    factory = ApiUserFactory(AsyncSessionLocal)
    first, second = await factory.create(), await factory.create()
    try:
        yield first.user_id, second.user_id
    finally:
        async with AsyncSessionLocal.begin() as session:
            await session.execute(delete(User).where(User.id.in_([first.user_id, second.user_id])))


def _token(user_id: int) -> TokenUser:
    return TokenUser(user_id=user_id, user_uuid="u", jti="j", role_name="user", active_modules=[])


async def _wait_until_blocked(pid: int | None) -> None:
    assert pid is not None
    async with asyncio.timeout(5), AsyncSessionLocal() as observer:
        while not await observer.scalar(select(func.pg_blocking_pids(pid))):
            await asyncio.sleep(0.01)


async def test_subscribe_given_concurrent_same_endpoint_will_recover_and_end_with_single_row_owned_by_loser(
    two_committed_users: tuple[int, int],
) -> None:
    """兩位使用者同時訂閱同一個 endpoint：落敗方復原後覆寫歸屬，資料庫恰好一筆、不出現 500。"""
    winner_id, loser_id = two_committed_users
    endpoint = f"https://fcm.googleapis.com/fcm/send/{uuid4().hex}"
    body = PushSubscriptionCreate(endpoint=endpoint, p256dh="loser-key", auth="loser-auth", user_agent=None)
    try:
        async with AsyncSessionLocal() as winner, AsyncSessionLocal() as loser:
            winner.add(PushSubscription(user_id=winner_id, endpoint=endpoint, p256dh="w", auth="w"))
            await winner.flush()
            loser_pid = await loser.scalar(select(func.pg_backend_pid()))
            service = NotificationService(loser, PushSubscriptionRepository(loser), WebPushClient())
            async with asyncio.TaskGroup() as group:
                pending = group.create_task(service.subscribe(_token(loser_id), body))
                await _wait_until_blocked(loser_pid)
                assert not pending.done()
                await winner.commit()
            assert pending.result().endpoint == endpoint

        async with AsyncSessionLocal() as session:
            rows = (
                (await session.execute(select(PushSubscription).where(PushSubscription.endpoint == endpoint)))
                .scalars()
                .all()
            )
        assert len(rows) == 1
        assert (rows[0].user_id, rows[0].p256dh) == (loser_id, "loser-key")
    finally:
        async with AsyncSessionLocal.begin() as session:
            await session.execute(delete(PushSubscription).where(PushSubscription.endpoint == endpoint))
