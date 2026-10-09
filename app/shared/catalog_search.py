"""目錄型資源（食物庫、動作庫）共用的搜尋範圍與排序規則。

兩個 repository 原本各抄一份逐行相同的 scope 過濾與 ORDER BY；改一邊忘了另一邊就會讓
食物庫與動作庫行為分歧，因此集中在這裡。前端 PWA 本機排序（offline/mirror/catalogLocalList.ts）
必須與這裡保持同一套規則。

Model 需具備欄位：id、name、is_public、creator_id、parent_id、deleted_at、updated_at。
"""

from collections.abc import Sequence
from typing import Any, Literal

from sqlalchemy import ColumnElement, Select, and_, asc, case, desc, func, or_, select

from app.shared.constants import SearchScope
from app.shared.sql_like import LIKE_ESCAPE_CHAR, escape_like

# public／unused_public 不含「我的私人項目」，套用「我的優先」沒有意義
_SCOPES_WITHOUT_MINE_FIRST = frozenset({SearchScope.PUBLIC, SearchScope.UNUSED_PUBLIC})


def forked_parent_ids(model: Any, user_id: int) -> Select[Any]:
    """「我已經 Fork 過」的來源項目 ID（subquery）。"""
    return select(model.parent_id).where(
        model.creator_id == user_id,
        model.parent_id.is_not(None),
        model.deleted_at.is_(None),
    )


def apply_scope(
    stmt: Select[Any],
    model: Any,
    user_id: int,
    scope: SearchScope,
    *,
    used_ids: Select[Any] | None = None,
) -> Select[Any]:
    """依搜尋範圍加上過濾條件。

    used_ids：「我已使用過」的來源項目 ID subquery（如飲食紀錄／訓練組引用），僅 unused_public 需要。
    """
    my_private = and_(model.creator_id == user_id, model.is_public.is_(False))
    forked = forked_parent_ids(model, user_id)

    if scope == SearchScope.MINE:
        # 我的私人 + 我自己建立、但還沒被我 Fork 過的公開項目
        my_public_not_forked = and_(model.creator_id == user_id, model.is_public.is_(True), model.id.not_in(forked))
        return stmt.where(or_(my_private, my_public_not_forked))
    if scope == SearchScope.SMART:
        # 我的私人 + (公開 - 我已 Fork 過的來源)
        return stmt.where(or_(my_private, and_(model.is_public.is_(True), model.id.not_in(forked))))
    if scope == SearchScope.PUBLIC:
        return stmt.where(model.is_public.is_(True))
    if scope == SearchScope.UNUSED_PUBLIC:
        conditions = [model.is_public.is_(True), model.id.not_in(forked)]
        if used_ids is not None:
            conditions.append(model.id.not_in(used_ids))
        return stmt.where(*conditions)
    # ALL：所有公開 + 我的私人（不做 Fork 排除，單純聯集）
    return stmt.where(or_(model.is_public.is_(True), my_private))


def keyword_filter(columns: Sequence[Any], keyword: str) -> ColumnElement[bool]:
    """任一欄位 ILIKE %keyword%（LIKE 萬用字元已跳脫）。"""
    pattern = f"%{escape_like(keyword)}%"
    return or_(*(column.ilike(pattern, escape=LIKE_ESCAPE_CHAR) for column in columns))


def keyword_rank(name_column: Any, keyword: str) -> ColumnElement[int]:
    """關鍵字相關度：名稱完全符合(0) < 開頭符合(1) < 包含(2) < 其他欄位才符合(3)。"""
    escaped = escape_like(keyword)
    return case(
        (func.lower(name_column) == keyword.lower(), 0),
        (name_column.ilike(f"{escaped}%", escape=LIKE_ESCAPE_CHAR), 1),
        (name_column.ilike(f"%{escaped}%", escape=LIKE_ESCAPE_CHAR), 2),
        else_=3,
    )


def apply_order(  # noqa: PLR0913
    stmt: Select[Any],
    model: Any,
    user_id: int,
    *,
    scope: SearchScope,
    keyword: str | None,
    sort_by: str,
    order: Literal["asc", "desc"],
    mine_first: bool,
) -> Select[Any]:
    """ORDER BY：我的優先 → 關鍵字相關度 → sort_by → updated_at DESC → id。

    - SMART 只優先自己的 Private；Public 不因建立者或 creator_id 為 NULL 而額外分層。
    - ALL／MINE 的建立者優先：creator_id 為 NULL 時比較結果為 NULL，DESC 預設 NULLS FIRST，
      需明確排最後（S10）。
    - 相關度只在預設的 updated_at 排序時套用；使用者明確選其他欄位時要的是該欄位順序。
    """
    sort_column = getattr(model, sort_by, model.updated_at)
    sort_func = desc if order == "desc" else asc

    if mine_first and scope not in _SCOPES_WITHOUT_MINE_FIRST:
        priority = model.creator_id == user_id
        if scope == SearchScope.SMART:
            priority = and_(priority, model.is_public.is_(False))
        stmt = stmt.order_by(desc(priority).nulls_last())
    if keyword and sort_by == "updated_at":
        stmt = stmt.order_by(keyword_rank(model.name, keyword))
    stmt = stmt.order_by(sort_func(sort_column))
    if sort_by != "updated_at":
        stmt = stmt.order_by(desc(model.updated_at))
    return stmt.order_by(sort_func(model.id))
