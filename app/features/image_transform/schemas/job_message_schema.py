"""與 image_toon worker 之間的 Redis Streams 訊息契約（job v2、結果 v1，status 含 started）。

worker 端在 workers/image_toon/contract.py 定義對應的 model；兩邊不共用程式碼，只共用欄位與版本。
檔名一律是 uploads 根目錄下的單一檔名，不含路徑。
"""

from typing import Literal

from pydantic import Field

from app.features.image_transform.schemas.generation_params_schema import ResolvedGenerationParams
from app.shared.base_schema import AutoSchema


class ImageTransformJobMessage(AutoSchema):
    version: Literal[2] = 2
    job_id: int
    source_filename: str
    params: ResolvedGenerationParams


class ImageTransformResultMessage(AutoSchema):
    version: Literal[1]
    job_id: int
    # started：worker 取到 Job、開始處理；處理逾時由此起算，之後同一個 Job 還會再有 succeeded 或 failed
    status: Literal["started", "succeeded", "failed"]
    output_filename: str | None = None
    error: str | None = Field(default=None, max_length=2000)
