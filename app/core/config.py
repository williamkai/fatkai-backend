from typing import Literal

from pydantic import AnyHttpUrl, BaseModel, EmailStr, PostgresDsn, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict

# --- 1. 定義子結構 ---


class ServerConfig(BaseModel):
    """伺服器啟動設定"""

    host: str = "0.0.0.0"
    port: int = 8000
    # 新增：後端基礎網址 (用於產生連結，如寄信)
    base_url: AnyHttpUrl = "http://localhost:8000"


class PostgresConfig(BaseModel):
    """PostgreSQL 設定"""

    host: str = "localhost"
    port: int = 5432
    user: str = "postgres"
    password: str = "password"
    db_name: str = "app_db"

    @computed_field
    @property
    def url(self) -> str:
        return str(
            PostgresDsn.build(
                scheme="postgresql+asyncpg",
                username=self.user,
                password=self.password,
                host=self.host,
                port=self.port,
                path=self.db_name,
            )
        )


class RedisConfig(BaseModel):
    """Redis 設定"""

    host: str = "localhost"
    port: int = 6379
    password: str | None = None
    db: int = 0


class DatabaseConfig(BaseModel):
    postgres: PostgresConfig = PostgresConfig()
    redis: RedisConfig = RedisConfig()


class AdminConfig(BaseModel):
    """初始化超級管理員設定"""

    username: str = "admin"
    email: EmailStr = "admin@example.com"
    password: str = "change_me_please"


class ProjectConfig(BaseModel):
    """專案通用設定"""

    api_key_name: str = "X-API-KEY"  # Header 裡的名稱
    init_admin: AdminConfig = AdminConfig()


class SentryConfig(BaseModel):
    """Sentry 監控設定"""

    dsn: str | None = None
    environment: str = "development"

class AuthConfig(BaseModel):
    """認證相關設定"""
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 7


# --- 2. 主設定 ---
class Settings(BaseSettings):
    PROJECT_NAME: str = "FastAPI Enterprise"
    VERSION: str = "0.1.0"
    MODE: Literal["development", "testing", "production"] = "development"
    API_V1_STR: str = "/v1"
    SECRET_KEY: str

    # 組織所有設定
    server: ServerConfig = ServerConfig()
    database: DatabaseConfig = DatabaseConfig()
    project: ProjectConfig = ProjectConfig()
    sentry: SentryConfig = SentryConfig()
    auth: AuthConfig = AuthConfig()
    BACKEND_CORS_ORIGINS: list[str] = []  #  AnyHttpUrl

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
        # 💡 [Template Note]: 這是巢狀設定的魔法
        # 環境變數 DATABASE__POSTGRES__HOST 會自動對應到 settings.database.postgres.host
        env_nested_delimiter="__",
    )


settings = Settings()
