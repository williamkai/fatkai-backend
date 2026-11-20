from pathlib import Path
from typing import Literal, Self
from urllib.parse import quote

from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    PostgresDsn,
    SecretStr,
    computed_field,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.shared.password import validate_bcrypt_password_bytes

# ECPay 物流公開的測試商店代號與電子地圖網址；測試值只允許出現在非 production
_ECPAY_STAGE_MERCHANT_C2C = "2000933"
_ECPAY_STAGE_MERCHANT_B2C = "2000132"
_ECPAY_MAP_URL_STAGE = "https://logistics-stage.ecpay.com.tw/Express/map"
_ECPAY_MAP_URL_PRODUCTION = "https://logistics.ecpay.com.tw/Express/map"

# ECPay 金流公開測試參數；production 啟用 Shop 時必須明確設定正式值
_ECPAY_PAYMENT_STAGE_MERCHANT_ID = "3002607"
_ECPAY_PAYMENT_STAGE_HASH_KEY = "pwFHCqoQZGmho4w6"
_ECPAY_PAYMENT_STAGE_HASH_IV = "EkRm7iFT261dpevs"
_ECPAY_PAYMENT_URL_STAGE = "https://payment-stage.ecpay.com.tw/Cashier/AioCheckOut/V5"
_ECPAY_PAYMENT_URL_PRODUCTION = "https://payment.ecpay.com.tw/Cashier/AioCheckOut/V5"


class ServerConfig(BaseModel):
    host: str = "0.0.0.0"
    port: int = 8000
    base_url: AnyHttpUrl = AnyHttpUrl("http://localhost:8000")


