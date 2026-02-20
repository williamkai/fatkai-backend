# app/api/dependencies/core.py
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db

# 唯一的職責：提供資料庫連線
DBSessionDep = Annotated[AsyncSession, Depends(get_db)]
