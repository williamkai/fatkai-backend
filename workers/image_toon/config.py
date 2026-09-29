import socket
import tempfile
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class WorkerSettings(BaseSettings):
    """worker 設定；環境變數一律以 IMAGE_TOON_ 為前綴，例如 IMAGE_TOON_REDIS_URL。"""

    model_config = SettingsConfigDict(env_prefix="IMAGE_TOON_")

    redis_url: str = "redis://localhost:6379/0"
    consumer_group: str = "image_toon_workers"
    # 同一個 group 內每個 worker 容器的識別名稱；容器 hostname 預設即為唯一值
    consumer_name: str = Field(default_factory=socket.gethostname)
    # XREADGROUP 最長阻塞時間；同時決定 heartbeat 更新頻率與停機反應時間
    block_ms: int = Field(default=5000, ge=100, le=30000)
    heartbeat_path: Path = Path(tempfile.gettempdir()) / "image_toon_heartbeat"
    # 與 API 共用的 uploads 目錄；讀原圖、寫結果圖（檔名平放在同一層，與 API 的檔案 URL 規則一致）
    uploads_dir: Path = Path("/data/uploads")
    # 主模型與 LoRA（.safetensors）所在目錄；檔名由 job 訊息的生成參數指定
    models_dir: Path = Path("/models")
    # PyTorch 執行緒數；伺服器 2 核 4 緒，見 docs/operations/server-hardware.md
    torch_threads: int = Field(default=2, ge=1, le=64)
    # 單筆 Job 的執行期限（秒）；超過就回報失敗並結束整個 worker 進程，交給容器 restart policy 重啟（M-015）。
    # 需大於伺服器實測單張耗時（約 15 分鐘）並小於 API 端 Job 處理逾時
    job_timeout_seconds: int = Field(default=2700, ge=60)
    # 原圖像素上限（寬×高）；超過就在解碼前回報失敗，避免極端大圖耗盡記憶體拖垮唯一的 worker（M-016）
    max_source_pixels: int = Field(default=50_000_000, ge=1)
