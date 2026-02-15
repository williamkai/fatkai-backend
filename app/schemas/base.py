# app/schemas/base_doc.py

from pydantic import BaseModel, ConfigDict


class AutoSchema(BaseModel):
    """
    [所有 Schema 的基底]
    用途：
    1. 統一開啟 from_attributes (ORM Mode)
    2. 統一處理時間格式
    3. 統一去除字串前後空白
    """
    model_config = ConfigDict(
        from_attributes=True,       # 讓 Pydantic 可以直接讀取 ORM 物件
        populate_by_name=True,      # 允許用 field name 或 alias 賦值
        str_strip_whitespace=True,  # 自動去除字串前後空白 (Input Cleaning)
    )

    # 如果你希望所有輸出時間都統一轉字串，可以在這裡寫 serializer
    # 但通常建議在 ResponseSchema 層處理，這裡保持原樣即可
