from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, Field, PositiveInt

from app.features.nutrition.constants import RECOMMEND_BLOCKLIST_BATCH_MAX
from app.shared.base_schema import AutoSchema


class BlocklistAddRequest(AutoSchema):
    """[請求] 將一個 Public 食物加入推薦黑名單"""

    food_item_id: PositiveInt = Field(..., description="要從推薦中排除的食物 ID（必須是 Public 食物）", examples=[123])


def _dedupe(values: list[int]) -> list[int]:
    """批次清單保留首次出現順序並去除重複。"""
    return list(dict.fromkeys(values))


class BlocklistBatchRequest(AutoSchema):
    """[請求] 批次加入或移除推薦黑名單"""

    food_item_ids: Annotated[
        list[PositiveInt],
        Field(
            min_length=1,
            max_length=RECOMMEND_BLOCKLIST_BATCH_MAX,
            description=f"食物 ID 清單（1～{RECOMMEND_BLOCKLIST_BATCH_MAX} 個，重複的會自動去除）",
        ),
        AfterValidator(_dedupe),
    ]


class BlocklistBatchResult(AutoSchema):
    """[回應] 批次操作結果"""

    affected_count: int = Field(..., ge=0, description="實際新增（或移除）的筆數；已存在（或本來就不在）的不計")


class BlocklistListParams(AutoSchema):
    """[查詢] 推薦黑名單分頁參數"""

    page: int = Field(1, ge=1, description="頁碼（從 1 起算）")
    per_page: int = Field(20, ge=1, le=100, description="每頁筆數（最多 100）")


class BlocklistItemRead(AutoSchema):
    """[回應] 推薦黑名單項目：自帶顯示資訊，供黑名單頁面使用"""

    food_id: int = Field(..., description="食物 ID")
    name: str = Field(..., description="食物名稱")
    brand: str | None = Field(default=None, description="品牌")
    image_url: str | None = Field(default=None, description="代表圖片網址")
    category_name: str | None = Field(default=None, description="食物分類名稱")
    blocked_at: datetime = Field(..., description="加入黑名單的時間")
