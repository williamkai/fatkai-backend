from collections.abc import MutableSequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DatabaseError


async def replace_collection[T](db: AsyncSession, collection: MutableSequence[T], new_items: list[T]) -> None:
    """全量替換子集合：先 flush 刪除舊列再新增，避免同一次 flush 先 INSERT 撞到 (父表, set_order) 唯一約束。"""
    collection.clear()
    await _flush(db)
    collection.extend(new_items)
    await _flush(db)


async def _flush(db: AsyncSession) -> None:
    """與 BaseRepository 的 flush 入口一致：錯誤包成 DatabaseError，commit 由上層負責。"""
    try:
        await db.flush()
    except Exception as e:
        raise DatabaseError() from e
