import asyncio
import contextlib
import json
import time
from typing import Any

from loguru import logger
from redis.asyncio import Redis

from app.core.realtime._constants import FORCE_DISCONNECT_EVENT
from app.core.realtime.connection_manager import ConnectionManager, RecipientGuard

_RECONNECT_DELAY_SECONDS = 3.0
_ALERT_AFTER_CONSECUTIVE_FAILURES = 3
_STABLE_AFTER_SECONDS = 30.0
"""訂閱成功後需持續運作超過這個秒數才算「穩定」，之後的中斷才會重新從第 1 次計算失敗次數。"""


class RealtimeSubscriber:
    """啟動時對指定 pattern 做 psubscribe；收到訊息後轉發給本 worker 的 ConnectionManager。

    每個 worker process 各自持有一份，彼此透過 Redis Pub/Sub 傳遞訊息，
    解決純記憶體 connection manager 無法跨 process 推播的問題。

    這是整條推播鏈「後段」的角色：publisher.py 的 publish_event() 只負責發布到 Redis，
    真正把訊息送回前端連線的動作在這裡完成。app 啟動時（app/core/setup/lifespan.py）
    會建立兩份實例：一份訂閱 note 留言的 pattern，一份訂閱 chat 房間的 pattern，
    各自跑一條獨立的背景迴圈（見 start()），彼此互不影響。
    """

    def __init__(
        self,
        redis: Redis,
        connection_manager: ConnectionManager,
        pattern: str,
        *,
        recipient_guard: RecipientGuard | None = None,
        revoked_close_code: int = 1008,
    ) -> None:
        self._redis = redis
        self._connection_manager = connection_manager
        self._pattern = pattern
        self._recipient_guard = recipient_guard
        self._revoked_close_code = revoked_close_code
        self._task: asyncio.Task[None] | None = None
        self._consecutive_failures = 0
        self._stable_after_seconds = _STABLE_AFTER_SECONDS
        self._subscribed_at: float | None = None
        self._stopping = False

    def start(self) -> None:
        """在背景建立一個永不 await 完成的 asyncio.Task，跑 _listen() 的無窮迴圈；
        呼叫後立刻返回，不會卡住 app 啟動流程（見 lifespan.py 的呼叫方式）。"""
        self._task = asyncio.create_task(self._listen())

    async def stop(self) -> None:
        """app 關閉時（lifespan 的 yield 之後）呼叫：取消背景任務並等它真正結束，
        避免 process 退出時留下一條還在跑的迴圈。"""
        if self._task is None:
            return
        # 先標記停止再取消：取消觸發的清理若拋出一般例外，會取代 CancelledError，
        # supervisor 靠這個旗標判斷不再重連，讓 task 結束、stop() 不會無限等待。
        self._stopping = True
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._task
        self._task = None

    async def _listen(self) -> None:
        """監聽迴圈的 supervisor：意外斷線（如 Redis pub/sub 連線中斷）時記錄警告、
        稍作等待後重新 psubscribe，避免單次斷線就讓整個 worker process 永久失去
        realtime 推播能力。CancelledError 是正常關閉流程的訊號，直接往外拋出，
        讓 stop() 能完成收尾，不會被此重連機制吞掉。

        部署換版時舊容器網路被拆掉會觸發一次性的斷線，屬預期內且會自動復原；未達
        _ALERT_AFTER_CONSECUTIVE_FAILURES 前只留本機 log，避免每次發版都送一則無害
        的 Sentry 新 issue，連續失敗到門檻才真正告警。"""
        while True:
            try:
                await self._listen_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                if self._stopping:
                    logger.warning("Realtime pub/sub 關閉時清理失敗，已略過並結束監聽")
                    return
                self._reset_failures_if_was_stable()
                self._consecutive_failures += 1
                if self._consecutive_failures >= _ALERT_AFTER_CONSECUTIVE_FAILURES:
                    logger.exception("Realtime pub/sub 監聽持續中斷，將於稍後重新連線")
                else:
                    logger.warning(
                        "Realtime pub/sub 監聽意外中斷，將於稍後重新連線（第 {} 次，未達告警門檻）",
                        self._consecutive_failures,
                    )
                await asyncio.sleep(_RECONNECT_DELAY_SECONDS)

    async def _listen_once(self) -> None:
        """一次完整的訂閱生命週期：psubscribe pattern（例如 "note:*:comments"，
        涵蓋所有筆記的頻道，不用逐篇動態訂閱/取消訂閱） → 用 async for 持續收訊息 →
        每收到一則就丟給 _dispatch() 處理。訊息型別除了真正的 pub/sub 訊息（"pmessage"）
        還有訂閱確認等雜訊，故用 message["type"] 過濾掉非訊息事件。"""
        pubsub = self._redis.pubsub()
        try:
            await pubsub.psubscribe(self._pattern)
            # 訂閱成功不代表穩定：反覆「連上就斷」時計數必須累積才會到告警門檻
            self._subscribed_at = time.monotonic()
            async for message in pubsub.listen():
                if message["type"] != "pmessage":
                    continue
                await self._dispatch(message["channel"], message["data"])
        finally:
            # punsubscribe 失敗（例如 Redis 已斷線）時仍要關閉連線，避免洩漏
            try:
                await pubsub.punsubscribe(self._pattern)
            finally:
                await pubsub.aclose()

    async def _dispatch(self, channel: str, raw: str) -> None:
        """收到一則 Redis 訊息後的分流：先檢查是不是 publish_force_disconnect() 發出的
        保留事件（強制斷線指令），是的話呼叫 ConnectionManager 對應方法直接關連線、
        不會被轉發給前端；不是的話（一般留言/聊天事件）原封不動交給 broadcast_local()，
        由它 send_text() 給本 worker 手上、屬於這個 channel（= room）的所有連線。
        channel 這裡就是 note_comments_channel(note_id) 或 chat_room_channel(room_id) 算出的字串，
        跟 WS endpoint 用 hub.connect() 登記時的 room 是同一個值，才能對到同一批連線。"""
        envelope = self._try_parse(raw)
        if envelope is not None and envelope.get("event") == FORCE_DISCONNECT_EVENT:
            command = self._parse_force_disconnect(envelope.get("data"))
            if command is None:
                # 保留事件格式錯誤：不可當一般訊息廣播給前端，也不能讓例外中斷整條訂閱迴圈
                logger.bind(channel=channel).warning("強制斷線指令格式錯誤，已忽略")
                return
            user_id, code = command
            if user_id is None:
                await self._connection_manager.disconnect_room(channel, code=code)
            else:
                await self._connection_manager.disconnect_user(channel, user_id, code=code)
            return
        await self._connection_manager.broadcast_local(
            channel, raw, recipient_guard=self._recipient_guard, revoked_close_code=self._revoked_close_code
        )

    def _reset_failures_if_was_stable(self) -> None:
        """上一次訂閱已穩定運作夠久才中斷（例如發版換網路），視為新的一輪異常，失敗計數歸零。"""
        subscribed_at, self._subscribed_at = self._subscribed_at, None
        if subscribed_at is not None and time.monotonic() - subscribed_at >= self._stable_after_seconds:
            self._consecutive_failures = 0

    @staticmethod
    def _try_parse(raw: str) -> dict[str, Any] | None:
        # 這裡的 `except A, B:`（不用括號）是 PEP 758／Python 3.14 新語法，等同
        # `except (A, B):`，不是舊版 Python 2 語法殘留；本專案 target-version 就是 py314。
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError, TypeError:
            return None
        # 合法 JSON 但頂層不是 object（例如 list／數字）時，不是事件 envelope
        return parsed if isinstance(parsed, dict) else None

    @staticmethod
    def _parse_force_disconnect(data: object) -> tuple[int | None, int] | None:
        """驗證強制斷線指令的 data：需為 object，code 為 int，user_id 為 int 或 None；不符回傳 None。"""
        if not isinstance(data, dict):
            return None
        user_id = data.get("user_id")
        code = data.get("code")
        if isinstance(code, bool) or not isinstance(code, int):
            return None
        if user_id is not None and (isinstance(user_id, bool) or not isinstance(user_id, int)):
            return None
        return user_id, code
