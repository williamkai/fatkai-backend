"""API 與 worker 之間的訊息契約（v1）。

API 端之後會定義對應的 schema；兩邊不共用程式碼，只共用這裡描述的欄位與 Stream 名稱。
Stream entry 固定只有一個欄位 PAYLOAD_FIELD，值為下列 model 的 JSON。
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
    # 相對於 uploads 根目錄的路徑；不傳圖片本體
    source_path: str
    style: str


class ResultMessageV1(BaseModel):
    version: Literal[1] = 1
    job_id: int
    status: JobStatus
    # 相對於 uploads 根目錄的輸出路徑；失敗時為 None
    output_path: str | None = None
    error: str | None = None
