import time
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

from sqlalchemy.ext.asyncio import AsyncSession

from app.database.postgres import AsyncSessionLocal
from app.features.chat.constants import CHAT_ROOM_CHANNEL_PATTERN
from app.features.chat.repositories import ChatRoomMemberRepository

CHAT_RECIPIENT_RECHECK_SECONDS = 5.0
"""有效成員資格的快取秒數；Ban 通知遺失時，舊連線最多在此秒數內仍可能收到訊息。"""

_CHANNEL_PREFIX, _CHANNEL_SUFFIX = CHAT_ROOM_CHANNEL_PATTERN.split("*")


class ChatRecipientGuard:
    """聊天室即時投遞前的成員資格重驗（H-002）。

    Ban／刪房間的 force-disconnect 只走 best-effort 的 Redis Pub/Sub，通知遺失時舊 WebSocket 會
    留在 hub 內繼續收訊；因此每次廣播前以 DB 為準重驗，資格不符者由 ConnectionManager 關閉連線。
    只快取「有效」結果 CHAT_RECIPIENT_RECHECK_SECONDS 秒，讓高頻訊息不必每則都查 DB；
    被封鎖者不快取，每次都重查。使用獨立短命 Session，不佔用任何 WebSocket 請求的連線。
    """

    def __init__(
        self,
        session_factory: Callable[[], AbstractAsyncContextManager[AsyncSession]] = AsyncSessionLocal,
        repo_factory: Callable[[AsyncSession], ChatRoomMemberRepository] = ChatRoomMemberRepository,
        recheck_seconds: float = CHAT_RECIPIENT_RECHECK_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._session_factory = session_factory
        self._repo_factory = repo_factory
        self._recheck_seconds = recheck_seconds
        self._clock = clock
        self._verified_until: dict[int, dict[int, float]] = {}

    async def __call__(self, channel: str, user_ids: set[int]) -> set[int]:
        room_id = self._parse_room_id(channel)
        now = self._clock()
        verified = self._verified_until.setdefault(room_id, {})
        for user_id in [uid for uid, expiry in verified.items() if expiry <= now]:
            del verified[user_id]
        allowed = {user_id for user_id in user_ids if user_id in verified}
        unchecked = user_ids - allowed
        if unchecked:
            async with self._session_factory() as session:
                active = await self._repo_factory(session).list_active_user_ids(room_id, unchecked)
            verified.update(dict.fromkeys(active, now + self._recheck_seconds))
            allowed |= active
        if not verified:
            self._verified_until.pop(room_id, None)
        return allowed

    @staticmethod
    def _parse_room_id(channel: str) -> int:
        raw = channel.removeprefix(_CHANNEL_PREFIX).removesuffix(_CHANNEL_SUFFIX)
        if not channel.startswith(_CHANNEL_PREFIX) or not channel.endswith(_CHANNEL_SUFFIX) or not raw.isdecimal():
            raise ValueError(f"無法解析聊天室頻道：{channel}")
        return int(raw)
