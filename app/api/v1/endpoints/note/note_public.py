from fastapi import APIRouter, Depends

from app.api.dependencies import PublicNoteReadRateLimitDep, PublicNoteUseCaseDep
from app.api.v1.docs.note import note_public as note_public_doc
from app.shared.base_schema import PageResponseSchema, ResponseSchema
from app.use_cases.note.schemas import NoteGuideParams, NotePublicListRead, NotePublicRead, NotePublicSearchParams

# 全檔 Public；掛載於 /v1/notes/public

router = APIRouter()


@router.get("", response_model=PageResponseSchema[NotePublicListRead], include_in_schema=False)
@router.get(
    "/",
    response_model=PageResponseSchema[NotePublicListRead],
    summary=note_public_doc.PUBLIC_LIST_SUMMARY,
    description=note_public_doc.PUBLIC_LIST_DESC,
    responses=note_public_doc.PUBLIC_LIST_RESPONSES,
)
async def list_public_notes(
    use_case: PublicNoteUseCaseDep,
    _: PublicNoteReadRateLimitDep,
    params: NotePublicSearchParams = Depends(),
) -> PageResponseSchema[NotePublicListRead]:
    result = await use_case.list_public_notes(params=params)
    return PageResponseSchema[NotePublicListRead](data=result)


# 固定路徑須宣告在 /{note_id} 之前，避免被當成 note_id 解析
@router.get(
    "/guides",
    response_model=ResponseSchema[list[NotePublicRead]],
    summary=note_public_doc.GUIDES_SUMMARY,
    description=note_public_doc.GUIDES_DESC,
    responses=note_public_doc.GUIDES_RESPONSES,
)
async def list_guide_notes(
    use_case: PublicNoteUseCaseDep,
    _: PublicNoteReadRateLimitDep,
    params: NoteGuideParams = Depends(),
) -> ResponseSchema[list[NotePublicRead]]:
    result = await use_case.list_guide_notes(params=params)
    return ResponseSchema[list[NotePublicRead]](data=result)


@router.get(
    "/{note_id}",
    response_model=ResponseSchema[NotePublicRead],
    summary=note_public_doc.PUBLIC_GET_SUMMARY,
    description=note_public_doc.PUBLIC_GET_DESC,
    responses=note_public_doc.PUBLIC_GET_RESPONSES,
)
async def get_public_note(
    note_id: int,
    use_case: PublicNoteUseCaseDep,
    _: PublicNoteReadRateLimitDep,
) -> ResponseSchema[NotePublicRead]:
    note = await use_case.get_public_note_by_id(note_id=note_id)
    return ResponseSchema[NotePublicRead](data=note)