class PostgresConfig(BaseModel):
    host: str
    port: int
    user: str
    password: SecretStr
    db_name: str

    @computed_field
    @property
    def url(self) -> str:
        return str(
            PostgresDsn.build(
                scheme="postgresql+asyncpg",
                username=self.user,
                password=self.password.get_secret_value(),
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
    socket_connect_timeout_seconds: float = Field(default=1.0, gt=0, le=10)
    socket_timeout_seconds: float = Field(default=1.0, gt=0, le=30)
    health_check_interval_seconds: int = Field(default=30, ge=0, le=300)

    @computed_field
    @property
    def url(self) -> str:
        # 密碼可能含 / @ : # % 等 URL 保留字元，必須百分比編碼（redis-py 解析時會還原）
        auth = f":{quote(self.password, safe='')}@" if self.password else ""
        return f"redis://{auth}{self.host}:{self.port}/{self.db}"


class DatabaseConfig(BaseModel):
    postgres: PostgresConfig
    redis: RedisConfig


class AdminConfig(BaseModel):
    username: str
    email: EmailStr
    password: SecretStr

    model_config = ConfigDict(hide_input_in_errors=True)

    @field_validator("password")
    @classmethod
    def validate_password_bytes(cls, value: SecretStr) -> SecretStr:
        validate_bcrypt_password_bytes(value.get_secret_value())
        return value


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


class RateLimitConfig(BaseModel):
    """fastapi-limiter 用，times = 次數，seconds = 時間窗口（秒）"""

    login_times: int = 10
    login_seconds: int = 60
    register_times: int = 5
    register_seconds: int = 60
    resend_verification_times: int = 3
    resend_verification_seconds: int = 60
    complete_registration_times: int = 10
    complete_registration_seconds: int = 60
    google_oauth_login_times: int = 10
    google_oauth_login_seconds: int = 60
    google_oauth_callback_times: int = 10
    google_oauth_callback_seconds: int = 60
    diet_log_batch_times: int = 30
    diet_log_batch_seconds: int = 60
    workout_write_times: int = 30
    workout_write_seconds: int = 60
    public_note_read_times: int = 60
    public_note_read_seconds: int = 60
    finance_budget_write_times: int = 30
    finance_budget_write_seconds: int = 60
    push_subscription_write_times: int = 10
    push_subscription_write_seconds: int = 60
    comment_write_times: int = 10
    comment_write_seconds: int = 60
    note_comments_ws_connect_times: int = 10
    note_comments_ws_connect_seconds: int = 60
    chat_room_create_times: int = 10
    chat_room_create_seconds: int = 60
    chat_ws_connect_times: int = 10
    chat_ws_connect_seconds: int = 60
    chat_message_send_times: int = 20
    chat_message_send_seconds: int = 60
    chat_message_write_times: int = 20
    chat_message_write_seconds: int = 60
    admin_test_email_times: int = 5
    admin_test_email_seconds: int = 60
    date_invite_guest_times: int = 60
    date_invite_guest_seconds: int = 60
    # 教練邀請預覽／接受：token 為高熵隨機值，限速只用來擋猜測與灌請求
    coaching_invitation_token_times: int = 20
    coaching_invitation_token_seconds: int = 60
    # 圖片轉換佔用 worker CPU，以每小時計；同時 pending 上限另由 service 檢查
    image_transform_create_times: int = 20
    image_transform_create_seconds: int = 3600
    # 食物推薦為 CPU 密集運算；以 IP 為 key（沿用 check_rate_limit），每個 IP 每分鐘 10 次
    food_recommendation_times: int = 10
    food_recommendation_seconds: int = 60
    # 一般使用者圖片上傳（單檔最大 10 MB）；限制連續灌檔的速度，不限制總容量（known-design §75）
    file_upload_times: int = 20
    file_upload_seconds: int = 60
    # 換發憑證：每個 IP 每分鐘 30 次；refresh token 一次性且前端有跨分頁鎖，正常流量遠低於此
    auth_refresh_times: int = 30
    auth_refresh_seconds: int = 60
    # Shop 公開瀏覽（分類、商品列表、商品頁）：免登入，以 IP 限速擋爬取與灌請求
    shop_public_read_times: int = 120
    shop_public_read_seconds: int = 60
    shop_order_create_times: int = Field(default=5, ge=1)
    shop_order_create_seconds: int = Field(default=60, ge=1)
    shop_payment_start_times: int = Field(default=10, ge=1)
    shop_payment_start_seconds: int = Field(default=60, ge=1)
    # 綠界通知與瀏覽器導回共用 IP 額度；來源集中，刻意給予寬鬆限制。
    shop_payment_notify_times: int = Field(default=300, ge=1)
    shop_payment_notify_seconds: int = Field(default=60, ge=1)
    # 門市地圖：建立選店 session 與 ECPay 經瀏覽器的回傳共用，以 IP 限速
    shop_store_map_times: int = Field(default=30, ge=1)
    shop_store_map_seconds: int = Field(default=60, ge=1)


class ImageTransformConfig(BaseModel):
    """圖片轉換：API 端背景結果 consumer 的開關。

    consumer 使用獨立 session 直接 commit，測試模式關閉以免繞過整合測試的外層交易。
    """

    result_consumer_enabled: bool = True


class RealtimeConfig(BaseModel):
    """WebSocket 即時推播：單一 worker 的同時連線數上限，防止資源耗盡。"""

    max_connections_per_room: int = 200
    max_connections_per_ip: int = 20


class VapidConfig(BaseModel):
    """Web Push 用 VAPID 金鑰對；未設定時 NotificationService 送推播會拋 NotificationNotConfiguredError。"""

    public_key: str | None = None
    private_key: str | None = None
    subject: str = "mailto:admin@example.com"


class GoogleOAuthConfig(BaseModel):
    client_id: str | None = None
    client_secret: str | None = None


class OAuthConfig(BaseModel):
    google: GoogleOAuthConfig


def _testing_rate_limit_config() -> RateLimitConfig:
    """測試模式的限流設定：次數放寬到不會被整合測試觸發。"""
    return RateLimitConfig(
        login_times=10000,
        login_seconds=60,
        register_times=10000,
        register_seconds=60,
        resend_verification_times=10000,
        resend_verification_seconds=60,
        complete_registration_times=10000,
        complete_registration_seconds=60,
        google_oauth_login_times=10000,
        google_oauth_login_seconds=60,
        google_oauth_callback_times=10000,
        google_oauth_callback_seconds=60,
        diet_log_batch_times=10000,
        diet_log_batch_seconds=60,
        workout_write_times=10000,
        workout_write_seconds=60,
        public_note_read_times=10000,
        public_note_read_seconds=60,
        finance_budget_write_times=10000,
        finance_budget_write_seconds=60,
        push_subscription_write_times=10000,
        push_subscription_write_seconds=60,
        comment_write_times=10000,
        comment_write_seconds=60,
        note_comments_ws_connect_times=10000,
        note_comments_ws_connect_seconds=60,
        chat_room_create_times=10000,
        chat_room_create_seconds=60,
        chat_ws_connect_times=10000,
        chat_ws_connect_seconds=60,
        chat_message_send_times=10000,
        chat_message_send_seconds=60,
        chat_message_write_times=10000,
        chat_message_write_seconds=60,
        date_invite_guest_times=10000,
        date_invite_guest_seconds=60,
        coaching_invitation_token_times=10000,
        coaching_invitation_token_seconds=60,
        image_transform_create_times=10000,
        image_transform_create_seconds=60,
        auth_refresh_times=10000,
        auth_refresh_seconds=60,
        shop_public_read_times=10000,
        shop_public_read_seconds=60,
        shop_order_create_times=10000,
        shop_order_create_seconds=60,
        shop_payment_start_times=10000,
        shop_payment_start_seconds=60,
        shop_payment_notify_times=10000,
        shop_payment_notify_seconds=60,
        shop_store_map_times=10000,
        shop_store_map_seconds=60,
    )


class Settings(BaseSettings):
    # --- 基本設定 ---
    PROJECT_NAME: str = "Fatkai FastAPI"
    VERSION: str = "0.1.0"
    MODE: Literal["development", "testing", "production"] = "development"
    API_V1_STR: str = "/v1"
    # 本地手動打 API 時觀測 SQL（方案 A 內容 + 方案 B 計數）；僅 development 生效
    DEBUG_SQL: bool = False

    # --- 必填（需在 .env 設定）---
    SECRET_KEY: SecretStr = Field(..., min_length=32)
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
    TRUST_CLOUDFLARE_IP: bool = False  # 僅在確認部署於 Cloudflare Tunnel 後面時設為 True

    # --- Turnstile ---
    TURNSTILE_ENABLED: bool = True
    TURNSTILE_SECRET_KEY: str | None = None

    # --- Shop ---
    # 此環境是否提供 Shop；關閉時所有 Shop 路由回 404（ADR-0015）。production 在正式販售前維持關閉
    SHOP_ENABLED: bool = False
    ECPAY_LOGISTICS_MERCHANT_ID: str | None = Field(default=None, min_length=1, max_length=10, pattern=r"^[0-9]+$")
    ECPAY_LOGISTICS_MAP_URL: AnyHttpUrl = AnyHttpUrl(_ECPAY_MAP_URL_STAGE)
    ECPAY_LOGISTICS_C2C: bool = True
    ECPAY_PAYMENT_MERCHANT_ID: str | None = Field(default=None, min_length=1, max_length=10, pattern=r"^[0-9]+$")
    ECPAY_PAYMENT_HASH_KEY: SecretStr | None = Field(default=None, min_length=1)
    ECPAY_PAYMENT_HASH_IV: SecretStr | None = Field(default=None, min_length=1)
    ECPAY_PAYMENT_URL: AnyHttpUrl = AnyHttpUrl(_ECPAY_PAYMENT_URL_STAGE)

    # --- OAuth ---
    OAUTH: OAuthConfig

    # --- Rate Limit（fastapi-limiter）---
    RATE_LIMIT: RateLimitConfig = RateLimitConfig()

    # --- Realtime（WebSocket 連線數上限）---
    REALTIME: RealtimeConfig = RealtimeConfig()

    # --- Web Push（VAPID）---
    VAPID: VapidConfig = VapidConfig()

    # --- 圖片轉換（背景 worker 結果處理）---
    IMAGE_TRANSFORM: ImageTransformConfig = ImageTransformConfig()

    @model_validator(mode="after")
    def _validate_security_settings(self) -> Self:
        """測試模式關閉 Turnstile、放寬限流；啟用 Turnstile 時必須有 Secret。"""
        if self.MODE == "testing":
            object.__setattr__(self, "TURNSTILE_ENABLED", False)
            object.__setattr__(self, "SHOP_ENABLED", True)
            object.__setattr__(self, "RATE_LIMIT", _testing_rate_limit_config())
            object.__setattr__(self, "IMAGE_TRANSFORM", ImageTransformConfig(result_consumer_enabled=False))
            return self
        if self.TURNSTILE_ENABLED and (not self.TURNSTILE_SECRET_KEY or not self.TURNSTILE_SECRET_KEY.strip()):
            msg = "已啟用 Turnstile（TURNSTILE_ENABLED=true）時必須設定 TURNSTILE_SECRET_KEY"
            raise ValueError(msg)
        return self

    @property
    def ecpay_logistics_merchant_id(self) -> str | None:
        """實際使用的物流商店代號；非 production 未設定時用 ECPay 公開測試代號。"""
        if self.ECPAY_LOGISTICS_MERCHANT_ID is not None or self.MODE == "production":
            return self.ECPAY_LOGISTICS_MERCHANT_ID
        return _ECPAY_STAGE_MERCHANT_C2C if self.ECPAY_LOGISTICS_C2C else _ECPAY_STAGE_MERCHANT_B2C

    @property
    def ecpay_payment_merchant_id(self) -> str | None:
        """實際使用的金流商店代號；只有非 production 三項皆未設定時使用測試值。"""
        if self._use_ecpay_payment_stage_credentials:
            return _ECPAY_PAYMENT_STAGE_MERCHANT_ID
        return self.ECPAY_PAYMENT_MERCHANT_ID

    @property
    def ecpay_payment_hash_key(self) -> str | None:
        """實際使用的金流 HashKey，與商店代號採同一組設定。"""
        if self._use_ecpay_payment_stage_credentials:
            return _ECPAY_PAYMENT_STAGE_HASH_KEY
        return self.ECPAY_PAYMENT_HASH_KEY.get_secret_value() if self.ECPAY_PAYMENT_HASH_KEY is not None else None

    @property
    def ecpay_payment_hash_iv(self) -> str | None:
        """實際使用的金流 HashIV，與商店代號採同一組設定。"""
        if self._use_ecpay_payment_stage_credentials:
            return _ECPAY_PAYMENT_STAGE_HASH_IV
        return self.ECPAY_PAYMENT_HASH_IV.get_secret_value() if self.ECPAY_PAYMENT_HASH_IV is not None else None

    @property
    def _use_ecpay_payment_stage_credentials(self) -> bool:
        return self.MODE != "production" and all(
            value is None
            for value in (self.ECPAY_PAYMENT_MERCHANT_ID, self.ECPAY_PAYMENT_HASH_KEY, self.ECPAY_PAYMENT_HASH_IV)
        )

    @model_validator(mode="after")
    def _validate_shop_store_map_settings(self) -> Self:
        """測試商店只供非 production；啟用正式 Shop 時必須明確設定正式物流參數。"""
        if self.MODE != "production" or not self.SHOP_ENABLED:
            return self
        merchant_id = self.ECPAY_LOGISTICS_MERCHANT_ID
        if not merchant_id or merchant_id in {_ECPAY_STAGE_MERCHANT_C2C, _ECPAY_STAGE_MERCHANT_B2C}:
            raise ValueError("production Shop 必須明確設定正式 ECPAY_LOGISTICS_MERCHANT_ID")
        if str(self.ECPAY_LOGISTICS_MAP_URL) != _ECPAY_MAP_URL_PRODUCTION:
            raise ValueError("production Shop 必須設定正式 ECPAY_LOGISTICS_MAP_URL")
        if self.SERVER.base_url.scheme != "https" or self.SERVER.base_url.host in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("production Shop 的 SERVER__BASE_URL 必須是公開 https 網址")
        return self

    @model_validator(mode="after")
    def _validate_shop_payment_settings(self) -> Self:
        """防止正式商店混用測試金鑰，並驗證 production Shop 的完整金流設定。"""
        credentials = (
            ("ECPAY_PAYMENT_MERCHANT_ID", self.ECPAY_PAYMENT_MERCHANT_ID, _ECPAY_PAYMENT_STAGE_MERCHANT_ID),
            ("ECPAY_PAYMENT_HASH_KEY", self.ecpay_payment_hash_key, _ECPAY_PAYMENT_STAGE_HASH_KEY),
            ("ECPAY_PAYMENT_HASH_IV", self.ecpay_payment_hash_iv, _ECPAY_PAYMENT_STAGE_HASH_IV),
        )
        if self.MODE != "production":
            if not self._use_ecpay_payment_stage_credentials:
                for name, value, _ in credentials:
                    if not value or not value.strip():
                        raise ValueError(f"金流設定必須完整提供，缺少 {name}")
            return self
        if not self.SHOP_ENABLED:
            return self
        for name, value, stage_value in credentials:
            if not value or not value.strip() or value == stage_value:
                raise ValueError(f"production Shop 必須明確設定正式 {name}")
        if str(self.ECPAY_PAYMENT_URL) != _ECPAY_PAYMENT_URL_PRODUCTION:
            raise ValueError("production Shop 必須設定正式 ECPAY_PAYMENT_URL")
        return self

    @model_validator(mode="after")
    def _validate_production_email_settings(self) -> Self:
        """production 必須設定 Resend；否則註冊會回成功卻寄不出驗證信。"""
        if self.MODE != "production":
            return self
        api_key = self.RESEND.api_key
        if not api_key or not api_key.strip() or not self.RESEND.from_email:
            msg = "production 模式必須設定 RESEND__API_KEY 與 RESEND__FROM_EMAIL，否則無法寄出註冊驗證信"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _validate_production_security_settings(self) -> Self:
        """production 啟動時擋下高風險設定：CORS 萬用字元、關閉 Turnstile、非 https 或 localhost 的前端網址。"""
        if self.MODE != "production":
            return self
        if any(origin.strip() == "*" for origin in self.BACKEND_CORS_ORIGINS):
            msg = 'production 模式的 BACKEND_CORS_ORIGINS 不可包含 "*"（CORS 會帶 Cookie 憑證）'
            raise ValueError(msg)
        if not self.TURNSTILE_ENABLED:
            msg = "production 模式必須啟用 Turnstile（TURNSTILE_ENABLED=true）"
            raise ValueError(msg)
        if self.FRONTEND_URL.scheme != "https" or self.FRONTEND_URL.host in {"localhost", "127.0.0.1", "::1"}:
            msg = "production 模式的 FRONTEND_URL 必須是 https 且不可指向 localhost"
            raise ValueError(msg)
        return self

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        env_nested_delimiter="__",
        case_sensitive=False,
    )


settings = Settings()  # pyright: ignore[reportCallIssue]
