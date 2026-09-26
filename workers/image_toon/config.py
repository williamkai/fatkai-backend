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
    # 主模型與 LoRA（.safetensors）所在目錄；檔名由 presets.toml 指定
    models_dir: Path = Path("/models")
    # PyTorch 執行緒數；伺服器 2 核 4 緒，見 docs/operations/server-hardware.md
    torch_threads: int = Field(default=2, ge=1, le=64)
