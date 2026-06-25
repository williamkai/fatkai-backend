from sqlalchemy.orm import noload

from app.features.user.models import User


def user_scalar_opts() -> tuple:
    """User 完全不載入任何 relationship（僅 scalar 欄位）。"""
    return (
        noload(User.role),
        noload(User.profile),
        noload(User.module_access),
        noload(User.metric_logs),
        noload(User.social_accounts),
    )
