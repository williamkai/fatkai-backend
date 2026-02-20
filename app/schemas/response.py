# app/schemas/response.py
from typing import Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")

class ResponseSchema(BaseModel, Generic[T]):
    """
    [統一回應格式]
    這是最外層的信封，所有 API 都回傳這個結構。
    """
    result: bool = Field(
        True,
        description="執行結果狀態 (True: 成功, False: 失敗)",
        examples=[True]
    )
    code: int = Field(
        200,
        description="業務狀態碼 (通常對應 HTTP Status Code)",
        examples=[200]
    )
    message: str = Field(
        "Success",
        description="回應訊息描述",
        examples=["Success", "資料建立成功", "找不到資源"]
    )
    data: T | None = Field(
        None,
        description="實際資料內容 (可能是物件、列表或 Null)"
    )

class PageData(BaseModel, Generic[T]):
    """[分頁資料內容] 放在 BaseResponse 的 data 裡面"""
    items: list[T] = Field(..., description="該頁的資料列表")
    total: int = Field(..., description="符合條件的總筆數", examples=[100])
    page: int = Field(..., description="當前頁碼", examples=[1])
    size: int = Field(..., description="每頁顯示筆數", examples=[20])
    pages: int = Field(..., description="總頁數", examples=[5])


class PageResponseSchema(ResponseSchema[PageData[T]], Generic[T]):
    """
    [分頁回應專用]
    這是一個語法糖，讓 Swagger/OpenAPI 能正確顯示 data 裡面的結構是 PageData。
    """
    pass
