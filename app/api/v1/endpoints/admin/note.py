from fastapi import APIRouter, Depends

from app.api.dependencies import NoteServiceDep, PublicNoteUseCaseDep
from app.api.v1.docs.admin import note as admin_note_doc
from app.features.note.schemas.note_schema import NoteRead
from app.shared.base_schema import PageResponseSchema, ResponseSchema
from app.use_cases.note.schemas import (
    NoteAdminReviewDetailRead,
    NoteAdminReviewListRead,
    NoteAdminReviewParams,
    NotePublicSearchParams,
)

router = APIRouter()


@router.get(
    "/pending",
    response_model=PageResponseSchema[NoteAdminReviewListRead],
    summary=admin_note_doc.LIST_PENDING_SUMMARY,
    description=admin_note_doc.LIST_PENDING_DESC,
    responses=admin_note_doc.LIST_PENDING_RESPONSES,
)
async def list_pending_notes(
    use_case: PublicNoteUseCaseDep,
    params: NoteAdminReviewParams = Depends(),
) -> PageResponseSchema[NoteAdminReviewListRead]:
    result = await use_case.list_pending_notes(params=params)
    return PageResponseSchema[NoteAdminReviewListRead](data=result)


@router.get(
    "/pending/{note_id}",
    response_model=ResponseSchema[NoteAdminReviewDetailRead],
    summary=admin_note_doc.GET_PENDING_SUMMARY,
    description=admin_note_doc.GET_PENDING_DESC,
    responses=admin_note_doc.GET_PENDING_RESPONSES,
)
async def get_pending_note(
    note_id: int,
    use_case: PublicNoteUseCaseDep,
) -> ResponseSchema[NoteAdminReviewDetailRead]:
    result = await use_case.get_pending_note_for_review(note_id=note_id)
    return ResponseSchema[NoteAdminReviewDetailRead](data=result)


@router.get(
    "/public",
    response_model=PageResponseSchema[NoteAdminReviewListRead],
    summary=admin_note_doc.LIST_PUBLIC_SUMMARY,
    description=admin_note_doc.LIST_PUBLIC_DESC,
    responses=admin_note_doc.LIST_PUBLIC_RESPONSES,
)
async def list_public_notes_for_admin(
    use_case: PublicNoteUseCaseDep,
    params: NotePublicSearchParams = Depends(),
) -> PageResponseSchema[NoteAdminReviewListRead]:
    result = await use_case.list_public_notes_for_admin(params=params)
    return PageResponseSchema[NoteAdminReviewListRead](data=result)


@router.patch(
    "/{note_id}/approve",
    response_model=ResponseSchema[NoteRead],
    summary=admin_note_doc.APPROVE_SUMMARY,
    description=admin_note_doc.APPROVE_DESC,
    responses=admin_note_doc.APPROVE_RESPONSES,
)
async def approve_note(
    note_id: int,
    service: NoteServiceDep,
) -> ResponseSchema[NoteRead]:
    result = await service.approve_note(note_id=note_id)
    return ResponseSchema[NoteRead](data=result)


@router.patch(
    "/{note_id}/reject",
    response_model=ResponseSchema[NoteRead],
    summary=admin_note_doc.REJECT_SUMMARY,
    description=admin_note_doc.REJECT_DESC,
    responses=admin_note_doc.REJECT_RESPONSES,
)
async def reject_note(
    note_id: int,
    service: NoteServiceDep,
) -> ResponseSchema[NoteRead]:
    result = await service.reject_note(note_id=note_id)
    return ResponseSchema[NoteRead](data=result)


@router.patch(
    "/{note_id}/takedown",
    response_model=ResponseSchema[NoteRead],
    summary=admin_note_doc.TAKEDOWN_SUMMARY,
    description=admin_note_doc.TAKEDOWN_DESC,
    responses=admin_note_doc.TAKEDOWN_RESPONSES,
)
async def take_down_note(
    note_id: int,
    service: NoteServiceDep,
) -> ResponseSchema[NoteRead]:
    result = await service.take_down_note(note_id=note_id)
    return ResponseSchema[NoteRead](data=result)
