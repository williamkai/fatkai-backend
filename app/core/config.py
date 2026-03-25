from pathlib import Path
from typing import Literal

from pydantic import AnyHttpUrl, BaseModel, EmailStr, PostgresDsn, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ServerConfig(BaseModel):
    host: str = "0.0.0.0"
    port: int = 8000
    base_url: AnyHttpUrl = "http://localhost:8000"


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


class DatabaseConfig(BaseModel):
    postgres: PostgresConfig


class AdminConfig(BaseModel):
    username: str
    email: EmailStr = "admin@example.com"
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
    PROJECT_NAME: str = "Fatkai FastAPI"
    VERSION: str = "0.1.0"
    MODE: Literal["development", "testing", "production"] = "development"
    API_V1_STR: str = "/v1"
    SECRET_KEY: str

    server: ServerConfig
    database: DatabaseConfig
    project: ProjectConfig
    sentry: SentryConfig = SentryConfig()
    jwt: JwtConfig

    # --- Email verification ---
    FRONTEND_URL: AnyHttpUrl = "http://localhost:3000"
    EMAIL_VERIFICATION_EXPIRE_HOURS: int = 24
    resend: ResendConfig = ResendConfig()

    # --- Upload directory ---
    UPLOAD_DIR: Path = Path("uploads")

    BACKEND_CORS_ORIGINS: list[str] = []

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
        env_nested_delimiter="__",
        case_sensitive=False,
    )


settings = Settings()
