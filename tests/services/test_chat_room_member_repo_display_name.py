# tests/services/test_chat_room_member_repo_display_name.py
"""ChatRoomMemberRepository.is_display_name_taken 的比對語意（以編譯後 SQL 驗證，不連 DB）。"""

from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.chat.repositories import ChatRoomMemberRepository


@pytest.mark.unit
@pytest.mark.asyncio
async def test_is_display_name_taken_given_name_will_compare_case_insensitively() -> None:
    """顯示名稱不分大小寫比對，避免以大小寫差異冒名（C-BE-01-chat-03）。"""
    session = AsyncMock(spec=AsyncSession)
    result = MagicMock()
    result.scalars.return_value.first.return_value = 1
    session.execute = AsyncMock(return_value=result)

    taken = await ChatRoomMemberRepository(session).is_display_name_taken(1, "Admin", exclude_user_id=2)

    sql = str(session.execute.await_args.args[0].compile(compile_kwargs={"literal_binds": True})).lower()
    assert taken is True
    assert "lower(chat_room_members.display_name)" in sql
    assert "'admin'" in sql
