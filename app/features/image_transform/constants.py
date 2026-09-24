from datetime import timedelta

# 每位使用者同時 pending 的 Job 上限；worker 以 CPU 逐筆處理，避免單一使用者塞滿佇列
MAX_PENDING_JOBS_PER_USER = 3
# 超過此時間仍為 pending 即標記失敗：涵蓋排入佇列失敗、訊息遺失、worker 長時間未啟用
JOB_TIMEOUT = timedelta(minutes=60)
# 對應 image_transform_jobs.error_message 欄位長度
ERROR_MESSAGE_MAX_LENGTH = 500
TIMEOUT_ERROR_MESSAGE = "處理逾時，請重新上傳"

# ── 與 worker 的 Redis Streams 契約（需與 workers/image_toon/contract.py 一致）──
CONTRACT_VERSION = 1
JOB_STREAM = "jobs:image_toon"
RESULT_STREAM = "jobs:image_toon:results"
PAYLOAD_FIELD = "payload"
RESULT_CONSUMER_GROUP = "fatkai_api_image_toon_results"
