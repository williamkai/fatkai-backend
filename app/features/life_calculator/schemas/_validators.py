from datetime import date

from pydantic import BaseModel

from app.utils.date_utils import today_tpe


def reject_explicit_null_fields(model: BaseModel, field_names: tuple[str, ...]) -> None:
    """拒絕 PATCH 對不可清除欄位明確傳入 null。"""
    for field_name in field_names:
        if field_name in model.model_fields_set and getattr(model, field_name) is None:
            raise ValueError(f"{field_name} 不可設為 null")


def reject_future_birthday(value: date | None) -> date | None:
    """生日不可晚於台北曆日今日（與 `UserProfileUpdate` 同一規則）；None 代表 PATCH 未帶，原樣放行。"""
    if value is not None and value > today_tpe():
        raise ValueError("生日不可晚於今日")
    return value
