from pydantic import BaseModel, Field


class ResponseSchema[T](BaseModel):
    """
    [統一回應格式]
    這是最外層的信封，所有 API 都回傳這個結構。
    """
    result: bool = Field(True, description="執行結果狀態")
    code: int = Field(200, description="業務狀態碼 (配合 HTTP Status)")
    message: str = Field("Success", description="回應訊息")
    data: T | None = Field(None, description="實際資料內容")

class PageData[T](BaseModel):
    """[分頁資料內容] 放在 BaseResponse 的 data 裡面"""
    items: list[T]
    total: int
    page: int
    size: int
    pages: int


class PageResponseSchema[T](ResponseSchema[PageData[T]]):
    """
    [分頁回應專用]
    這是一個語法糖，讓 Swagger/OpenAPI 能正確顯示 data 裡面的結構是 PageData。
    繼承後 data 的型別會自動變成 PageData[T]。
    """
    pass