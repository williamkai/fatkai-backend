# app/api/v1/endpoints/note_public.py
from fastapi import APIRouter, Depends

from app.api.dependencies import NoteServiceDep
from app.api.v1.docs import note_public_doc
from app.features.note.schemas.note_schema import NotePublicRead, NotePublicSearchParams
from app.shared.base_schema import PageResponseSchema, ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=PageResponseSchema[NotePublicRead],
    summary=note_public_doc.PUBLIC_LIST_SUMMARY,
    description=note_public_doc.PUBLIC_LIST_DESC,
    responses=note_public_doc.PUBLIC_LIST_RESPONSES,
)
async def list_public_notes(
    service: NoteServiceDep,
    params: NotePublicSearchParams = Depends(),
) -> PageResponseSchema[NotePublicRead]:
    # Public Endpoint, no auth required
    result = await service.list_public_notes(params=params)
    return PageResponseSchema[NotePublicRead](data=result)


@router.get(
    "/{note_id}",
    response_model=ResponseSchema[NotePublicRead],
    summary=note_public_doc.PUBLIC_GET_SUMMARY,
    description=note_public_doc.PUBLIC_GET_DESC,
    responses=note_public_doc.PUBLIC_GET_RESPONSES,
)
async def get_public_note(
    note_id: int,
    service: NoteServiceDep,
) -> ResponseSchema[NotePublicRead]:
    # Public Endpoint, no auth required
    note = await service.get_public_note_by_id(note_id=note_id)
    return ResponseSchema[NotePublicRead](data=note)
