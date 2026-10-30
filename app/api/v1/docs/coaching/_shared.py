from typing import Any, cast

from app.api.v1.docs.base_doc import (
    AUTH_ERROR_401,
    PERMISSION_ERROR_403,
    VALIDATION_ERROR_422,
    doc_from_exc,
)
from app.core.exceptions.types import (
    BusinessError,
    ConflictError,
    NotFoundError,
    RateLimitError,
    ServiceUnavailableError,
)

BASE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], AUTH_ERROR_401 | VALIDATION_ERROR_422
)
MAINTENANCE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], doc_from_exc(ServiceUnavailableError, description="教練模組維護中")
)
# 所有教練端點都掛 require_module，模組維護中一律回 503
COACH_BASE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | PERMISSION_ERROR_403 | MAINTENANCE_RESPONSES
)
NOT_FOUND_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], doc_from_exc(NotFoundError, description="資源不存在或不屬於本人")
)
CONFLICT_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], doc_from_exc(ConflictError, description="狀態衝突")
)
TOKEN_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | doc_from_exc(
        NotFoundError,
        description="邀請連結無效（未知、已撤銷、已過期、已被他人使用或教練已失去資格，一律同一回應）",
        examples={"邀請無效": "邀請連結無效"},
    )
    | doc_from_exc(ConflictError, description="同意版本已更新，或你已與這位教練綁定")
    | doc_from_exc(BusinessError, description="不可接受自己發出的邀請")
    | doc_from_exc(RateLimitError, description="請求過於頻繁")
    | doc_from_exc(ServiceUnavailableError, description="教練模組維護中"),
)

BUSINESS_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    doc_from_exc(BusinessError, description="違反業務規則（例如動作不是存活的 Public Exercise、日期早於今天）"),
)
CONFLICT_VERSION_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    doc_from_exc(ConflictError, description="內容版本衝突（expected_version 不符）或日期重複"),
)
TRAINING_WRITE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    COACH_BASE_RESPONSES | NOT_FOUND_RESPONSES | BUSINESS_RESPONSES | CONFLICT_VERSION_RESPONSES,
)
# 建立模板：無既有資源可找，也無版本／日期衝突，只可能 400
TRAINING_CREATE_TEMPLATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], COACH_BASE_RESPONSES | BUSINESS_RESPONSES
)
# PUT 取代週期計畫：關係不存在回 404，整份取代不比對版本，故無 409
TRAINING_REPLACE_PROGRAM_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], COACH_BASE_RESPONSES | NOT_FOUND_RESPONSES | BUSINESS_RESPONSES
)
