# app/schemas/response.py
from pydantic import BaseModel, Field

# 🔥 移除 typing import Generic, TypeVar 和 T = TypeVar("T")

class ResponseSchema[T](BaseModel):
    """[統一回應格式]"""
    result: bool = Field(True, description="執行結果狀態", examples=[True])
    code: str | int = Field(200, description="業務狀態碼 (通常對應 HTTP Status Code)", examples=[200])
    message: str = Field("Success", description="回應訊息描述", examples=["Success", "資料建立成功", "找不到資源"])
    data: T | None = Field(None, description="實際資料內容 (可能是物件、列表或 Null)")

class PageData[T](BaseModel):
    """[分頁資料內容] 放在 BaseResponse 的 data 裡面"""
    items: list[T] = Field(..., description="該頁的資料列表")
    total: int = Field(..., description="符合條件的總筆數", examples=[100])
    page: int = Field(..., description="當前頁碼", examples=[1])
    size: int = Field(..., description="每頁顯示筆數", examples=[20])
    pages: int = Field(..., description="總頁數", examples=[5])

class PageResponseSchema[T](ResponseSchema[PageData[T]]):
    """[分頁回應專用]"""
    pass
