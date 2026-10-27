"""跨 feature 共用的 Schema 驗證工具。"""

from pydantic import BaseModel


def reject_explicit_null_fields(model: BaseModel, field_names: tuple[str, ...]) -> None:
    """拒絕 PATCH 對不可清除欄位明確傳入 null。"""
    for field_name in field_names:
        if field_name in model.model_fields_set and getattr(model, field_name) is None:
            raise ValueError(f"{field_name} 不可設為 null")
