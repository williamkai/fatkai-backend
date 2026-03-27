# app/api/dependencies/core.py
from typing import Annotated

from fastapi import Depends
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.postgres import get_db
from app.database.redis import get_redis

# 唯一的職責：提供資料庫連線
DBSessionDep = Annotated[AsyncSession, Depends(get_db)]
RedisDep = Annotated[Redis, Depends(get_redis)]
