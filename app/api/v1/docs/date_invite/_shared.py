from typing import Any, cast

from app.api.v1.docs.base_doc import AUTH_ERROR_401, PERMISSION_ERROR_403, VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions.types import BusinessError, NotFoundError

# host 端（locations／invites）共用：需登入且開通 DATE_INVITE 模組
BASE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], AUTH_ERROR_401 | PERMISSION_ERROR_403
)
NOT_FOUND_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES | VALIDATION_ERROR_422 | doc_from_exc(NotFoundError, description="資源不存在或不屬於本人"),
)
BUSINESS_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    NOT_FOUND_RESPONSES | doc_from_exc(BusinessError, description="違反業務規則"),
)
