"""配置与密钥管理。

约定：
- 配置只从环境变量与 `.env` 读取，禁止在代码中写死环境差异。
- 密钥类字段一律使用 ``SecretStr``，禁止整体打印 Settings。
- 新模块按前缀扩展命名空间（#8 ``S3_``、#12 ``AI_``），不在业务代码里读裸环境变量。
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

AppEnv = Literal["dev", "test", "prod"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        case_sensitive=False,
    )

    app_env: AppEnv = "dev"
    app_name: str = "eelab-backend"
    app_version: str = "0.1.0"
    git_sha: str = "unknown"

    api_v1_prefix: str = "/api/v1"
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]

    log_level: str = "INFO"
    log_json: bool = False

    database_url: str = "mysql+pymysql://eelab:eelab@127.0.0.1:3306/eelab?charset=utf8mb4"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_recycle_s: int = 1800
    db_echo: bool = False

    redis_url: str = "redis://127.0.0.1:6379/0"
    celery_broker_url: str = "redis://127.0.0.1:6379/1"
    celery_result_backend: str = "redis://127.0.0.1:6379/2"

    ai_default_provider: str = "openai"
    ai_default_model: str = "gpt-4o-mini"
    ai_fallback_providers: Annotated[list[str], NoDecode] = []
    ai_timeout_s: float = 60.0
    ai_max_retries: int = 2
    ai_retry_backoff_s: float = 1.0
    ai_openai_base_url: str = "https://api.openai.com/v1"
    ai_openai_api_key: SecretStr | None = None
    ai_anthropic_base_url: str = "https://api.anthropic.com/v1"
    ai_anthropic_api_key: SecretStr | None = None
    ai_input_cost_per_million_tokens: float = 0.0
    ai_output_cost_per_million_tokens: float = 0.0

    @field_validator("cors_origins", "ai_fallback_providers", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @model_validator(mode="after")
    def _check_prod_hardening(self) -> Settings:
        if self.app_env == "prod" and "*" in self.cors_origins:
            raise ValueError("生产环境禁止使用通配 CORS 来源")
        return self

    @property
    def is_prod(self) -> bool:
        return self.app_env == "prod"

    @property
    def docs_enabled(self) -> bool:
        return not self.is_prod


@lru_cache
def get_settings() -> Settings:
    return Settings()
