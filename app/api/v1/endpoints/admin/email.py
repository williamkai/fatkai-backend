from fastapi import APIRouter

from app.api.dependencies import AdminTestEmailRateLimitDep, EmailSenderDep
from app.api.v1.docs.admin import email as admin_doc
from app.features.auth.schemas.admin_schema import TestEmailRequest, TestEmailResult
from app.shared.base_schema import ResponseSchema

router = APIRouter()


@router.post(
    "/test-send",
    response_model=ResponseSchema[TestEmailResult],
    summary=admin_doc.TEST_SEND_SUMMARY,
    description=admin_doc.TEST_SEND_DESC,
    responses=admin_doc.TEST_SEND_RESPONSES,
)
async def send_test_email(
    data: TestEmailRequest,
    email_sender: EmailSenderDep,
    _rate_limit: AdminTestEmailRateLimitDep,
) -> ResponseSchema[TestEmailResult]:
    result = await email_sender.send_test_email(to_email=data.to_email)
    return ResponseSchema[TestEmailResult](data=result)
