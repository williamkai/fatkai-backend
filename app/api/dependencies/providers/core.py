from typing import Annotated

from fastapi import Depends
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.realtime import ConnectionManager, connection_manager
from app.database.postgres import get_db
from app.database.redis import get_redis

# 唯一的職責：提供資料庫連線
DBSessionDep = Annotated[AsyncSession, Depends(get_db)]
RedisDep = Annotated[Redis, Depends(get_redis)]


def get_connection_manager() -> ConnectionManager:
    """回傳跨 request 共用的單一 worker 內連線清單（app 啟動時建立的 singleton）。
    WS endpoint（note_comment_ws／chat_room_ws）透過 ConnectionManagerDep 注入，
    RealtimeSubscriber（見 lifespan.py）也是拿同一個 connection_manager 物件，
    兩邊操作的是同一份記憶體資料，不是各自的副本。"""
    return connection_manager


ConnectionManagerDep = Annotated[ConnectionManager, Depends(get_connection_manager)]
