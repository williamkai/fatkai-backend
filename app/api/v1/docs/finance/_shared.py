from typing import Any, cast

from app.api.v1.docs.base_doc import (
    AUTH_ERROR_401,
    PERMISSION_ERROR_403,
    VALIDATION_ERROR_422,
    doc_from_exc,
)
from app.core.exceptions.types import AccessDeniedError, BusinessError, ConflictError, NotFoundError

BASE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], AUTH_ERROR_401 | PERMISSION_ERROR_403
)
NOT_FOUND_RESPONSES = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES | VALIDATION_ERROR_422 | doc_from_exc(NotFoundError, description="資源不存在"),
)
BUSINESS_ERROR_RESPONSES = cast(
    dict[int | str, dict[str, Any]],
    doc_from_exc(BusinessError, description="違反業務規則"),
)
CONFLICT_ERROR_RESPONSES = cast(
    dict[int | str, dict[str, Any]],
    doc_from_exc(ConflictError, description="資料衝突"),
)
SYSTEM_RESOURCE_ERROR_RESPONSES = cast(
    dict[int | str, dict[str, Any]],
    doc_from_exc(AccessDeniedError, description="無寫入權限（嘗試修改系統資源）"),
)
