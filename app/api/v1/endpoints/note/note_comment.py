from fastapi import APIRouter, Depends

from app.api.dependencies import (
    CommentServiceDep,
    CommentUseCaseDep,
    CommentWriteRateLimitDep,
    CurrentUser,
    PublicNoteReadRateLimitDep,
)
from app.api.v1.docs.note import note_comment as note_comment_doc
from app.features.note.schemas.comment_schema import CommentCreate, CommentListParams, CommentUpdate
from app.shared.base_schema import PageResponseSchema, ResponseSchema
from app.use_cases.note.schemas import CommentRead, CommentThreadRead

# 留言讀取免登入（比照 note_public），寫入須登入；掛載於 /v1/notes

router = APIRouter()


@router.get(
    "/{note_id}/comments",
    response_model=PageResponseSchema[CommentThreadRead],
    summary=note_comment_doc.LIST_SUMMARY,
    description=note_comment_doc.LIST_DESC,
    responses=note_comment_doc.LIST_RESPONSES,
)
async def list_comments(
    note_id: int,
    use_case: CommentUseCaseDep,
    _: PublicNoteReadRateLimitDep,
    params: CommentListParams = Depends(),
) -> PageResponseSchema[CommentThreadRead]:
    result = await use_case.list_comments(note_id=note_id, params=params)
    return PageResponseSchema[CommentThreadRead](data=result)


@router.get(
    "/{note_id}/comments/mine",
    response_model=ResponseSchema[list[int]],
    summary=note_comment_doc.MINE_SUMMARY,
    description=note_comment_doc.MINE_DESC,
    responses=note_comment_doc.MINE_RESPONSES,
)
async def list_my_comment_ids(
    note_id: int,
    service: CommentServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[list[int]]:
    comment_ids = await service.list_my_comment_ids(note_id=note_id, current_user=current_user)
    return ResponseSchema[list[int]](data=comment_ids)


@router.post(
    "/{note_id}/comments",
    response_model=ResponseSchema[CommentRead],
    summary=note_comment_doc.CREATE_SUMMARY,
    description=note_comment_doc.CREATE_DESC,
    responses=note_comment_doc.CREATE_RESPONSES,
)
async def create_comment(
    note_id: int,
    data: CommentCreate,
    use_case: CommentUseCaseDep,
    current_user: CurrentUser,
    _: CommentWriteRateLimitDep,
) -> ResponseSchema[CommentRead]:
    comment = await use_case.create_comment(note_id=note_id, current_user=current_user, obj_in=data)
    return ResponseSchema[CommentRead](data=comment)


@router.patch(
    "/{note_id}/comments/{comment_id}",
    response_model=ResponseSchema[CommentRead],
    summary=note_comment_doc.UPDATE_SUMMARY,
    description=note_comment_doc.UPDATE_DESC,
    responses=note_comment_doc.UPDATE_RESPONSES,
)
async def update_comment(
    note_id: int,
    comment_id: int,
    data: CommentUpdate,
    use_case: CommentUseCaseDep,
    current_user: CurrentUser,
    _: CommentWriteRateLimitDep,
) -> ResponseSchema[CommentRead]:
    comment = await use_case.update_comment(
        note_id=note_id, comment_id=comment_id, current_user=current_user, obj_in=data
    )
    return ResponseSchema[CommentRead](data=comment)


@router.delete(
    "/{note_id}/comments/{comment_id}",
    response_model=ResponseSchema[bool],
    summary=note_comment_doc.DELETE_SUMMARY,
    description=note_comment_doc.DELETE_DESC,
    responses=note_comment_doc.DELETE_RESPONSES,
)
async def delete_comment(
    note_id: int,
    comment_id: int,
    service: CommentServiceDep,
    current_user: CurrentUser,
    _: CommentWriteRateLimitDep,
) -> ResponseSchema[bool]:
    result = await service.delete_comment(note_id=note_id, comment_id=comment_id, current_user=current_user)
    return ResponseSchema[bool](data=result)
