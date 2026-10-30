from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from app.core.exceptions import BusinessError, NotFoundError
from app.core.realtime import publish_force_disconnect
from app.features.file.services import FileService
from app.features.note.constants import note_comments_channel
from app.features.note.models import NoteFileAttachment
from app.features.note.repositories import NoteFileAttachmentRepository, NoteRepository, PrivateNoteListProjection
from app.features.note.schemas.note_schema import (
    NoteCreate,
    NoteListRead,
    NoteRead,
    NoteSearchParams,
    NoteUpdate,
)
from app.features.note.utils.content_preview import build_note_content_summary
from app.features.note.utils.file_urls import extract_note_file_urls
from app.shared.base_schema import PageData
from app.shared.constants import NoteVisibility
from app.shared.security import TokenUser


class NoteService:
    def __init__(
        self,
        session: AsyncSession,
        note_repo: NoteRepository,
        note_file_attachment_repo: NoteFileAttachmentRepository,
        file_service: FileService,
        redis: Redis,
    ) -> None:
        self.session = session
        self.note_repo = note_repo
        self.note_file_attachment_repo = note_file_attachment_repo
        self.file_service = file_service
        self.redis = redis

    async def create_note(self, current_user: TokenUser, obj_in: NoteCreate) -> NoteRead:
        data = obj_in.model_dump()
        data["visibility"] = self._resolve_note_visibility(
            current=NoteVisibility.PRIVATE.value,
            requested=data["visibility"],
            is_admin=current_user.is_admin,
        )
        data["user_id"] = current_user.user_id
        note = await self.note_repo.create(data)

        await self._sync_note_content(
            note_id=note.id,
            owner_id=current_user.user_id,
            content=note.content,
        )
        fresh = await self.note_repo.get_by_id(note.id)
        if not fresh:
            raise NotFoundError(message="找不到該筆記")
        result = NoteRead.model_validate(fresh)
        await self.session.commit()
        return result

    async def get_note_by_id(self, note_id: int, current_user: TokenUser) -> NoteRead:
        note = await self.note_repo.get_by_id(note_id)
        if not note:
            raise NotFoundError(message="找不到該筆記")
        if note.user_id != current_user.user_id:
            # 非 owner 與不存在同回 404，避免枚舉他人筆記 id
            raise NotFoundError(message="找不到該筆記")
        return NoteRead.model_validate(note)

    async def search_notes(self, user_id: int, params: NoteSearchParams) -> PageData[NoteListRead]:
        page_note_data = await self.note_repo.search_notes(
            user_id=user_id,
            keyword=params.keyword,
            tag=params.tag,
            visibility=params.visibility.value if params.visibility else None,
            page=params.page,
            per_page=params.per_page,
        )
        return PageData.from_pagination(
            page_note_data,
            [self._to_list_read(m) for m in page_note_data.items],
        )

    async def update_note(self, note_id: int, current_user: TokenUser, obj_in: NoteUpdate) -> NoteRead:
        # 鎖列後再判斷 visibility 轉換，與 Admin 下架／核准的條件式 UPDATE 序列化
        old_note = await self.note_repo.get_by_id_for_update(note_id)
        if not old_note:
            raise NotFoundError(message="找不到該筆記")
        if old_note.user_id != current_user.user_id:
            # 非 owner 與不存在同回 404，避免枚舉他人筆記 id
            raise NotFoundError(message="找不到該筆記")
        was_public = old_note.visibility == NoteVisibility.PUBLIC.value

        # title／content／visibility 的 explicit null 已被 schema 拒絕，None 即代表未送出
        update_data = obj_in.model_dump(exclude_unset=True)
        if obj_in.visibility is not None:
            update_data["visibility"] = self._resolve_note_visibility(
                current=old_note.visibility,
                requested=obj_in.visibility,
                is_admin=current_user.is_admin,
            )
        updated_note = await self.note_repo.update(note_id, update_data)
        if not updated_note:
            raise NotFoundError(message="更新失敗，該筆記可能已被刪除")

        if obj_in.content is not None:
            await self._sync_note_content(
                note_id=updated_note.id,
                owner_id=old_note.user_id,
                content=updated_note.content or "",
            )

        fresh = await self.note_repo.get_by_id(updated_note.id)
        if not fresh:
            raise NotFoundError(message="更新失敗，該筆記可能已被刪除")
        result = NoteRead.model_validate(fresh)
        await self.session.commit()
        if was_public and result.visibility != NoteVisibility.PUBLIC.value:
            await self._close_comment_room(note_id)
        return result

    async def delete_note(self, note_id: int, current_user: TokenUser) -> bool:
        note = await self.note_repo.get_by_id(note_id)
        if not note:
            raise NotFoundError(message="找不到該筆記")
        if note.user_id != current_user.user_id:
            # 非 owner 與不存在同回 404，避免枚舉他人筆記 id
            raise NotFoundError(message="找不到該筆記")
        was_public = note.visibility == NoteVisibility.PUBLIC.value

        deleted = await self.note_repo.soft_delete(note_id)
        if not deleted:
            raise NotFoundError(message="找不到該筆記")
        # 解除檔案引用，讓孤兒清除（§33）與 Admin 手動刪除能重新抓到這些附件；
        # 圖片本身不在此刪除，只是解除「仍被此筆記使用中」的綁定狀態。
        # 用參數 note_id 而非 note.id：soft_delete() 內部呼叫 expire_all() 後，note 這個 ORM
        # 物件的屬性已過期，此刻在 async context 外同步存取 note.id 會觸發隱式 reload 而丟
        # MissingGreenlet（僅整合測試會抓到，mock 測試不會）；note_id 是原始參數，不受影響。
        await self._sync_file_ids(note_id=note_id, file_ids=[])
        await self.session.commit()
        if was_public:
            await self._close_comment_room(note_id)
        return True

    async def approve_note(self, note_id: int) -> NoteRead:
        return await self._transition_visibility(
            note_id, NoteVisibility.PENDING, NoteVisibility.PUBLIC, invalid_state_message="此筆記目前非審核中狀態"
        )

    async def reject_note(self, note_id: int) -> NoteRead:
        return await self._transition_visibility(
            note_id, NoteVisibility.PENDING, NoteVisibility.REJECTED, invalid_state_message="此筆記目前非審核中狀態"
        )

    async def take_down_note(self, note_id: int) -> NoteRead:
        """Admin 對已公開內容的即時下架：改回 private，非審核流程的 reject。"""
        result = await self._transition_visibility(
            note_id, NoteVisibility.PUBLIC, NoteVisibility.PRIVATE, invalid_state_message="此筆記目前非公開狀態"
        )
        await self._close_comment_room(note_id)
        return result

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _close_comment_room(self, note_id: int) -> None:
        """Note 離開公開狀態（轉私人、下架、刪除）後，通知所有 worker 關閉該 Note 的匿名留言 WS room，
        避免已連線的訪客繼續收到留言推播。commit 後盡力發布；即使 Redis 失敗，
        留言寫入本身也會因 Note 非公開而被拒絕，不會再有新內容推播。"""
        await publish_force_disconnect(self.redis, note_comments_channel(note_id), code=status.WS_1008_POLICY_VIOLATION)

    async def _transition_visibility(
        self,
        note_id: int,
        expected: NoteVisibility,
        target: NoteVisibility,
        invalid_state_message: str,
    ) -> NoteRead:
        """Admin 狀態轉移共用流程：先讀取以區分 404 與狀態不符，再以條件式 UPDATE 原子轉移；
        讀取後若作者或其他 Admin 已改動狀態，條件不成立即拒絕，不覆寫較新的狀態。"""
        note = await self.note_repo.get_by_id(note_id)
        if not note:
            raise NotFoundError(message="找不到該筆記")
        if note.visibility != expected.value:
            raise BusinessError(message=invalid_state_message)
        updated_note = await self.note_repo.transition_visibility(note_id, expected=expected, target=target)
        if not updated_note:
            raise BusinessError(message=invalid_state_message)
        result = NoteRead.model_validate(updated_note)
        await self.session.commit()
        return result

    @staticmethod
    def _resolve_note_visibility(current: str, requested: str, is_admin: bool) -> str:
        """單一 visibility 欄位同時承載可見性目標與審核狀態。
        非 Admin 申請 public：已核准公開者維持 public（編輯內容不重新觸發審核）；
        其餘情況（首次申請或曾被駁回）一律先進 pending。"""
        if requested != NoteVisibility.PUBLIC.value:
            return requested
        if is_admin or current == NoteVisibility.PUBLIC.value:
            return NoteVisibility.PUBLIC.value
        return NoteVisibility.PENDING.value

    @staticmethod
    def _to_list_read(
        note: PrivateNoteListProjection,
    ) -> NoteListRead:
        summary = build_note_content_summary(note.content_excerpt)

        return NoteListRead(
            id=note.id,
            title=note.title,
            tags=note.tags,
            visibility=note.visibility,
            content_preview=summary.content_preview,
            cover_image_url=summary.cover_image_url,
            created_at=note.created_at,
            updated_at=note.updated_at,
        )

    async def _sync_note_content(self, note_id: int, owner_id: int, content: str) -> None:
        """依筆記內容同步附件；只納入筆記擁有者上傳的本站檔案。"""
        urls = self._extract_image_urls(content)
        if not urls:
            await self._sync_file_ids(note_id=note_id, file_ids=[])
            return

        files = await self.file_service.get_owned_files_by_urls_for_update(user_id=owner_id, urls=urls)
        file_by_url = {file.url: file for file in files}
        file_ids = [file_by_url[url].id for url in urls if url in file_by_url]
        await self._sync_file_ids(note_id=note_id, file_ids=file_ids)

    @staticmethod
    def _extract_image_urls(content: str) -> list[str]:
        """從文字中依首次出現順序解析本站上傳的圖片 URL。"""
        return extract_note_file_urls(content)

    async def _sync_file_ids(self, note_id: int, file_ids: list[int]) -> None:
        """同步筆記目前引用的檔案集合；file_ids 已依內容首次出現順序排列。"""
        unique_file_ids = list(dict.fromkeys(file_ids))
        existing = await self.note_file_attachment_repo.list_by_note_id(note_id)
        existing_by_file_id = {item.file_resource_id: item for item in existing}

        target_ids = set(unique_file_ids)
        removed_ids = set(existing_by_file_id) - target_ids
        await self.note_file_attachment_repo.delete_by_note_id_and_file_ids(note_id=note_id, file_ids=removed_ids)

        new_items: list[NoteFileAttachment] = []
        for sort_order, file_id in enumerate(unique_file_ids):
            attachment = existing_by_file_id.get(file_id)
            if attachment is None:
                new_items.append(NoteFileAttachment(note_id=note_id, file_resource_id=file_id, sort_order=sort_order))
            elif attachment.sort_order != sort_order:
                attachment.sort_order = sort_order

        await self.note_file_attachment_repo.save_changes(new_items)
