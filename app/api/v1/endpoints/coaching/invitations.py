from fastapi import APIRouter, Depends

from app.api.dependencies import (
    AcceptInvitationUseCaseDep,
    CoachingInvitationServiceDep,
    CoachingInvitationTokenRateLimitDep,
    CurrentUser,
    PreviewInvitationUseCaseDep,
    require_module,
)
from app.api.v1.docs.coaching import invitations as invitation_doc
from app.features.coaching.schemas.invitation_schema import (
    InvitationAcceptBody,
    InvitationCreated,
    InvitationListParams,
    InvitationRead,
    InvitationTokenBody,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema
from app.shared.constants import ModuleCode
from app.use_cases.coaching.schemas import InvitationPreviewRead, RelationshipDetailRead

# ─────────────────────────────────────────────────────────────────────────────
# 混合守衛：建立邀請需教練模組；列表、撤銷、預覽、接受只需登入（學員不需教練模組）
# token 一律走 body，不進 URL 與日誌
# ─────────────────────────────────────────────────────────────────────────────

router = APIRouter()


# --- 教練端 ---
@router.post(
    "",
    response_model=ResponseSchema[InvitationCreated],
    dependencies=[Depends(require_module(ModuleCode.FITNESS_COACHING))],
    summary=invitation_doc.CREATE_SUMMARY,
    description=invitation_doc.CREATE_DESC,
    responses=invitation_doc.CREATE_RESPONSES,
)
async def create_invitation(
    service: CoachingInvitationServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[InvitationCreated]:
    result = await service.create(current_user.user_id)
    return ResponseSchema[InvitationCreated](data=result)


@router.get(
    "",
    response_model=PageResponseSchema[InvitationRead],
    summary=invitation_doc.LIST_SUMMARY,
    description=invitation_doc.LIST_DESC,
    responses=invitation_doc.LIST_RESPONSES,
)
async def list_invitations(
    service: CoachingInvitationServiceDep,
    current_user: CurrentUser,
    params: InvitationListParams = Depends(),
) -> PageResponseSchema[InvitationRead]:
    result = await service.list_invitations(current_user.user_id, params)
    return PageResponseSchema[InvitationRead](data=result)


@router.post(
    "/{invitation_id}/revoke",
    response_model=ResponseSchema[InvitationRead],
    summary=invitation_doc.REVOKE_SUMMARY,
    description=invitation_doc.REVOKE_DESC,
    responses=invitation_doc.REVOKE_RESPONSES,
)
async def revoke_invitation(
    invitation_id: int,
    service: CoachingInvitationServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[InvitationRead]:
    result = await service.revoke(current_user.user_id, invitation_id)
    return ResponseSchema[InvitationRead](data=result)


# --- 學員端（僅需登入）---
@router.post(
    "/preview",
    response_model=ResponseSchema[InvitationPreviewRead],
    summary=invitation_doc.PREVIEW_SUMMARY,
    description=invitation_doc.PREVIEW_DESC,
    responses=invitation_doc.PREVIEW_RESPONSES,
)
async def preview_invitation(
    data: InvitationTokenBody,
    use_case: PreviewInvitationUseCaseDep,
    current_user: CurrentUser,
    _: CoachingInvitationTokenRateLimitDep,
) -> ResponseSchema[InvitationPreviewRead]:
    result = await use_case.execute(current_user, data)
    return ResponseSchema[InvitationPreviewRead](data=result)


@router.post(
    "/accept",
    response_model=ResponseSchema[RelationshipDetailRead],
    summary=invitation_doc.ACCEPT_SUMMARY,
    description=invitation_doc.ACCEPT_DESC,
    responses=invitation_doc.ACCEPT_RESPONSES,
)
async def accept_invitation(
    data: InvitationAcceptBody,
    use_case: AcceptInvitationUseCaseDep,
    current_user: CurrentUser,
    _: CoachingInvitationTokenRateLimitDep,
) -> ResponseSchema[RelationshipDetailRead]:
    result = await use_case.execute(current_user, data)
    return ResponseSchema[RelationshipDetailRead](data=result)
