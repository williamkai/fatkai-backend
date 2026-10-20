from pydantic import Field

from app.shared.base_schema import AutoSchema


class FoodRecommendationResult(AutoSchema):
    """[回應] 食物推薦結果（目前為固定空結果，搭配與候選池待後續切片補齊）"""

    bundles: list[str] = Field(default_factory=list, description="推薦搭配（Recommendation Bundle）")
    pools: list[str] = Field(default_factory=list, description="候選池（Recommendation Pool），依 Slot 分組")
    warnings: list[str] = Field(default_factory=list, description="提示訊息（例如找不到合格搭配、搜尋被截斷）")
