"""API 與 worker 之間的訊息契約（v1）。

API 端在 app/features/image_transform/schemas/job_message_schema.py 定義對應的 model；兩邊不共用程式碼，
只共用這裡描述的欄位、版本與 Stream 名稱。Stream entry 固定只有一個欄位 PAYLOAD_FIELD，值為下列 model 的 JSON。
檔名一律是 uploads 根目錄下的單一檔名（uuid4 hex + 副檔名），不含路徑。
"""

from typing import Literal

from pydantic import BaseModel

JOB_STREAM = "jobs:image_toon"
RESULT_STREAM = "jobs:image_toon:results"
# 無法解析的訊息移到這裡保留原文，避免卡在 pending 反覆失敗
DEAD_LETTER_STREAM = "jobs:image_toon:dead"
PAYLOAD_FIELD = "payload"

type JobStatus = Literal["succeeded", "failed"]


class JobMessageV1(BaseModel):
    version: Literal[1]
    job_id: int
    source_filename: str
    style: str


class ResultMessageV1(BaseModel):
    version: Literal[1] = 1
    job_id: int
    status: JobStatus
    # 失敗時為 None
    output_filename: str | None = None
    error: str | None = None
