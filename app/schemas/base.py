# app/schemas/base.py
from pydantic import BaseModel, ConfigDict


class AutoSchema(BaseModel):
    """
    [所有 Schema 的基底]
    用途：
    1. 統一開啟 from_attributes (ORM Mode): 讓 Pydantic 能直接讀取 SQLAlchemy 物件
    2. 統一開啟 populate_by_name: 允許用 field name 或 alias 賦值
    3. 統一開啟 str_strip_whitespace: 自動去除字串前後空白 (Input Cleaning)
    """

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
    )
