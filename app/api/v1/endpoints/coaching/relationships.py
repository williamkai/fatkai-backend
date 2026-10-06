from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import (
    CoachingRelationshipQueryUseCaseDep,
    CoachingRelationshipServiceDep,
    CurrentUser,
)
from app.api.v1.docs.coaching import relationships as relationship_doc
from app.features.coaching.constants import RelationshipRole, RelationshipState
from app.features.coaching.schemas.relationship_schema import RelationshipListParams, RelationshipRead
from app.shared.base_schema import PageResponseSchema, ResponseSchema
from app.use_cases.coaching.schemas import RelationshipDetailRead, RelationshipSummaryRead

# 全檔只需登入，不要求教練模組：教練模組被撤銷或維護時，當事人仍可查閱與解除關係

router = APIRouter()


def _list_params(
    as_role: Annotated[
        RelationshipRole | None,
        Query(alias="as", description="coach：我是教練；trainee：我是學員；不帶則兩個方向都列"),
    ] = None,
    state: Annotated[RelationshipState | None, Query(description="active 有效、ended 已解除；不帶則全部")] = None,
    page: Annotated[int, Query(ge=1, description="當前頁碼 (從 1 開始)")] = 1,
    per_page: Annotated[int, Query(ge=1, le=100, description="每頁筆數 (最大 100)")] = 20,
) -> RelationshipListParams:
    """`as` 是 Python 關鍵字，Pydantic model 搭配 Depends() 又不會套用 alias，因此以明確的 Query 參數組出 schema。"""
    return RelationshipListParams(as_role=as_role, state=state, page=page, per_page=per_page)


@router.get(
    "",
    response_model=PageResponseSchema[RelationshipSummaryRead],
    summary=relationship_doc.LIST_SUMMARY,
    description=relationship_doc.LIST_DESC,
    responses=relationship_doc.LIST_RESPONSES,
)
async def list_relationships(
    use_case: CoachingRelationshipQueryUseCaseDep,
    current_user: CurrentUser,
    params: Annotated[RelationshipListParams, Depends(_list_params)],
) -> PageResponseSchema[RelationshipSummaryRead]:
    result = await use_case.list_relationships(current_user.user_id, params)
    return PageResponseSchema[RelationshipSummaryRead](data=result)


@router.get(
    "/{relationship_id}",
    response_model=ResponseSchema[RelationshipDetailRead],
    summary=relationship_doc.GET_SUMMARY,
    description=relationship_doc.GET_DESC,
    responses=relationship_doc.GET_RESPONSES,
)
async def get_relationship(
    relationship_id: int,
    use_case: CoachingRelationshipQueryUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[RelationshipDetailRead]:
    result = await use_case.get_relationship(current_user.user_id, relationship_id)
    return ResponseSchema[RelationshipDetailRead](data=result)


@router.post(
    "/{relationship_id}/end",
    response_model=ResponseSchema[RelationshipRead],
    summary=relationship_doc.END_SUMMARY,
    description=relationship_doc.END_DESC,
    responses=relationship_doc.END_RESPONSES,
)
async def end_relationship(
    relationship_id: int,
    service: CoachingRelationshipServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[RelationshipRead]:
    result = await service.end(current_user.user_id, relationship_id)
    return ResponseSchema[RelationshipRead](data=result)
