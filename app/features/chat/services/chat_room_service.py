from typing import Any, cast

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from app.core.exceptions import (
    AccessDeniedError,
    AuthenticationError,
    BusinessError,
    ChatRoomBannedError,
    ChatRoomPasswordError,
    ChatRoomPasswordLockedError,
    ConflictError,
    DatabaseError,
    NotFoundError,
    RedisUnavailableError,
)
from app.core.realtime import publish_event, publish_force_disconnect
from app.features.chat.constants import (
    CHAT_PASSWORD_LOCK_SECONDS,
    CHAT_PASSWORD_MAX_FAILURES,
    ChatEventType,
    chat_room_channel,
    chat_room_online_members_key,
    chat_room_password_failures_key,
)
from app.features.chat.models import ChatRoom, ChatRoomMember
from app.features.chat.repositories import ChatRoomMemberRepository, ChatRoomRepository
from app.features.chat.schemas.chat_room_member_schema import (
    ChatRoomMemberListChanged,
    ChatRoomMemberListParams,
    ChatRoomMemberRead,
)
from app.features.chat.schemas.chat_room_schema import (
    ChatRoomCreate,
    ChatRoomDetailRead,
    ChatRoomListItemRead,
    ChatRoomListParams,
    ChatRoomUpdate,
)
from app.shared.base_schema import PageData
from app.shared.security import TokenUser, hash_password_async, verify_password_async
from app.utils.date_utils import now_utc


