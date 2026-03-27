from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import UNBOUND_RESOURCE_ID, ResourceType
from app.core.exceptions.types import AccessDeniedError
from app.database.base import Base
from app.database.postgres import AsyncSessionLocal, engine
from app.models import FileResource, Note, User, UserRole
from app.repositories.file_resource_repo import FileResourceRepository
from app.repositories.note_repo import NoteRepository
from app.schemas.note_schema import NoteCreate, NoteUpdate
from app.services.note_service import NoteService


async def _create_schema() -> None:
    await engine.dispose()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def _drop_schema() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


async def _make_user(session: AsyncSession, *, user_uuid: str, email: str, username: str, role: UserRole) -> User:
    user = User(
        user_uuid=user_uuid,
        email=email,
        username=username,
        password_hash="hashed",
        is_active=True,
        role_id=role.id,
    )
    user.role = role
    user.profile = None
    user.module_access = []
    session.add(user)
    await session.flush()
    return user


async def _make_temp_file_resource(
    session: AsyncSession,
    *,
    user_id: int,
    filename: str,
    resource_type: str,
) -> FileResource:
    url = f"{settings.API_V1_STR}/files/public/{filename}"
    file_resource = FileResource(
        user_id=user_id,
        url=url,
        filename=filename,
        file_type="image/png",
        resource_type=resource_type,
        resource_id=UNBOUND_RESOURCE_ID,
    )
    session.add(file_resource)
    await session.flush()
    return file_resource


@pytest.mark.asyncio
async def test_note_create_binds_temp_images_from_content() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            role = UserRole(name="user", display_name="一般會員", is_default=True, permissions=[])
            session.add(role)
            await session.flush()

            user = await _make_user(
                session,
                user_uuid="88888888-8888-8888-8888-888888888888",
                email="user@example.com",
                username="user",
                role=role,
            )

            temp_file = await _make_temp_file_resource(
                session,
                user_id=user.id,
                filename="note-img-1.png",
                resource_type=ResourceType.NOTE.value,
            )

            note_service = NoteService(note_repo=NoteRepository(session), file_repo=FileResourceRepository(session))
            created = await note_service.create_note(
                user,
                NoteCreate(
                    title="我的筆記",
                    content=f"這是一段內容：{temp_file.url}",
                    tags=["test"],
                ),
            )

            bound = (
                (await session.execute(select(FileResource).where(FileResource.id == temp_file.id))).scalars().first()
            )
            assert bound is not None
            assert bound.resource_id == created.id
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_note_update_unbind_removed_and_bind_added_images() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            role = UserRole(name="user", display_name="一般會員", is_default=True, permissions=[])
            session.add(role)
            await session.flush()

            user = await _make_user(
                session,
                user_uuid="99999999-9999-9999-9999-999999999999",
                email="user@example.com",
                username="user",
                role=role,
            )

            temp_file_1 = await _make_temp_file_resource(
                session,
                user_id=user.id,
                filename="note-img-2.png",
                resource_type=ResourceType.NOTE.value,
            )
            temp_file_2 = await _make_temp_file_resource(
                session,
                user_id=user.id,
                filename="note-img-3.png",
                resource_type=ResourceType.NOTE.value,
            )

            note_service = NoteService(note_repo=NoteRepository(session), file_repo=FileResourceRepository(session))
            created = await note_service.create_note(
                user,
                NoteCreate(
                    title="update note",
                    content=f"內容含圖：{temp_file_1.url}",
                    tags=[],
                ),
            )

            updated = await note_service.update_note(
                created.id,
                user,
                NoteUpdate(content=f"新內容含圖：{temp_file_2.url}"),
            )

            unbound_1 = (
                (await session.execute(select(FileResource).where(FileResource.id == temp_file_1.id))).scalars().first()
            )
            bound_2 = (
                (await session.execute(select(FileResource).where(FileResource.id == temp_file_2.id))).scalars().first()
            )

            assert unbound_1 is not None
            assert unbound_1.resource_id == UNBOUND_RESOURCE_ID
            assert bound_2 is not None
            assert bound_2.resource_id == updated.id
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_note_delete_unbinds_images_and_deletes_note() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            role = UserRole(name="user", display_name="一般會員", is_default=True, permissions=[])
            session.add(role)
            await session.flush()

            user = await _make_user(
                session,
                user_uuid="12121212-1212-1212-1212-121212121212",
                email="user@example.com",
                username="user",
                role=role,
            )

            temp_file = await _make_temp_file_resource(
                session,
                user_id=user.id,
                filename="note-img-4.png",
                resource_type=ResourceType.NOTE.value,
            )

            note_service = NoteService(note_repo=NoteRepository(session), file_repo=FileResourceRepository(session))
            created = await note_service.create_note(
                user,
                NoteCreate(
                    title="delete note",
                    content=f"內容含圖：{temp_file.url}",
                    tags=[],
                ),
            )

            assert created.id == created.id
            assert await note_service.delete_note(created.id, user) is True

            deleted_note = (await session.execute(select(Note).where(Note.id == created.id))).scalars().first()
            assert deleted_note is None

            unbound_file = (
                (await session.execute(select(FileResource).where(FileResource.id == temp_file.id))).scalars().first()
            )
            assert unbound_file is not None
            assert unbound_file.resource_id == UNBOUND_RESOURCE_ID
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_get_note_by_id_denied_for_non_owner() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            role = UserRole(name="user", display_name="一般會員", is_default=True, permissions=[])
            session.add(role)
            await session.flush()

            user1 = await _make_user(
                session,
                user_uuid="13131313-1313-1313-1313-131313131313",
                email="user1@example.com",
                username="user1",
                role=role,
            )
            user2 = await _make_user(
                session,
                user_uuid="14141414-1414-1414-1414-141414141414",
                email="user2@example.com",
                username="user2",
                role=role,
            )

            note_service = NoteService(note_repo=NoteRepository(session), file_repo=FileResourceRepository(session))
            created = await note_service.create_note(
                user1,
                NoteCreate(
                    title="private note",
                    content="hello",
                    tags=[],
                ),
            )

            with pytest.raises(AccessDeniedError, match="無權查看此筆記"):
                await note_service.get_note_by_id(created.id, user2)
    finally:
        await _drop_schema()
