from typing import Any, cast

from app.api.v1.docs.base_doc import doc_from_exc
from app.core.exceptions.types import RateLimitError

# 公開瀏覽端點共用：免登入，只有限流錯誤
PUBLIC_BASE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], doc_from_exc(RateLimitError, description="Shop 公開讀取次數超過限制")
)
