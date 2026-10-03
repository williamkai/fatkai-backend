from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, SerializationInfo, SerializerFunctionWrapHandler, model_serializer

from app.shared.types import PaginationResult


def _decimal_to_json_number(value: object) -> object:
    """JSON 序列化時將 Decimal 轉為 float，維持 API 數字契約。"""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {k: _decimal_to_json_number(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_decimal_to_json_number(v) for v in value]
    return value


def omit_null_in_json_schema(schema: dict[str, Any]) -> None:
    """
    Field 層級 json_schema_extra：PATCH 欄位「可省略但送 null 會被 validator 拒絕」時，
    從 JSON Schema 移除 null 分支，讓 OpenAPI 契約與 runtime 一致（L-013、L-015）。
    只影響文件；runtime 型別仍為 `X | None`，Field 限制照常只套在非 None 分支。
    """
    variants = schema.get("anyOf")
    if not isinstance(variants, list):
        return
    non_null = [variant for variant in variants if variant.get("type") != "null"]
    if len(non_null) == 1:
        del schema["anyOf"]
        schema.update(non_null[0])
    else:
        schema["anyOf"] = non_null


class AutoSchema(BaseModel):
    """
    [所有 Schema 的基底]
    用途：
    1. 統一開啟 from_attributes (ORM Mode): 讓 Pydantic 能直接讀取 SQLAlchemy 物件
    2. 統一開啟 populate_by_name: 允許用 field name 或 alias 賦值
    3. 統一開啟 str_strip_whitespace: 自動去除字串前後空白 (Input Cleaning)
    4. JSON 輸出時 Decimal 序列化為 float（前端仍收到 number）
    """

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
        # 回應一律會帶出有預設值的欄位：OpenAPI 回應 schema 要標成 required，前端產生的型別才不會把它們變成可省略
        json_schema_serialization_defaults_required=True,
    )

    @model_serializer(mode="wrap")
    def _serialize_decimals_as_float(
        self,
        handler: SerializerFunctionWrapHandler,
        info: SerializationInfo,
    ):
        # 不可標回傳型別：Pydantic 會用它推導 serialization JSON Schema，
        # 標成 object/Any 會讓 OpenAPI 失去 properties（ApiDecimal → number 契約崩壞）。
        if info.mode == "json":
            return _decimal_to_json_number(self.model_dump(mode="python"))
        return handler(self)


class ResponseSchema[T](BaseModel):
    """
    [統一回應格式]
    所有 API 回傳的 JSON 都應該長這樣，讓前端可以統一攔截處理
    """

    result: bool = Field(default=True, description="執行結果狀態", examples=[True])
    code: str = Field(default="SUCCESS", description="業務狀態碼 (例如: USER_NOT_FOUND)")
    message: str = Field(default="Success", description="對開發者友善的除錯訊息", examples=["Success", "找不到資源"])
    data: T | None = Field(None, description="實際資料內容 (可能是物件、列表或 Null)")


class PageData[T](BaseModel):
    """
    [分頁資料結構]
    對應 SQL 的 LIMIT / OFFSET 結果
    """

    items: list[T] = Field(..., description="該頁的資料列表")
    total: int = Field(..., description="符合條件的總筆數", examples=[100])
    page: int = Field(..., description="當前頁碼", examples=[1])
    per_page: int = Field(..., description="每頁顯示筆數", examples=[20])
    total_pages: int = Field(..., description="總頁數", examples=[5])

    @classmethod
    def from_pagination[TSrc, TItem](
        cls,
        result: PaginationResult[TSrc],
        items: Sequence[TItem],
    ) -> PageData[TItem]:
        """由 repo PaginationResult 與已轉換的 items 組出 API PageData。"""
        return PageData[TItem](
            items=list(items),
            total=result.total,
            page=result.page,
            per_page=result.per_page,
            total_pages=result.total_pages,
        )


class PageResponseSchema[T](ResponseSchema[PageData[T]]):
    """
    [分頁回應專用]
    這是一個捷徑，讓 Router 定義 response_model 時可以少打一點字
    """

    pass


__all__ = ["AutoSchema", "PageData", "PageResponseSchema", "ResponseSchema", "omit_null_in_json_schema"]
