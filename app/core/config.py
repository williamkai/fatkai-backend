from pathlib import Path
from typing import Literal

from pydantic import AnyHttpUrl, BaseModel, EmailStr, Field, PostgresDsn, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ServerConfig(BaseModel):
    host: str = "0.0.0.0"
    port: int = 8000
    base_url: AnyHttpUrl = AnyHttpUrl("http://localhost:8000")


class PostgresConfig(BaseModel):
    host: str
    port: int
    user: str
    password: str
    db_name: str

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
    host: str
    port: int
    password: str | None = None
    db: int = 0

    @computed_field
    @property
    def url(self) -> str:
        auth = f":{self.password}@" if self.password else ""
        return f"redis://{auth}{self.host}:{self.port}/{self.db}"


class DatabaseConfig(BaseModel):
    postgres: PostgresConfig
    redis: RedisConfig


class AdminConfig(BaseModel):
    username: str
    email: EmailStr
    password: str


class ProjectConfig(BaseModel):
    api_key_name: str = "X-API-KEY"
    init_admin: AdminConfig


class SentryConfig(BaseModel):
    dsn: str | None = None


class JwtConfig(BaseModel):
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 7


class ResendConfig(BaseModel):
    api_key: str | None = None
    from_email: EmailStr | None = None


class Settings(BaseSettings):
    # --- 基本設定 ---
    PROJECT_NAME: str = "Fatkai FastAPI"
    VERSION: str = "0.1.0"
    MODE: Literal["development", "testing", "production"] = "development"
    API_V1_STR: str = "/v1"

    # --- 必填（需在 .env 設定）---
    SECRET_KEY: str = Field(..., min_length=32)
    DATABASE: DatabaseConfig
    PROJECT: ProjectConfig

    # --- 選填（有預設值）---
    SERVER: ServerConfig = ServerConfig()
    JWT: JwtConfig = JwtConfig()
    SENTRY: SentryConfig = SentryConfig()
    RESEND: ResendConfig = ResendConfig()

    # --- Email 驗證 ---
    FRONTEND_URL: AnyHttpUrl = AnyHttpUrl("http://localhost:3000")
    EMAIL_VERIFICATION_EXPIRE_HOURS: int = 24

    # --- 其他 ---
    UPLOAD_DIR: Path = Path("uploads")
    BACKEND_CORS_ORIGINS: list[str] = []

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
        env_nested_delimiter="__",
        case_sensitive=False,
    )


settings = Settings()  # pyright: ignore[reportCallIssue]
