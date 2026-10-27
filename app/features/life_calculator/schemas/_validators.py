from datetime import date

from app.utils.date_utils import today_tpe


def reject_future_birthday(value: date | None) -> date | None:
    """生日不可晚於台北曆日今日（與 `UserProfileUpdate` 同一規則）；None 代表 PATCH 未帶，原樣放行。"""
    if value is not None and value > today_tpe():
        raise ValueError("生日不可晚於今日")
    return value
