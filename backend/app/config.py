"""Environment-based settings. Never log the Settings object."""
from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from cryptography.fernet import Fernet


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    app_env: str = "development"
    database_url: SecretStr
    redis_url: SecretStr = SecretStr("redis://127.0.0.1:6379/0")
    ops_api_key: SecretStr
    pii_encryption_key: SecretStr
    pii_hmac_secret: SecretStr
    tms_base_url: str = "https://d2fx6o52qv8n2b.cloudfront.net"
    tms_rate_limit: int = 30
    tms_retry_attempts: int = 4
    tms_request_budget_seconds: float = 95.0
    tms_poll_interval_seconds: int = 300
    enable_tms_ops_writes: bool = False
    enable_eval_hooks: bool = False
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_timeout_seconds: float = 8.0
    enable_agent_reminders: bool = True
    reminder_after_seconds: int = 3600
    handoff_after_seconds: int = 3600
    reminder_scan_seconds: int = 30
    customer_access_hours: int = 72
    enable_voice_sandbox: bool = False
    voice_sandbox_expiry_seconds: int = 300
    pincode_cache_seconds: int = 120
    recovery_base_seconds: int = 30
    allowed_origins: str = "http://localhost:5173"
    serve_frontend: bool = False
    frontend_dir: str = "../frontend/dist"
    enable_recovery_worker: bool = False
    recovery_scan_seconds: int = 15
    tms_poll_tenant: str = ""
    max_body_bytes: int = 65536

    @field_validator("database_url", mode="before")
    @classmethod
    def database_driver(cls, value):
        # Managed hosts often supply postgres:// or postgresql://, but psycopg3
        # is the installed driver. SecretStr stays secret.
        is_secret = isinstance(value, SecretStr)
        raw = value.get_secret_value() if is_secret else value
        if isinstance(raw, str):
            for scheme in ("postgres://", "postgresql://"):
                if raw.startswith(scheme):
                    raw = "postgresql+psycopg://" + raw[len(scheme):]
                    break
        return SecretStr(raw) if is_secret else raw

    @field_validator("app_env")
    @classmethod
    def environment(cls, value):
        if value not in {"development", "test", "production"}:
            raise ValueError("Invalid APP_ENV")
        return value

    @field_validator("max_body_bytes")
    @classmethod
    def body_limit(cls, value):
        if not 16384 <= value <= 1048576:
            raise ValueError("Invalid request body limit")
        return value

    @field_validator("recovery_scan_seconds")
    @classmethod
    def recovery_interval(cls, value):
        if not 5 <= value <= 300:
            raise ValueError("Recovery interval must be 5–300 seconds")
        return value

    @model_validator(mode="after")
    def production_settings(self):
        if self.app_env == "production":
            from urllib.parse import urlparse
            if not self.database_url.get_secret_value().startswith("postgresql+psycopg://"):
                raise ValueError("Production requires PostgreSQL with psycopg")
            if self.tms_base_url != "https://d2fx6o52qv8n2b.cloudfront.net":
                raise ValueError("Production TMS must use the official sandbox")
            if not self.redis_url.get_secret_value().startswith(("redis://", "rediss://")):
                raise ValueError("Production requires Redis")
            for origin in self.origins:
                p = urlparse(origin)
                if p.scheme != "https" or not p.hostname or p.username or p.password or p.path or p.query or p.fragment:
                    raise ValueError("Production CORS origins must be exact HTTPS origins or empty")
            if self.ops_api_key.get_secret_value() == self.pii_hmac_secret.get_secret_value():
                raise ValueError("Use independent secrets")
        return self

    @field_validator("ops_api_key", "pii_hmac_secret")
    @classmethod
    def strong_secret(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("secret must contain at least 32 characters")
        return value

    @field_validator("pii_encryption_key")
    @classmethod
    def valid_encryption_key(cls, value: SecretStr) -> SecretStr:
        try:
            Fernet(value.get_secret_value().encode())
        except Exception:
            raise ValueError("expected a Fernet key") from None
        return value

    @field_validator("tms_rate_limit")
    @classmethod
    def rate_limit(cls, value: int) -> int:
        if not 1 <= value <= 30:
            raise ValueError("TMS limit must be between 1 and 30 per minute")
        return value

    @field_validator("tms_retry_attempts")
    @classmethod
    def retry_attempts(cls, value: int) -> int:
        if not 1 <= value <= 6:
            raise ValueError("TMS retry attempts must be between 1 and 6")
        return value

    @field_validator("tms_request_budget_seconds")
    @classmethod
    def request_budget(cls, value: float) -> float:
        if not 10 <= value <= 120:
            raise ValueError("TMS request budget must be 10–120 seconds")
        return value

    @field_validator("tms_poll_interval_seconds")
    @classmethod
    def poll_interval(cls, value: int) -> int:
        if value < 60:
            raise ValueError("poll interval must be at least 60 seconds")
        return value

    @field_validator("tms_base_url")
    @classmethod
    def tms_url(cls, value: str) -> str:
        from urllib.parse import urlparse
        parsed = urlparse(value)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("TMS base URL must be HTTPS without embedded credentials")
        return value.rstrip("/")

    @field_validator("gemini_model")
    @classmethod
    def valid_gemini_model(cls, value: str) -> str:
        import re
        if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", value):
            raise ValueError("Invalid model identifier")
        return value

    @field_validator("gemini_timeout_seconds")
    @classmethod
    def gemini_timeout(cls, value: float) -> float:
        if not 1 <= value <= 30:
            raise ValueError("Gemini timeout must be 1–30 seconds")
        return value

    @field_validator("reminder_after_seconds", "handoff_after_seconds", "reminder_scan_seconds")
    @classmethod
    def positive_timer(cls, value: int) -> int:
        if value < 1:
            raise ValueError("Timer must be positive")
        return value

    @field_validator("customer_access_hours")
    @classmethod
    def access_hours(cls, value: int) -> int:
        if not 1<=value<=168: raise ValueError("Chat access must expire in 1–168 hours")
        return value

    @field_validator("voice_sandbox_expiry_seconds")
    @classmethod
    def voice_expiry(cls,value:int):
        if not 10<=value<=1800:raise ValueError("Voice sandbox expiry must be 10–1800 seconds")
        return value

    @field_validator("pincode_cache_seconds")
    @classmethod
    def pin_cache(cls,value:int):
        if not 0<=value<=300:raise ValueError("PIN cache must be 0–300 seconds")
        return value

    @field_validator("recovery_base_seconds")
    @classmethod
    def recovery_base(cls,value:int):
        if not 1<=value<=300:raise ValueError("Recovery base must be 1–300 seconds")
        return value

    @property
    def origins(self) -> list[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]