class ChatRoomService:
    def __init__(
        self,
        session: AsyncSession,
        room_repo: ChatRoomRepository,
        member_repo: ChatRoomMemberRepository,
        redis: Redis,
    ) -> None:
        self.session = session
        self.room_repo = room_repo
        self.member_repo = member_repo
        self.redis = redis

    async def create_room(self, current_user: TokenUser, obj_in: ChatRoomCreate) -> ChatRoomListItemRead:
        password_hash = await hash_password_async(obj_in.password) if obj_in.password else None
        room = await self.room_repo.create(
            {
                "owner_id": current_user.user_id,
                "name": obj_in.name,
                "is_public": obj_in.is_public,
                "password_hash": password_hash,
            }
        )
        await self.session.commit()
        return ChatRoomListItemRead(
            id=room.id,
            name=room.name,
            is_public=room.is_public,
            member_count=0,
            online_count=0,
            created_at=room.created_at,
        )

    async def update_room(self, current_user: TokenUser, room_id: int, obj_in: ChatRoomUpdate) -> None:
        room = await self._get_room_or_raise(room_id)
        if not current_user.is_admin and current_user.user_id != room.owner_id:
            raise AccessDeniedError(message="僅房主可修改房間設定")
        if obj_in.password is not None and room.is_public:
            raise BusinessError(message="公開房間不需要設定密碼")

        updates: dict[str, Any] = {}
        if obj_in.name is not None:
            updates["name"] = obj_in.name
        if obj_in.password is not None:
            updates["password_hash"] = await hash_password_async(obj_in.password)
        if not updates:
            return
        await self.room_repo.update_instance(room, updates)
        await self.session.commit()

    async def list_rooms(self, params: ChatRoomListParams) -> PageData[ChatRoomListItemRead]:
        page_data = await self.room_repo.list_rooms(page=params.page, per_page=params.per_page)
        rooms = list(page_data.items)
        room_ids = [room.id for room in rooms]
        member_counts = await self.member_repo.count_members_by_room_ids(room_ids)
        online_counts = await self._batch_online_counts(room_ids)
        items = [
            ChatRoomListItemRead(
                id=room.id,
                name=room.name,
                is_public=room.is_public,
                member_count=member_counts.get(room.id, 0),
                online_count=online_counts.get(room.id, 0),
                created_at=room.created_at,
            )
            for room in rooms
        ]
        return PageData.from_pagination(page_data, items)

    async def get_room_detail(self, current_user: TokenUser, room_id: int) -> ChatRoomDetailRead:
        room = await self._get_room_or_raise(room_id)
        member = await self.member_repo.get_by_room_and_user(room_id, current_user.user_id)
        active_member = member if member is not None and member.banned_at is None else None
        is_privileged = current_user.is_admin or current_user.user_id == room.owner_id
        is_banned = not is_privileged and member is not None and member.banned_at is not None
        member_counts = await self.member_repo.count_members_by_room_ids([room_id])
        online_user_ids = await self.get_online_user_ids(room_id)
        visible_online_user_ids = online_user_ids if active_member is not None or is_privileged else []
        return ChatRoomDetailRead(
            id=room.id,
            name=room.name,
            is_public=room.is_public,
            member_count=member_counts.get(room_id, 0),
            online_count=len(online_user_ids),
            online_user_ids=visible_online_user_ids,
            is_member=active_member is not None,
            is_owner=current_user.user_id == room.owner_id,
            is_banned=is_banned,
            my_display_name=active_member.display_name if active_member is not None else None,
        )

    async def authorize_and_join(self, current_user: TokenUser, room_id: int, password: str | None) -> ChatRoom:
        """WS 連線建立前呼叫：驗證封鎖狀態與密碼，第一次連線則建立成員紀錄；每次連線都重新驗證。"""
        room = await self._get_room_or_raise(room_id)
        is_privileged = current_user.is_admin or current_user.user_id == room.owner_id
        member = await self.member_repo.get_by_room_and_user(room_id, current_user.user_id)

        if not is_privileged:
            if member is not None and member.banned_at is not None:
                raise ChatRoomBannedError()
            if not room.is_public:
                await self._verify_room_password(room, current_user.user_id, password)

        if member is None:
            # 首次加入前以共享列鎖重確認 Room 仍有效，避免與 delete_room 交錯後加入已刪 Room
            if await self.room_repo.get_by_id_for_share(room_id) is None:
                raise NotFoundError(message="找不到該聊天室")
            try:
                async with self.session.begin_nested():
                    await self.member_repo.create({"room_id": room_id, "user_id": current_user.user_id})
            except DatabaseError as db_err:
                if not isinstance(db_err.__cause__, IntegrityError):
                    raise
                # race：同一使用者兩條連線同時搶第一次加入，唯一索引擋下重複建立；對方已經成功加入。
                # 但對方加入後可能已被 Ban，落敗方必須重讀成員狀態再判斷，不能直接視為加入成功。
                winner = await self.member_repo.get_by_room_and_user(room_id, current_user.user_id)
                if winner is None:
                    # 非唯一衝突（例如 FK 違規）：沒有任何成員紀錄，不能當成加入成功。
                    raise
                if not is_privileged and winner.banned_at is not None:
                    raise ChatRoomBannedError() from db_err
            await self.session.commit()
            await publish_event(
                self.redis,
                chat_room_channel(room_id),
                ChatEventType.MEMBER_LIST_CHANGED.value,
                ChatRoomMemberListChanged(),
            )
        return room

    async def release_transaction(self) -> None:
        """結束目前的唯讀 transaction，把 DB connection 還給 pool。

        WS 長連線與 request 共用同一個 Session；握手與每個 frame 處理完、進入等待前必須呼叫，
        否則 SQLAlchemy autobegin 的 transaction 會佔用 connection 直到連線結束。
        呼叫時所有寫入都已由各 Service commit，這裡只丟棄沒有未提交變更的唯讀 transaction。
        """
        await self.session.rollback()

    async def set_display_name(self, current_user: TokenUser, room_id: int, display_name: str) -> None:
        await self._get_room_or_raise(room_id)
        member = await self.member_repo.get_by_room_and_user(room_id, current_user.user_id)
        if member is None or member.banned_at is not None:
            raise AccessDeniedError(message="您尚未加入此聊天室")
        if await self.member_repo.is_display_name_taken(room_id, display_name, exclude_user_id=current_user.user_id):
            raise ConflictError(message="這個名稱已經有人在用，請換一個")
        try:
            await self.member_repo.update_instance(member, {"display_name": display_name})
        except DatabaseError as db_err:
            # 併發時 is_display_name_taken 檢查後仍可能被搶先寫入；由唯一索引擋下並轉為 409。
            if isinstance(db_err.__cause__, IntegrityError):
                raise ConflictError(message="這個名稱已經有人在用，請換一個") from db_err
            raise
        await self.session.commit()
        await publish_event(
            self.redis, chat_room_channel(room_id), ChatEventType.MEMBER_LIST_CHANGED.value, ChatRoomMemberListChanged()
        )

    async def delete_room(self, current_user: TokenUser, room_id: int) -> None:
        room = await self._get_room_or_raise(room_id)
        if not current_user.is_admin and current_user.user_id != room.owner_id:
            raise AccessDeniedError(message="僅房主可刪除此聊天室")
        await self.room_repo.soft_delete(room_id)
        await self.session.commit()
        await publish_force_disconnect(self.redis, chat_room_channel(room_id), code=status.WS_1001_GOING_AWAY)

    async def list_members(
        self, current_user: TokenUser, room_id: int, params: ChatRoomMemberListParams
    ) -> PageData[ChatRoomMemberRead]:
        """房主／管理員可看到全部成員（含已封鎖）；一般成員只看得到未封鎖成員，且必須自己也是未封鎖成員。"""
        room = await self._get_room_or_raise(room_id)
        is_privileged = current_user.is_admin or current_user.user_id == room.owner_id
        member = await self.member_repo.get_by_room_and_user(room_id, current_user.user_id)
        if not is_privileged and (member is None or member.banned_at is not None):
            raise AccessDeniedError(message="您尚未加入此聊天室")
        page_data = await self.member_repo.paginate_by_room(
            room_id, include_banned=is_privileged, page=params.page, per_page=params.per_page
        )
        items = [
            ChatRoomMemberRead(
                user_id=m.user_id,
                display_name=m.display_name,
                is_owner=m.user_id == room.owner_id,
                is_banned=m.banned_at is not None,
                joined_at=m.created_at,
            )
            for m in page_data.items
        ]
        return PageData.from_pagination(page_data, items)

    async def unban_member(self, current_user: TokenUser, room_id: int, target_user_id: int) -> None:
        room = await self._get_room_or_raise(room_id)
        if not current_user.is_admin and current_user.user_id != room.owner_id:
            raise AccessDeniedError(message="僅房主可解除封鎖")
        member = await self.member_repo.get_by_room_and_user(room_id, target_user_id)
        if member is None:
            raise NotFoundError(message="該使用者不是此聊天室成員")
        if member.banned_at is None:
            raise ConflictError(message="該成員未被封鎖")
        await self.member_repo.update_instance(member, {"banned_at": None})
        await self.session.commit()
        await publish_event(
            self.redis, chat_room_channel(room_id), ChatEventType.MEMBER_LIST_CHANGED.value, ChatRoomMemberListChanged()
        )

    async def get_online_user_ids(self, room_id: int) -> list[int]:
        """該房間目前在線（連線數 > 0）的使用者 id 清單；同一人開多個分頁只會出現一次。
        不用 HKEYS：field 遞減到 <=0 時刻意保留不刪除，HKEYS 會把已離線的使用者也列進來，
        一律以 value > 0 才視為在線（見 chat_room_ws.py 的 _mark_offline）。"""
        raw = cast("dict[str, str]", await self.redis.hgetall(chat_room_online_members_key(room_id)))
        return [int(user_id) for user_id, value in raw.items() if int(value) > 0]

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _verify_room_password(self, room: ChatRoom, user_id: int, password: str | None) -> None:
        """驗證非公開房間密碼並維護 (房間, 使用者) 的失敗節流。

        已達失敗門檻就直接拒絕（不跑 bcrypt）；密碼錯誤計數 +1 並重設 TTL；驗證成功清除計數。
        Redis 不可用時 fail-closed（比照限流），避免節流在 Redis 故障時被繞過。
        """
        key = chat_room_password_failures_key(room.id, user_id)
        try:
            failures = int(await self.redis.get(key) or 0)
            if failures >= CHAT_PASSWORD_MAX_FAILURES:
                raise ChatRoomPasswordLockedError()
            if await self._password_matches(password, room.password_hash):
                if failures:
                    await self.redis.delete(key)
                return
            async with self.redis.pipeline(transaction=True) as pipe:
                pipe.incr(key)
                pipe.expire(key, CHAT_PASSWORD_LOCK_SECONDS)
                await pipe.execute()
        except RedisError as exc:
            raise RedisUnavailableError() from exc
        raise ChatRoomPasswordError()

    @staticmethod
    async def _password_matches(password: str | None, password_hash: str | None) -> bool:
        """超過 bcrypt 上限的密碼不可能是正確密碼，一律視為不符，對應專用的密碼錯誤 close code。"""
        if not password or not password_hash:
            return False
        try:
            return await verify_password_async(password, password_hash)
        except AuthenticationError:
            return False

    async def _kick_member_uncommitted(
        self, current_user: TokenUser, room_id: int, target_user_id: int, *, target_is_admin: bool
    ) -> ChatRoomMember:
        """踢人但不 commit；target_is_admin 由呼叫端（跨 feature Use Case）查詢後傳入，
        Service 本身不得直接查詢 user feature。"""
        room = await self._get_room_or_raise(room_id)
        if not current_user.is_admin and current_user.user_id != room.owner_id:
            raise AccessDeniedError(message="僅房主可移除成員")
        if target_user_id == room.owner_id:
            raise AccessDeniedError(message="無法移除房主")
        if target_is_admin:
            raise AccessDeniedError(message="無法將管理員移出聊天室")
        member = await self.member_repo.get_by_room_and_user(room_id, target_user_id)
        if member is None:
            raise NotFoundError(message="該使用者不是此聊天室成員")
        if member.banned_at is not None:
            raise ConflictError(message="該成員已被封鎖")
        return await self.member_repo.update_instance(member, {"banned_at": now_utc()})

    async def _get_room_or_raise(self, room_id: int) -> ChatRoom:
        room = await self.room_repo.get_by_id(room_id)
        if room is None:
            raise NotFoundError(message="找不到該聊天室")
        return room

    async def _batch_online_counts(self, room_ids: list[int]) -> dict[int, int]:
        """批次查詢多個房間的在線人數。不用 HLEN：field 遞減到 <=0 時刻意保留（避免刪除造成的
        競態，見 chat_room_ws.py 的 _mark_offline），HLEN 會把這些已離線的殘值也算進去，
        改用 HGETALL 取回後過濾 value > 0 才是真正在線人數；HLEN 無法像 MGET 一次查多個 key，
        改用 pipeline 單次往返。"""
        if not room_ids:
            return {}
        pipe = self.redis.pipeline(transaction=False)
        for room_id in room_ids:
            pipe.hgetall(chat_room_online_members_key(room_id))
        results = cast("list[dict[str, str]]", await pipe.execute())
        return {
            room_id: sum(1 for value in mapping.values() if int(value) > 0)
            for room_id, mapping in zip(room_ids, results, strict=True)
        }
