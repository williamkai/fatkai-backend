from typing import Any, cast

from app.api.v1.docs.base_doc import AUTH_ERROR_401, PERMISSION_ERROR_403

BASE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], AUTH_ERROR_401 | PERMISSION_ERROR_403
)
