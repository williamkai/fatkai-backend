from app.core.config import settings
from app.core.exceptions import NotFoundError


def require_shop_enabled() -> None:
    """此環境未提供 Shop 時一律回 404，不透露功能是否存在（ADR-0015）。"""
    if not settings.SHOP_ENABLED:
        raise NotFoundError()
