from datetime import timedelta

# 每位使用者同時 pending 的 Job 上限；worker 以 CPU 逐筆處理，避免單一使用者塞滿佇列
MAX_PENDING_JOBS_PER_USER = 3
# 超過此時間仍為 pending 即標記失敗：涵蓋排入佇列失敗、訊息遺失、worker 長時間未啟用
JOB_TIMEOUT = timedelta(minutes=60)
# 對應 image_transform_jobs.error_message 欄位長度
ERROR_MESSAGE_MAX_LENGTH = 500
TIMEOUT_ERROR_MESSAGE = "處理逾時，請重新上傳"

# ── 一般使用者可調整的生成參數範圍；風格預設值可超出此範圍，但使用者覆寫時必須落在範圍內 ──
USER_STRENGTH_MIN = 0.2
USER_STRENGTH_MAX = 0.8
USER_STRENGTH_STEP = 0.05
USER_STEPS_MIN = 10
USER_STEPS_MAX = 40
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
