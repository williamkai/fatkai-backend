"""API 與 worker 之間的訊息契約（job v2、結果 v1，status 含 started）。

API 端在 app/features/image_transform/schemas/job_message_schema.py 定義對應的 model；兩邊不共用程式碼，
只共用這裡描述的欄位、版本與 Stream 名稱。Stream entry 固定只有一個欄位 PAYLOAD_FIELD，值為下列 model 的 JSON。
檔名一律是 uploads 根目錄下的單一檔名（uuid4 hex + 副檔名），不含路徑。
"""

from typing import Literal

from pydantic import BaseModel, Field

from workers.image_toon.presets import MAX_SEED, GenerationParams

JOB_STREAM = "jobs:image_toon"
RESULT_STREAM = "jobs:image_toon:results"
# 無法解析的訊息移到這裡保留原文，避免卡在 pending 反覆失敗
DEAD_LETTER_STREAM = "jobs:image_toon:dead"
PAYLOAD_FIELD = "payload"
# Result／Dead-letter Stream 長度上限（近似裁切）：XACK 不會刪除 entry，worker 寫入時一併修剪以免無限成長
STREAM_MAXLEN = 10_000
# worker 回報模型清單的 Redis key（JSON，帶 TTL）；API 後台據此列出可用模型並驗證參數
MODEL_INVENTORY_KEY = "image_toon:models"

# started：取到 Job、開始處理（API 據此起算處理逾時），之後同一個 Job 還會再回報 succeeded 或 failed
type JobStatus = Literal["started", "succeeded", "failed"]


class JobParams(GenerationParams):
    # API 已決定實際 seed，job 訊息一定帶整數
    seed: int = Field(ge=0, le=MAX_SEED)


class JobMessageV2(BaseModel):
    version: Literal[2]
    job_id: int
    source_filename: str
    params: JobParams


class ResultMessageV1(BaseModel):
    version: Literal[1] = 1
    job_id: int
    status: JobStatus
    # 失敗時為 None
    output_filename: str | None = None
    error: str | None = None
