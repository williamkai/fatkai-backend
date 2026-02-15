from pydantic import BaseModel, Field


class ResponseSchema[T](BaseModel):
    """
    [通用單筆回應]
    """
    code: int = Field(200, description="業務狀態碼")
    message: str = Field("Success", description="回應訊息")
    data: T | None = Field(None, description="實際資料內容")

class PageData[T](BaseModel):
    """分頁資料結構"""
    items: list[T]
    total: int
    page: int
    size: int
    pages: int

class PageResponseSchema[T](BaseModel):
    """
    🔥 [優化] 通用分頁回應
    未來所有列表 API 都回傳這個格式
    """
    code: int = Field(200)
    message: str = Field("Success")
    data: PageData[T]
