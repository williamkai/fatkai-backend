from datetime import timedelta

# 每位使用者同時 pending 的 Job 上限；worker 以 CPU 逐筆處理，避免單一使用者塞滿佇列
MAX_PENDING_JOBS_PER_USER = 3
# 建立 Job 的 per-user advisory lock 命名空間（pg_advisory_xact_lock 雙 int4 形式的第一個 key），
# 序列化同一使用者的「計數 → 建立」流程，避免併發請求繞過上限（S8）
JOB_CREATE_LOCK_NAMESPACE = 0x1A7E0001
# 逾時分兩段（見 docs/planning/image-transform-engine.md「逾時方案」）：
# 尚未開始處理的 Job 排隊超過此時間即標記失敗：涵蓋排入佇列失敗、訊息遺失、worker 長時間未啟用
QUEUE_TIMEOUT = timedelta(hours=24)
# worker 回報開始處理後，超過此時間仍未回報結果即標記失敗：涵蓋 worker 當機或單張跑太久
PROCESSING_TIMEOUT = timedelta(hours=1)
# worker 輸出檔超過此時間仍無 FileResource 記錄即視為殘留並清除（M-013）；需遠大於 PROCESSING_TIMEOUT，
# 避免刪到剛寫出、尚未登記的結果檔
UNREGISTERED_OUTPUT_MIN_AGE = timedelta(hours=24)
# 對應 image_transform_jobs.error_message 欄位長度
ERROR_MESSAGE_MAX_LENGTH = 500
QUEUE_TIMEOUT_ERROR_MESSAGE = "等待處理太久，請稍後重新上傳"
TIMEOUT_ERROR_MESSAGE = "處理逾時，請重新上傳"

# ── 一般使用者可調整的生成參數範圍；風格預設值可超出此範圍，但使用者覆寫時必須落在範圍內 ──
# 實際步數約 steps × strength；上限 30 × 0.6 約為預設（20 × 0.35）的 2.6 倍，伺服器上仍在 PROCESSING_TIMEOUT 內
USER_STRENGTH_MIN = 0.2
USER_STRENGTH_MAX = 0.6
USER_STRENGTH_STEP = 0.05
USER_STEPS_MIN = 10
USER_STEPS_MAX = 30
USER_GUIDANCE_SCALE_MIN = 3.0
USER_GUIDANCE_SCALE_MAX = 12.0
USER_GUIDANCE_SCALE_STEP = 0.5
# 與 worker 的 seed 上限一致（torch Generator 接受的範圍內，前端數字輸入也不會溢位）
MAX_SEED = 2**32 - 1

# ── 與 worker 的 Redis Streams 契約（需與 workers/image_toon/contract.py 一致）──
JOB_STREAM = "jobs:image_toon"
RESULT_STREAM = "jobs:image_toon:results"
PAYLOAD_FIELD = "payload"
RESULT_CONSUMER_GROUP = "fatkai_api_image_toon_results"
# worker 定期寫入的模型清單（JSON，帶 TTL）；key 不存在代表 worker 未上線
MODEL_INVENTORY_KEY = "image_toon:models"
