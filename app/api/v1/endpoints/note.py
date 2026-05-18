# app/api/v1/endpoints/note.py
from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, NoteServiceDep
from app.api.dependencies.permissions import require_module
from app.api.v1.docs import note_doc
from app.features.note.schemas.note_schema import NoteCreate, NoteRead, NoteSearchParams, NoteUpdate
from app.shared.base_schema import PageResponseSchema, ResponseSchema
from app.shared.constants import ModuleCode

router = APIRouter()
_note_module = [Depends(require_module(ModuleCode.NOTE))]


@router.get(
    "/",
    response_model=PageResponseSchema[NoteRead],
    summary=note_doc.SEARCH_SUMMARY,
    description=note_doc.SEARCH_DESC,
    responses=note_doc.SEARCH_RESPONSES,
    dependencies=_note_module,
)
async def search_notes(
    service: NoteServiceDep,
    current_user: CurrentUser,
    params: NoteSearchParams = Depends(),
) -> PageResponseSchema[NoteRead]:
    result = await service.search_notes(user_id=current_user.user_id, params=params)
    return PageResponseSchema[NoteRead](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[NoteRead],
    summary=note_doc.CREATE_SUMMARY,
    description=note_doc.CREATE_DESC,
    responses=note_doc.CREATE_RESPONSES,
    dependencies=_note_module,
)
async def create_note(
    data: NoteCreate,
    service: NoteServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[NoteRead]:
    new_note = await service.create_note(user_id=current_user.user_id, obj_in=data)
    return ResponseSchema[NoteRead](data=new_note)


@router.get(
    "/{note_id}",
    response_model=ResponseSchema[NoteRead],
    summary=note_doc.GET_SUMMARY,
    description=note_doc.GET_DESC,
    responses=note_doc.GET_RESPONSES,
    dependencies=_note_module,
)
async def get_note(
    note_id: int,
    service: NoteServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[NoteRead]:
    note = await service.get_note_by_id(note_id=note_id, current_user=current_user)
    return ResponseSchema[NoteRead](data=note)


@router.patch(
    "/{note_id}",
    response_model=ResponseSchema[NoteRead],
    summary=note_doc.UPDATE_SUMMARY,
    description=note_doc.UPDATE_DESC,
    responses=note_doc.UPDATE_RESPONSES,
    dependencies=_note_module,
)
async def update_note(
    note_id: int,
    data: NoteUpdate,
    service: NoteServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[NoteRead]:
    updated_note = await service.update_note(note_id=note_id, current_user=current_user, obj_in=data)
    return ResponseSchema[NoteRead](data=updated_note)


@router.delete(
    "/{note_id}",
    response_model=ResponseSchema[bool],
    summary=note_doc.DELETE_SUMMARY,
    description=note_doc.DELETE_DESC,
    responses=note_doc.DELETE_RESPONSES,
    dependencies=_note_module,
)
async def delete_note(
    note_id: int,
    service: NoteServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.delete_note(note_id=note_id, current_user=current_user)
    return ResponseSchema[bool](data=result)
