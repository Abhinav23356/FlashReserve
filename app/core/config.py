from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "FlashReserve"
    app_env: str = "development"
    log_level: str = "INFO"
    database_url: str = "postgresql+psycopg://flashreserve:flashreserve@localhost:5432/flashreserve"
    db_pool_size: int = Field(default=10, ge=1)
    db_max_overflow: int = Field(default=20, ge=0)
    db_pool_timeout: int = Field(default=30, ge=1)
    db_pool_recycle: int = Field(default=1800, ge=1)
    jwt_secret_key: str = "development-only-change-this-secret-before-deployment"
    access_token_minutes: int = Field(default=15, ge=1, le=60)
    redis_url: str = "redis://localhost:6379/0"
    rabbitmq_url: str = "amqp://flashreserve:flashreserve@localhost:5672//"
    otel_exporter_otlp_traces_endpoint: str = "http://localhost:4318/v1/traces"
    cache_ttl_seconds: int = Field(default=30, ge=1, le=3600)
    reservation_ttl_seconds: int = Field(default=600, ge=30, le=3600)

    @model_validator(mode="after")
    def validate_production_secrets(self) -> "Settings":
        if self.app_env.lower() == "production" and (
            self.jwt_secret_key == "development-only-change-this-secret-before-deployment"
            or len(self.jwt_secret_key) < 32
        ):
            raise ValueError("JWT_SECRET_KEY must be at least 32 characters in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
