from typing import Annotated
from functools import lru_cache
from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.database.session import get_db
from app.services.token_service import TokenService

# 資料庫依賴
DBSessionDep = Annotated[AsyncSession, Depends(get_db)]

# Token Service (因為它不依賴 DB，算是基礎工具，放這裡)
@lru_cache
def get_token_service() -> TokenService:
    return TokenService()